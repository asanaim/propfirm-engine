"""The engine process: the only writer of the journal.

    python -m propfirm.service.engine

Starts the runner on PostgreSQL and the Valkey input stream (rebuild,
anchors, price key; see `propfirm.journal.runner`), sends the inputs that
bring the engine in line with the policy in force (the policy file with the
applied admin changes; `policy_changes`), then polls until SIGTERM or
SIGINT. A new journal starts from the policy in force.
After each batch it republishes the live state (at most every
`publish_ms`) and its metrics (`propfirm.service.metrics`). A stop request
finishes the current batch first, so nothing is half done; a crash is safe
anyway (acceptance test 4).
"""

import asyncio
import logging
import os
import signal
import time

import asyncpg
import valkey.asyncio as avalkey

from propfirm.journal.anchor import FileAnchorStore
from propfirm.journal.anchor_remote import anchor_store
from propfirm.journal.inputs import UpdateTrading
from propfirm.journal.postgres import PostgresJournal
from propfirm.journal.runner import Runner
from propfirm.journal.setup import EngineSetup
from propfirm.journal.stream import InputStreamReader, InputStreamWriter
from propfirm.policy import Policy, load_policy
from propfirm.service.config import ServiceConfig
from propfirm.service.feeder import now_ms
from propfirm.service.live import LivePublisher
from propfirm.service.metrics import EngineMetrics, start
from propfirm.service.setup import held_for_notice, policy_changes, setup_from_policy
from propfirm.settings.store import announced_trading, policy_in_force

NOTICE_CHECK_S = 60.0
GAUGE_S = 5.0  # the metrics' state gauges (price age, accounts)
log = logging.getLogger(__name__)


async def run(
    config: ServiceConfig,
    setup: EngineSetup,
    stop: asyncio.Event,
    policy: Policy | None = None,
) -> Runner:
    """Run until `stop` is set; return the runner (for tests). With a
    `policy`, an existing journal keeps its setup and receives the policy's
    changes as inputs; a change that needs a new version number stops the
    start with PolicyError."""
    client = avalkey.Valkey.from_url(config.valkey_url)
    store = await PostgresJournal.connect(config.database_url, config.schema)
    try:
        reader = InputStreamReader(client, config.stream, config.group, config.consumer)
        await reader.ensure_group()
        local = FileAnchorStore(config.anchor_path) if config.anchor_path else None
        anchors = anchor_store(os.environ, local, "journal")  # mirrored to a bucket if set
        runner = await Runner.start(
            store, reader, setup, anchors=anchors, keep_stored_setup=policy is not None
        )
        writer = InputStreamWriter(client, config.stream)
        held = False
        if policy is not None:
            announced = await announced_trading(config.database_url, config.settings_schema)
            now = now_ms()
            held = held_for_notice(policy, runner.machine, now, announced)
            for item in policy_changes(policy, runner.machine, now, announced):
                await writer.publish(item)
            if held:
                log.warning(
                    "trading settings %s wait for their notice (rule AC03); %s stays in force",
                    policy.trading.config_version,
                    runner.machine.supervisor.engine.config_version,
                )
        checked = time.monotonic()
        metrics = EngineMetrics()
        metrics.last_commit.set(now_ms() / 1000)  # from the start: no stall alert at once
        publisher = LivePublisher(client, config.live_prefix)
        await publisher.publish(runner.machine, full=True)
        metrics.state(runner.machine, now_ms())
        published = gauged = time.monotonic()
        dirty = False
        while not stop.is_set():
            if held and policy is not None and time.monotonic() - checked >= NOTICE_CHECK_S:
                checked = time.monotonic()
                try:
                    announced = await announced_trading(config.database_url, config.settings_schema)
                    now = now_ms()
                    if not held_for_notice(policy, runner.machine, now, announced):
                        for item in policy_changes(policy, runner.machine, now, announced):
                            if isinstance(item, UpdateTrading):
                                await writer.publish(item)
                        held = False
                except OSError, asyncpg.PostgresError:  # looked at again next time
                    log.exception("trading notices not read")
            dirty |= await runner.poll(config.batch, config.block_ms) > 0
            metrics.batch(runner.committed, now_ms())
            if dirty and (time.monotonic() - published) * 1000 >= config.publish_ms:
                began = time.monotonic()
                await publisher.publish(runner.machine)
                published, dirty = time.monotonic(), False
                metrics.publish.observe(published - began)
            if time.monotonic() - gauged >= GAUGE_S:  # also while no input comes
                metrics.state(runner.machine, now_ms())
                metrics.anchor_pending.set(runner.anchor_error is not None)
                gauged = time.monotonic()
        if dirty:
            await publisher.publish(runner.machine, full=True)
        return runner
    finally:
        await store.close()
        await client.aclose()


async def _main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    config = ServiceConfig.from_env(os.environ)
    start("engine")
    policy = await policy_in_force(
        config.database_url, config.settings_schema, load_policy(config.policy_path)
    )
    await run(config, setup_from_policy(policy), stop, policy)


if __name__ == "__main__":
    asyncio.run(_main())
