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
        return cls(
            database_url=url,
            schema=check_schema(env.get("SEO_SCHEMA", "").strip() or "seo"),
            worker=env.get("SEO_WORKER", "").strip() or f"{socket.gethostname()}:{os.getpid()}",
            tick_ms=_int(env, "SEO_TICK_SECONDS", 30) * 1000,
            lease_ms=_int(env, "SEO_LEASE_SECONDS", 900) * 1000,
            caps_cents=caps,
            quotas=quotas,
            site_url=site_url(env.get("SEO_SITE_URL", "")),
            crawl_delay_ms=_int(env, "SEO_CRAWL_DELAY_MS", 1_000, low=0),
        )
