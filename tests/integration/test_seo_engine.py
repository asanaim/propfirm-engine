"""SEO engine M0 against PostgreSQL (D-15.143; blueprint phase P1 tests):
one job per slot, leases, retries with a run log, the dead letter state,
pausing on a quota or spend cap, the quota ledger and the breaker."""

import asyncio
import random
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
import pytest

from propfirm.seo_engine.errors import Fatal, OverBudget, ProviderError
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import JobContext, JobSpec, Runner, Spent
from propfirm.seo_engine.schedule import Schedule
from propfirm.seo_engine.store import JobStore, Run, migrate

pytestmark = pytest.mark.integration

T0 = 1_797_487_200_000  # 2026-12-17T06:00:00Z
DAILY = Schedule("daily", hour=6)


class Clock:
    def __init__(self, ms: int) -> None:
        self.ms = ms

    def __call__(self) -> int:
        return self.ms


async def _setup(
    database_url: str,
    schema: str,
    handlers: dict[str, Callable[[JobContext], Awaitable[None]]],
    quotas: dict[str, int] | None = None,
    caps: dict[str, int] | None = None,
    worker: str = "w1",
) -> tuple[asyncpg.Pool, JobStore, QuotaLedger, Runner, Clock]:
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        assert await migrate(conn, schema) == [1, 2, 3, 4, 5, 6, 7]
        assert await migrate(conn, schema) == []  # a second start applies nothing
    store = JobStore(pool, schema)
    quota = QuotaLedger(pool, schema, quotas or {}, caps or {})
    clock = Clock(T0 + 1_000)
    specs = [JobSpec(name, DAILY, h) for name, h in handlers.items()]
    runner = Runner(store, quota, specs, worker, 900_000, clock, random.Random(1))
    return pool, store, quota, runner, clock


def run(coro: Awaitable[Any]) -> Any:
    return asyncio.run(coro)


def test_a_slot_runs_once_however_often_the_runner_ticks(database_url: str, pg_schema: str) -> None:
    calls: list[str] = []

    async def handler(ctx: JobContext) -> None:
        calls.append(ctx.key)

    async def scenario() -> None:
        pool, store, _, runner, clock = await _setup(database_url, pg_schema, {"gsc": handler})
        try:
            assert await runner.tick() == 1
            assert await runner.tick() == 0  # same slot: nothing new
            clock.ms += 3_600_000
            assert await runner.tick() == 0
            assert calls == ["gsc:2026-12-17T06:00Z"]
            job = await store.get("gsc", "gsc:2026-12-17T06:00Z")
            assert job is not None and job.status == "done" and job.attempt == 1
            runs = await store.runs("gsc", job.key)
            assert [(r.outcome, r.attempt, r.worker) for r in runs] == [("ok", 1, "w1")]
            clock.ms += 86_400_000  # the next day's slot
            assert await runner.tick() == 1
            assert calls[-1] == "gsc:2026-12-18T06:00Z"
            # the run log refuses changes
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"UPDATE {pg_schema}.job_runs SET outcome = 'dead'")
        finally:
            await pool.close()

    run(scenario())


def test_a_429_is_retried_after_about_a_minute_and_logged(
    database_url: str, pg_schema: str
) -> None:
    answers = [429, 503, None]

    async def handler(ctx: JobContext) -> None:
        status = answers.pop(0)

        async def call() -> str:
            if status is not None:
                raise ProviderError("gsc", status, "slow down")
            return "rows"

        await ctx.call("gsc", 1, 0, call)

    async def scenario() -> None:
        pool, store, quota, runner, clock = await _setup(database_url, pg_schema, {"gsc": handler})
        try:
            assert await runner.tick() == 1
            key = "gsc:2026-12-17T06:00Z"
            job = await store.get("gsc", key)
            assert job is not None and job.status == "queued" and job.attempt == 1
            assert 54_000 <= job.due_ms - clock.ms <= 66_000
            assert await runner.tick() == 0  # not yet due
            clock.ms = job.due_ms
            assert await runner.tick() == 1  # 503: retried again, about 4 minutes on
            job = await store.get("gsc", key)
            assert job is not None and 216_000 <= job.due_ms - clock.ms <= 264_000
            clock.ms = job.due_ms
            assert await runner.tick() == 1
            runs = await store.runs("gsc", key)
            assert [(r.outcome, r.error_class) for r in runs] == [
                ("retry", "http_429"), ("retry", "http_503"), ("ok", None),
            ]  # fmt: skip
            assert runs[0].error is not None and "429" in runs[0].error
            assert runs[2].units == 1
            # the failed calls were given back: one unit used today
            assert (await quota.usage("gsc", clock.ms)).units_today == 1
            done = await store.get("gsc", key)
            assert done is not None and done.status == "done" and done.attempt == 3
        finally:
            await pool.close()

    run(scenario())


def test_dead_letter_after_the_retries_and_revive(database_url: str, pg_schema: str) -> None:
    async def handler(ctx: JobContext) -> None:
        async def call() -> None:
            raise ProviderError("bing", 500)

        await ctx.call("bing", 1, 0, call)

    async def scenario() -> None:
        pool, store, _, runner, clock = await _setup(database_url, pg_schema, {"bing": handler})
        try:
            key = "bing:2026-12-17T06:00Z"
            for _ in range(4):
                await runner.tick()
                job = await store.get("bing", key)
                assert job is not None
                clock.ms = max(clock.ms, job.due_ms)
            job = await store.get("bing", key)
            assert job is not None and job.status == "dead" and job.attempt == 4
            outcomes = [r.outcome for r in await store.runs("bing", key)]
            assert outcomes == ["retry", "retry", "retry", "dead"]
            assert [j.key for j in await store.dead()] == [key]
            assert await store.revive("bing", key, clock.ms)
            assert not await store.revive("bing", key, clock.ms)  # only a dead job
            again = await store.get("bing", key)
            assert again is not None and again.status == "queued" and again.attempt == 0
        finally:
            await pool.close()

    run(scenario())


@pytest.mark.parametrize(
    ("exc", "cls"),
    [(ProviderError("gsc", 403, "forbidden"), "http_403"), (Fatal("bad"), "fatal"),
     (KeyError("bug"), "fault")],
)  # fmt: skip
def test_failures_a_retry_cannot_fix_go_dead_at_once(
    database_url: str, pg_schema: str, exc: Exception, cls: str
) -> None:
    async def handler(ctx: JobContext) -> None:
        raise exc

    async def scenario() -> None:
        pool, store, _, runner, _ = await _setup(database_url, pg_schema, {"gsc": handler})
        try:
            await runner.tick()
            key = "gsc:2026-12-17T06:00Z"
            job = await store.get("gsc", key)
            assert job is not None and job.status == "dead" and job.attempt == 1
            [r] = await store.runs("gsc", key)
            assert (r.outcome, r.error_class) == ("dead", cls)
        finally:
            await pool.close()

    run(scenario())


def test_over_the_daily_quota_the_job_pauses_until_tomorrow(
    database_url: str, pg_schema: str
) -> None:
    async def handler(ctx: JobContext) -> None:
        async def call() -> None:
            return None

        for _ in range(3):
            await ctx.call("gsc_url_inspection", 1, 0, call)

    async def scenario() -> None:
        pool, store, quota, runner, clock = await _setup(
            database_url, pg_schema, {"inspect": handler}, quotas={"gsc_url_inspection": 2}
        )
        try:
            await runner.tick()
            key = "inspect:2026-12-17T06:00Z"
            job = await store.get("inspect", key)
            assert job is not None and job.status == "queued"
            assert job.attempt == 0  # pausing uses no attempt
            assert job.due_ms == T0 + 18 * 3_600_000  # next UTC midnight
            [r] = await store.runs("inspect", key)
            assert (r.outcome, r.error_class, r.units) == ("paused", "daily_quota", 2)
            assert (await quota.usage("gsc_url_inspection", clock.ms)).units_today == 2
        finally:
            await pool.close()

    run(scenario())


def test_spend_cap_and_settlement(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool, _, quota, _, clock = await _setup(
            database_url,
            pg_schema,
            {},
            caps={"dataforseo": 1},  # 1 cent = 10,000 micro
        )
        try:
            r1 = await quota.reserve("dataforseo", 1, 6_000, clock.ms, "serp", "k")
            with pytest.raises(OverBudget) as caught:
                await quota.reserve("dataforseo", 1, 6_000, clock.ms)
            assert caught.value.reason == "monthly_cap"
            assert caught.value.resume_ms == 1_798_761_600_000  # 2027-01-01
            await quota.settle(r1, 1, 600, clock.ms)  # it really cost $0.0006
            u = await quota.usage("dataforseo", clock.ms)
            assert (u.units_today, u.cost_month_micro, u.cap_month_micro) == (1, 600, 10_000)
            r2 = await quota.reserve("dataforseo", 1, 6_000, clock.ms)
            await quota.release(r2, clock.ms)
            u = await quota.usage("dataforseo", clock.ms)
            assert u.cost_month_micro == 600
            with pytest.raises(asyncpg.UniqueViolationError):
                await quota.settle(r1, 1, 600, clock.ms)  # a reservation settles once
            with pytest.raises(ValueError):
                await quota.reserve("dataforseo", -1, 0, clock.ms)
            # a provider with no quota and no cap is metered, not limited
            await quota.reserve("bing", 10_000, 0, clock.ms)
            assert (await quota.usage("bing", clock.ms)).quota_today is None
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"DELETE FROM {pg_schema}.quota_ledger")
        finally:
            await pool.close()

    run(scenario())


def test_call_records_what_was_really_spent(database_url: str, pg_schema: str) -> None:
    async def handler(ctx: JobContext) -> None:
        async def call() -> int:
            return 7  # results returned

        got = await ctx.call("dataforseo", 10, 6_000, call, lambda n: Spent(n, n * 600))
        assert got == 7

    async def scenario() -> None:
        pool, store, quota, runner, clock = await _setup(
            database_url, pg_schema, {"serp": handler}, caps={"dataforseo": 2_000}
        )
        try:
            await runner.tick()
            [r] = await store.runs("serp", "serp:2026-12-17T06:00Z")
            assert (r.outcome, r.units, r.cost_micro) == ("ok", 7, 4_200)
            u = await quota.usage("dataforseo", clock.ms)
            assert (u.units_today, u.cost_month_micro) == (7, 4_200)
        finally:
            await pool.close()

    run(scenario())


def test_breaker_opens_and_waits_out_its_hour(database_url: str, pg_schema: str) -> None:
    async def handler(ctx: JobContext) -> None:
        async def call() -> None:
            raise ProviderError("psi", 503)

        await ctx.call("psi", 1, 0, call)

    async def scenario() -> None:
        pool, store, _, runner, clock = await _setup(database_url, pg_schema, {"perf": handler})
        try:
            for _ in range(4):  # four failures in a row already
                runner.breakers.failure("psi", clock.ms)
            await runner.tick()  # the fifth failure opens it
            assert runner.breakers.is_open("psi", clock.ms)
            job = await store.get("perf", "perf:2026-12-17T06:00Z")
            assert job is not None and job.status == "queued"
            clock.ms = job.due_ms
            await runner.tick()  # refused at once: waits for the breaker
            job = await store.get("perf", "perf:2026-12-17T06:00Z")
            assert job is not None and job.due_ms >= runner.breakers.open_until("psi")
            runs = await store.runs("perf", job.key)
            assert runs[-1].error_class == "breaker_open"
        finally:
            await pool.close()

    run(scenario())


def test_a_lost_lease_is_taken_over_and_the_old_worker_writes_nothing(
    database_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        pool, store, _, _, clock = await _setup(database_url, pg_schema, {})
        try:
            await store.enqueue("x", "x:1", clock.ms, clock.ms)
            first = await store.claim("w1", clock.ms, 1_000, ["x"])
            assert first is not None and first.attempt == 1
            assert await store.claim("w2", clock.ms, 1_000, ["x"]) is None  # held
            clock.ms += 1_000  # the lease runs out
            second = await store.claim("w2", clock.ms, 1_000, ["x"])
            assert second is not None and second.attempt == 2 and second.lease_owner == "w2"
            late = Run("x", "x:1", 1, "w1", 0, 1, "ok", None, None, 0, 0)
            assert not await store.record(first, late)  # w1 lost it
            assert await store.runs("x", "x:1") == []
            with pytest.raises(ValueError):
                await store.record(second, Run("x", "x:1", 2, "w2", 0, 1, "retry", None, None,
                                               0, 0))  # fmt: skip
        finally:
            await pool.close()

    run(scenario())


def test_a_job_that_keeps_stopping_its_worker_goes_dead(database_url: str, pg_schema: str) -> None:
    ran: list[int] = []

    async def handler(ctx: JobContext) -> None:
        ran.append(ctx.attempt)

    async def scenario() -> None:
        pool, store, _, runner, clock = await _setup(database_url, pg_schema, {"x": handler})
        try:
            await runner.enqueue_due()
            key = "x:2026-12-17T06:00Z"
            for _ in range(4):  # four workers took it and stopped mid-run
                assert await store.claim("gone", clock.ms, 1, ["x"]) is not None
                clock.ms += 1
            assert await runner.tick() == 1
            job = await store.get("x", key)
            assert job is not None and job.status == "dead" and job.attempt == 5
            assert ran == []
        finally:
            await pool.close()

    run(scenario())


def test_runner_refuses_two_jobs_of_one_name(database_url: str, pg_schema: str) -> None:
    async def handler(ctx: JobContext) -> None:
        return None

    async def scenario() -> None:
        pool, store, quota, _, clock = await _setup(database_url, pg_schema, {})
        try:
            spec = JobSpec("a", DAILY, handler)
            with pytest.raises(ValueError):
                Runner(store, quota, [spec, spec], "w", 1, clock, random.Random(1))
        finally:
            await pool.close()

    run(scenario())


def test_run_forever_stops_when_told(database_url: str, pg_schema: str) -> None:
    calls: list[str] = []

    async def handler(ctx: JobContext) -> None:
        calls.append(ctx.key)

    async def scenario() -> None:
        pool, _, _, runner, _ = await _setup(database_url, pg_schema, {"x": handler})
        try:
            stop = asyncio.Event()
            task = asyncio.create_task(runner.run_forever(10, stop))
            await asyncio.sleep(0.2)
            stop.set()
            await asyncio.wait_for(task, 2)
            assert calls == ["x:2026-12-17T06:00Z"]
        finally:
            await pool.close()

    run(scenario())


def test_the_service_migrates_then_stops_when_told(database_url: str, pg_schema: str) -> None:
    from propfirm.seo_engine.__main__ import run as serve
    from propfirm.seo_engine.__main__ import wall_ms
    from propfirm.seo_engine.config import SeoConfig

    async def scenario() -> None:
        stop = asyncio.Event()
        stop.set()
        config = SeoConfig.from_env({"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema})
        await serve(config, stop)
        conn = await asyncpg.connect(database_url)
        try:
            assert (
                await conn.fetchval(f"SELECT max(version) FROM {pg_schema}.schema_migrations") == 7
            )
        finally:
            await conn.close()

    run(scenario())
    assert wall_ms() > T0
