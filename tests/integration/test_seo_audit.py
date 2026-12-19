"""SEO engine M2 against PostgreSQL (D-15.152): the daily audit over the
inventory, the 15 minute watch, findings opened, resolved and reopened as
events, alerts for Critical and High, and the watch never closing what
only the daily audit judges."""

import asyncio
import random
from collections.abc import Callable

import asyncpg
import httpx
import pytest
from prometheus_client import REGISTRY

from propfirm.seo_engine.audit import Audit, FindingStore, Watch
from propfirm.seo_engine.inventory import Inventory, PageStore, http_fetch
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import JobSpec, Runner
from propfirm.seo_engine.schedule import Schedule
from propfirm.seo_engine.store import JobStore, migrate

pytestmark = pytest.mark.integration

SITE = "https://p.example"
T0 = 1_797_487_200_000  # 2026-12-17T06:00:00Z
BODY = "Pass the evaluation, then trade a funded account and keep most of the profit. " * 3


def page(path: str, title: str, links: list[str], robots: str = "index") -> str:
    a = "".join(f'<a href="{x}">{x}</a>' for x in links)
    return (
        f"<html><head><title>{title}</title>"
        f'<meta name="description" content="{title} on pipridge, the simulated prop firm '
        f'evaluation.">'
        f'<meta name="robots" content="{robots}"><link rel="canonical" href="{SITE}{path}">'
        f"</head><body><h1>{title}</h1><main class='prerendered'><p>{BODY}</p>{a}</main>"
        "</body></html>"
    )


class Site:
    def __init__(self) -> None:
        self.robots = (200, "User-agent: *\nDisallow: /api/\n")
        self.sitemap_status = 200
        self.pages: dict[str, tuple[int, str]] = {
            "/": (200, page("/", "pipridge: trade the evaluation and keep the profit", ["/shop"])),
            "/shop": (
                200, page("/shop", "Challenges and prices for every evaluation", ["/", "/gone"])
            ),
        }  # fmt: skip

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            status, body = self.robots
        elif path == "/sitemap.xml":
            locs = "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in self.pages)
            status, body = self.sitemap_status, f"<urlset>{locs}</urlset>"
        else:
            status, body = self.pages.get(path, (404, "not found"))
        return httpx.Response(status, text=body)


class Clock:
    def __init__(self) -> None:
        self.ms = T0 + 1_000

    def __call__(self) -> int:
        return self.ms


def run(scenario: Callable[[], object]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


def alerts(severity: str, kind: str) -> float:
    value = REGISTRY.get_sample_value(
        "propfirm_seo_alerts_total", {"severity": severity, "kind": kind}
    )
    return value or 0.0


async def _setup(
    database_url: str, schema: str, site: Site
) -> tuple[asyncpg.Pool, FindingStore, Runner, Clock, Audit, Watch, httpx.AsyncClient]:
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await migrate(conn, schema)
    http = httpx.AsyncClient(transport=httpx.MockTransport(site.handler))

    async def sleep(s: float) -> None:
        return None

    pages = PageStore(pool, schema)
    findings = FindingStore(pool, schema)
    inventory = Inventory(pages, SITE, http_fetch(http), sleep, 0)
    audit = Audit(findings, pages, SITE, http_fetch(http), sleep, 0)
    watch = Watch(findings, SITE, http_fetch(http), sleep, 0)
    clock = Clock()
    # the inventory's slot comes first, as in production (hourly, before the audit)
    specs = [JobSpec("inventory", Schedule("daily", hour=5), inventory),
             JobSpec("audit", Schedule("daily", hour=6), audit),
             JobSpec("watch", Schedule("every", every=15), watch)]  # fmt: skip
    runner = Runner(JobStore(pool, schema), QuotaLedger(pool, schema, {}, {}), specs, "w1",
                    900_000, clock, random.Random(1))  # fmt: skip
    return pool, findings, runner, clock, audit, watch, http


def test_audit_finds_resolves_and_reopens(database_url: str, pg_schema: str) -> None:
    site = Site()

    async def scenario() -> None:
        pool, findings, runner, clock, _, _, http = await _setup(database_url, pg_schema, site)
        try:
            assert await runner.tick() == 3  # inventory, audit, watch
            got = {(f.url, f.rule): f.severity for f in await findings.open()}
            # /shop links to a missing page
            assert got == {(f"{SITE}/shop", "broken_link"): "high"}, got
            detail = (await findings.open())[0].detail
            assert detail == f"{SITE}/gone answered 404"

            # the link is fixed and the shop starts saying noindex
            site.pages["/shop"] = (200, page("/shop", "Challenges and prices for every evaluation",
                                             ["/"], robots="noindex"))  # fmt: skip
            high = alerts("high", "noindex")
            clock.ms += 86_400_000
            await runner.tick()
            got = {(f.url, f.rule): f.severity for f in await findings.open()}
            assert got == {(f"{SITE}/shop", "noindex"): "high",
                           (SITE, "sitewide_noindex"): "critical"}  # fmt: skip
            assert alerts("high", "noindex") == high + 1
            assert await findings.events(f"{SITE}/shop", "broken_link") == ["opened", "resolved"]

            # the link breaks again: reopened
            site.pages["/shop"] = (200, page("/shop", "Challenges and prices for every evaluation",
                                             ["/", "/gone"]))  # fmt: skip
            clock.ms += 86_400_000
            await runner.tick()
            assert await findings.events(f"{SITE}/shop", "broken_link") == [
                "opened", "resolved", "reopened"
            ]  # fmt: skip
            gauge = REGISTRY.get_sample_value("propfirm_seo_findings_open", {"severity": "high"})
            assert gauge == 1
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"UPDATE {pg_schema}.audit_events SET kind = 'opened'")
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_watch_raises_critical_and_never_closes_daily_findings(
    database_url: str, pg_schema: str
) -> None:
    site = Site()

    async def scenario() -> None:
        pool, findings, runner, clock, _, watch, http = await _setup(database_url, pg_schema, site)
        try:
            await runner.tick()  # all three: the shop's broken link is open
            before = alerts("critical", "robots_blocks_crawler")
            site.robots = (200, "User-agent: OAI-SearchBot\nDisallow: /\n")
            site.sitemap_status = 500
            clock.ms += 15 * 60_000  # the next watch slot only
            assert await runner.tick() == 1
            got = {(f.url, f.rule): f.severity for f in await findings.open()}
            assert got == {
                (SITE, "robots_blocks_crawler"): "critical",
                (SITE, "sitemap_unreachable"): "critical",
                (f"{SITE}/shop", "broken_link"): "high",  # left open: the watch doesn't judge it
            }  # fmt: skip
            assert alerts("critical", "robots_blocks_crawler") == before + 1
            # fixed: the next watch resolves its own findings
            site.robots = (200, "User-agent: *\nDisallow: /api/\n")
            site.sitemap_status = 200
            clock.ms += 15 * 60_000
            await runner.tick()
            still = {(f.url, f.rule) for f in await findings.open()}
            assert still == {(f"{SITE}/shop", "broken_link")}
            # the home page going down is seen within 15 minutes, as Critical
            site.pages["/"] = (503, "down")
            clock.ms += 15 * 60_000
            await runner.tick()
            assert {(f.url, f.rule): f.severity for f in await findings.open()}[
                (f"{SITE}/", "http_error")
            ] == "critical"
            assert watch.last["opened"][0].rule == "http_error"
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)


def test_robots_error_blocks_every_page(database_url: str, pg_schema: str) -> None:
    site = Site()
    site.robots = (503, "")

    async def scenario() -> None:
        pool, findings, runner, _, _, _, http = await _setup(database_url, pg_schema, site)
        try:
            await runner.tick()
            got = {(f.url, f.rule) for f in await findings.open()}
            assert (SITE, "robots_error") in got
            assert (f"{SITE}/", "blocked_by_robots") in got
            assert (f"{SITE}/shop", "blocked_by_robots") in got
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)
