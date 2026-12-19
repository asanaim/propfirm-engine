"""M5 search data ingest: Google Search Console and Bing Webmaster Tools
(blueprint v1, module M5; D-15.150).

Daily at 06:00 UTC (Search Console data lags about two days) the
`gsc_daily` job fetches clicks, impressions and average position by date,
query, page, country and device:
- the last 10 days (Google revises recent days, so they are fetched again
  and their rows replaced: a repeated run doubles nothing);
- and, until 16 months are stored (Search Console keeps 16 months), the
  31 days before the oldest stored day: about 16 daily runs fill the
  history, each within the API's limits.
The `bing_daily` job (06:30) fetches Bing's query and page statistics, which
cover about the last six months, and replaces its rows the same way.

Positions are kept as whole thousandths (`units.position_milli`). Each job
runs only when its account is configured (`jobs.py`). The AI report imports
(Search Console's generative AI report, Bing's AI Performance report) wait
for a real export and the Office upload screen: their formats are not
confirmed (docs/modules/M5.md).
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Final

import asyncpg

from propfirm.pgschema import check_schema
from propfirm.seo_engine.bing import BingWebmaster, Stat
from propfirm.seo_engine.google import Row, SearchConsole
from propfirm.seo_engine.runner import JobContext
from propfirm.seo_engine.units import position_milli

DIMENSIONS: Final = ("date", "query", "page", "country", "device")
RECENT_DAYS: Final = 10
HISTORY_DAYS: Final = 486  # Search Console keeps 16 months
BACKFILL_DAYS: Final = 31


def _day(ms: int) -> date:
    return datetime.fromtimestamp(ms // 1000, tz=UTC).date()


class SearchStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def put_gsc(self, rows: Sequence[Row], now_ms: int) -> int:
        values = []
        for r in rows:
            if len(r.keys) != len(DIMENSIONS):
                raise ValueError(f"a Search Console row has {len(r.keys)} keys")
            day, query, page, country, device = r.keys
            values.append((date.fromisoformat(day), query, page, country, device, r.clicks,
                           r.impressions, position_milli(r.position), now_ms))  # fmt: skip
        if values:
            await self._pool.executemany(
                f"""
                INSERT INTO {self._s}.gsc_daily (date, query, page, country, device, clicks,
                    impressions, position_milli, fetched_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (date, query, page, country, device) DO UPDATE SET
                    clicks = excluded.clicks, impressions = excluded.impressions,
                    position_milli = excluded.position_milli, fetched_ms = excluded.fetched_ms
                """,
                values,
            )
        return len(values)

    async def put_bing(self, kind: str, stats: Sequence[Stat], now_ms: int) -> int:
        values = [
            (date.fromisoformat(s.date), kind, s.key, s.clicks, s.impressions,
             position_milli(s.click_position), position_milli(s.impression_position), now_ms)
            for s in stats
        ]  # fmt: skip
        if values:
            await self._pool.executemany(
                f"""
                INSERT INTO {self._s}.bing_stats (date, kind, key, clicks, impressions,
                    click_position_milli, impression_position_milli, fetched_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (date, kind, key) DO UPDATE SET clicks = excluded.clicks,
                    impressions = excluded.impressions,
                    click_position_milli = excluded.click_position_milli,
                    impression_position_milli = excluded.impression_position_milli,
                    fetched_ms = excluded.fetched_ms
                """,
                values,
            )
        return len(values)

    async def clicks_since(self, since: date) -> dict[str, int]:
        """Search Console clicks per page from `since` on (M3 picks the
        most visited pages of each type with it)."""
        rows = await self._pool.fetch(
            f"SELECT page, sum(clicks)::bigint AS clicks FROM {self._s}.gsc_daily "
            "WHERE date >= $1 GROUP BY page",
            since,
        )
        return {r["page"]: int(r["clicks"]) for r in rows}

    async def query_pages(self, since: date) -> list[tuple[str, str, int, int]]:
        """(query, page, clicks, impressions) summed from `since` on (M6)."""
        rows = await self._pool.fetch(
            f"SELECT query, page, sum(clicks)::bigint AS c, sum(impressions)::bigint AS i "
            f"FROM {self._s}.gsc_daily WHERE date >= $1 AND query <> '' GROUP BY query, page",
            since,
        )
        return [(r["query"], r["page"], int(r["c"]), int(r["i"])) for r in rows]

    async def oldest_gsc(self) -> date | None:
        value = await self._pool.fetchval(f"SELECT min(date) FROM {self._s}.gsc_daily")
        return value if isinstance(value, date) else None


def windows(today: date, oldest: date | None) -> list[tuple[date, date]]:
    """The date ranges one run fetches: the recent days, then one backfill
    step before the oldest stored day, never past 16 months."""
    recent = (today - timedelta(days=RECENT_DAYS), today - timedelta(days=1))
    floor = today - timedelta(days=HISTORY_DAYS)
    first = recent[0] if oldest is None else min(oldest, recent[0])
    out = [recent]
    if first > floor:
        start = max(floor, first - timedelta(days=BACKFILL_DAYS))
        out.append((start, first - timedelta(days=1)))
    return out


class GscIngest:
    """The `gsc_daily` job's handler."""

    def __init__(self, store: SearchStore, client: SearchConsole, property: str) -> None:
        self._store = store
        self._client = client
        self._property = property
        self.last: list[tuple[str, str, int]] = []

    async def __call__(self, ctx: JobContext) -> None:
        today = _day(ctx.now())
        self.last = []
        for start, end in windows(today, await self._store.oldest_gsc()):
            rows = await self._client.query(
                ctx, self._property, start.isoformat(), end.isoformat(), DIMENSIONS
            )
            stored = await self._store.put_gsc(rows, ctx.now())
            self.last.append((start.isoformat(), end.isoformat(), stored))


class BingIngest:
    """The `bing_daily` job's handler."""

    def __init__(self, store: SearchStore, client: BingWebmaster, site: str) -> None:
        self._store = store
        self._client = client
        self._site = site
        self.last: dict[str, int] = {}

    async def __call__(self, ctx: JobContext) -> None:
        self.last = {}
        for kind in ("query", "page"):
            stats = await self._client.stats(ctx, self._site, kind)
            self.last[kind] = await self._store.put_bing(kind, stats, ctx.now())
