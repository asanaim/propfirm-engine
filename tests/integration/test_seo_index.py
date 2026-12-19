"""SEO engine M4 against PostgreSQL (D-15.156): URL inspection and sitemap
checks through the job runner with Google answered by a mock (rows, the
inspection order and cap, a repeated run, the coverage drop and sitemap
alerts, the failures), and crawler hits counted from access log files
(verification against published ranges, a day read again, no IP kept)."""

import asyncio
import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from prometheus_client import REGISTRY

from propfirm.seo_engine import google
from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.crawlers import RANGES, CrawlerLogs, HitStore
from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.google import SearchConsole, ServiceAccount
from propfirm.seo_engine.index import IndexSampling, IndexStore
from propfirm.seo_engine.inventory import Observed, PageStore
from propfirm.seo_engine.jobs import CRAWLER_LOGS, INDEX_DAILY, jobs
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import Handler, JobSpec, Runner
from propfirm.seo_engine.schedule import Schedule
from propfirm.seo_engine.store import JobStore, migrate

pytestmark = pytest.mark.integration

SITE = "https://pipridge.example"
PROPERTY = "sc-domain:pipridge.example"
T0 = 1_797_490_800_000  # 2026-12-17T07:00:00Z
RUN_KEY = "index_daily:2026-12-17T07:00Z"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()
ACCOUNT = {"client_email": "seo@p.iam.gserviceaccount.com", "private_key_id": "k1",
           "private_key": PEM}  # fmt: skip
PATHS = ("/", "/shop", "/rules/a", "/rules/b", "/gone")


class Google:
    def __init__(self) -> None:
        self.verdicts: dict[str, str] = {}
        self.status = 200
        self.sitemap_errors = 0
        self.inspected: list[str] = []
        self.fail_after: int | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == google.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer t"
        if str(request.url) == google.INSPECT_URL:
            body = json.loads(request.content)
            assert body["siteUrl"] == PROPERTY
            if self.fail_after is not None and len(self.inspected) >= self.fail_after:
                return httpx.Response(429, json={})
            if self.status != 200:
                return httpx.Response(self.status, json={})
            url = body["inspectionUrl"]
            self.inspected.append(url)
            verdict = self.verdicts.get(url, "PASS")
            return httpx.Response(200, json={"inspectionResult": {"indexStatusResult": {
                "verdict": verdict, "coverageState": "Submitted and indexed"
                if verdict == "PASS" else "Crawled - currently not indexed",
                "robotsTxtState": "ALLOWED", "indexingState": "INDEXING_ALLOWED",
                "pageFetchState": "SUCCESSFUL", "googleCanonical": url, "userCanonical": url,
                "lastCrawlTime": "2026-12-16T10:00:00Z"}}})  # fmt: skip
        assert str(request.url) == f"{google.API}/sc-domain%3Apipridge.example/sitemaps"
        return httpx.Response(200, json={"sitemap": [{
            "path": SITE + "/sitemap.xml", "lastDownloaded": "2026-12-16T09:00:00Z",
            "errors": str(self.sitemap_errors), "warnings": "1", "isPending": False,
            "contents": [{"type": "web", "submitted": "4", "indexed": "3"}]}]})  # fmt: skip


class Clock:
    def __init__(self, ms: int = T0 + 1_000) -> None:
        self.ms = ms

    def __call__(self) -> int:
        return self.ms


def run(scenario: Callable[[], object]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


def alerts(kind: str) -> float:
    value = REGISTRY.get_sample_value(
        "propfirm_seo_alerts_total", {"severity": "high", "kind": kind}
    )
    return value or 0.0


async def _runner(
    database_url: str, schema: str, transport: httpx.MockTransport, name: str,
    schedule: Schedule, make: Callable[[asyncpg.Pool, httpx.AsyncClient], Handler],
    clock: Clock, quotas: dict[str, int] | None = None,
) -> tuple[asyncpg.Pool, JobStore, Runner, httpx.AsyncClient]:  # fmt: skip
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await migrate(conn, schema)
    pages = PageStore(pool, schema)
    for path in PATHS:
        await pages.observe(Observed(SITE + path, 404 if path == "/gone" else 200, "h", "t"),
                            T0 - 86_400_000)  # fmt: skip
    http = httpx.AsyncClient(transport=transport)
    store = JobStore(pool, schema)
    runner = Runner(store, QuotaLedger(pool, schema, quotas or {}, {}),
                    [JobSpec(name, schedule, make(pool, http))], "w1", 900_000, clock,
                    random.Random(1))  # fmt: skip
    return pool, store, runner, http


def sampling(schema: str, **kw: int) -> Callable[[asyncpg.Pool, httpx.AsyncClient], Handler]:
    def make(pool: asyncpg.Pool, http: httpx.AsyncClient) -> Handler:
        client = SearchConsole(http, ServiceAccount.parse(Secret(json.dumps(ACCOUNT))))
        return IndexSampling(IndexStore(pool, schema), PageStore(pool, schema), client,
                             PROPERTY, **kw)  # fmt: skip

    return make


def test_index_daily_inspects_and_keeps_the_answers(database_url: str, pg_schema: str) -> None:
    g = Google()
    g.verdicts = {SITE + "/rules/b": "NEUTRAL"}

    async def scenario() -> None:
        clock = Clock()
        pool, store, runner, http = await _runner(
            database_url, pg_schema, httpx.MockTransport(g.handler), "index_daily",
            INDEX_DAILY, sampling(pg_schema), clock, {"gsc_url_inspection": 1_500},
        )  # fmt: skip
        try:
            assert await runner.tick() == 1
            [r] = await store.runs("index_daily", RUN_KEY)
            assert r.outcome == "ok" and r.units == 1 + 4  # sitemaps.list, 4 inspections
            assert sorted(g.inspected) == [SITE + p for p in ("/", "/rules/a", "/rules/b",
                                                              "/shop")]  # fmt: skip
            rows = await pool.fetch(
                f"SELECT url, verdict, coverage_state, last_crawl_ms FROM "
                f"{pg_schema}.index_checks ORDER BY url"
            )
            assert [(x["url"], x["verdict"]) for x in rows] == [
                (SITE + "/", "PASS"), (SITE + "/rules/a", "PASS"), (SITE + "/rules/b", "NEUTRAL"),
                (SITE + "/shop", "PASS"),
            ]  # fmt: skip
            assert rows[0]["last_crawl_ms"] == 1_797_415_200_000  # 16 Dec, 10:00 UTC
            sm = await pool.fetchrow(f"SELECT * FROM {pg_schema}.sitemap_checks")
            assert sm is not None
            assert (sm["errors"], sm["warnings"], sm["submitted"], sm["indexed"]) == (0, 1, 4, 3)
            gauge = REGISTRY.get_sample_value("propfirm_seo_pages_indexed", {"verdict": "PASS"})
            assert gauge == 3
            # the rows refuse change and deletion (AC27)
            for sql in (f"UPDATE {pg_schema}.index_checks SET verdict = 'FAIL'",
                        f"DELETE FROM {pg_schema}.sitemap_checks"):  # fmt: skip
                with pytest.raises(asyncpg.RaiseError):
                    await pool.execute(sql)
            # the next day: two pages drop out of the index, the sitemap shows errors
            before_drop, before_sm = alerts("index_drop"), alerts("sitemap_errors")
            g.verdicts = {SITE + "/rules/b": "NEUTRAL", SITE + "/shop": "FAIL",
                          SITE + "/rules/a": "NEUTRAL"}  # fmt: skip
            g.sitemap_errors = 2
            g.inspected = []
            clock.ms += 86_400_000
            assert await runner.tick() == 1
            assert alerts("index_drop") - before_drop == 1  # 3 indexed -> 1
            assert alerts("sitemap_errors") - before_sm == 1
            # the third day the same errors raise nothing new
            clock.ms += 86_400_000
            await runner.tick()
            assert alerts("sitemap_errors") - before_sm == 1
            assert alerts("index_drop") - before_drop == 1
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_index_daily_caps_and_resumes(database_url: str, pg_schema: str) -> None:
    g = Google()
    g.fail_after = 2  # the third inspection is refused with 429

    async def scenario() -> None:
        clock = Clock()
        pool, store, runner, http = await _runner(
            database_url, pg_schema, httpx.MockTransport(g.handler), "index_daily",
            INDEX_DAILY, sampling(pg_schema, max_daily=3), clock,
        )  # fmt: skip
        try:
            await runner.tick()
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.index_checks") == 2
            g.fail_after = None
            clock.ms += 120_000
            first = list(g.inspected)
            await runner.tick()
            runs = await store.runs("index_daily", RUN_KEY)
            assert [x.outcome for x in runs] == ["retry", "ok"]
            # the retry inspects only what is left, and the day's cap of 3 holds
            assert len(g.inspected) - len(first) == 1
            assert not set(g.inspected[len(first) :]) & set(first)
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.index_checks") == 3
            # the next day starts with the page never inspected
            day1 = set(await pool.fetchval(
                f"SELECT array_agg(url) FROM {pg_schema}.index_checks WHERE run_key = $1", RUN_KEY
            ))  # fmt: skip
            never = {SITE + p for p in ("/", "/rules/a", "/rules/b", "/shop")} - day1
            assert len(never) == 1
            clock.ms += 86_400_000
            g.inspected = []
            await runner.tick()
            assert g.inspected[0] in never
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


@pytest.mark.parametrize(("status", "outcome", "cls"),
                         [(403, "dead", "fatal"), (503, "retry", "http_503")])  # fmt: skip
def test_index_daily_failures(
    database_url: str, pg_schema: str, status: int, outcome: str, cls: str
) -> None:
    g = Google()
    g.status = status

    async def scenario() -> None:
        pool, store, runner, http = await _runner(
            database_url, pg_schema, httpx.MockTransport(g.handler), "index_daily",
            INDEX_DAILY, sampling(pg_schema), Clock(),
        )  # fmt: skip
        try:
            await runner.tick()
            [r] = await store.runs("index_daily", RUN_KEY)
            assert (r.outcome, r.error_class) == (outcome, cls)
            assert r.error is not None and "PRIVATE" not in r.error
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def log_line(agent: str, ip: str, ts: float, uri: str = "/rules/a", status: int = 200) -> str:
    return json.dumps({"ts": ts, "request": {"client_ip": ip, "host": "pipridge.example",
                                             "uri": uri, "headers": {"User-Agent": [agent]}},
                       "status": status})  # fmt: skip


def test_crawler_logs_count_verify_and_replace(
    database_url: str, pg_schema: str, tmp_path: Path
) -> None:
    day1 = 1_797_465_600  # 2026-12-17T00:00Z
    log = tmp_path / "access.log"
    log.write_text("\n".join([
        log_line("Googlebot/2.1", "66.249.64.5", day1 + 10),
        log_line("Googlebot/2.1", "66.249.64.6", day1 + 20, uri="/rules/a?session=abc"),
        log_line("Googlebot/2.1", "198.51.100.7", day1 + 30),  # claims Googlebot, is not
        log_line("OAI-SearchBot/1.0", "20.42.10.1", day1 + 40, uri="/shop", status=503),
        log_line("ClaudeBot/1.0", "160.79.104.1", day1 + 50),
        log_line("Mozilla/5.0 Chrome/131", "203.0.113.1", day1 + 60),
        log_line("Googlebot/2.1", "66.249.64.5", day1 + 86_400 + 5),  # today: not read
    ]) + "\n")  # fmt: skip
    asked: list[str] = []

    def ranges(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if str(request.url) == RANGES["googlebot"]:
            return httpx.Response(200, json={"prefixes": [{"ipv4Prefix": "66.249.64.0/27"}]})
        if str(request.url) == RANGES["oai-searchbot"]:
            return httpx.Response(200, json={"prefixes": [{"ipv4Prefix": "20.42.10.0/24"}]})
        return httpx.Response(503)  # the rest cannot be fetched this run

    async def scenario() -> None:
        clock = Clock(day1 * 1000 + 86_400_000 + 3 * 3_600_000 + 1_000)  # 18 Dec, 03:00
        pool, store, runner, http = await _runner(
            database_url, pg_schema, httpx.MockTransport(ranges), "crawler_logs", CRAWLER_LOGS,
            lambda pool, http: CrawlerLogs(HitStore(pool, pg_schema), http,
                                           str(tmp_path / "access*.log"), SITE),
            clock,
        )  # fmt: skip
        try:
            assert await runner.tick() == 1
            [r] = await store.runs("crawler_logs", "crawler_logs:2026-12-18T03:00Z")
            assert r.outcome == "ok" and r.units == len(RANGES)
            rows = await pool.fetch(
                f"SELECT day::text, bot, verified, path, status, hits FROM "
                f"{pg_schema}.crawler_hits ORDER BY bot, verified, path"
            )
            assert [tuple(x) for x in rows] == [
                ("2026-12-17", "claudebot", "unknown", "/rules/a", 200, 1),
                ("2026-12-17", "googlebot", "no", "/rules/a", 200, 1),
                ("2026-12-17", "googlebot", "yes", "/rules/a", 200, 2),
                ("2026-12-17", "oai-searchbot", "yes", "/shop", 503, 1),
            ]  # fmt: skip
            columns = {
                c["column_name"] for c in await pool.fetch(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = $1 AND table_name = 'crawler_hits'", pg_schema,
                )
            }  # fmt: skip
            assert not columns & {"ip", "client_ip", "user_agent"}
            gauge = REGISTRY.get_sample_value(
                "propfirm_seo_crawler_hits", {"bot": "googlebot", "verified": "yes"}
            )
            assert gauge == 2
            # the next day reads 17 Dec again: its counts are replaced, never added
            with log.open("a") as f:
                f.write(log_line("Googlebot/2.1", "66.249.64.5", day1 + 70) + "\n")
            clock.ms += 86_400_000
            await runner.tick()
            assert (
                await pool.fetchval(
                    f"SELECT hits FROM {pg_schema}.crawler_hits WHERE day = '2026-12-17' "
                    "AND bot = 'googlebot' AND verified = 'yes'"
                )
                == 3
            )
            assert (
                await pool.fetchval(
                    f"SELECT hits FROM {pg_schema}.crawler_hits WHERE day = '2026-12-18' "
                    "AND bot = 'googlebot' AND verified = 'yes'"
                )
                == 1
            )
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"DELETE FROM {pg_schema}.crawler_hits")
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_jobs_register_m4(database_url: str, pg_schema: str, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        http = httpx.AsyncClient()
        try:
            env: dict[str, Any] = {"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema,
                                   "SEO_GSC_PROPERTY": PROPERTY,
                                   "SEO_ACCESS_LOG": str(tmp_path / "*.log")}  # fmt: skip
            names = [
                s.name
                for s in jobs(
                    SeoConfig.from_env(env),
                    pool,
                    http,
                    env={"SEO_GSC_SERVICE_ACCOUNT": json.dumps(ACCOUNT)},
                )
            ]
            assert names == ["crawler_logs", "gsc_daily", "index_daily", "keywords_weekly"]
            assert [s.name for s in jobs(SeoConfig.from_env(env), pool, http, env={})] == [
                "crawler_logs", "keywords_weekly"
            ]  # fmt: skip
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)
