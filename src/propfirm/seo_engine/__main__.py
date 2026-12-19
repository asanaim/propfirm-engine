"""Run the SEO engine: `python -m propfirm.seo_engine`.

Applies the schema's migrations, then runs the registered jobs until it is
stopped (SIGTERM or SIGINT), finishing the job in hand. Configuration:
`propfirm.seo_engine.config`.
"""

import asyncio
import logging
import os
import random
import signal
import time

import asyncpg
from prometheus_client import start_http_server

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.inventory import client
from propfirm.seo_engine.jobs import jobs
from propfirm.seo_engine.quota import QuotaLedger
from propfirm.seo_engine.runner import Runner
from propfirm.seo_engine.store import JobStore, migrate

log = logging.getLogger("propfirm.seo_engine")


def wall_ms() -> int:
    """The wall clock, read here at the edge and given to the runner."""
    return time.time_ns() // 1_000_000


async def run(config: SeoConfig, stop: asyncio.Event) -> None:
    pool = await asyncpg.create_pool(config.database_url, min_size=1, max_size=4)
    http = client()
    try:
        async with pool.acquire() as conn:
            if applied := await migrate(conn, config.schema):
                log.info("seo schema %s: migrations %s applied", config.schema, applied)
        specs = jobs(config, pool, http)
        if config.site_url is None:
            log.warning("SEO_SITE_URL not set: the site inventory (M1) is off")
        runner = Runner(
            JobStore(pool, config.schema),
            QuotaLedger(pool, config.schema, config.quotas, config.caps_cents),
            specs,
            config.worker,
            config.lease_ms,
            wall_ms,
            random.Random(),  # nosec B311: retry jitter only, not a secret
        )
        log.info("seo engine running %d job(s) as %s", len(specs), config.worker)
        await runner.run_forever(config.tick_ms, stop)
    finally:
        await http.aclose()
        await pool.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    config = SeoConfig.from_env()
    port = int(os.environ.get("PROPFIRM_METRICS_PORT", "0") or 0)
    if port:
        start_http_server(port)

    async def go() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await run(config, stop)

    asyncio.run(go())


if __name__ == "__main__":
    main()
