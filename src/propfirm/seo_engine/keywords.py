"""M6 keywords: the keywords the site should rank for, their monthly search
volume, grouped into clusters with an intent and the page that serves
each cluster (blueprint v1, module M6; D-15.158).

Weekly on Monday at 08:00 UTC the `keywords_weekly` job
1. takes Search Console's queries of the last 28 days with at least
   `SEO_KEYWORDS_MIN_IMPRESSIONS` impressions (default 10) (M5);
2. with DataForSEO (Naim's choice, 19 Dec 2026), expands the seed list:
   keyword ideas for the seeds expanded longest ago, `SEO_KEYWORDS_IDEAS`
   a week (default 4); an idea is kept when it shares a word with its seed
   and has at least `SEO_KEYWORDS_MIN_VOLUME` searches a month (default 10);
3. with DataForSEO, looks up Google Ads monthly volume for keywords with
   none, or one older than 30 days, up to `SEO_KEYWORDS_VOLUME_TASKS`
   tasks of 1,000 keywords a week (default 1);
4. groups every keyword into a cluster, labels the cluster's intent and
   maps it to the page that serves it.

At the defaults a week costs at most about $0.46 (4 x $0.096 + $0.075, the
blueprint's $0.50 a week), under the $20 monthly cap M0 enforces. Without
the DataForSEO login steps 2 and 3 are skipped: keywords come from Search
Console only, the blueprint's degraded mode. Keywords stop at
`SEO_KEYWORDS_MAX` (default 2,000).

Clusters: a keyword's signature is its words, lower case, without filler
words ("a", "for", "the" ...) and with a plural's "s" cut, sorted; keywords
with the same signature form one cluster ("instant funding prop firms" and
"prop firm with instant funding"). Clustering by the search results the
keywords share needs M7's data and comes with it. The cluster's label is
its keyword with the most volume (then Search Console impressions, then the
shortest, then alphabetical); its intent is the label's.

Intent, by rule: navigational (the brand alone or with a login or site
word), transactional (buy, price, discount, sign up ...), commercial (best,
vs, review, alternative ...), informational (what, how, rules, guide ...);
otherwise commercial when the keyword names the product (prop firm,
funded account, challenge, evaluation), else informational.

Target page: the page Search Console sent the cluster's clicks to (most
clicks, then impressions); else the inventory page whose title and address
share at least 60% of the cluster's signature; else none, which M8 reads
as a gap.

Tables: `keyword_seeds`, `keywords` and `clusters` hold the current state;
`keyword_volumes` (every volume read) and `dataforseo_calls` (every paid
call, which stops a repeated run of the same week paying twice) are
append-only. Nothing is deleted: a cluster no keyword maps to any more is
marked retired.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

import asyncpg

from propfirm.pgschema import check_schema
from propfirm.seo_engine import metrics
from propfirm.seo_engine.dataforseo import VOLUME_BATCH, DataForSeo
from propfirm.seo_engine.ingest import SearchStore
from propfirm.seo_engine.inventory import Page, PageStore
from propfirm.seo_engine.runner import JobContext

INTENTS: Final = ("navigational", "transactional", "commercial", "informational")
CLICK_DAYS: Final = 28
VOLUME_MAX_AGE_MS: Final = 30 * 86_400_000
MATCH_SHARE: Final = 60  # percent of the signature a page must share
ADS_MAX_CHARS: Final = 80
ADS_MAX_WORDS: Final = 10

# the blueprint's keyword themes to validate in phase 3 (section 9)
DEFAULT_SEEDS: Final = (
    "pipridge",
    "prop firm",
    "instant funding prop firm",
    "one step challenge prop firm",
    "prop firm no minimum trading days",
    "prop firm crypto payout",
    "funded trading account",
    "prop firm rules",
    "pipridge vs ftmo",
)

# fmt: off
STOPWORDS: Final = frozenset({
    "a", "an", "the", "for", "to", "of", "in", "on", "at", "by", "with", "and", "or", "is",
    "are", "be", "my", "your", "our", "you", "i", "me", "it", "this", "that", "from", "as",
    "do", "does", "can",
})
TRANSACTIONAL: Final = frozenset({
    "buy", "price", "prices", "pricing", "cost", "costs", "discount", "coupon", "coupons",
    "promo", "code", "cheap", "cheapest", "signup", "register", "join", "purchase", "order",
})
COMMERCIAL: Final = frozenset({
    "best", "top", "vs", "versus", "review", "reviews", "compare", "comparison", "alternative",
    "alternatives", "legit", "scam", "worth",
})
INFORMATIONAL: Final = frozenset({
    "what", "how", "why", "when", "who", "which", "rules", "rule", "guide", "meaning",
    "explained", "definition", "tutorial", "example", "examples", "tips", "learn",
})
NAV_WORDS: Final = frozenset({
    "login", "log", "sign", "app", "dashboard", "site", "website", "official", "account",
})
# fmt: on
PRODUCT: Final = (("prop", "firm"), ("funded",), ("challenge",), ("evaluation",))

_NON_WORD = re.compile(r"[^\w\s'-]+")
_SPACE = re.compile(r"\s+")


def normalize(keyword: str) -> str:
    """Lower case, one space between words, punctuation other than ' and -
    turned into spaces."""
    text = unicodedata.normalize("NFKC", keyword).lower()
    return _SPACE.sub(" ", _NON_WORD.sub(" ", text)).strip()


def words(keyword: str) -> list[str]:
    return [w for w in re.split(r"[\s-]+", normalize(keyword)) if w]


def stem(word: str) -> str:
    """A plural's ending cut: firms -> firm, strategies -> strategy."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def signature(keyword: str) -> str:
    kept = sorted({stem(w) for w in words(keyword) if w not in STOPWORDS})
    return " ".join(kept) or normalize(keyword)


def intent(keyword: str, brands: Sequence[str]) -> str:
    ws = set(words(keyword))
    stems = {stem(w) for w in ws}
    brand = any(b in ws for b in brands)
    rest = ws - set(brands) - STOPWORDS
    if brand and rest <= NAV_WORDS:
        return "navigational"
    if ws & TRANSACTIONAL or "sign up" in normalize(keyword):
        return "transactional"
    if ws & COMMERCIAL:
        return "commercial"
    if ws & INFORMATIONAL:
        return "informational"
    if any(all(p in stems for p in phrase) for phrase in PRODUCT):
        return "commercial"
    return "informational"


def ads_ok(keyword: str) -> bool:
    """Google Ads takes keywords of at most 80 characters and 10 words."""
    return 0 < len(keyword) <= ADS_MAX_CHARS and len(keyword.split()) <= ADS_MAX_WORDS


def related(idea: str, seed: str) -> bool:
    """An idea shares at least one word, filler aside, with its seed."""
    return bool(set(signature(idea).split()) & set(signature(seed).split()))


@dataclass(frozen=True, slots=True)
class Keyword:
    keyword: str
    volume: int | None
    impressions: int
    clicks: int


@dataclass(frozen=True, slots=True)
class Cluster:
    signature: str
    label: str
    intent: str
    keywords: int
    volume: int | None
    impressions: int
    clicks: int
    target_url: str | None
    target_source: str | None


def _page_words(page: Page) -> set[str]:
    return set(signature(page.title + " " + page.path.replace("/", " ")).split())


def clusters(
    keywords: Sequence[Keyword],
    query_pages: Sequence[tuple[str, str, int, int]],
    pages: Sequence[Page],
    brands: Sequence[str],
) -> list[Cluster]:
    """Group keywords by signature; label, intent and target page each."""
    groups: dict[str, list[Keyword]] = defaultdict(list)
    for k in keywords:
        groups[signature(k.keyword)].append(k)
    to_page: dict[str, dict[str, tuple[int, int]]] = defaultdict(dict)
    for query, page, c, i in query_pages:
        sig = signature(query)
        before = to_page[sig].get(page, (0, 0))
        to_page[sig][page] = (before[0] + c, before[1] + i)
    live = [p for p in pages if p.status == 200 and p.removed_ms is None]
    page_words = {p.url: _page_words(p) for p in live}
    out: list[Cluster] = []
    for sig in sorted(groups):
        ks = groups[sig]
        label = sorted(ks, key=lambda k: (-(k.volume or 0), -k.impressions, len(k.keyword),
                                          k.keyword))[0]  # fmt: skip
        vols = [k.volume for k in ks if k.volume is not None]
        target, source = None, None
        if to_page.get(sig):
            target = sorted(to_page[sig].items(), key=lambda x: (-x[1][0], -x[1][1], x[0]))[0][0]
            source = "gsc"
        else:
            want = set(sig.split())
            best = sorted(
                ((len(want & ws) * 100 // len(want), url) for url, ws in page_words.items()),
                key=lambda x: (-x[0], x[1]),
            )
            if best and best[0][0] >= MATCH_SHARE:
                target, source = best[0][1], "match"
        out.append(Cluster(sig, label.keyword, intent(label.keyword, brands), len(ks),
                           sum(vols) if vols else None, sum(k.impressions for k in ks),
                           sum(k.clicks for k in ks), target, source))  # fmt: skip
    return out


class KeywordStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def add_seeds(self, seeds: Sequence[str], now_ms: int) -> None:
        await self._pool.executemany(
            f"INSERT INTO {self._s}.keyword_seeds (keyword, added_ms) VALUES ($1, $2) "
            "ON CONFLICT DO NOTHING",
            [(normalize(s), now_ms) for s in seeds if normalize(s)],
        )

    async def seeds_to_expand(self, n: int) -> list[str]:
        rows = await self._pool.fetch(
            f"SELECT keyword FROM {self._s}.keyword_seeds "
            "ORDER BY expanded_ms NULLS FIRST, keyword LIMIT $1",
            n,
        )
        return [r["keyword"] for r in rows]

    async def calls(self, run_key: str, kind: str) -> int:
        n = await self._pool.fetchval(
            f"SELECT count(*) FROM {self._s}.dataforseo_calls WHERE run_key = $1 AND kind = $2",
            run_key, kind,
        )  # fmt: skip
        return int(n)

    async def record_call(self, run_key: str, kind: str, subject: str, now_ms: int) -> None:
        await self._pool.execute(
            f"INSERT INTO {self._s}.dataforseo_calls (run_key, kind, subject, at_ms) "
            "VALUES ($1, $2, $3, $4)",
            run_key, kind, subject[:200], now_ms,
        )  # fmt: skip

    async def mark_expanded(self, seed: str, now_ms: int) -> None:
        await self._pool.execute(
            f"UPDATE {self._s}.keyword_seeds SET expanded_ms = $2 WHERE keyword = $1",
            seed, now_ms,
        )  # fmt: skip

    async def count(self) -> int:
        return int(await self._pool.fetchval(f"SELECT count(*) FROM {self._s}.keywords"))

    async def add(self, keyword: str, source: str, now_ms: int) -> bool:
        """A new keyword; True when it was new. A known one is seen again."""
        added = await self._pool.fetchval(
            f"""
            INSERT INTO {self._s}.keywords (keyword, source, first_seen_ms, last_seen_ms)
            VALUES ($1, $2, $3, $3)
            ON CONFLICT (keyword) DO UPDATE SET last_seen_ms = excluded.last_seen_ms
            RETURNING (xmax = 0)
            """,
            keyword, source, now_ms,
        )  # fmt: skip
        return bool(added)

    async def set_volume(
        self, keyword: str, volume: int | None, source: str, run_key: str, now_ms: int
    ) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                f"INSERT INTO {self._s}.keyword_volumes (keyword, volume, source, run_key, "
                "fetched_ms) VALUES ($1, $2, $3, $4, $5)",
                keyword, volume, source, run_key, now_ms,
            )  # fmt: skip
            await conn.execute(
                f"UPDATE {self._s}.keywords SET volume = $2, volume_source = $3, volume_ms = $4 "
                "WHERE keyword = $1",
                keyword, volume, source, now_ms,
            )  # fmt: skip

    async def needing_volume(self, now_ms: int, order: Mapping[str, int]) -> list[str]:
        rows = await self._pool.fetch(
            f"SELECT keyword FROM {self._s}.keywords WHERE volume_ms IS NULL OR volume_ms < $1",
            now_ms - VOLUME_MAX_AGE_MS,
        )
        found = [r["keyword"] for r in rows if ads_ok(r["keyword"])]
        return sorted(found, key=lambda k: (-order.get(k, 0), k))

    async def keywords(self) -> list[tuple[str, int | None]]:
        rows = await self._pool.fetch(f"SELECT keyword, volume FROM {self._s}.keywords")
        return [(r["keyword"], r["volume"]) for r in rows]

    async def put_clusters(self, found: Sequence[Cluster], now_ms: int) -> int:
        """Upsert the clusters; retire those no keyword maps to now."""
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.executemany(
                f"""
                INSERT INTO {self._s}.clusters (signature, label, intent, keywords, volume,
                    impressions_28d, clicks_28d, target_url, target_source, updated_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                ON CONFLICT (signature) DO UPDATE SET label = excluded.label,
                    intent = excluded.intent, keywords = excluded.keywords,
                    volume = excluded.volume, impressions_28d = excluded.impressions_28d,
                    clicks_28d = excluded.clicks_28d, target_url = excluded.target_url,
                    target_source = excluded.target_source, updated_ms = excluded.updated_ms,
                    retired_ms = NULL
                """,
                [(c.signature, c.label, c.intent, c.keywords, c.volume, c.impressions, c.clicks,
                  c.target_url, c.target_source, now_ms) for c in found],
            )  # fmt: skip
            retired = await conn.fetchval(
                f"""
                WITH r AS (UPDATE {self._s}.clusters SET retired_ms = $2
                    WHERE retired_ms IS NULL AND NOT (signature = ANY($1::text[])) RETURNING 1)
                SELECT count(*) FROM r
                """,
                [c.signature for c in found], now_ms,
            )  # fmt: skip
        return int(retired)

    async def set_signatures(self, rows: Sequence[tuple[str, str, str]]) -> None:
        await self._pool.executemany(
            f"UPDATE {self._s}.keywords SET signature = $2, intent = $3 WHERE keyword = $1 "
            "AND (signature IS DISTINCT FROM $2 OR intent IS DISTINCT FROM $3)",
            list(rows),
        )

    async def clusters(self) -> list[asyncpg.Record]:
        return await self._pool.fetch(
            f"SELECT * FROM {self._s}.clusters WHERE retired_ms IS NULL ORDER BY signature"
        )


@dataclass(slots=True)
class KeywordResult:
    from_gsc: int = 0
    from_ideas: int = 0
    volumes: int = 0
    clusters: int = 0
    retired: int = 0


class Keywords:
    """The `keywords_weekly` job's handler."""

    def __init__(
        self,
        store: KeywordStore,
        search: SearchStore,
        pages: PageStore,
        client: DataForSeo | None,
        seeds: Sequence[str] = DEFAULT_SEEDS,
        brands: Sequence[str] = ("pipridge",),
        min_impressions: int = 10,
        min_volume: int = 10,
        ideas_per_week: int = 4,
        volume_tasks: int = 1,
        max_keywords: int = 2_000,
    ) -> None:
        self._store = store
        self._search = search
        self._pages = pages
        self._client = client
        self._seeds = tuple(seeds)
        self._brands = tuple(normalize(b) for b in brands if normalize(b))
        self._min_impressions = min_impressions
        self._min_volume = min_volume
        self._ideas = ideas_per_week
        self._volume_tasks = volume_tasks
        self._max = max_keywords
        self.last = KeywordResult()

    async def _room(self) -> int:
        return self._max - await self._store.count()

    async def __call__(self, ctx: JobContext) -> None:
        now = ctx.now()
        result = KeywordResult()
        self.last = result
        since = (datetime.fromtimestamp(now // 1000, tz=UTC) - timedelta(days=CLICK_DAYS)).date()
        query_pages = await self._search.query_pages(since)
        per_query: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
        for query, _, c, i in query_pages:
            q = normalize(query)
            per_query[q] = (per_query[q][0] + c, per_query[q][1] + i)
        ranked = sorted(per_query.items(), key=lambda x: (-x[1][1], x[0]))
        for query, (_, impressions) in ranked:
            if impressions < self._min_impressions or not query:
                continue
            if await self._room() <= 0:
                break
            if await self._store.add(query, "gsc", now):
                result.from_gsc += 1
        await self._store.add_seeds(self._seeds, now)
        if self._client is not None:
            await self._expand(ctx, result)
            await self._lookup(ctx, {q: v[1] for q, v in per_query.items()}, result)
        rows = await self._store.keywords()
        found = clusters(
            [Keyword(k, v, per_query.get(k, (0, 0))[1], per_query.get(k, (0, 0))[0])
             for k, v in rows],
            query_pages, await self._pages.pages(), self._brands,
        )  # fmt: skip
        await self._store.set_signatures(
            [(k, signature(k), intent(k, self._brands)) for k, _ in rows]
        )
        result.retired = await self._store.put_clusters(found, ctx.now())
        result.clusters = len(found)
        by_intent: dict[str, int] = defaultdict(int)
        for cluster in found:
            by_intent[cluster.intent] += 1
        for name in INTENTS:
            metrics.CLUSTERS.labels(name).set(by_intent[name])

    async def _expand(self, ctx: JobContext, result: KeywordResult) -> None:
        assert self._client is not None
        left = self._ideas - await self._store.calls(ctx.key, "ideas")
        for seed in await self._store.seeds_to_expand(max(left, 0)):
            ideas = await self._client.ideas(ctx, seed)
            await self._store.record_call(ctx.key, "ideas", seed, ctx.now())
            await self._store.mark_expanded(seed, ctx.now())
            for idea in sorted(ideas, key=lambda i: (-(i.volume or 0), i.keyword)):
                keyword = normalize(idea.keyword)
                if not keyword or (idea.volume or 0) < self._min_volume:
                    continue
                if not related(keyword, seed):
                    continue
                if await self._room() <= 0:
                    break
                if await self._store.add(keyword, "ideas", ctx.now()):
                    result.from_ideas += 1
                await self._store.set_volume(keyword, idea.volume, "dataforseo_labs", ctx.key,
                                             ctx.now())  # fmt: skip

    async def _lookup(
        self, ctx: JobContext, impressions: Mapping[str, int], result: KeywordResult
    ) -> None:
        assert self._client is not None
        left = self._volume_tasks - await self._store.calls(ctx.key, "volume")
        if left <= 0:
            return
        todo = await self._store.needing_volume(ctx.now(), impressions)
        for start in range(0, min(len(todo), left * VOLUME_BATCH), VOLUME_BATCH):
            batch = todo[start : start + VOLUME_BATCH]
            found = await self._client.volumes(ctx, batch)
            await self._store.record_call(ctx.key, "volume", f"{len(batch)} keywords", ctx.now())
            by_norm = {normalize(k): v for k, v in found.items()}
            for keyword in batch:
                await self._store.set_volume(keyword, by_norm.get(keyword), "google_ads",
                                             ctx.key, ctx.now())  # fmt: skip
                result.volumes += 1
