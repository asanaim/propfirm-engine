"""The jobs the engine runs. Each module adds its `JobSpec` here.

inventory   M1  hourly at :05      when SEO_SITE_URL is set
audit       M2  daily at 02:00     when SEO_SITE_URL is set
watch       M2  every 15 minutes   when SEO_SITE_URL is set
gsc_daily   M5  daily at 06:00     when SEO_GSC_PROPERTY and the
                                   SEO_GSC_SERVICE_ACCOUNT key are set
crawler_logs M4 daily at 03:00     when SEO_ACCESS_LOG is set
perf_weekly M3  Monday at 04:00     when SEO_SITE_URL and the SEO_GOOGLE_API_KEY
                                   key are set
bing_daily  M5  daily at 06:30     when the SEO_BING_API_KEY key and a
                                   Bing site (SEO_BING_SITE or SEO_SITE_URL)
                                   are set
index_daily M4  daily at 07:00     as gsc_daily
keywords_weekly M6 Monday at 08:00 with the Search Console property or the
                                   DataForSEO login; the paid steps only with
                                   the login (secrets SEO_DATAFORSEO_LOGIN and
                                   SEO_DATAFORSEO_PASSWORD)
"""

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping

import asyncpg
import httpx

from propfirm.seo_engine.audit import Audit, FindingStore, Watch
from propfirm.seo_engine.bing import BingWebmaster
from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.crawlers import CrawlerLogs, HitStore
from propfirm.seo_engine.credentials import secret
from propfirm.seo_engine.dataforseo import DataForSeo
from propfirm.seo_engine.google import SearchConsole, ServiceAccount
from propfirm.seo_engine.index import IndexSampling, IndexStore
from propfirm.seo_engine.ingest import BingIngest, GscIngest, SearchStore
from propfirm.seo_engine.inventory import Inventory, PageStore, http_fetch
from propfirm.seo_engine.keywords import DEFAULT_SEEDS, Keywords, KeywordStore
from propfirm.seo_engine.perf import PageSpeed, Perf, PerfStore
from propfirm.seo_engine.runner import JobSpec
from propfirm.seo_engine.schedule import Schedule

INVENTORY = Schedule("hourly", minute=5)
GSC_DAILY = Schedule("daily", hour=6)
BING_DAILY = Schedule("daily", hour=6, minute=30)
AUDIT = Schedule("daily", hour=2)
WATCH = Schedule("every", every=15)
PERF_WEEKLY = Schedule("weekly", weekday=0, hour=4)
CRAWLER_LOGS = Schedule("daily", hour=3)
INDEX_DAILY = Schedule("daily", hour=7)
KEYWORDS_WEEKLY = Schedule("weekly", weekday=0, hour=8)


def jobs(
    config: SeoConfig,
    pool: asyncpg.Pool,
    http: httpx.AsyncClient,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    env: Mapping[str, str] | None = None,
) -> tuple[JobSpec, ...]:
    env = os.environ if env is None else env
    specs: list[JobSpec] = []
    if config.site_url is not None:
        inventory = Inventory(PageStore(pool, config.schema), config.site_url,
                              http_fetch(http), sleep, config.crawl_delay_ms / 1000)  # fmt: skip
        specs.append(JobSpec("inventory", INVENTORY, inventory))
        findings = FindingStore(pool, config.schema)
        delay = config.crawl_delay_ms / 1000
        audit = Audit(findings, PageStore(pool, config.schema), config.site_url,
                      http_fetch(http), sleep, delay)  # fmt: skip
        specs.append(JobSpec("audit", AUDIT, audit))
        watch = Watch(findings, config.site_url, http_fetch(http), sleep, delay)
        specs.append(JobSpec("watch", WATCH, watch))
    if config.access_log is not None:
        logs = CrawlerLogs(HitStore(pool, config.schema), http, config.access_log,
                           config.site_url)  # fmt: skip
        specs.append(JobSpec("crawler_logs", CRAWLER_LOGS, logs))
    search = SearchStore(pool, config.schema)
    google_key = secret("SEO_GOOGLE_API_KEY", env)
    if config.site_url is not None and google_key is not None:
        perf = Perf(PerfStore(pool, config.schema), PageStore(pool, config.schema), search,
                    PageSpeed(http, google_key), config.site_url, config.perf_urls_per_type,
                    config.perf_max_urls, config.perf_budget_ms, config.perf_parallel)  # fmt: skip
        specs.append(JobSpec("perf_weekly", PERF_WEEKLY, perf))
    key = secret("SEO_GSC_SERVICE_ACCOUNT", env)
    if config.gsc_property is not None and key is not None:
        client = SearchConsole(http, ServiceAccount.parse(key))
        specs.append(JobSpec("gsc_daily", GSC_DAILY,
                             GscIngest(search, client, config.gsc_property)))  # fmt: skip
        index = IndexSampling(IndexStore(pool, config.schema), PageStore(pool, config.schema),
                              client, config.gsc_property, config.index_max_daily,
                              config.index_budget_ms)  # fmt: skip
        specs.append(JobSpec("index_daily", INDEX_DAILY, index))
    bing_key = secret("SEO_BING_API_KEY", env)
    if config.bing_site is not None and bing_key is not None:
        specs.append(JobSpec("bing_daily", BING_DAILY,
                             BingIngest(search, BingWebmaster(http, bing_key),
                                        config.bing_site)))  # fmt: skip
    login, password = secret("SEO_DATAFORSEO_LOGIN", env), secret("SEO_DATAFORSEO_PASSWORD", env)
    paid = None
    if login is not None and password is not None:
        paid = DataForSeo(http, login, password, config.dataforseo_location,
                          config.dataforseo_language)  # fmt: skip
    if config.gsc_property is not None or paid is not None:
        keywords = Keywords(
            KeywordStore(pool, config.schema), search, PageStore(pool, config.schema), paid,
            config.keyword_seeds or DEFAULT_SEEDS, config.brand_terms,
            config.keywords_min_impressions, config.keywords_min_volume, config.keywords_ideas,
            config.keywords_volume_tasks, config.keywords_max,
        )  # fmt: skip
        specs.append(JobSpec("keywords_weekly", KEYWORDS_WEEKLY, keywords))
    return tuple(specs)
