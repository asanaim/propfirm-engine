"""The engine's configuration, from the environment (M0).

    DATABASE_URL                PostgreSQL (the engine's own role in production:
                                grants on the `seo` schema only)
    SEO_SCHEMA                  its schema, default `seo`
    SEO_WORKER                  this worker's name in leases, default host:pid
    SEO_TICK_SECONDS            how often the runner looks for due jobs, default 30
    SEO_LEASE_SECONDS           how long a running job is held, default 900
    SEO_CAP_<PROVIDER>_CENTS    monthly spend cap per paid provider
    SEO_QUOTA_<PROVIDER>_DAILY  daily unit quota per provider
    SEO_SITE_URL                the public site, as `https://pipridge.example`;
                                unset: the jobs that read the site (M1) are off
    SEO_CRAWL_DELAY_MS          the pause between two requests to the site,
                                default 1000 (one request a second)
    SEO_GSC_PROPERTY            the Search Console property, as `sc-domain:example.com`
                                or `https://example.com/`; with the service account
                                key (secret SEO_GSC_SERVICE_ACCOUNT) it turns on M5's
                                `gsc_daily` job
    SEO_BING_SITE               the site as verified in Bing Webmaster Tools, default
                                SEO_SITE_URL with a closing slash; with the API key
                                (secret SEO_BING_API_KEY) it turns on `bing_daily`
    SEO_PERF_URLS_PER_TYPE      M3: pages measured per page type, default 5
    SEO_PERF_MAX_URLS           M3: pages measured in all, default 60 (two
                                PageSpeed calls each: phone and desktop)
    SEO_PERF_BUDGET_SECONDS     M3: no new measurement starts after this long,
                                default 600 (two thirds of the lease when
                                that is shorter); under SEO_LEASE_SECONDS
    SEO_PERF_PARALLEL           M3: PageSpeed calls at once, default 4
                                (with SEO_SITE_URL and the secret
                                SEO_GOOGLE_API_KEY it turns on `perf_weekly`)
    SEO_INDEX_MAX_DAILY         M4: URL inspections a day, default 1,500
                                (Google allows 2,000 a property)
    SEO_INDEX_BUDGET_SECONDS    M4: no new inspection starts after this long,
                                default as SEO_PERF_BUDGET_SECONDS
    SEO_ACCESS_LOG              M4: the web server's JSON access log, a path or a
                                glob (rolled and gzipped files included); set, it
                                turns on `crawler_logs`
    SEO_KEYWORDS_MIN_IMPRESSIONS  M6: a Search Console query becomes a keyword
                                at this many impressions in 28 days, default 10
    SEO_KEYWORDS_MIN_VOLUME     M6: a keyword idea is kept at this many searches
                                a month, default 10
    SEO_KEYWORDS_IDEAS          M6: DataForSEO keyword idea calls a week, default 4
    SEO_KEYWORDS_VOLUME_TASKS   M6: DataForSEO volume tasks (1,000 keywords
                                each) a week, default 1
    SEO_KEYWORDS_MAX            M6: keywords kept, default 2,000
    SEO_KEYWORD_SEEDS           M6: seed keywords, comma separated; default the
                                blueprint's themes (keywords.DEFAULT_SEEDS)
    SEO_BRAND_TERMS             M6: the brand's own words, comma separated,
                                default pipridge
    SEO_DATAFORSEO_LOCATION     M6: DataForSEO location code, default 2840
                                (United States)
    SEO_DATAFORSEO_LANGUAGE     M6: DataForSEO language code, default en
                                (with the secrets SEO_DATAFORSEO_LOGIN and
                                SEO_DATAFORSEO_PASSWORD the paid steps run)
    PROPFIRM_METRICS_PORT       Prometheus port, as for every other process

Caps and quotas default to the blueprint's figures (section 12 and the
Search Console limits) and are changed by the operator under rule AC00
when the Office settings for the engine exist (a later module).
"""

import os
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from propfirm.pgschema import check_schema

# monthly spend caps, cents (blueprint section 12)
DEFAULT_CAPS_CENTS: dict[str, int] = {"dataforseo": 2_000, "deepseek": 1_000, "ai_panel": 1_000}
# daily unit quotas, under the providers' own limits (blueprint section 4)
DEFAULT_QUOTAS: dict[str, int] = {"gsc_url_inspection": 1_500, "psi": 20_000}


def _int(env: Mapping[str, str], name: str, default: int, low: int = 1) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    value = int(raw)
    if value < low:
        raise ValueError(f"{name} must be at least {low}")
    return value


def _list(env: Mapping[str, str], name: str) -> tuple[str, ...] | None:
    """A comma separated setting; None when unset or empty."""
    items = tuple(x.strip() for x in env.get(name, "").split(",") if x.strip())
    return items or None


def _language(raw: str) -> str:
    raw = raw.strip().lower() or "en"
    if not raw.replace("-", "").isalpha() or len(raw) > 8:
        raise ValueError("SEO_DATAFORSEO_LANGUAGE must be a language code such as en")
    return raw


def site_url(raw: str) -> str | None:
    """The site's address as scheme and host only, or None when unset."""
    raw = raw.strip().rstrip("/")
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme not in ("https", "http") or not parts.netloc:
        raise ValueError("SEO_SITE_URL must be an http(s) address such as https://example.com")
    if parts.path or parts.query or parts.fragment or "@" in parts.netloc:
        raise ValueError("SEO_SITE_URL must be the site's address alone, with no path")
    return f"{parts.scheme}://{parts.netloc}"


def gsc_property(raw: str) -> str | None:
    """A Search Console property: a domain property or a URL prefix one."""
    raw = raw.strip()
    if not raw:
        return None
    if raw.startswith("sc-domain:") and len(raw) > len("sc-domain:"):
        return raw
    parts = urlsplit(raw)
    if parts.scheme in ("https", "http") and parts.netloc and raw.endswith("/"):
        return raw
    raise ValueError("SEO_GSC_PROPERTY must be sc-domain:<domain> or a URL ending in /")


@dataclass(frozen=True, slots=True)
class SeoConfig:
    database_url: str
    schema: str = "seo"
    worker: str = "seo-engine"
    tick_ms: int = 30_000
    lease_ms: int = 900_000
    caps_cents: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_CAPS_CENTS))
    quotas: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_QUOTAS))
    site_url: str | None = None
    crawl_delay_ms: int = 1_000
    gsc_property: str | None = None
    bing_site: str | None = None
    perf_urls_per_type: int = 5
    perf_max_urls: int = 60
    perf_budget_ms: int = 600_000
    perf_parallel: int = 4
    index_max_daily: int = 1_500
    index_budget_ms: int = 600_000
    access_log: str | None = None
    keywords_min_impressions: int = 10
    keywords_min_volume: int = 10
    keywords_ideas: int = 4
    keywords_volume_tasks: int = 1
    keywords_max: int = 2_000
    keyword_seeds: tuple[str, ...] | None = None
    brand_terms: tuple[str, ...] = ("pipridge",)
    dataforseo_location: int = 2840
    dataforseo_language: str = "en"

    def __post_init__(self) -> None:
        if self.perf_budget_ms >= self.lease_ms:
            raise ValueError("SEO_PERF_BUDGET_SECONDS must be under SEO_LEASE_SECONDS")
        if self.index_budget_ms >= self.lease_ms:
            raise ValueError("SEO_INDEX_BUDGET_SECONDS must be under SEO_LEASE_SECONDS")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> SeoConfig:
        env = os.environ if env is None else env
        url = env.get("DATABASE_URL", "").strip()
        if not url:
            raise ValueError("DATABASE_URL is required")
        caps = {
            p: _int(env, f"SEO_CAP_{p.upper()}_CENTS", c, low=0)
            for p, c in DEFAULT_CAPS_CENTS.items()
        }
        quotas = {
            p: _int(env, f"SEO_QUOTA_{p.upper()}_DAILY", q, low=0)
            for p, q in DEFAULT_QUOTAS.items()
        }
        lease_s = _int(env, "SEO_LEASE_SECONDS", 900)
        budget_s = min(600, max(1, lease_s * 2 // 3))
        return cls(
            database_url=url,
            schema=check_schema(env.get("SEO_SCHEMA", "").strip() or "seo"),
            worker=env.get("SEO_WORKER", "").strip() or f"{socket.gethostname()}:{os.getpid()}",
            tick_ms=_int(env, "SEO_TICK_SECONDS", 30) * 1000,
            lease_ms=lease_s * 1000,
            caps_cents=caps,
            quotas=quotas,
            site_url=site_url(env.get("SEO_SITE_URL", "")),
            crawl_delay_ms=_int(env, "SEO_CRAWL_DELAY_MS", 1_000, low=0),
            gsc_property=gsc_property(env.get("SEO_GSC_PROPERTY", "")),
            bing_site=env.get("SEO_BING_SITE", "").strip()
            or (f"{site}/" if (site := site_url(env.get("SEO_SITE_URL", ""))) else None),
            perf_urls_per_type=_int(env, "SEO_PERF_URLS_PER_TYPE", 5),
            perf_max_urls=_int(env, "SEO_PERF_MAX_URLS", 60),
            perf_budget_ms=_int(env, "SEO_PERF_BUDGET_SECONDS", budget_s) * 1000,
            perf_parallel=_int(env, "SEO_PERF_PARALLEL", 4),
            index_max_daily=_int(env, "SEO_INDEX_MAX_DAILY", 1_500),
            index_budget_ms=_int(env, "SEO_INDEX_BUDGET_SECONDS", budget_s) * 1000,
            access_log=env.get("SEO_ACCESS_LOG", "").strip() or None,
            keywords_min_impressions=_int(env, "SEO_KEYWORDS_MIN_IMPRESSIONS", 10),
            keywords_min_volume=_int(env, "SEO_KEYWORDS_MIN_VOLUME", 10, low=0),
            keywords_ideas=_int(env, "SEO_KEYWORDS_IDEAS", 4, low=0),
            keywords_volume_tasks=_int(env, "SEO_KEYWORDS_VOLUME_TASKS", 1, low=0),
            keywords_max=_int(env, "SEO_KEYWORDS_MAX", 2_000),
            keyword_seeds=_list(env, "SEO_KEYWORD_SEEDS"),
            brand_terms=_list(env, "SEO_BRAND_TERMS") or ("pipridge",),
            dataforseo_location=_int(env, "SEO_DATAFORSEO_LOCATION", 2840),
            dataforseo_language=_language(env.get("SEO_DATAFORSEO_LANGUAGE", "")),
        )
