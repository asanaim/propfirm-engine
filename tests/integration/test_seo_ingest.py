"""SEO engine M5 against PostgreSQL (D-15.150): Search Console and Bing
data through the job runner, with Google's sign in checked end to end, a
repeated run doubling nothing, the 16 month backfill and the failures."""

import asyncio
import json
import random
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

import asyncpg
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from propfirm.seo_engine import google
from propfirm.seo_engine.bing import BingWebmaster
from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.google import SearchConsole, ServiceAccount
from propfirm.seo_engine.ingest import BingIngest, GscIngest, SearchStore
from propfirm.seo_engine.jobs import jobs
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import JobSpec, Runner
from propfirm.seo_engine.schedule import Schedule
from propfirm.seo_engine.store import JobStore, migrate

pytestmark = pytest.mark.integration

T0 = 1_797_487_200_000  # 2026-12-17T06:00:00Z
DAILY = Schedule("daily", hour=6)
PROPERTY = "sc-domain:pipridge.example"
QUERY_URL = (
    "https://searchconsole.googleapis.com/webmasters/v3/sites/"
    "sc-domain%3Apipridge.example/searchAnalytics/query"
)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()
ACCOUNT = {"client_email": "seo@p.iam.gserviceaccount.com", "private_key_id": "k1",
           "private_key": PEM, "token_uri": "https://evil.example/token"}  # fmt: skip


class Google:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.status = 200
        self.token_status = 200
        self.tokens = 0
        self.queries: list[dict[str, Any]] = []
        self.hosts: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.hosts.append(request.url.host)
        if str(request.url) == google.TOKEN_URL:
            form = parse_qs(request.content.decode())
            assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]
            # the signature is checked; its times come from the test clock, not today's
            claims = jwt.decode(form["assertion"][0], KEY.public_key(), algorithms=["RS256"],
                                audience=google.TOKEN_URL,
                                options={"verify_exp": False, "verify_iat": False})  # fmt: skip
            assert claims["exp"] - claims["iat"] == 3600
            assert claims["iss"] == ACCOUNT["client_email"]
            assert claims["scope"] == google.SCOPE
            assert jwt.get_unverified_header(form["assertion"][0])["kid"] == "k1"
            self.tokens += 1
            return httpx.Response(self.token_status, json={"access_token": f"t{self.tokens}",
                                                           "expires_in": 3600})  # fmt: skip
        assert str(request.url) == QUERY_URL
        assert request.headers["authorization"].startswith("Bearer t")
        body = json.loads(request.content)
        self.queries.append(body)
        if self.status != 200:
            return httpx.Response(self.status, json={})
        start, limit = body["startRow"], body["rowLimit"]
        return httpx.Response(200, json={"rows": self.rows[start : start + limit]})


def row(day: str, query: str, clicks: int, impressions: int, position: float) -> dict[str, Any]:
    return {"keys": [day, query, "https://pipridge.example/", "bgd", "MOBILE"],
            "clicks": clicks, "impressions": impressions, "position": position}  # fmt: skip


class Clock:
    def __init__(self) -> None:
        self.ms = T0 + 1_000

    def __call__(self) -> int:
        return self.ms


async def _setup(
    database_url: str, schema: str, handler: Callable[[httpx.Request], httpx.Response],
    make: Callable[[SearchStore, httpx.AsyncClient], Any], name: str,
) -> tuple[asyncpg.Pool, JobStore, Runner, Clock, Any, httpx.AsyncClient]:  # fmt: skip
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await migrate(conn, schema)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    handler_obj = make(SearchStore(pool, schema), http)
    clock = Clock()
    store = JobStore(pool, schema)
    runner = Runner(store, QuotaLedger(pool, schema, {}, {}), [JobSpec(name, DAILY, handler_obj)],
                    "w1", 900_000, clock, random.Random(1))  # fmt: skip
    return pool, store, runner, clock, handler_obj, http


def run(scenario: Callable[[], object]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


def gsc(g: Google) -> Callable[[SearchStore, httpx.AsyncClient], GscIngest]:
    def make(store: SearchStore, http: httpx.AsyncClient) -> GscIngest:
        account = ServiceAccount.parse(Secret(json.dumps(ACCOUNT)))
        return GscIngest(store, SearchConsole(http, account), PROPERTY)

    return make


def test_gsc_ingest_signs_in_pages_and_replaces_its_rows(
    database_url: str, pg_schema: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(google, "ROW_LIMIT", 2)
    g = Google()
    g.rows = [row("2026-12-15", "prop firm", 3, 40, 7.1235),
              row("2026-12-15", "pipridge", 9, 12, 1.0),
              row("2026-12-16", "prop firm", 1, 30, 8.5)]  # fmt: skip

    async def scenario() -> None:
        pool, store, runner, clock, _, http = await _setup(
            database_url, pg_schema, g.handler, gsc(g), "gsc_daily"
        )
        try:
            assert await runner.tick() == 1
            [r] = await store.runs("gsc_daily", "gsc_daily:2026-12-17T06:00Z")
            assert r.outcome == "ok"
            # recent 10 days, then 31 days of history before them
            windows = [(q["startDate"], q["endDate"]) for q in g.queries]
            assert ("2026-12-07", "2026-12-16") in windows and (
                "2026-11-06",
                "2026-12-06",
            ) in windows
            assert {q["dimensions"][0] for q in g.queries} == {"date"}
            assert g.queries[0]["startRow"] == 0 and g.queries[1]["startRow"] == 2  # pages
            assert g.tokens == 1  # one sign in for the whole run
            assert set(g.hosts) <= {"oauth2.googleapis.com", "searchconsole.googleapis.com"}
            got = await pool.fetch(
                f"SELECT date::text, query, clicks, impressions, position_milli "
                f"FROM {pg_schema}.gsc_daily ORDER BY date, query"
            )
            # every window answered the same rows here: stored once each
            assert [tuple(x) for x in got] == [
                ("2026-12-15", "pipridge", 9, 12, 1_000), ("2026-12-15", "prop firm", 3, 40, 7_124),
                ("2026-12-16", "prop firm", 1, 30, 8_500),
            ]  # fmt: skip
            # Google revises a day: the next run replaces the row, never doubles it
            g.rows[0] = row("2026-12-15", "prop firm", 4, 41, 7.0)
            clock.ms += 86_400_000
            await runner.tick()
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.gsc_daily") == 3
            assert (
                await pool.fetchval(
                    f"SELECT clicks FROM {pg_schema}.gsc_daily WHERE query = 'prop firm' "
                    "AND date = '2026-12-15'"
                )
                == 4
            )
            assert g.tokens == 2  # the hour old token was renewed
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


@pytest.mark.parametrize(
    ("status", "token_status", "outcome", "cls"),
    [(429, 200, "retry", "http_429"), (503, 200, "retry", "http_503"),
     (200, 403, "dead", "fatal"), (403, 200, "dead", "fatal"), (400, 200, "dead", "http_400")],
)  # fmt: skip
def test_gsc_failures(
    database_url: str, pg_schema: str, status: int, token_status: int, outcome: str, cls: str
) -> None:
    g = Google()
    g.status, g.token_status = status, token_status

    async def scenario() -> None:
        pool, store, runner, _, _, http = await _setup(
            database_url, pg_schema, g.handler, gsc(g), "gsc_daily"
        )
        try:
            await runner.tick()
            [r] = await store.runs("gsc_daily", "gsc_daily:2026-12-17T06:00Z")
            assert (r.outcome, r.error_class) == (outcome, cls)
            assert r.error is not None and "PRIVATE" not in r.error
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


BING_KEY = "bing-secret-key-123"


def bing_handler(
    answers: dict[str, Any], seen: list[httpx.Request]
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        method = request.url.path.rsplit("/", 1)[-1]
        assert request.url.params["apikey"] == BING_KEY
        assert request.url.params["siteUrl"] == "https://pipridge.example/"
        answer = answers[method]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, json={})
        return httpx.Response(200, json={"d": answer})

    return handler


def bing(store: SearchStore, http: httpx.AsyncClient) -> BingIngest:
    return BingIngest(store, BingWebmaster(http, Secret(BING_KEY)), "https://pipridge.example/")


def test_bing_ingest_and_replace(database_url: str, pg_schema: str) -> None:
    answers: dict[str, Any] = {
        "GetQueryStats": [{"Date": "/Date(1797235200000-0800)/", "Query": "prop firm",
                           "Clicks": 2, "Impressions": 50, "AvgClickPosition": 4,
                           "AvgImpressionPosition": 6.25}],
        "GetPageStats": [{"Date": "/Date(1797235200000-0800)/",
                          "Query": "https://pipridge.example/shop", "Clicks": 1,
                          "Impressions": 9, "AvgClickPosition": -1, "AvgImpressionPosition": None}],
    }  # fmt: skip
    seen: list[httpx.Request] = []

    async def scenario() -> None:
        pool, _, runner, clock, ingest, http = await _setup(
            database_url, pg_schema, bing_handler(answers, seen), bing, "bing_daily"
        )
        try:
            await runner.tick()
            assert ingest.last == {"query": 1, "page": 1}
            got = await pool.fetch(
                f"SELECT date::text, kind, key, clicks, impressions, click_position_milli, "
                f"impression_position_milli FROM {pg_schema}.bing_stats ORDER BY kind"
            )
            assert [tuple(x) for x in got] == [
                ("2026-12-14", "page", "https://pipridge.example/shop", 1, 9, -1_000, 0),
                ("2026-12-14", "query", "prop firm", 2, 50, 4_000, 6_250),
            ]  # fmt: skip
            answers["GetQueryStats"][0]["Clicks"] = 3
            clock.ms += 86_400_000
            await runner.tick()
            assert await pool.fetchval(f"SELECT count(*) FROM {pg_schema}.bing_stats") == 2
            assert (
                await pool.fetchval(
                    f"SELECT clicks FROM {pg_schema}.bing_stats WHERE kind = 'query'"
                )
                == 3
            )
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


@pytest.mark.parametrize(
    ("answer", "outcome", "cls"),
    [(503, "retry", "http_503"), (401, "dead", "fatal"),
     (httpx.ConnectError("boom"), "retry", "no_answer")],
)  # fmt: skip
def test_bing_failures_never_show_the_key(
    database_url: str, pg_schema: str, answer: Any, outcome: str, cls: str
) -> None:
    answers: dict[str, Any] = {"GetQueryStats": answer, "GetPageStats": []}

    async def scenario() -> None:
        pool, store, runner, _, _, http = await _setup(
            database_url, pg_schema, bing_handler(answers, []), bing, "bing_daily"
        )
        try:
            await runner.tick()
            [r] = await store.runs("bing_daily", "bing_daily:2026-12-17T06:00Z")
            assert (r.outcome, r.error_class) == (outcome, cls)
            assert r.error is not None and BING_KEY not in r.error
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_jobs_register_m5_only_with_their_accounts(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        http = httpx.AsyncClient()
        try:
            base = {"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema}
            assert jobs(SeoConfig.from_env(base), pool, http, env={}) == ()
            full = {**base, "SEO_SITE_URL": "https://pipridge.example",
                    "SEO_GSC_PROPERTY": PROPERTY}  # fmt: skip
            secrets = {"SEO_GSC_SERVICE_ACCOUNT": json.dumps(ACCOUNT), "SEO_BING_API_KEY": "k"}
            names = [s.name for s in jobs(SeoConfig.from_env(full), pool, http, env=secrets)]
            assert names == [
                "inventory",
                "audit",
                "watch",
                "gsc_daily",
                "index_daily",
                "bing_daily",
                "keywords_weekly",
            ]
            # a property without its key, or a key without a site, stays off
            only_site = {**base, "SEO_SITE_URL": "https://pipridge.example"}
            assert [s.name for s in jobs(SeoConfig.from_env(only_site), pool, http, env={})] == [
                "inventory", "audit", "watch"
            ]  # fmt: skip
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)
