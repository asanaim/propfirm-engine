"""M3 page speed: Core Web Vitals in the lab and in the field, sampled by
page type (blueprint v1, module M3; D-15.154).

Weekly on Monday at 04:00 UTC the `perf_weekly` job measures a sample of
the site's pages:
- the sample: for each page type of the inventory (M1: home, product,
  rule, trust, tool, about, legal, other), the pages answering 200 with the
  most Search Console clicks over the last 28 days (M5), then by address;
  `SEO_PERF_URLS_PER_TYPE` a type (default 5) and `SEO_PERF_MAX_URLS` in
  all (default 60). The page type stands in for the blueprint's template;
- PageSpeed Insights for each sampled page, phone and desktop: the
  Lighthouse lab run (largest contentful paint, cumulative layout shift,
  total blocking time, the performance score) and, when Chrome's field
  data covers that page itself, its field values (LCP, INP, CLS at the
  75th percentile);
- the Chrome UX Report API for the whole origin, phone and desktop: the
  field values every page shares when a single page has too few visits.

Every measure is a whole number: milliseconds, and layout shift in
thousandths (0.05 -> 50), rounded half up by `units.scaled_half_up`.
`perf_samples` is append-only (AC27). A repeated run of the same week
does not measure a page twice: rows already stored for the run's key are
skipped, so a retry after a 429 picks up where the last attempt stopped.

A field LCP that moves to poor (above 4 s) raises a High alert (blueprint
section 8). A page Lighthouse could not measure (PSI's 400 or 500 for that
page) is stored as a row with its error and the run goes on; a 429, a
502, 503 or 504 (the API itself) and any 5xx from CrUX are retried by the
runner.

A run stops starting new measurements after `SEO_PERF_BUDGET_SECONDS`
(default 600), inside the 15 minute lease; the pages left are logged and
measured the next week. PSI and CrUX are free; the calls are metered in
the quota ledger (PSI under its 20,000 a day quota). Off until
`SEO_SITE_URL` and the Google API key (secret `SEO_GOOGLE_API_KEY`) are
set. The blueprint's fallback when PSI is down, a local Lighthouse
container, is a deployment step and is not part of this module.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import asyncpg
import httpx

from propfirm.pgschema import check_schema
from propfirm.seo_engine import metrics
from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.errors import Fatal, ProviderError
from propfirm.seo_engine.ingest import SearchStore
from propfirm.seo_engine.inventory import Page, PageStore
from propfirm.seo_engine.runner import JobContext, alert
from propfirm.seo_engine.units import scaled_half_up

log = logging.getLogger("propfirm.seo_engine")

PSI: Final = "psi"
CRUX: Final = "crux"
PSI_API: Final = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
CRUX_API: Final = "https://chromeuxreport.googleapis.com/v1/records:queryRecord"
PSI_TIMEOUT_S: Final = 90.0  # a Lighthouse run takes 10 to 60 seconds
CLICK_DAYS: Final = 28
ERROR_MAX: Final = 300
GATEWAY: Final = (502, 503, 504)

# PSI strategy -> the form factor stored (CrUX's names)
STRATEGIES: Final = {"mobile": "phone", "desktop": "desktop"}
CRUX_FORM_FACTORS: Final = {"phone": "PHONE", "desktop": "DESKTOP"}

# Core Web Vitals thresholds (web.dev): good at or below the first,
# poor above the second; CLS in thousandths
THRESHOLDS: Final = {"lcp": (2_500, 4_000), "inp": (200, 500), "cls": (100, 250)}

_PSI_FIELD: Final = {"lcp": "LARGEST_CONTENTFUL_PAINT_MS", "inp": "INTERACTION_TO_NEXT_PAINT",
                     "cls": "CUMULATIVE_LAYOUT_SHIFT_SCORE"}  # fmt: skip
_CRUX_FIELD: Final = {"lcp": "largest_contentful_paint", "inp": "interaction_to_next_paint",
                      "cls": "cumulative_layout_shift"}  # fmt: skip


def rating(metric: str, value: int) -> str:
    """good, needs_improvement or poor, by the Core Web Vitals thresholds."""
    good, poor = THRESHOLDS[metric]
    if value <= good:
        return "good"
    return "needs_improvement" if value <= poor else "poor"


@dataclass(frozen=True, slots=True)
class Sample:
    scope: str  # "url" or "origin"
    url: str
    page_type: str
    form_factor: str  # "phone" or "desktop"
    source: str  # "lab" or "field"
    lcp_ms: int | None = None
    inp_ms: int | None = None
    cls_milli: int | None = None
    tbt_ms: int | None = None
    score: int | None = None
    error: str | None = None


def pick(
    pages: Sequence[Page], clicks: Mapping[str, int], per_type: int, max_urls: int
) -> list[Page]:
    """The pages to measure: per type, the most clicked first, then by
    address; types in order of their best page's clicks, then name."""
    by_type: dict[str, list[Page]] = {}
    for p in pages:
        if p.status == 200 and p.removed_ms is None:
            by_type.setdefault(p.type, []).append(p)
    ranked = {
        t: sorted(ps, key=lambda p: (-clicks.get(p.url, 0), p.url))[:per_type]
        for t, ps in by_type.items()
    }
    order = sorted(ranked, key=lambda t: (-clicks.get(ranked[t][0].url, 0), t))
    # round robin over the types, so a low cap still covers every type
    out: list[Page] = []
    for i in range(per_type):
        for t in order:
            if i < len(ranked[t]) and len(out) < max_urls:
                out.append(ranked[t][i])
    return out


def _audit_value(audits: Mapping[str, Any], name: str, scale: int) -> int | None:
    value = audits.get(name, {}).get("numericValue")
    return None if value is None else scaled_half_up(value, scale)


def psi_lab(page: Page, form_factor: str, body: Mapping[str, Any]) -> Sample:
    """The Lighthouse lab run of one PSI answer."""
    lh = body.get("lighthouseResult") or {}
    runtime = lh.get("runtimeError") or {}
    if not lh or runtime.get("code"):
        error = str(runtime.get("message") or runtime.get("code") or "no Lighthouse result")
        return Sample("url", page.url, page.type, form_factor, "lab", error=error[:ERROR_MAX])
    audits = lh.get("audits") or {}
    score = (lh.get("categories") or {}).get("performance", {}).get("score")
    return Sample(
        "url", page.url, page.type, form_factor, "lab",
        lcp_ms=_audit_value(audits, "largest-contentful-paint", 1),
        cls_milli=_audit_value(audits, "cumulative-layout-shift", 1_000),
        tbt_ms=_audit_value(audits, "total-blocking-time", 1),
        score=None if score is None else scaled_half_up(score, 100),
    )  # fmt: skip


def psi_field(page: Page, form_factor: str, body: Mapping[str, Any]) -> Sample | None:
    """The page's own field values in one PSI answer, or None when Chrome's
    data does not cover the page (PSI then falls back to the origin's,
    which the CrUX call stores once for the whole site)."""
    exp = body.get("loadingExperience") or {}
    found = exp.get("metrics") or {}
    if exp.get("origin_fallback") or not found:
        return None
    values: dict[str, int | None] = {}
    for metric, key in _PSI_FIELD.items():
        p75 = (found.get(key) or {}).get("percentile")
        # PSI writes CLS times 100 (5 is 0.05): times 10 is thousandths
        values[metric] = None if p75 is None else scaled_half_up(p75, 10 if metric == "cls" else 1)
    if all(v is None for v in values.values()):
        return None
    return Sample("url", page.url, page.type, form_factor, "field", lcp_ms=values["lcp"],
                  inp_ms=values["inp"], cls_milli=values["cls"])  # fmt: skip


def crux_field(origin: str, form_factor: str, body: Mapping[str, Any]) -> Sample | None:
    """The origin's field values from one CrUX API answer."""
    found = (body.get("record") or {}).get("metrics") or {}
    values: dict[str, int | None] = {}
    for metric, key in _CRUX_FIELD.items():
        p75 = ((found.get(key) or {}).get("percentiles") or {}).get("p75")
        values[metric] = None if p75 is None else scaled_half_up(
            str(p75), 1_000 if metric == "cls" else 1
        )  # fmt: skip
    if all(v is None for v in values.values()):
        return None
    return Sample("origin", origin, "origin", form_factor, "field", lcp_ms=values["lcp"],
                  inp_ms=values["inp"], cls_milli=values["cls"])  # fmt: skip


def _error_text(resp: httpx.Response) -> str:
    try:
        message = resp.json().get("error", {}).get("message", "")
    except ValueError:
        message = ""
    return f"HTTP {resp.status_code} {message}".strip()[:ERROR_MAX]


class PageSpeed:
    """PageSpeed Insights and the CrUX API with one Google API key. The key
    is a query parameter (Google's scheme for these APIs) and never goes
    into an error, a log line or the run log."""

    def __init__(self, http: httpx.AsyncClient, key: Secret) -> None:
        self._http = http
        self._key = key

    def _check(self, provider: str, resp: httpx.Response, what: str) -> None:
        if resp.status_code in (401, 403):
            raise Fatal(f"{provider} {what}: HTTP {resp.status_code}: check the API key and "
                        "that the API is enabled in its Google Cloud project")  # fmt: skip
        # PSI answers 400 or 500 when Lighthouse cannot measure one page: that
        # is the page's result. A 429, or a 5xx from CrUX or a gateway, is the
        # API's: retried by the runner and counted by the breaker.
        status = resp.status_code
        if status == 429 or status in GATEWAY or (provider == CRUX and status >= 500):
            raise ProviderError(provider, status, what)

    async def run(self, ctx: JobContext, url: str, strategy: str) -> httpx.Response:
        async def call() -> httpx.Response:
            try:
                resp = await self._http.get(
                    PSI_API,
                    params={"url": url, "strategy": strategy, "category": "performance",
                            "key": self._key.reveal()},
                    timeout=PSI_TIMEOUT_S,
                )  # fmt: skip
            except httpx.TransportError:
                raise ProviderError(PSI, 0, "runPagespeed") from None  # no address: it has the key
            self._check(PSI, resp, "runPagespeed")
            return resp

        return await ctx.call(PSI, 1, 0, call)

    async def origin(self, ctx: JobContext, origin: str, form_factor: str) -> httpx.Response:
        async def call() -> httpx.Response:
            try:
                resp = await self._http.post(
                    CRUX_API,
                    params={"key": self._key.reveal()},
                    json={"origin": origin, "formFactor": CRUX_FORM_FACTORS[form_factor],
                          "metrics": list(_CRUX_FIELD.values())},
                )  # fmt: skip
            except httpx.TransportError:
                raise ProviderError(CRUX, 0, "queryRecord") from None
            self._check(CRUX, resp, "queryRecord")
            return resp

        return await ctx.call(CRUX, 1, 0, call)


class PerfStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def done(self, run_key: str) -> set[tuple[str, str, str]]:
        """(scope, url, form factor) already measured under `run_key`."""
        rows = await self._pool.fetch(
            f"SELECT DISTINCT scope, url, form_factor FROM {self._s}.perf_samples "
            "WHERE run_key = $1",
            run_key,
        )
        return {(r["scope"], r["url"], r["form_factor"]) for r in rows}

    async def add(self, run_key: str, sample: Sample, now_ms: int) -> int | None:
        """Store a sample. Returns None when this run already stored it
        (nothing is written twice); else, for a field sample, the field LCP
        in ms of the latest earlier run, and -1 when there is none (and for
        a lab sample)."""
        async with self._pool.acquire() as conn, conn.transaction():
            before = None
            if sample.source == "field":
                before = await conn.fetchval(
                    f"SELECT lcp_ms FROM {self._s}.perf_samples WHERE scope = $1 AND url = $2 "
                    "AND form_factor = $3 AND source = 'field' AND lcp_ms IS NOT NULL "
                    "AND run_key <> $4 ORDER BY sampled_ms DESC, id DESC LIMIT 1",
                    sample.scope, sample.url, sample.form_factor, run_key,
                )  # fmt: skip
            added = await conn.fetchval(
                f"""
                INSERT INTO {self._s}.perf_samples (run_key, scope, url, page_type,
                    form_factor, source, lcp_ms, inp_ms, cls_milli, tbt_ms, score, error,
                    sampled_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                ON CONFLICT DO NOTHING RETURNING 1
                """,
                run_key, sample.scope, sample.url, sample.page_type, sample.form_factor,
                sample.source, sample.lcp_ms, sample.inp_ms, sample.cls_milli, sample.tbt_ms,
                sample.score, sample.error, now_ms,
            )  # fmt: skip
        if added is None:
            return None
        return -1 if before is None else int(before)

    async def samples(self, run_key: str) -> list[Sample]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.perf_samples WHERE run_key = $1 "
            "ORDER BY scope, url, form_factor, source",
            run_key,
        )
        return [
            Sample(r["scope"], r["url"], r["page_type"], r["form_factor"], r["source"],
                   r["lcp_ms"], r["inp_ms"], r["cls_milli"], r["tbt_ms"], r["score"], r["error"])
            for r in rows
        ]  # fmt: skip


def lcp_turned_poor(sample: Sample, before_ms: int) -> bool:
    """A field LCP that is poor now and was not before (or had no value)."""
    if sample.source != "field" or sample.lcp_ms is None:
        return False
    if rating("lcp", sample.lcp_ms) != "poor":
        return False
    return before_ms < 0 or rating("lcp", before_ms) != "poor"


@dataclass(slots=True)
class PerfResult:
    measured: int = 0
    skipped: int = 0
    errors: int = 0
    left: int = 0


class Perf:
    """The `perf_weekly` job's handler."""

    def __init__(
        self,
        store: PerfStore,
        pages: PageStore,
        search: SearchStore,
        client: PageSpeed,
        site: str,
        per_type: int = 5,
        max_urls: int = 60,
        budget_ms: int = 600_000,
        parallel: int = 4,
    ) -> None:
        if min(per_type, max_urls, budget_ms, parallel) < 1:
            raise ValueError("per_type, max_urls, budget_ms and parallel must be at least 1")
        self._store = store
        self._pages = pages
        self._search = search
        self._client = client
        self._site = site
        self._per_type = per_type
        self._max_urls = max_urls
        self._budget_ms = budget_ms
        self._parallel = parallel
        self.last = PerfResult()

    async def _keep(self, ctx: JobContext, sample: Sample, result: PerfResult) -> None:
        before = await self._store.add(ctx.key, sample, ctx.now())
        if before is None:
            return
        result.measured += 1
        if sample.error is not None:
            result.errors += 1
        if lcp_turned_poor(sample, before):
            seconds = f"{sample.lcp_ms / 1000:.1f}" if sample.lcp_ms is not None else "?"
            where = "the whole site" if sample.scope == "origin" else sample.url
            alert("high", "lcp_poor",
                  f"field LCP on {sample.form_factor} is poor ({seconds} s): {where}")  # fmt: skip

    async def _origin(self, ctx: JobContext, done: set[tuple[str, str, str]],
                      result: PerfResult) -> None:  # fmt: skip
        for form_factor in CRUX_FORM_FACTORS:
            if ("origin", self._site, form_factor) in done:
                result.skipped += 1
                continue
            resp = await self._client.origin(ctx, self._site, form_factor)
            if resp.status_code == 404:
                continue  # too few Chrome visits for field data: not a failure
            if resp.status_code != 200:
                raise ProviderError(CRUX, resp.status_code, "queryRecord")
            sample = crux_field(self._site, form_factor, resp.json())
            if sample is not None:
                await self._keep(ctx, sample, result)

    async def _page(self, ctx: JobContext, page: Page, strategy: str, deadline_ms: int,
                    gate: asyncio.Semaphore, result: PerfResult) -> None:  # fmt: skip
        form_factor = STRATEGIES[strategy]
        async with gate:
            if ctx.now() >= deadline_ms:
                result.left += 1
                return
            resp = await self._client.run(ctx, page.url, strategy)
        if resp.status_code != 200:
            # Lighthouse could not measure this page (PSI answers 400 or 500
            # for it): kept as a row with the error, the run goes on
            sample = Sample("url", page.url, page.type, form_factor, "lab",
                            error=_error_text(resp))  # fmt: skip
            await self._keep(ctx, sample, result)
            return
        body = resp.json()
        await self._keep(ctx, psi_lab(page, form_factor, body), result)
        field = psi_field(page, form_factor, body)
        if field is not None:
            await self._keep(ctx, field, result)

    async def __call__(self, ctx: JobContext) -> None:
        start = ctx.now()
        deadline = start + self._budget_ms
        result = PerfResult()
        self.last = result
        done = await self._store.done(ctx.key)
        await self._origin(ctx, done, result)
        since = (datetime.fromtimestamp(start // 1000, tz=UTC) - timedelta(days=CLICK_DAYS)).date()
        sample = pick(await self._pages.pages(), await self._search.clicks_since(since),
                      self._per_type, self._max_urls)  # fmt: skip
        todo = []
        for page in sample:
            for strategy, form_factor in STRATEGIES.items():
                if ("url", page.url, form_factor) in done:
                    result.skipped += 1
                else:
                    todo.append((page, strategy))
        gate = asyncio.Semaphore(self._parallel)
        try:
            async with asyncio.TaskGroup() as group:
                for page, strategy in todo:
                    group.create_task(self._page(ctx, page, strategy, deadline, gate, result))
        except ExceptionGroup as failed:
            # the runner classes one failure (a 429, a dead key) as it would alone
            raise failed.exceptions[0] from None
        if result.left:
            log.warning("seo perf %s: time budget used, %d measurement(s) left for next week",
                        ctx.key, result.left)  # fmt: skip
        await self._gauge(ctx.key)

    async def _gauge(self, run_key: str) -> None:
        counts = {(m, f): 0 for m in THRESHOLDS for f in CRUX_FORM_FACTORS}
        for s in await self._store.samples(run_key):
            if s.scope != "url" or s.source != "field":
                continue
            for metric, value in (("lcp", s.lcp_ms), ("inp", s.inp_ms), ("cls", s.cls_milli)):
                if value is not None and rating(metric, value) == "poor":
                    counts[(metric, s.form_factor)] += 1
        for (metric, form_factor), n in counts.items():
            metrics.PERF_POOR.labels(metric, form_factor).set(n)
