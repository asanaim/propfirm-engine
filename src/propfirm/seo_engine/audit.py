"""M2 audit: the public site checked the way a search engine reads it
(blueprint v1, module M2; D-15.152).

Two jobs:
- `audit` (daily at 02:00 UTC): robots.txt, the sitemap, then every page in
  the inventory (M1) and the internal links they point to, one request a
  second, read without running scripts (`htmlread`). Every rule below runs.
- `watch` (every 15 minutes): robots.txt, the sitemap and the home page
  only, for the Critical findings the blueprint wants seen within 15
  minutes. It judges only the rules it runs, on the addresses it reads,
  so it never closes a finding the daily audit opened elsewhere.

A finding is a URL and a rule with a severity and a short detail. New ones
are opened, ones no longer seen are resolved, ones seen again reopened,
each as an append-only event (`audit_events`); `audit_findings` is the
current state. A newly opened or reopened Critical or High finding raises
an alert (log and metric now; the Office and the staff channel later).
Nothing is sent to traders and no page is changed: findings are for staff.

The rules and their severities are listed in `docs/modules/M2.md`.

Lengths are the usual search result limits, which change; they are low
severity for that reason. Hreflang is not checked: the site is English only
(blueprint question 2, default).
"""

import json
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import asyncpg
import httpx

from propfirm.pgschema import check_schema
from propfirm.seo_engine import metrics
from propfirm.seo_engine.htmlread import PageRead, read_page
from propfirm.seo_engine.inventory import (
    PROVIDER,
    Fetch,
    PageStore,
    page_type,
    same_site,
    site_host,
)
from propfirm.seo_engine.runner import JobContext, alert

SEVERITIES: Final = ("critical", "high", "medium", "low")
CRAWLERS: Final = ("Googlebot", "Bingbot", "OAI-SearchBot", "PerplexityBot", "ClaudeBot")
MIN_TEXT: Final = 100
TITLE_RANGE: Final = (30, 60)
DESCRIPTION_RANGE: Final = (50, 160)
MAX_DEPTH: Final = 3
MAX_LINK_CHECKS: Final = 200
SITE: Final = "site"  # the URL of site-wide findings is the site's address itself

WATCH_RULES: Final = frozenset(
    {"robots_error", "robots_blocks_crawler", "sitemap_unreachable", "http_error", "noindex",
     "canonical_off_site"}
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Finding:
    url: str
    rule: str
    severity: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Fetched:
    url: str
    status: int
    body: str
    robots_header: str


def robots_findings(site: str, status: int, body: str) -> tuple[list[Finding], RobotFileParser]:
    """Site findings from robots.txt, and the parsed rules (allow all when
    robots.txt is missing, as search engines do)."""
    parser = RobotFileParser()
    if status == 0 or status >= 500:
        parser.parse(["User-agent: *", "Disallow: /"])
        return [Finding(site, "robots_error", "critical", f"robots.txt answered {status}")], parser
    parser.parse(body.splitlines() if status == 200 else [])
    blocked = [bot for bot in CRAWLERS if not parser.can_fetch(bot, f"{site}/")]
    if blocked:
        return [Finding(site, "robots_blocks_crawler", "critical", ", ".join(blocked))], parser
    return [], parser


def _noindex(read: PageRead, header: str) -> bool:
    return any("noindex" in v.lower() for v in (read.robots, header))


def page_findings(page: Fetched, read: PageRead | None, kind: str, site: str) -> list[Finding]:
    """The rules about one page alone."""
    out: list[Finding] = []
    url = page.url
    if page.status == 0 or page.status >= 400:
        sev = "critical" if kind in ("home", "product") else "high"
        return [Finding(url, "http_error", sev, f"answered {page.status}")]
    if 300 <= page.status < 400:
        return [Finding(url, "redirect", "medium", f"answered {page.status}")]
    if read is None:
        return out
    if _noindex(read, page.robots_header):
        out.append(Finding(url, "noindex", "critical" if kind == "home" else "high"))
    scheme, host = site_host(site)
    if not read.canonical:
        out.append(Finding(url, "canonical_missing", "low"))
    else:
        canonical = urljoin(url, read.canonical)
        if not same_site(canonical, scheme, host):
            out.append(Finding(url, "canonical_off_site", "critical", canonical[:300]))
        elif urldefrag(canonical)[0] != url:
            out.append(Finding(url, "canonical_elsewhere", "medium", canonical[:300]))
    if not read.title:
        out.append(Finding(url, "title_missing", "high"))
    elif not TITLE_RANGE[0] <= len(read.title) <= TITLE_RANGE[1]:
        out.append(Finding(url, "title_length", "low", f"{len(read.title)} characters"))
    if not read.description:
        out.append(Finding(url, "description_missing", "medium"))
    elif not DESCRIPTION_RANGE[0] <= len(read.description) <= DESCRIPTION_RANGE[1]:
        out.append(Finding(url, "description_length", "low",
                           f"{len(read.description)} characters"))  # fmt: skip
    if read.h1 == 0:
        out.append(Finding(url, "h1_missing", "medium"))
    elif read.h1 > 1:
        out.append(Finding(url, "h1_multiple", "low", f"{read.h1} H1s"))
    if len(read.text) < MIN_TEXT:
        out.append(Finding(url, "no_text_without_scripts", "high",
                           f"{len(read.text)} characters"))  # fmt: skip
    for block in read.json_ld:
        try:
            json.loads(block)
        except ValueError:
            out.append(Finding(url, "structured_data_invalid", "medium"))
            break
    return out


def duplicates(reads: Mapping[str, PageRead]) -> list[Finding]:
    out: list[Finding] = []
    for attr, rule, sev in (("title", "title_duplicate", "medium"),
                            ("description", "description_duplicate", "low")):  # fmt: skip
        seen: dict[str, list[str]] = {}
        for url, read in reads.items():
            value = getattr(read, attr)
            if value:
                seen.setdefault(value, []).append(url)
        for urls in seen.values():
            if len(urls) > 1:
                for url in urls:
                    others = ", ".join(u for u in urls if u != url)
                    out.append(Finding(url, rule, sev, f"also on {others}"[:300]))
    return out


def internal_links(page_url: str, read: PageRead, scheme: str, host: str) -> list[str]:
    out = []
    for href in read.links:
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        target = urldefrag(urljoin(page_url, href))[0]
        if same_site(target, scheme, host) and target not in out:
            out.append(target)
    return out


def structure(home: str, pages: Sequence[str], links: Mapping[str, Sequence[str]]) -> list[Finding]:
    """Orphans and deep pages, from the links between sitemap pages."""
    out: list[Finding] = []
    inbound = {p: 0 for p in pages}
    for source, targets in links.items():
        for t in targets:
            if t in inbound and t != source:
                inbound[t] += 1
    depth = {home: 0}
    queue = deque([home])
    while queue:
        at = queue.popleft()
        for t in links.get(at, ()):
            if t in inbound and t not in depth:
                depth[t] = depth[at] + 1
                queue.append(t)
    for p in pages:
        if p == home:
            continue
        if inbound[p] == 0:
            out.append(Finding(p, "orphan", "low"))
        elif depth.get(p, MAX_DEPTH + 1) > MAX_DEPTH:
            d = depth.get(p)
            where = f"{d} clicks" if d is not None else "not reached from home"
            out.append(Finding(p, "deep_page", "low", where))
    return out


@dataclass(frozen=True, slots=True)
class Open:
    url: str
    rule: str
    severity: str
    detail: str
    first_seen_ms: int
    last_seen_ms: int
    resolved_ms: int | None


class FindingStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def record(
        self,
        findings: Iterable[Finding],
        urls: Iterable[str],
        rules: Iterable[str] | None,
        now_ms: int,
    ) -> dict[str, list[Finding]]:
        """Record one run: open or keep its findings, and resolve the open
        findings it judged and no longer saw (on `urls`, for `rules`, or every
        rule when None). Returns the findings by event kind."""
        seen = {(f.url, f.rule): f for f in findings}
        urls = sorted(set(urls))
        events: dict[str, list[Finding]] = {}
        async with self._pool.acquire() as conn, conn.transaction():
            for (url, rule), f in sorted(seen.items()):
                row = await conn.fetchrow(
                    f"SELECT * FROM {self._s}.audit_findings WHERE url = $1 AND rule = $2 "
                    "FOR UPDATE", url, rule,
                )  # fmt: skip
                if row is None:
                    kind: str | None = "opened"
                elif row["resolved_ms"] is not None:
                    kind = "reopened"
                elif (row["severity"], row["detail"]) != (f.severity, f.detail):
                    kind = "changed"
                else:
                    kind = None
                if kind is not None:
                    await self._event(conn, f, kind, now_ms)
                    events.setdefault(kind, []).append(f)
                await conn.execute(
                    f"""
                    INSERT INTO {self._s}.audit_findings (url, rule, severity, detail,
                        first_seen_ms, last_seen_ms)
                    VALUES ($1, $2, $3, $4, $5, $5)
                    ON CONFLICT (url, rule) DO UPDATE SET severity = $3, detail = $4,
                        last_seen_ms = $5, resolved_ms = NULL,
                        first_seen_ms = CASE WHEN {self._s}.audit_findings.resolved_ms
                            IS NULL THEN {self._s}.audit_findings.first_seen_ms ELSE $5 END
                    """,
                    f.url, f.rule, f.severity, f.detail, now_ms,
                )  # fmt: skip
            gone = await conn.fetch(
                f"SELECT url, rule, severity, detail FROM {self._s}.audit_findings "
                "WHERE resolved_ms IS NULL AND url = ANY($1::text[]) "
                "AND ($2::text[] IS NULL OR rule = ANY($2::text[])) ORDER BY url, rule",
                urls, None if rules is None else sorted(set(rules)),
            )  # fmt: skip
            for r in gone:
                if (r["url"], r["rule"]) in seen:
                    continue
                f = Finding(r["url"], r["rule"], r["severity"], r["detail"])
                await self._event(conn, f, "resolved", now_ms)
                await conn.execute(
                    f"UPDATE {self._s}.audit_findings SET resolved_ms = $3 "
                    "WHERE url = $1 AND rule = $2",
                    f.url, f.rule, now_ms,
                )  # fmt: skip
                events.setdefault("resolved", []).append(f)
            counts = await conn.fetch(
                f"SELECT severity, count(*) AS n FROM {self._s}.audit_findings "
                "WHERE resolved_ms IS NULL GROUP BY severity"
            )
        open_by = {r["severity"]: r["n"] for r in counts}
        for sev in SEVERITIES:
            metrics.FINDINGS_OPEN.labels(sev).set(open_by.get(sev, 0))
        return events

    async def _event(self, conn: asyncpg.pool.PoolConnectionProxy[asyncpg.Record],
                     f: Finding, kind: str, now_ms: int) -> None:  # fmt: skip
        await conn.execute(
            f"INSERT INTO {self._s}.audit_events (url, rule, kind, severity, detail, at_ms) "
            "VALUES ($1, $2, $3, $4, $5, $6)",
            f.url, f.rule, kind, f.severity, f.detail, now_ms,
        )  # fmt: skip

    async def open(self) -> list[Open]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.audit_findings WHERE resolved_ms IS NULL "
            "ORDER BY array_position(ARRAY['critical','high','medium','low'], severity), url, rule"
        )
        return [Open(r["url"], r["rule"], r["severity"], r["detail"], r["first_seen_ms"],
                     r["last_seen_ms"], r["resolved_ms"]) for r in rows]  # fmt: skip

    async def events(self, url: str, rule: str) -> list[str]:
        rows = await self._pool.fetch(
            f"SELECT kind FROM {self._s}.audit_events WHERE url = $1 AND rule = $2 ORDER BY id",
            url, rule,
        )  # fmt: skip
        return [r["kind"] for r in rows]


def _raise_alerts(events: Mapping[str, Sequence[Finding]]) -> None:
    for kind in ("opened", "reopened"):
        for f in events.get(kind, ()):
            if f.severity in ("critical", "high"):
                alert(f.severity, f.rule, f"{f.url} {f.detail}".strip())


class _Reader:
    def __init__(self, fetch: Fetch, sleep: Callable[[float], Awaitable[None]],
                 delay_s: float) -> None:  # fmt: skip
        self._fetch = fetch
        self._sleep = sleep
        self._delay_s = delay_s
        self._first = True

    async def get(self, ctx: JobContext, url: str) -> Fetched:
        if not self._first:
            await self._sleep(self._delay_s)
        self._first = False

        async def call() -> httpx.Response | None:
            try:
                return await self._fetch(url)
            except httpx.TransportError:
                return None

        resp = await ctx.call(PROVIDER, 1, 0, call)
        if resp is None:
            return Fetched(url, 0, "", "")
        return Fetched(url, resp.status_code, resp.text, resp.headers.get("x-robots-tag", ""))


class Audit:
    """The daily `audit` job."""

    def __init__(
        self,
        findings: FindingStore,
        pages: PageStore,
        site_url: str,
        fetch: Fetch,
        sleep: Callable[[float], Awaitable[None]],
        delay_s: float = 1.0,
    ) -> None:
        self._findings = findings
        self._pages = pages
        self._site = site_url.rstrip("/")
        self._scheme, self._host = site_host(site_url)
        self._fetch = fetch
        self._sleep = sleep
        self._delay_s = delay_s
        self.last: dict[str, list[Finding]] = {}

    async def __call__(self, ctx: JobContext) -> None:
        reader = _Reader(self._fetch, self._sleep, self._delay_s)
        robots = await reader.get(ctx, f"{self._site}/robots.txt")
        found, rules = robots_findings(self._site, robots.status, robots.body)
        sitemap = await reader.get(ctx, f"{self._site}/sitemap.xml")
        if sitemap.status != 200:
            found.append(Finding(self._site, "sitemap_unreachable", "critical",
                                 f"answered {sitemap.status}"))  # fmt: skip
        listed = [p for p in await self._pages.pages()]
        urls = [p.url for p in listed]
        home = f"{self._site}/"
        reads: dict[str, PageRead] = {}
        links: dict[str, list[str]] = {}
        noindexed = 0
        for p in listed:
            page = await reader.get(ctx, p.url)
            read = read_page(page.body) if page.status == 200 else None
            found += page_findings(page, read, page_type(urlsplit(p.url).path or "/"), self._site)
            if not rules.can_fetch("Googlebot", p.url):
                found.append(Finding(p.url, "blocked_by_robots", "high"))
            if read is not None:
                reads[p.url] = read
                links[p.url] = internal_links(p.url, read, self._scheme, self._host)
                noindexed += _noindex(read, page.robots_header)
        if listed and (
            noindexed * 2 >= len(listed) or (home in reads and _noindex(reads[home], ""))
        ):
            found.append(Finding(self._site, "sitewide_noindex", "critical",
                                 f"{noindexed} of {len(listed)} pages"))  # fmt: skip
        found += duplicates(reads)
        found += structure(home, urls, links)
        status = {p.url: p.status for p in listed}
        checked = 0
        for source in sorted(links):
            for target in links[source]:
                if target not in status:
                    if checked >= MAX_LINK_CHECKS:
                        continue
                    status[target] = (await reader.get(ctx, target)).status
                    checked += 1
                code = status[target]
                if code == 0 or code >= 400:
                    found.append(
                        Finding(source, "broken_link", "high", f"{target} answered {code}"[:300])
                    )
        found = list({(f.url, f.rule): f for f in found}.values())
        events = await self._findings.record(found, [self._site, *urls], None, ctx.now())
        _raise_alerts(events)
        self.last = events


class Watch:
    """The 15 minute `watch` job: robots.txt, the sitemap and the home page."""

    def __init__(
        self,
        findings: FindingStore,
        site_url: str,
        fetch: Fetch,
        sleep: Callable[[float], Awaitable[None]],
        delay_s: float = 1.0,
    ) -> None:
        self._findings = findings
        self._site = site_url.rstrip("/")
        self._fetch = fetch
        self._sleep = sleep
        self._delay_s = delay_s
        self.last: dict[str, list[Finding]] = {}

    async def __call__(self, ctx: JobContext) -> None:
        reader = _Reader(self._fetch, self._sleep, self._delay_s)
        robots = await reader.get(ctx, f"{self._site}/robots.txt")
        found, _ = robots_findings(self._site, robots.status, robots.body)
        sitemap = await reader.get(ctx, f"{self._site}/sitemap.xml")
        if sitemap.status != 200:
            found.append(Finding(self._site, "sitemap_unreachable", "critical",
                                 f"answered {sitemap.status}"))  # fmt: skip
        home = f"{self._site}/"
        page = await reader.get(ctx, home)
        read = read_page(page.body) if page.status == 200 else None
        found += [f for f in page_findings(page, read, "home", self._site) if f.rule in WATCH_RULES]
        events = await self._findings.record(found, [self._site, home], WATCH_RULES, ctx.now())
        _raise_alerts(events)
        self.last = events
