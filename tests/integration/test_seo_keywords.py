"""SEO engine M6 against PostgreSQL (D-15.158): the weekly keyword run
through the job runner with DataForSEO answered by a mock: Search Console
queries, seed expansion, volume lookup, clusters and targets; the vendor's
cost settled in the quota ledger; a repeated run paying nothing twice; the
monthly cap stopping a call before it is made; Search Console only without
the login; failures with the login kept out of the run log."""

import asyncio
import base64
import json
import random
from collections.abc import Callable
from typing import Any

import asyncpg
import httpx
import pytest

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.dataforseo import API, IDEAS_PATH, VOLUME_PATH, DataForSeo
from propfirm.seo_engine.google import Row
from propfirm.seo_engine.ingest import SearchStore
from propfirm.seo_engine.inventory import Observed, PageStore
from propfirm.seo_engine.jobs import KEYWORDS_WEEKLY, jobs
from propfirm.seo_engine.keywords import Keywords, KeywordStore
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import JobSpec, Runner
from propfirm.seo_engine.store import JobStore, migrate

pytestmark = pytest.mark.integration

SITE = "https://pipridge.example"
LOGIN, PASSWORD = "ops@pipridge.example", "dfs-pass-123"  # pragma: allowlist secret
T0 = 1_797_840_000_000  # 2026-12-21T08:00:00Z, a Monday
RUN_KEY = "keywords_weekly:2026-12-21T08:00Z"


class Vendor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.status = 20000

    def handler(self, request: httpx.Request) -> httpx.Response:
        expected = base64.b64encode(f"{LOGIN}:{PASSWORD}".encode()).decode()
        assert request.headers["authorization"] == f"Basic {expected}"
        [task] = json.loads(request.content)
        assert (task["location_code"], task["language_code"]) == (2840, "en")
        path = str(request.url).removeprefix(API)
        self.calls.append((path, task))
        if self.status != 20000:
            return httpx.Response(200, json={"status_code": self.status, "tasks": []})
        if path == IDEAS_PATH:
            seed = task["keywords"][0]
            items = [
                {"keyword": f"{seed} uk", "keyword_info": {"search_volume": 320}},
                {"keyword": f"cheap {seed}", "keyword_info": {"search_volume": 5}},
                {"keyword": "weather today", "keyword_info": {"search_volume": 9000}},
            ]
            return httpx.Response(
                200,
                json={
                    "status_code": 20000,
                    "cost": 0.0954,
                    "tasks": [{"status_code": 20000, "cost": 0.0954, "result": [{"items": items}]}],
                },
            )
        assert path == VOLUME_PATH
        result = [{"keyword": k, "search_volume": 1000 + i} for i, k in enumerate(task["keywords"])]
        return httpx.Response(200, json={"status_code": 20000, "cost": 0.075, "tasks": [
            {"status_code": 20000, "cost": 0.075, "result": result}]})  # fmt: skip


class Clock:
    def __init__(self) -> None:
        self.ms = T0 + 1_000

    def __call__(self) -> int:
        return self.ms


def run(scenario: Callable[[], object]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


async def _setup(
    database_url: str, schema: str, vendor: Vendor | None, clock: Clock,
    caps: dict[str, int] | None = None, **kw: Any,
) -> tuple[asyncpg.Pool, JobStore, Runner, Keywords, httpx.AsyncClient]:  # fmt: skip
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await migrate(conn, schema)
    pages = PageStore(pool, schema)
    for path, title in (("/rules/a", "Prop firm rules"), ("/shop", "Instant funding prop firm")):
        await pages.observe(Observed(SITE + path, 200, "h", title), T0 - 86_400_000)
    search = SearchStore(pool, schema)
    await search.put_gsc([
        Row(("2026-12-10", "prop firm rules", SITE + "/rules/a", "bgd", "MOBILE"), 9, 300, 4.0),
        Row(("2026-12-11", "Prop Firms rules", SITE + "/rules/a", "bgd", "MOBILE"), 1, 20, 6.0),
        Row(("2026-12-10", "rare query", SITE + "/", "bgd", "MOBILE"), 0, 3, 40.0),
    ], T0)  # fmt: skip
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(vendor.handler if vendor else lambda r: httpx.Response(500))
    )
    client = None if vendor is None else DataForSeo(http, Secret(LOGIN), Secret(PASSWORD), 2840,
                                                    "en")  # fmt: skip
    handler = Keywords(KeywordStore(pool, schema), search, pages, client,
                       seeds=("prop firm", "pipridge"), **kw)  # fmt: skip
    store = JobStore(pool, schema)
    runner = Runner(store, QuotaLedger(pool, schema, {}, caps or {"dataforseo": 2_000}),
                    [JobSpec("keywords_weekly", KEYWORDS_WEEKLY, handler)], "w1", 900_000,
                    clock, random.Random(1))  # fmt: skip
    return pool, store, runner, handler, http


def test_weekly_run_builds_keywords_and_clusters(database_url: str, pg_schema: str) -> None:
    v = Vendor()

    async def scenario() -> None:
        pool, store, runner, handler, http = await _setup(
            database_url, pg_schema, v, Clock(), ideas_per_week=2
        )
        try:
            assert await runner.tick() == 1
            [r] = await store.runs("keywords_weekly", RUN_KEY)
            assert r.outcome == "ok"
            # two idea calls ($0.0954 each), one volume task ($0.075), as the vendor billed
            assert [p for p, _ in v.calls] == [IDEAS_PATH, IDEAS_PATH, VOLUME_PATH]
            assert (r.units, r.cost_micro) == (3, 95_400 * 2 + 75_000)
            # the ledger holds each reservation at list price and its settlement to the
            # billed cost: together, this month's spend
            spent = await pool.fetchval(
                f"SELECT sum(cost_micro) FROM {pg_schema}.quota_ledger "
                "WHERE provider = 'dataforseo'"
            )
            assert spent == 265_800
            got = {x["keyword"]: (x["source"], x["volume_source"]) for x in await pool.fetch(
                f"SELECT keyword, source, volume_source FROM {pg_schema}.keywords")}  # fmt: skip
            # Search Console's queries at 10 impressions or more; ideas sharing a word with
            # their seed and at 10 searches or more; the rare query, the cheap and the
            # unrelated idea left out
            assert set(got) == {"prop firm rules", "prop firms rules", "prop firm uk",
                                "pipridge uk"}  # fmt: skip
            assert got["prop firm uk"] == ("ideas", "dataforseo_labs")
            assert got["prop firm rules"] == ("gsc", "google_ads")
            assert handler.last.from_gsc == 2 and handler.last.from_ideas == 2
            rules = await pool.fetchrow(
                f"SELECT * FROM {pg_schema}.clusters WHERE signature = 'firm prop rule'"
            )
            assert rules is not None
            assert (rules["keywords"], rules["intent"], rules["target_url"],
                    rules["target_source"], rules["clicks_28d"]) == (
                2, "informational", SITE + "/rules/a", "gsc", 10)  # fmt: skip
            # the same week again pays for nothing
            calls = len(v.calls)
            await handler(_ctx(runner))
            assert len(v.calls) == calls
            assert (
                await pool.fetchval(
                    f"SELECT count(*) FROM {pg_schema}.dataforseo_calls WHERE run_key = $1", RUN_KEY
                )
                == 3
            )
            for sql in (f"UPDATE {pg_schema}.keyword_volumes SET volume = 1",
                        f"DELETE FROM {pg_schema}.keywords"):  # fmt: skip
                with pytest.raises(asyncpg.RaiseError):
                    await pool.execute(sql)
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def _ctx(runner: Runner) -> Any:
    from propfirm.seo_engine.runner import JobContext

    return JobContext("keywords_weekly", RUN_KEY, 2, T0, runner._now, runner._quota,
                      runner.breakers)  # fmt: skip


def test_the_monthly_cap_stops_a_call_before_it_is_made(database_url: str, pg_schema: str) -> None:
    v = Vendor()

    async def scenario() -> None:
        pool, store, runner, _, http = await _setup(
            database_url, pg_schema, v, Clock(), caps={"dataforseo": 0}
        )
        try:
            await runner.tick()
            [r] = await store.runs("keywords_weekly", RUN_KEY)
            assert (r.outcome, r.error_class) == ("paused", "monthly_cap")
            assert v.calls == []
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_without_the_login_keywords_come_from_search_console(
    database_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        pool, store, runner, handler, http = await _setup(database_url, pg_schema, None, Clock())
        try:
            await runner.tick()
            [r] = await store.runs("keywords_weekly", RUN_KEY)
            assert (r.outcome, r.cost_micro) == ("ok", 0)
            assert handler.last.from_gsc == 2 and handler.last.volumes == 0
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.clusters") == 1
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


@pytest.mark.parametrize(("status", "outcome", "cls"),
                         [(40100, "dead", "fatal"), (50000, "retry", "http_500")])  # fmt: skip
def test_vendor_failures_keep_the_login_out(
    database_url: str, pg_schema: str, status: int, outcome: str, cls: str
) -> None:
    v = Vendor()
    v.status = status

    async def scenario() -> None:
        pool, store, runner, _, http = await _setup(database_url, pg_schema, v, Clock())
        try:
            await runner.tick()
            [r] = await store.runs("keywords_weekly", RUN_KEY)
            assert (r.outcome, r.error_class) == (outcome, cls)
            assert r.error is not None and PASSWORD not in r.error and LOGIN not in r.error
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_jobs_register_keywords(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        http = httpx.AsyncClient()
        try:
            base = {"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema}
            assert jobs(SeoConfig.from_env(base), pool, http, env={}) == ()
            names = [
                s.name
                for s in jobs(
                    SeoConfig.from_env(base),
                    pool,
                    http,
                    env={"SEO_DATAFORSEO_LOGIN": LOGIN, "SEO_DATAFORSEO_PASSWORD": PASSWORD},
                )
            ]
            assert names == ["keywords_weekly"]
            # the login alone, without its password, pays for nothing
            only = jobs(SeoConfig.from_env(base), pool, http, env={"SEO_DATAFORSEO_LOGIN": LOGIN})
            assert only == ()
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)
