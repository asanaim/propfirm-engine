"""M4 indexing, part 2: what search and AI crawlers fetched, from the web
server's access log (blueprint v1, module M4; D-15.156).

Daily at 03:00 UTC the `crawler_logs` job reads the access log files named
by `SEO_ACCESS_LOG` (a path or a glob; Caddy's JSON access log, one request
a line, rolled files included, gzipped or not) and counts, for the two
whole UTC days before today, each crawler's requests by page path and
HTTP status:

- the crawler is named from its user agent: googlebot, bingbot,
  oai-searchbot, chatgpt-user, gptbot, perplexitybot, claudebot;
- `verified` says whether the request's IP address is inside the ranges
  the crawler's owner publishes (fetched each run): yes, no (a user agent
  that claims to be the crawler from elsewhere), or unknown (the owner
  publishes no ranges, or they could not be fetched this run);
- the path is the address without its query, so no id or token in a query
  string is kept.

No IP address and no user agent is stored: the blueprint keeps server log
IPs only to verify bots and truncates them after 30 days, and engine rows
are never deleted (AC27), so the address is used in memory and dropped.
Requests from anything that is not one of these crawlers are not counted.

`crawler_hits` holds one row per day, crawler, verified state, path and
status; the counts of a day are replaced when the day is read again (the
day before yesterday is read twice, so a late rolled file still counts).
Gauge: `propfirm_seo_crawler_hits{bot,verified}` for yesterday.

Off until `SEO_ACCESS_LOG` is set. The web server must write the log and,
behind a proxy such as Cloudflare, log the visitor's address rather than
the proxy's, or no hit verifies (docs/modules/M4.md, owner to-do O21).
"""

import asyncio
import glob
import gzip
import ipaddress
import json
import logging
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final
from urllib.parse import urlsplit

import asyncpg
import httpx

from propfirm.pgschema import check_schema
from propfirm.seo_engine import metrics
from propfirm.seo_engine.errors import BreakerOpen, ProviderError
from propfirm.seo_engine.runner import JobContext

log = logging.getLogger("propfirm.seo_engine")

PROVIDER: Final = "bot_ranges"
PATH_MAX: Final = 500
DAYS_BACK: Final = 2

# user agent token -> crawler name; first match wins, so the more specific
# OpenAI tokens come before any shorter one
BOTS: Final = (
    ("oai-searchbot", "oai-searchbot"),
    ("chatgpt-user", "chatgpt-user"),
    ("gptbot", "gptbot"),
    ("googlebot", "googlebot"),
    ("bingbot", "bingbot"),
    ("perplexitybot", "perplexitybot"),
    ("claudebot", "claudebot"),
)

# the ranges each crawler's owner publishes (JSON: {"prefixes": [{"ipv4Prefix"
# | "ipv6Prefix": ...}]}); claudebot has no such list
RANGES: Final = {
    "googlebot": "https://developers.google.com/static/search/apis/ipranges/googlebot.json",
    "bingbot": "https://www.bing.com/toolbox/bingbot.json",
    "oai-searchbot": "https://openai.com/searchbot.json",
    "chatgpt-user": "https://openai.com/chatgpt-user.json",
    "gptbot": "https://openai.com/gptbot.json",
    "perplexitybot": "https://www.perplexity.com/perplexitybot.json",
}

type Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def bot_of(user_agent: str) -> str | None:
    ua = user_agent.lower()
    for token, name in BOTS:
        if token in ua:
            return name
    return None


def parse_ranges(body: object) -> list[Network]:
    """The networks of one published range list; entries that are not
    networks are skipped."""
    out: list[Network] = []
    prefixes = body.get("prefixes") if isinstance(body, dict) else None
    for p in prefixes if isinstance(prefixes, list) else []:
        if not isinstance(p, dict):
            continue
        for key in ("ipv4Prefix", "ipv6Prefix"):
            raw = p.get(key)
            if isinstance(raw, str):
                try:
                    out.append(ipaddress.ip_network(raw, strict=False))
                except ValueError:
                    continue
    return out


def verified(bot: str, ip: str, ranges: Mapping[str, Sequence[Network] | None]) -> str:
    """yes, no or unknown."""
    networks = ranges.get(bot)
    if networks is None:
        return "unknown"
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return "no"
    return "yes" if any(addr in n for n in networks) else "no"


def day_of_ts(ts: float) -> date:
    """The UTC day of a Unix time in seconds (Caddy's `ts`), the fraction
    cut off (floor): the day is all that is kept."""
    return datetime.fromtimestamp(int(ts // 1), tz=UTC).date()


@dataclass(frozen=True, slots=True)
class Hit:
    day: date
    bot: str
    ip: str
    path: str
    status: int


def read_hit(line: str, host: str | None) -> Hit | None:
    """One Caddy JSON access log line as a crawler hit, or None."""
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict):
        return None
    req = entry.get("request")
    ts = entry.get("ts")
    if not isinstance(req, dict) or not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return None
    headers = req.get("headers")
    agents = (
        headers.get("User-Agent") or headers.get("user-agent")
        if isinstance(headers, dict)
        else None
    )
    agent = agents[0] if isinstance(agents, list) and agents else agents
    bot = bot_of(agent) if isinstance(agent, str) else None
    if bot is None:
        return None
    if host is not None and req.get("host") not in (None, host):
        return None
    ip = req.get("client_ip") or req.get("remote_ip") or ""
    uri = req.get("uri")
    path = urlsplit(uri).path if isinstance(uri, str) else ""
    status = entry.get("status")
    code = status if isinstance(status, int) and not isinstance(status, bool) else 0
    return Hit(day_of_ts(ts), bot, str(ip), (path or "/")[:PATH_MAX], code)


def _lines(path: str) -> Iterator[str]:
    opener: Any = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        yield from f


def count_hits(
    paths: Iterable[str], days: Sequence[date], host: str | None,
    ranges: Mapping[str, Sequence[Network] | None],
) -> Counter[tuple[date, str, str, str, int]]:  # fmt: skip
    """(day, bot, verified, path, status) -> requests, for `days` only."""
    wanted = set(days)
    counts: Counter[tuple[date, str, str, str, int]] = Counter()
    for path in paths:
        for line in _lines(path):
            hit = read_hit(line, host)
            if hit is not None and hit.day in wanted:
                counts[(hit.day, hit.bot, verified(hit.bot, hit.ip, ranges), hit.path,
                        hit.status)] += 1  # fmt: skip
    return counts


class HitStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def put(self, counts: Mapping[tuple[date, str, str, str, int], int], now_ms: int) -> int:
        values = [(d, b, v, p, s, n, now_ms) for (d, b, v, p, s), n in sorted(counts.items())]
        if values:
            await self._pool.executemany(
                f"""
                INSERT INTO {self._s}.crawler_hits (day, bot, verified, path, status, hits,
                    counted_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                ON CONFLICT (day, bot, verified, path, status) DO UPDATE SET
                    hits = excluded.hits, counted_ms = excluded.counted_ms
                """,
                values,
            )
        return len(values)


class CrawlerLogs:
    """The `crawler_logs` job's handler."""

    def __init__(
        self, store: HitStore, http: httpx.AsyncClient, pattern: str, site_url: str | None
    ) -> None:
        self._store = store
        self._http = http
        self._pattern = pattern
        self._host = urlsplit(site_url).netloc if site_url else None
        self.last: Counter[tuple[date, str, str, str, int]] = Counter()

    async def _ranges(self, ctx: JobContext) -> dict[str, Sequence[Network] | None]:
        out: dict[str, Sequence[Network] | None] = {name: None for _, name in BOTS}
        for bot, url in RANGES.items():

            async def call(url: str = url, bot: str = bot) -> httpx.Response:
                try:
                    return await self._http.get(url)
                except httpx.TransportError:
                    raise ProviderError(PROVIDER, 0, bot) from None

            try:
                resp = await ctx.call(PROVIDER, 1, 0, call)
            except (ProviderError, BreakerOpen) as exc:
                # verification waits; the day is read again tomorrow
                log.warning("seo crawler ranges for %s not fetched: %s", bot, exc)
                continue
            if resp.status_code != 200:
                log.warning("seo crawler ranges for %s: HTTP %d", bot, resp.status_code)
                continue
            try:
                networks = parse_ranges(resp.json())
            except ValueError:
                networks = []
            out[bot] = networks or None
        return out

    async def __call__(self, ctx: JobContext) -> None:
        today = datetime.fromtimestamp(ctx.now() // 1000, tz=UTC).date()
        days = [today - timedelta(days=n) for n in range(DAYS_BACK, 0, -1)]
        paths = sorted(glob.glob(self._pattern))
        if not paths:
            log.warning("seo crawler logs: no file matches %s", self._pattern)
        ranges = await self._ranges(ctx)
        counts = await asyncio.to_thread(count_hits, paths, days, self._host, ranges)
        await self._store.put(counts, ctx.now())
        self.last = counts
        yesterday = days[-1]
        totals: Counter[tuple[str, str]] = Counter()
        for (d, bot, ver, _, _), n in counts.items():
            if d == yesterday:
                totals[(bot, ver)] += n
        for _, bot in BOTS:
            for ver in ("yes", "no", "unknown"):
                metrics.CRAWLER_HITS.labels(bot, ver).set(totals[(bot, ver)])
