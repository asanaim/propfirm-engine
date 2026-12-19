"""M4 indexing, part 1: whether Google has indexed each page, and the health
of the sitemaps Google reads (blueprint v1, module M4; D-15.156).

Daily at 07:00 UTC the `index_daily` job
- lists the property's sitemaps in Search Console (`sitemaps.list`): when
  Google last read each, its errors and warnings, and how many URLs it
  submits and Google says it indexed. One row per sitemap and run;
- asks the URL Inspection API about the inventory's pages (M1, those
  answering 200): pages never inspected first, then the longest since
  their last inspection, up to `SEO_INDEX_MAX_DAILY` a day (default 1,500,
  the engine's quota under Google's 2,000 a day) and inside
  `SEO_INDEX_BUDGET_SECONDS`. For each page it keeps Google's verdict
  (PASS, PARTIAL, FAIL, NEUTRAL), coverage state, indexing and robots
  state, page fetch state, the canonical Google chose and the one the page
  declares, and when Google last crawled it.

Every row is append-only (AC27) and carries the run's key: a repeated run
of the same day skips the pages and sitemaps it already checked.

Alerts (blueprint section 8): High when the number of inspected pages
Google indexes (latest verdict PASS) falls by more than 10% from the last
run; High when a sitemap shows errors it did not show before. Gauges:
`propfirm_seo_pages_indexed{verdict}`.

Off until `SEO_GSC_PROPERTY` and the service account key are set (as M5).
The blueprint also names Bing as a source: Bing's per-URL API answer is
not confirmed, so Bing index checks wait (docs/modules/M4.md).
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

import asyncpg

from propfirm.pgschema import check_schema
from propfirm.seo_engine import metrics
from propfirm.seo_engine.google import SearchConsole
from propfirm.seo_engine.inventory import Page, PageStore
from propfirm.seo_engine.runner import JobContext, alert

log = logging.getLogger("propfirm.seo_engine")

VERDICTS: Final = ("PASS", "PARTIAL", "FAIL", "NEUTRAL", "VERDICT_UNSPECIFIED")
TEXT_MAX: Final = 500
DROP_PERCENT: Final = 10


def rfc3339_ms(raw: object) -> int | None:
    """Google's RFC 3339 time (`2026-12-17T08:30:00Z`, fractions allowed) as
    UTC milliseconds, cut to the whole millisecond; None when absent or
    unreadable."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        return None
    return int(at.timestamp()) * 1000 + at.microsecond // 1000


def _text(value: object) -> str | None:
    return None if value is None else str(value)[:TEXT_MAX]


def _int(value: object) -> int | None:
    try:
        return None if value is None else int(str(value))
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class IndexCheck:
    url: str
    verdict: str
    coverage_state: str | None = None
    indexing_state: str | None = None
    robots_state: str | None = None
    fetch_state: str | None = None
    google_canonical: str | None = None
    user_canonical: str | None = None
    last_crawl_ms: int | None = None


def index_check(url: str, result: Mapping[str, Any]) -> IndexCheck:
    """One URL Inspection answer's index status."""
    status = result.get("indexStatusResult") or {}
    verdict = str(status.get("verdict") or "VERDICT_UNSPECIFIED")
    if verdict not in VERDICTS:
        verdict = "VERDICT_UNSPECIFIED"
    return IndexCheck(
        url, verdict, _text(status.get("coverageState")), _text(status.get("indexingState")),
        _text(status.get("robotsTxtState")), _text(status.get("pageFetchState")),
        _text(status.get("googleCanonical")), _text(status.get("userCanonical")),
        rfc3339_ms(status.get("lastCrawlTime")),
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class SitemapCheck:
    path: str
    last_downloaded_ms: int | None
    errors: int
    warnings: int
    pending: bool
    submitted: int | None
    indexed: int | None


def sitemap_check(raw: Mapping[str, Any]) -> SitemapCheck:
    """One `sitemaps.list` entry; web pages' counts summed over its contents."""
    submitted = indexed = None
    for c in raw.get("contents") or []:
        if isinstance(c, dict) and c.get("type", "web") == "web":
            s, i = _int(c.get("submitted")), _int(c.get("indexed"))
            submitted = s if submitted is None else submitted + (s or 0)
            indexed = i if indexed is None else indexed + (i or 0)
    return SitemapCheck(
        str(raw.get("path", ""))[:TEXT_MAX], rfc3339_ms(raw.get("lastDownloaded")),
        _int(raw.get("errors")) or 0, _int(raw.get("warnings")) or 0,
        bool(raw.get("isPending")), submitted, indexed,
    )  # fmt: skip


def order(pages: Sequence[Page], last: Mapping[str, int]) -> list[Page]:
    """Pages to inspect: answering 200, never inspected first, then the
    longest since their last inspection, then by address."""
    live = [p for p in pages if p.status == 200 and p.removed_ms is None]
    return sorted(live, key=lambda p: (p.url in last, last.get(p.url, 0), p.url))


def dropped(before: int, now: int) -> bool:
    """More than a 10% fall, counted in whole pages (no rounding)."""
    return before > 0 and (before - now) * 100 > before * DROP_PERCENT


class IndexStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def last_checked(self) -> dict[str, int]:
        rows = await self._pool.fetch(
            f"SELECT url, max(checked_ms) AS at FROM {self._s}.index_checks GROUP BY url"
        )
        return {r["url"]: r["at"] for r in rows}

    async def checked(self, run_key: str) -> set[str]:
        rows = await self._pool.fetch(
            f"SELECT url FROM {self._s}.index_checks WHERE run_key = $1", run_key
        )
        return {r["url"] for r in rows}

    async def add_check(self, run_key: str, c: IndexCheck, now_ms: int) -> bool:
        added = await self._pool.fetchval(
            f"""
            INSERT INTO {self._s}.index_checks (run_key, url, verdict, coverage_state,
                indexing_state, robots_state, fetch_state, google_canonical, user_canonical,
                last_crawl_ms, checked_ms)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
            ON CONFLICT DO NOTHING RETURNING 1
            """,
            run_key, c.url, c.verdict, c.coverage_state, c.indexing_state, c.robots_state,
            c.fetch_state, c.google_canonical, c.user_canonical, c.last_crawl_ms, now_ms,
        )  # fmt: skip
        return added is not None

    async def verdicts(self, urls: Sequence[str], before_key: str | None = None) -> dict[str, int]:
        """Pages by their latest verdict, among `urls`; with `before_key`,
        as they stood before that run."""
        rows = await self._pool.fetch(
            f"""
            SELECT verdict, count(*) AS n FROM (
                SELECT DISTINCT ON (url) url, verdict FROM {self._s}.index_checks
                WHERE url = ANY($1::text[]) AND ($2::text IS NULL OR run_key <> $2)
                ORDER BY url, checked_ms DESC, id DESC) latest
            GROUP BY verdict
            """,
            list(urls), before_key,
        )  # fmt: skip
        return {r["verdict"]: int(r["n"]) for r in rows}

    async def sitemap_errors(self, path: str, run_key: str) -> int | None:
        """The errors the sitemap showed at its latest earlier run."""
        value = await self._pool.fetchval(
            f"SELECT errors FROM {self._s}.sitemap_checks WHERE path = $1 AND run_key <> $2 "
            "ORDER BY checked_ms DESC, id DESC LIMIT 1",
            path, run_key,
        )  # fmt: skip
        return None if value is None else int(value)

    async def add_sitemap(self, run_key: str, m: SitemapCheck, now_ms: int) -> bool:
        added = await self._pool.fetchval(
            f"""
            INSERT INTO {self._s}.sitemap_checks (run_key, path, last_downloaded_ms, errors,
                warnings, pending, submitted, indexed, checked_ms)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT DO NOTHING RETURNING 1
            """,
            run_key, m.path, m.last_downloaded_ms, m.errors, m.warnings, m.pending, m.submitted,
            m.indexed, now_ms,
        )  # fmt: skip
        return added is not None


@dataclass(slots=True)
class IndexResult:
    inspected: int = 0
    skipped: int = 0
    left: int = 0
    sitemaps: int = 0


class IndexSampling:
    """The `index_daily` job's handler."""

    def __init__(
        self,
        store: IndexStore,
        pages: PageStore,
        client: SearchConsole,
        property: str,
        max_daily: int = 1_500,
        budget_ms: int = 600_000,
    ) -> None:
        if min(max_daily, budget_ms) < 1:
            raise ValueError("max_daily and budget_ms must be at least 1")
        self._store = store
        self._pages = pages
        self._client = client
        self._property = property
        self._max = max_daily
        self._budget_ms = budget_ms
        self.last = IndexResult()

    async def _sitemaps(self, ctx: JobContext, result: IndexResult) -> None:
        for raw in await self._client.sitemaps(ctx, self._property):
            m = sitemap_check(raw)
            before = await self._store.sitemap_errors(m.path, ctx.key)
            if not await self._store.add_sitemap(ctx.key, m, ctx.now()):
                continue
            result.sitemaps += 1
            if m.errors and not before:
                alert("high", "sitemap_errors",
                      f"Google reports {m.errors} error(s) in sitemap {m.path}")  # fmt: skip

    async def __call__(self, ctx: JobContext) -> None:
        deadline = ctx.now() + self._budget_ms
        result = IndexResult()
        self.last = result
        await self._sitemaps(ctx, result)
        done = await self._store.checked(ctx.key)
        todo = order(await self._pages.pages(), await self._store.last_checked())
        urls = [p.url for p in todo]
        budget = self._max - len(done)
        for page in todo:
            if page.url in done:
                result.skipped += 1
                continue
            if budget <= 0 or ctx.now() >= deadline:
                result.left += 1
                continue
            answer = await self._client.inspect(ctx, self._property, page.url)
            if await self._store.add_check(ctx.key, index_check(page.url, answer), ctx.now()):
                result.inspected += 1
                budget -= 1
        if result.left:
            log.warning("seo index %s: %d page(s) left for the next run", ctx.key, result.left)
        now = await self._store.verdicts(urls)
        before = await self._store.verdicts(urls, before_key=ctx.key)
        for verdict in VERDICTS:
            metrics.PAGES_INDEXED.labels(verdict).set(now.get(verdict, 0))
        if dropped(before.get("PASS", 0), now.get("PASS", 0)):
            alert("high", "index_drop",
                  f"pages Google indexes fell from {before.get('PASS', 0)} "
                  f"to {now.get('PASS', 0)}")  # fmt: skip
