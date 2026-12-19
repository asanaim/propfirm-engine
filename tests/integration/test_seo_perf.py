"""SEO engine M3 against PostgreSQL (D-15.154): the weekly page speed run
through the job runner, with PageSpeed Insights and CrUX answered by a
mock: the sample, the stored measures, a repeated or retried run measuring
nothing twice, the poor LCP alert, a page Lighthouse cannot measure, the
key kept out of errors and the time budget."""

import asyncio
import random
from collections.abc import Callable
from datetime import date
from typing import Any

import asyncpg
import httpx
import pytest
from prometheus_client import REGISTRY

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.google import Row
from propfirm.seo_engine.ingest import SearchStore
from propfirm.seo_engine.inventory import Observed, PageStore
from propfirm.seo_engine.jobs import PERF_WEEKLY, jobs
from propfirm.seo_engine.perf import CRUX_API, PSI_API, PageSpeed, Perf, PerfStore
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import JobSpec, Runner
from propfirm.seo_engine.store import JobStore, migrate

pytestmark = pytest.mark.integration

SITE = "https://pipridge.example"
KEY = "test-google-key-123"
T0 = 1_797_825_600_000  # 2026-12-21T04:00:00Z, a Monday
RUN_KEY = "perf_weekly:2026-12-21T04:00Z"


class Google:
    def __init__(self) -> None:
        self.lcp: dict[str, int] = {}  # page -> field LCP (ms); absent: no field data
        self.page_status: dict[str, int] = {}
        self.status = 200
        self.crux_status = 200
        self.calls: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.params["key"] == KEY
        url = str(request.url.copy_with(query=None))
        if url == CRUX_API:
            self.calls.append(("crux", request.read().decode()))
            if self.crux_status != 200:
                return httpx.Response(self.crux_status, json={"error": {"message": "x"}})
            return httpx.Response(200, json={"record": {"metrics": {
                "largest_contentful_paint": {"percentiles": {"p75": 2400}},
                "interaction_to_next_paint": {"percentiles": {"p75": 150}},
                "cumulative_layout_shift": {"percentiles": {"p75": "0.08"}},
            }}})  # fmt: skip
        assert url == PSI_API
        page = request.url.params["url"]
        strategy = request.url.params["strategy"]
        assert request.url.params["category"] == "performance"
        self.calls.append((page, strategy))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "slow down"}})
        if page in self.page_status:
            return httpx.Response(self.page_status[page], json={"error": {
                "message": "Lighthouse returned error: NO_FCP"}})  # fmt: skip
        body: dict[str, Any] = {"lighthouseResult": {
            "audits": {"largest-contentful-paint": {"numericValue": 1800.4},
                       "cumulative-layout-shift": {"numericValue": 0.01},
                       "total-blocking-time": {"numericValue": 50}},
            "categories": {"performance": {"score": 0.97}}}}  # fmt: skip
        if page in self.lcp:
            body["loadingExperience"] = {"metrics": {
                "LARGEST_CONTENTFUL_PAINT_MS": {"percentile": self.lcp[page]},
                "INTERACTION_TO_NEXT_PAINT": {"percentile": 120},
                "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 2}}}  # fmt: skip
        else:
            body["loadingExperience"] = {"origin_fallback": True, "metrics": {}}
        return httpx.Response(200, json=body)


class Clock:
    def __init__(self, step: int = 0) -> None:
        self.ms = T0 + 1_000
        self.step = step

    def __call__(self) -> int:
        self.ms += self.step
        return self.ms


def run(scenario: Callable[[], object]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


async def _setup(
    database_url: str, schema: str, g: Google, clock: Clock, **perf: int
) -> tuple[asyncpg.Pool, JobStore, Runner, Perf, httpx.AsyncClient]:
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=6)
    async with pool.acquire() as conn:
        await migrate(conn, schema)
    pages = PageStore(pool, schema)
    for path in ("/", "/shop", "/rules/a", "/rules/b", "/legal/terms", "/missing"):
        status = 404 if path == "/missing" else 200
        await pages.observe(Observed(SITE + path, status, "h", "t"), T0 - 86_400_000)
    search = SearchStore(pool, schema)
    row = Row(("2026-12-10", "prop firm", SITE + "/rules/b", "bgd", "MOBILE"), 30, 400, 4.0)
    await search.put_gsc([row], T0 - 86_400_000)
    http = httpx.AsyncClient(transport=httpx.MockTransport(g.handler))
    handler = Perf(PerfStore(pool, schema), pages, search, PageSpeed(http, Secret(KEY)), SITE,
                   **perf)  # fmt: skip
    store = JobStore(pool, schema)
    runner = Runner(store, QuotaLedger(pool, schema, {"psi": 20_000}, {}),
                    [JobSpec("perf_weekly", PERF_WEEKLY, handler)], "w1", 900_000, clock,
                    random.Random(1))  # fmt: skip
    return pool, store, runner, handler, http


def alerts(kind: str) -> float:
    return (
        REGISTRY.get_sample_value("propfirm_seo_alerts_total", {"severity": "high", "kind": kind})
        or 0.0
    )


def test_weekly_run_measures_the_sample_once(database_url: str, pg_schema: str) -> None:
    g = Google()
    g.lcp = {SITE + "/shop": 4_300, SITE + "/": 2_000}

    async def scenario() -> None:
        pool, store, runner, handler, http = await _setup(
            database_url, pg_schema, g, Clock(), per_type=1, parallel=2
        )
        before = alerts("lcp_poor")
        try:
            assert await runner.tick() == 1
            [r] = await store.runs("perf_weekly", RUN_KEY)
            assert r.outcome == "ok" and r.units == 2 + 4 * 2  # CrUX twice, 4 pages x 2
            # one page per type; the rule page with clicks, never the 404
            pages = {c[0] for c in g.calls if c[0] != "crux"}
            assert pages == {SITE + "/", SITE + "/shop", SITE + "/rules/b", SITE + "/legal/terms"}
            got = await pool.fetch(
                f"SELECT scope, url, form_factor, source, lcp_ms, inp_ms, cls_milli, tbt_ms, "
                f"score FROM {pg_schema}.perf_samples WHERE url IN ($1, $2) "
                "ORDER BY scope, url, form_factor, source",
                SITE, SITE + "/shop",
            )  # fmt: skip
            assert [tuple(x) for x in got] == [
                ("origin", SITE, "desktop", "field", 2400, 150, 80, None, None),
                ("origin", SITE, "phone", "field", 2400, 150, 80, None, None),
                ("url", SITE + "/shop", "desktop", "field", 4300, 120, 20, None, None),
                ("url", SITE + "/shop", "desktop", "lab", 1800, None, 10, 50, 97),
                ("url", SITE + "/shop", "phone", "field", 4300, 120, 20, None, None),
                ("url", SITE + "/shop", "phone", "lab", 1800, None, 10, 50, 97),
            ]  # fmt: skip
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.perf_samples") == 14
            # the shop page's field LCP is poor on both form factors: two alerts
            assert alerts("lcp_poor") - before == 2
            gauge = REGISTRY.get_sample_value(
                "propfirm_seo_perf_poor", {"metric": "lcp", "form_factor": "phone"}
            )
            assert gauge == 1
            # the same week's slot run again measures nothing twice
            calls = len(g.calls)
            await handler(_ctx(runner, store))
            assert len(g.calls) == calls and handler.last.skipped == 2 + 8
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.perf_samples") == 14
            # the samples refuse change and deletion (AC27)
            for sql in (f"UPDATE {pg_schema}.perf_samples SET lcp_ms = 1",
                        f"DELETE FROM {pg_schema}.perf_samples"):  # fmt: skip
                with pytest.raises(asyncpg.RaiseError):
                    await pool.execute(sql)
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def _ctx(runner: Runner, store: JobStore) -> Any:
    from propfirm.seo_engine.runner import JobContext

    return JobContext("perf_weekly", RUN_KEY, 2, T0, runner._now, runner._quota,
                      runner.breakers)  # fmt: skip


def test_next_week_alerts_only_on_a_move_to_poor(database_url: str, pg_schema: str) -> None:
    g = Google()
    g.lcp = {SITE + "/shop": 4_300, SITE + "/": 3_000}

    async def scenario() -> None:
        clock = Clock()
        pool, _, runner, _, http = await _setup(database_url, pg_schema, g, clock, per_type=1)
        try:
            await runner.tick()
            before = alerts("lcp_poor")
            g.lcp = {SITE + "/shop": 4_500, SITE + "/": 4_100}  # shop stays poor, home turns
            clock.ms += 7 * 86_400_000
            assert await runner.tick() == 1
            assert alerts("lcp_poor") - before == 2  # home, phone and desktop
            assert (
                await pool.fetchval(f"SELECT count(DISTINCT run_key) FROM {pg_schema}.perf_samples")
                == 2
            )
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_a_page_lighthouse_cannot_measure_is_kept_with_its_error(
    database_url: str, pg_schema: str
) -> None:
    g = Google()
    g.page_status = {SITE + "/legal/terms": 500}
    g.crux_status = 404  # too few Chrome visits: no origin row, not a failure

    async def scenario() -> None:
        pool, store, runner, handler, http = await _setup(
            database_url, pg_schema, g, Clock(), per_type=1
        )
        try:
            await runner.tick()
            [r] = await store.runs("perf_weekly", RUN_KEY)
            assert r.outcome == "ok"
            rows = await pool.fetch(
                f"SELECT form_factor, error FROM {pg_schema}.perf_samples "
                "WHERE url = $1 ORDER BY form_factor",
                SITE + "/legal/terms",
            )
            assert [tuple(x) for x in rows] == [
                ("desktop", "HTTP 500 Lighthouse returned error: NO_FCP"),
                ("phone", "HTTP 500 Lighthouse returned error: NO_FCP"),
            ]
            assert handler.last.errors == 2
            assert (
                await pool.fetchval(
                    f"SELECT count(*) FROM {pg_schema}.perf_samples WHERE scope = 'origin'"
                )
                == 0
            )
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


@pytest.mark.parametrize(
    ("status", "crux_status", "outcome", "cls"),
    [(429, 200, "retry", "http_429"), (503, 200, "retry", "http_503"),
     (403, 200, "dead", "fatal"), (200, 403, "dead", "fatal"), (200, 500, "retry", "http_500")],
)  # fmt: skip
def test_failures_are_classed_and_never_show_the_key(
    database_url: str, pg_schema: str, status: int, crux_status: int, outcome: str, cls: str
) -> None:
    g = Google()
    g.status, g.crux_status = status, crux_status

    async def scenario() -> None:
        pool, store, runner, _, http = await _setup(database_url, pg_schema, g, Clock())
        try:
            await runner.tick()
            [r] = await store.runs("perf_weekly", RUN_KEY)
            assert (r.outcome, r.error_class) == (outcome, cls)
            assert r.error is not None and KEY not in r.error
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_a_retry_after_429_measures_only_what_is_left(database_url: str, pg_schema: str) -> None:
    g = Google()

    async def scenario() -> None:
        clock = Clock()
        pool, store, runner, _, http = await _setup(
            database_url, pg_schema, g, clock, per_type=1, parallel=1
        )
        try:
            original = g.handler

            def limited(request: httpx.Request) -> httpx.Response:
                psi = [c for c in g.calls if c[0] != "crux"]
                g.status = 429 if len(psi) == 3 else 200  # the fourth page call is refused
                return original(request)

            http._transport = httpx.MockTransport(limited)
            await runner.tick()
            stored = await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.perf_samples")
            assert stored == 2 + 3  # both origin rows, three lab rows
            clock.ms += 120_000  # past the first retry delay
            g.status = 200
            http._transport = httpx.MockTransport(original)
            calls = len(g.calls)
            await runner.tick()
            runs = await store.runs("perf_weekly", RUN_KEY)
            assert [x.outcome for x in runs] == ["retry", "ok"]
            assert len(g.calls) - calls == 8 - 3  # the five page calls left, no CrUX again
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.perf_samples") == 2 + 8
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_the_time_budget_leaves_the_rest_for_next_week(database_url: str, pg_schema: str) -> None:
    g = Google()

    async def scenario() -> None:
        # the clock moves 10 s each time it is read; a 60 s budget
        pool, store, runner, handler, http = await _setup(
            database_url, pg_schema, g, Clock(step=10_000), per_type=1, parallel=1,
            budget_ms=60_000,
        )  # fmt: skip
        try:
            await runner.tick()
            [r] = await store.runs("perf_weekly", RUN_KEY)
            assert r.outcome == "ok"
            assert handler.last.left > 0
            assert handler.last.left + len([c for c in g.calls if c[0] != "crux"]) == 8
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_jobs_register_perf_with_the_site_and_key(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        http = httpx.AsyncClient()
        try:
            base = {"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema,
                    "SEO_SITE_URL": SITE}  # fmt: skip
            names = [s.name for s in jobs(SeoConfig.from_env(base), pool, http,
                                          env={"SEO_GOOGLE_API_KEY": KEY})]  # fmt: skip
            assert names == ["inventory", "audit", "watch", "perf_weekly"]
            no_site = {"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema}
            assert jobs(SeoConfig.from_env(no_site), pool, http,
                        env={"SEO_GOOGLE_API_KEY": KEY}) == ()  # fmt: skip
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_clicks_since_sums_search_console_clicks(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        try:
            async with pool.acquire() as conn:
                await migrate(conn, pg_schema)
            search = SearchStore(pool, pg_schema)
            rows = [Row((d, q, SITE + "/", "bgd", "MOBILE"), c, 10, 1.0)
                    for d, q, c in (("2026-11-01", "a", 5), ("2026-12-01", "a", 3),
                                    ("2026-12-02", "b", 4))]  # fmt: skip
            await search.put_gsc(rows, T0)
            assert await search.clicks_since(date(2026, 11, 23)) == {SITE + "/": 7}
        finally:
            await pool.close()

    run(scenario)
