"""The jobs the engine runs. Each module adds its `JobSpec` here.

inventory   M1  hourly at :05, when SEO_SITE_URL is set
"""

import asyncio
from collections.abc import Awaitable, Callable

import asyncpg
import httpx

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.inventory import Inventory, PageStore, http_fetch
from propfirm.seo_engine.runner import JobSpec
from propfirm.seo_engine.schedule import Schedule

INVENTORY = Schedule("hourly", minute=5)


def jobs(
    config: SeoConfig,
    pool: asyncpg.Pool,
    http: httpx.AsyncClient,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[JobSpec, ...]:
    specs: list[JobSpec] = []
    if config.site_url is not None:
        inventory = Inventory(PageStore(pool, config.schema), config.site_url,
                              http_fetch(http), sleep, config.crawl_delay_ms / 1000)  # fmt: skip
        specs.append(JobSpec("inventory", INVENTORY, inventory))
    return tuple(specs)
