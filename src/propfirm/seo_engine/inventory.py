"""M1 inventory: every public URL of the site, its type, status and last
change (blueprint v1, module M1; D-15.144).

Hourly, the engine reads the site as any crawler does: it fetches the
sitemap from `SEO_SITE_URL`, then each page it lists, at most one request
a second (blueprint: crawl the own site at 1 request a second). For each
URL it records
- its type, from its path (`page_type`): home, product, rule, trust,
  tool, about, legal, other. The scorer (M16) weighs clicks by type;
- the HTTP status the page answered with (no redirect is followed, so a
  301 shows as 301; 0 when it did not answer);
- a hash of what a search engine reads first: the page's title and its
  prerendered text (`<main class="prerendered">`, propfirm.seo), or the
  whole body when it has none. Hashing only that keeps a change to a
  script file name or a nonce from looking like a content change;
- its title.

Only URLs on the site's own host are taken: a sitemap entry for any other
host is skipped and counted. A sitemap index is followed one level down,
on the same host. The sitemap is read with a pattern for `<loc>`, never an
XML parser, so no entity in it is ever expanded.

What changed is recorded as an append-only event (added, changed, status,
removed, returned); `pages` holds the current state and is rebuilt from
the events by `PageStore.rebuild`. A URL that leaves the sitemap is marked
removed, never deleted. A run that sees nothing new writes nothing, so a
repeated run of the same hour changes nothing.

The sitemap not answering 200 fails the job (429 and 5xx are retried, any
other status goes to the dead letter state with a High alert: M2 makes
it Critical). A single page's status is data, not a failure.

"On publish" runs come with the Office publish flow (M15).
"""

import hashlib
import html
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

import asyncpg
import httpx

from propfirm.pgschema import check_schema
from propfirm.seo_engine.errors import ProviderError
from propfirm.seo_engine.runner import JobContext

PROVIDER: Final = "own_site"
MAX_URLS: Final = 5_000
TITLE_MAX: Final = 300
USER_AGENT: Final = "pipridge-seo-engine/1"
EVENT_KINDS: Final = ("added", "changed", "status", "removed", "returned")

_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.IGNORECASE)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_MAIN = re.compile(r'<main class="prerendered">.*?</main>', re.DOTALL)
_SPACE = re.compile(r"\s+")

# path -> type: exact paths first, then prefixes (blueprint section 9, V)
_EXACT: Final = {
    "/": "home",
    "/shop": "product",
    "/how-payouts-work": "rule",
    "/proof": "trust",
    "/about": "about",
}
_PREFIXES: Final = (("/tools", "tool"), ("/legal/", "legal"), ("/rules/", "rule"))


def page_type(path: str) -> str:
    if path in _EXACT:
        return _EXACT[path]
    for prefix, kind in _PREFIXES:
        if path == prefix or path.startswith(prefix if prefix.endswith("/") else prefix + "/"):
            return kind
    return "other"


def site_host(site_url: str) -> tuple[str, str]:
    parts = urlsplit(site_url)
    return parts.scheme, parts.netloc


def parse_sitemap(text: str) -> tuple[bool, list[str]]:
    """(is a sitemap index, the `<loc>` addresses in order, unescaped)."""
    index = "<sitemapindex" in text[:2_000].lower()
    return index, [html.unescape(m.group(1)) for m in _LOC.finditer(text)]


def same_site(url: str, scheme: str, host: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == scheme and parts.netloc == host


def title_of(body: str) -> str:
    m = _TITLE.search(body)
    if m is None:
        return ""
    return _SPACE.sub(" ", html.unescape(m.group(1))).strip()[:TITLE_MAX]


def content_hash(body: str) -> str:
    """sha256 of the title and the prerendered text, else the whole body."""
    main = _MAIN.search(body)
    readable = title_of(body) + "\n" + (main.group(0) if main else body)
    return hashlib.sha256(readable.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Observed:
    url: str
    status: int
    content_hash: str
    title: str


@dataclass(frozen=True, slots=True)
class Page:
    url: str
    path: str
    type: str
    status: int
    content_hash: str
    title: str
    first_seen_ms: int
    last_seen_ms: int
    last_changed_ms: int
    removed_ms: int | None


def _page(r: asyncpg.Record) -> Page:
    return Page(
        r["url"], r["path"], r["type"], r["status"], r["content_hash"], r["title"],
        r["first_seen_ms"], r["last_seen_ms"], r["last_changed_ms"], r["removed_ms"],
    )  # fmt: skip


class PageStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def observe(self, seen: Observed, now_ms: int) -> str | None:
        """Record one fetch; the event kind it caused, or None when the page
        is as it was (only its last seen time moves)."""
        path = urlsplit(seen.url).path or "/"
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"SELECT * FROM {self._s}.pages WHERE url = $1 FOR UPDATE", seen.url
            )
            if row is None:
                kind: str | None = "added"
            elif row["removed_ms"] is not None:
                kind = "returned"
            elif row["content_hash"] != seen.content_hash or row["title"] != seen.title:
                kind = "changed"
            elif row["status"] != seen.status:
                kind = "status"
            else:
                kind = None
            if kind is None:
                await conn.execute(
                    f"UPDATE {self._s}.pages SET last_seen_ms = $2 WHERE url = $1",
                    seen.url, now_ms,
                )  # fmt: skip
                return None
            await conn.execute(
                f"INSERT INTO {self._s}.page_events (url, kind, status, content_hash, title, "
                "at_ms) VALUES ($1, $2, $3, $4, $5, $6)",
                seen.url, kind, seen.status, seen.content_hash, seen.title, now_ms,
            )  # fmt: skip
            await conn.execute(
                f"""
                INSERT INTO {self._s}.pages (url, path, type, status, content_hash, title,
                    first_seen_ms, last_seen_ms, last_changed_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $7, $7)
                ON CONFLICT (url) DO UPDATE SET status = $4, content_hash = $5, title = $6,
                    last_seen_ms = $7, last_changed_ms = $7, removed_ms = NULL, type = $3
                """,
                seen.url, path, page_type(path), seen.status, seen.content_hash, seen.title,
                now_ms,
            )  # fmt: skip
            return kind

    async def remove_missing(self, present: Sequence[str], now_ms: int) -> list[str]:
        """Mark every listed URL not in `present` removed; the URLs marked."""
        async with self._pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                f"SELECT url, status, content_hash, title FROM {self._s}.pages "
                "WHERE removed_ms IS NULL AND NOT (url = ANY($1::text[])) ORDER BY url FOR UPDATE",
                list(present),
            )  # fmt: skip
            for r in rows:
                await conn.execute(
                    f"INSERT INTO {self._s}.page_events (url, kind, status, content_hash, "
                    "title, at_ms) VALUES ($1, 'removed', $2, $3, $4, $5)",
                    r["url"], r["status"], r["content_hash"], r["title"], now_ms,
                )  # fmt: skip
                await conn.execute(
                    f"UPDATE {self._s}.pages SET removed_ms = $2, last_changed_ms = $2 "
                    "WHERE url = $1",
                    r["url"], now_ms,
                )  # fmt: skip
        return [r["url"] for r in rows]

    async def pages(self, include_removed: bool = False) -> list[Page]:
        where = "" if include_removed else "WHERE removed_ms IS NULL"
        rows = await self._pool.fetch(f"SELECT * FROM {self._s}.pages {where} ORDER BY url")
        return [_page(r) for r in rows]

    async def events(self, url: str) -> list[tuple[str, int]]:
        rows = await self._pool.fetch(
            f"SELECT kind, at_ms FROM {self._s}.page_events WHERE url = $1 ORDER BY id", url
        )
        return [(r["kind"], r["at_ms"]) for r in rows]

    async def rebuild(self) -> int:
        """Rewrite `pages` from `page_events` (the cache from the record);
        the number of URLs. Last seen times, which no event records, become
        each URL's last event time."""
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                f"""
                WITH ordered AS (
                    SELECT e.*, first_value(at_ms) OVER w AS first_ms,
                        row_number() OVER (PARTITION BY url ORDER BY id DESC) AS rn
                    FROM {self._s}.page_events e
                    WINDOW w AS (PARTITION BY url ORDER BY id)
                )
                INSERT INTO {self._s}.pages (url, path, type, status, content_hash, title,
                    first_seen_ms, last_seen_ms, last_changed_ms, removed_ms)
                SELECT url, '', '', status, content_hash, title, first_ms, at_ms, at_ms,
                    CASE WHEN kind = 'removed' THEN at_ms END
                FROM ordered WHERE rn = 1
                ON CONFLICT (url) DO UPDATE SET status = excluded.status,
                    content_hash = excluded.content_hash, title = excluded.title,
                    first_seen_ms = excluded.first_seen_ms,
                    last_changed_ms = excluded.last_changed_ms, removed_ms = excluded.removed_ms
                """
            )
            rows = await conn.fetch(f"SELECT url FROM {self._s}.pages")
            for r in rows:
                path = urlsplit(r["url"]).path or "/"
                await conn.execute(
                    f"UPDATE {self._s}.pages SET path = $2, type = $3 WHERE url = $1",
                    r["url"], path, page_type(path),
                )  # fmt: skip
        return len(rows)


type Fetch = Callable[[str], Awaitable[httpx.Response]]


@dataclass(frozen=True, slots=True)
class SyncResult:
    pages: int
    events: dict[str, int]
    skipped_other_hosts: int


class Inventory:
    """The `inventory` job's handler."""

    def __init__(
        self,
        store: PageStore,
        site_url: str,
        fetch: Fetch,
        sleep: Callable[[float], Awaitable[None]],
        delay_s: float = 1.0,
    ) -> None:
        self._store = store
        self._site = site_url.rstrip("/")
        self._scheme, self._host = site_host(site_url)
        self._fetch = fetch
        self._sleep = sleep
        self._delay_s = delay_s
        self.last: SyncResult | None = None

    async def _get(self, ctx: JobContext, url: str, first: bool) -> httpx.Response | None:
        if not first:
            await self._sleep(self._delay_s)

        async def call() -> httpx.Response | None:
            try:
                return await self._fetch(url)
            except httpx.TransportError:
                return None

        return await ctx.call(PROVIDER, 1, 0, call)

    async def _sitemap(self, ctx: JobContext, url: str, first: bool) -> tuple[bool, list[str]]:
        resp = await self._get(ctx, url, first)
        if resp is None:
            raise ProviderError(PROVIDER, 0, f"{url} did not answer")
        if resp.status_code != 200:
            raise ProviderError(PROVIDER, resp.status_code, f"{url}")
        return parse_sitemap(resp.text)

    async def __call__(self, ctx: JobContext) -> None:
        index, locs = await self._sitemap(ctx, f"{self._site}/sitemap.xml", True)
        skipped = 0
        if index:
            children = []
            for loc in locs:
                if same_site(loc, self._scheme, self._host):
                    children.append(loc)
                else:
                    skipped += 1
            locs = []
            for child in children:
                is_index, found = await self._sitemap(ctx, child, False)
                if not is_index:  # one level down only
                    locs += found
        urls: list[str] = []
        for loc in locs:
            if not same_site(loc, self._scheme, self._host):
                skipped += 1
            elif loc not in urls and len(urls) < MAX_URLS:
                urls.append(loc)
        events: dict[str, int] = {}
        for url in urls:
            resp = await self._get(ctx, url, False)
            if resp is None:
                seen = Observed(url, 0, "", "")
            else:
                body = resp.text
                seen = Observed(url, resp.status_code, content_hash(body), title_of(body))
            kind = await self._store.observe(seen, ctx.now())
            if kind is not None:
                events[kind] = events.get(kind, 0) + 1
        removed = await self._store.remove_missing(urls, ctx.now())
        if removed:
            events["removed"] = len(removed)
        self.last = SyncResult(len(urls), events, skipped)


def http_fetch(client: httpx.AsyncClient) -> Fetch:
    async def fetch(url: str) -> httpx.Response:
        return await client.get(url, follow_redirects=False)

    return fetch


def client(timeout_s: float = 20.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout_s, headers={"User-Agent": USER_AGENT})
