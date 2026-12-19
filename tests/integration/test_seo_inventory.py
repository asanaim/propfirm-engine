"""SEO engine M1 inventory against PostgreSQL (D-15.144): the site is read
from its sitemap through the job runner, one request at a time; changes
become events; a repeated run writes nothing; the cache rebuilds."""

import asyncio
import random
from collections.abc import Callable

import asyncpg
import httpx
import pytest

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.inventory import Inventory, PageStore, http_fetch
from propfirm.seo_engine.jobs import jobs
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import JobSpec, Runner
from propfirm.seo_engine.schedule import Schedule
from propfirm.seo_engine.store import JobStore, migrate

pytestmark = pytest.mark.integration

SITE = "https://pipridge.example"
T0 = 1_797_487_500_000  # 2026-12-17T06:05:00Z
HOURLY = Schedule("hourly", minute=5)


def page(title: str, text: str) -> str:
    return (
        f"<html><head><title>{title}</title><script src='/assets/x.js'></script></head>"
        f'<body><main class="prerendered"><h1>{text}</h1></main></body></html>'
    )


def sitemap(*paths: str, other: str = "") -> str:
    locs = "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in paths)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}{other}</urlset>'


class Site:
    def __init__(self) -> None:
        self.pages: dict[str, tuple[int, str]] = {}
        self.sitemap: tuple[int, str] = (200, "")
        self.extra: dict[str, tuple[int, str]] = {}
        self.down: set[str] = set()
        self.requests: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        assert request.headers["user-agent"] == "pipridge-seo-engine/1"
        if url in self.down:
            raise httpx.ConnectError("down", request=request)
        if url == f"{SITE}/sitemap.xml":
            status, body = self.sitemap
        elif url in self.extra:
            status, body = self.extra[url]
        else:
            status, body = self.pages.get(url[len(SITE) :], (404, "not found"))
        return httpx.Response(status, text=body)


class Clock:
    def __init__(self) -> None:
        self.ms = T0

    def __call__(self) -> int:
        return self.ms


async def _setup(
    database_url: str, schema: str, site: Site
) -> tuple[asyncpg.Pool, JobStore, PageStore, Runner, Clock, Inventory, list[float]]:
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await migrate(conn, schema)
    pages = PageStore(pool, schema)
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(site.handler),
        headers={"User-Agent": "pipridge-seo-engine/1"},
    )
    pauses: list[float] = []

    async def sleep(s: float) -> None:
        pauses.append(s)

    inventory = Inventory(pages, SITE, http_fetch(http), sleep, 1.0)
    clock = Clock()
    store = JobStore(pool, schema)
    runner = Runner(store, QuotaLedger(pool, schema, {}, {}),
                    [JobSpec("inventory", HOURLY, inventory)], "w1", 900_000, clock,
                    random.Random(1))  # fmt: skip
    return pool, store, pages, runner, clock, inventory, pauses


def run(scenario: Callable[[], object]) -> None:
    asyncio.run(scenario())  # type: ignore[arg-type]


def test_inventory_records_pages_and_their_changes(database_url: str, pg_schema: str) -> None:
    site = Site()
    site.sitemap = (
        200,
        sitemap("/", "/shop", "/legal/terms", other="<url><loc>https://evil.example/x</loc></url>"),
    )
    site.pages = {
        "/": (200, page("pipridge", "Trade the evaluation")),
        "/shop": (200, page("Challenges", "Challenges")),
        "/legal/terms": (200, page("Terms", "Terms")),
    }

    async def scenario() -> None:
        pool, store, pages, runner, clock, inventory, pauses = await _setup(
            database_url, pg_schema, site
        )
        try:
            assert await runner.tick() == 1
            got = await pages.pages()
            assert [(p.path, p.type, p.status, p.title) for p in got] == [
                ("/", "home", 200, "pipridge"), ("/legal/terms", "legal", 200, "Terms"),
                ("/shop", "product", 200, "Challenges"),
            ]  # fmt: skip
            assert inventory.last is not None
            assert inventory.last.events == {"added": 3} and inventory.last.skipped_other_hosts == 1
            assert "https://evil.example/x" not in site.requests
            assert pauses == [1.0, 1.0, 1.0]  # one request a second after the sitemap
            [r] = await store.runs("inventory", "inventory:2026-12-17T06:05Z")
            assert (r.outcome, r.units) == ("ok", 4)

            # next hour: nothing new, nothing written but the last seen time
            clock.ms += 3_600_000
            await runner.tick()
            assert inventory.last.events == {}
            home = next(p for p in await pages.pages() if p.path == "/")
            assert home.last_seen_ms == clock.ms and home.last_changed_ms == T0
            assert await pages.events(f"{SITE}/") == [("added", T0)]

            # text changes, a status changes, a page leaves the sitemap
            site.pages["/"] = (200, page("pipridge", "Keep 90% of the profit"))
            site.pages["/shop"] = (500, page("Challenges", "Challenges"))
            site.sitemap = (200, sitemap("/", "/shop"))
            clock.ms += 3_600_000
            await runner.tick()
            assert inventory.last.events == {"changed": 1, "status": 1, "removed": 1}
            assert [p.path for p in await pages.pages()] == ["/", "/shop"]
            terms = [p for p in await pages.pages(include_removed=True) if p.path == "/legal/terms"]
            assert terms[0].removed_ms == clock.ms

            # it comes back
            site.sitemap = (200, sitemap("/", "/shop", "/legal/terms"))
            clock.ms += 3_600_000
            await runner.tick()
            assert inventory.last.events == {"returned": 1}
            kinds = [k for k, _ in await pages.events(f"{SITE}/legal/terms")]
            assert kinds == ["added", "removed", "returned"]

            # the cache rebuilds from the record
            before = await pages.pages(include_removed=True)
            assert await pages.rebuild() == 3
            after = await pages.pages(include_removed=True)
            assert [(p.url, p.path, p.type, p.status, p.content_hash, p.title, p.first_seen_ms,
                     p.last_changed_ms, p.removed_ms) for p in after] == [
                (p.url, p.path, p.type, p.status, p.content_hash, p.title, p.first_seen_ms,
                 p.last_changed_ms, p.removed_ms) for p in before]  # fmt: skip
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"UPDATE {pg_schema}.page_events SET kind = 'added'")
        finally:
            await pool.close()

    run(scenario)


def test_sitemap_index_one_level_and_a_page_that_does_not_answer(
    database_url: str, pg_schema: str
) -> None:
    site = Site()
    site.sitemap = (
        200,
        f"<sitemapindex><sitemap><loc>{SITE}/s1.xml</loc></sitemap>"
        f"<sitemap><loc>{SITE}/s2.xml</loc></sitemap>"
        "<sitemap><loc>https://evil.example/s.xml</loc></sitemap></sitemapindex>",
    )
    site.extra = {
        f"{SITE}/s1.xml": (200, sitemap("/", "/about")),
        f"{SITE}/s2.xml": (
            200,
            f"<sitemapindex><sitemap><loc>{SITE}/s3.xml</loc></sitemap></sitemapindex>",
        ),
    }
    site.pages = {"/": (200, page("Home", "Home"))}
    site.down = {f"{SITE}/about"}

    async def scenario() -> None:
        pool, _, pages, runner, _, inventory, _ = await _setup(database_url, pg_schema, site)
        try:
            await runner.tick()
            got = {p.path: (p.status, p.type) for p in await pages.pages()}
            assert got == {"/": (200, "home"), "/about": (0, "about")}
            assert f"{SITE}/s3.xml" not in site.requests  # one level down only
            assert inventory.last is not None and inventory.last.skipped_other_hosts == 1
        finally:
            await pool.close()

    run(scenario)


@pytest.mark.parametrize(("status", "outcome"), [(503, "retry"), (404, "dead"), (None, "retry")])
def test_a_sitemap_that_does_not_answer_200_fails_the_job(
    database_url: str, pg_schema: str, status: int | None, outcome: str
) -> None:
    site = Site()
    if status is None:
        site.down = {f"{SITE}/sitemap.xml"}
    else:
        site.sitemap = (status, "x")

    async def scenario() -> None:
        pool, store, pages, runner, _, _, _ = await _setup(database_url, pg_schema, site)
        try:
            await runner.tick()
            [r] = await store.runs("inventory", "inventory:2026-12-17T06:05Z")
            assert r.outcome == outcome
            assert await pages.pages() == []
        finally:
            await pool.close()

    run(scenario)


def test_jobs_register_the_inventory_only_with_a_site(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
        http = httpx.AsyncClient()
        try:
            off = SeoConfig.from_env({"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema})
            assert jobs(off, pool, http) == ()
            on = SeoConfig.from_env({"DATABASE_URL": database_url, "SEO_SCHEMA": pg_schema,
                                     "SEO_SITE_URL": SITE})  # fmt: skip
            spec = jobs(on, pool, http)[0]
            assert (spec.name, spec.schedule) == ("inventory", Schedule("hourly", minute=5))
        finally:
            await http.aclose()
            await pool.close()

    run(scenario)
