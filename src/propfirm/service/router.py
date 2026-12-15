"""The price router (rule AC24, D-15.15): main and backup providers into
the engine's one price input.

    python -m propfirm.service.router

The provider connectors run with PROPFIRM_FEED_ROUTED=1 and write their
prices to `<stream>:candidates`. This service alone writes prices to the
engine's input stream: the active provider's, per symbol, numbered with its
own sequence (kept in `<stream>:seq:router` in the same transaction as each
update, as the connectors do). It reads the providers chosen and its limits
from the policy in force every 30 seconds, so an approved change of
provider takes effect without a restart.

Several routers may run (D-15.16): they share a lease in Valkey, the holder
alone writes, and a standby takes over within `[feeds] router_lease_ms` of
the leader stopping. What it does is published to `<stream>:feeds` (the state per symbol, for
the back office) and kept in `feed_events` (settings schema, no prices);
each failover, restore and halt notifies the risk desk (news.desk holders
and admins). Writing those never holds up a price.

Environment: VALKEY_URL, DATABASE_URL, PROPFIRM_STREAM, PROPFIRM_POLICY,
PROPFIRM_SETTINGS_SCHEMA, PROPFIRM_STAFF_SCHEMA.
"""

import asyncio
import contextlib
import json
import logging
import os
import signal
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Protocol

import asyncpg
import valkey.asyncio as avalkey

from propfirm.journal.postgres import last_price_seqs
from propfirm.journal.stream import encode_input
from propfirm.market.router import (
    Candidate,
    FeedEvent,
    FeedEventKind,
    Router,
    decode_candidate,
)
from propfirm.market.sequence import SeqFloor
from propfirm.market.symbols import SYMBOLS
from propfirm.market.types import PriceUpdate
from propfirm.pgschema import check_schema
from propfirm.policy import FeedsPolicy, load_policy
from propfirm.service.config import ServiceConfig
from propfirm.service.feeder import now_ms
from propfirm.service.metrics import start as start_metrics
from propfirm.settings.store import policy_in_force
from propfirm.staff.desk import StaffDesk, load_duties

log = logging.getLogger("propfirm.router")

CANDIDATES_MAXLEN = 10_000  # licensed prices, kept only as long as needed
READ_BLOCK_MS = 250
PUBLISH_EVERY_MS = 1_000
POLICY_EVERY_S = 30.0
NOTICE_KIND = "price_feed"
AUDIENCE = "news.desk"  # the risk desk and admins


def candidates_key(stream: str) -> str:
    return f"{stream}:candidates"


def router_seq_key(stream: str) -> str:
    return f"{stream}:seq:router"


def feeds_key(stream: str) -> str:
    return f"{stream}:feeds"


class EventSink(Protocol):
    async def record(self, event: FeedEvent) -> None: ...


class Notices(Protocol):
    async def notify(
        self,
        audience: str,
        kind: str,
        ref: str,
        title: str,
        body: str,
        ts: int,
        urgent: bool = False,
    ) -> int: ...

    async def close(self, ref: str, reason: str, ts: int, kind: str | None = None) -> int: ...


_TITLES = {
    FeedEventKind.FAILOVER: "Price feed failover: {symbol} now on {active}",
    FeedEventKind.RESTORED: "Price feed restored: {symbol} back on {active}",
    FeedEventKind.HALTED: "Prices disagree: {symbol} halted",
    FeedEventKind.RESUMED: "Prices agree again: {symbol} resumed",
    FeedEventKind.SWITCHED: "Price providers changed: main {active}",
}


class FeedEventStore:
    """`feed_events` (settings schema), and the risk desk's notifications."""

    def __init__(self, pool: asyncpg.Pool, schema: str, notices: Notices | None) -> None:
        self._pool = pool
        self._s = check_schema(schema)
        self._notices = notices

    async def record(self, event: FeedEvent) -> None:
        await self._pool.execute(
            f"INSERT INTO {self._s}.feed_events (symbol, kind, active, detail, ts) "
            f"VALUES ($1, $2, $3, $4, $5)",
            event.symbol,
            event.kind.value,
            event.active,
            event.detail,
            event.at,
        )
        if self._notices is None:
            return
        ref = f"price-feed:{event.symbol}"
        title = _TITLES[event.kind].format(symbol=event.symbol, active=event.active)
        if event.kind in (FeedEventKind.RESTORED, FeedEventKind.RESUMED):
            await self._notices.close(ref, event.detail, event.at, NOTICE_KIND)
            return
        await self._notices.notify(
            AUDIENCE, NOTICE_KIND, ref, title, event.detail, event.at, urgent=True
        )

    async def latest(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self._pool.fetch(
            f"SELECT symbol, kind, active, detail, ts FROM {self._s}.feed_events "
            f"ORDER BY id DESC LIMIT $1",
            limit,
        )
        return [dict(r) for r in rows]


class FeedReader:
    """For the API: the router's state (Valkey) and its recent events."""

    def __init__(self, client: avalkey.Valkey, stream: str, events: FeedEventStore) -> None:
        self._client = client
        self._stream = stream
        self._events = events

    async def state(self) -> dict[str, Any] | None:
        raw = await self._client.get(feeds_key(self._stream))
        if raw is None:
            return None
        found: dict[str, Any] = json.loads(raw)
        return found

    async def events(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self._events.latest(limit)


def lease_key(stream: str) -> str:
    return f"{stream}:router:lease"


# D-15.16: a write to the engine's input only while this router holds the
# lease, checked in Valkey in the same step as the write. A leader paused
# past its lease (a stalled host, a long garbage collection) can therefore
# never write after a standby has taken over.
_FORWARD = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('HSET', KEYS[2], ARGV[2], ARGV[3])
redis.call('XADD', KEYS[3], '*', 'input', ARGV[4])
return 1
"""
_RENEW = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
return redis.call('PEXPIRE', KEYS[1], ARGV[2])
"""


class RouterService:
    """One router of a leader and hot standbys (D-15.16). Every router reads
    the candidates and keeps its state current; only the holder of the lease
    writes prices, reports events and publishes its state. A standby that
    takes the lease continues every symbol's sequence where the engine's
    input left it."""

    def __init__(
        self,
        client: avalkey.Valkey,
        stream: str,
        feeds: FeedsPolicy,
        sink: EventSink,
        clock: Callable[[], int] = now_ms,
        symbols: Sequence[str] = tuple(SYMBOLS),
        name: str | None = None,
        floor: SeqFloor | None = None,
    ) -> None:
        """`floor`: each symbol's last sequence on the engine's own record
        (the journal), for when Valkey lost the routers' (audit pass 4, D01)."""
        self._floor = floor
        self.name = name or uuid.uuid4().hex
        self.leader = False
        self._held_at: int | None = None
        self._forward_script = client.register_script(_FORWARD)
        self._renew_script = client.register_script(_RENEW)
        self._client = client
        self._stream = stream
        self._sink = sink
        self._clock = clock
        self._symbols = tuple(symbols)
        self._feeds = feeds
        self.router = Router(feeds.main, feeds.backup, feeds.router, started=clock())
        # set by `load_seq` to the newest candidate: an old price is never forwarded
        self._last_id = "0-0"
        self._published = 0
        self._queue: asyncio.Queue[FeedEvent] = asyncio.Queue()
        self.forwarded = 0

    async def _stored_seq(self) -> dict[str, int]:
        """Each symbol's last sequence on the engine's input: the routers' or
        the connector's from before a router ran."""
        found: dict[str, int] = {}
        for key in (f"{self._stream}:seq:twelve_data", router_seq_key(self._stream)):
            raw: Mapping[bytes, bytes] = await self._client.hgetall(key)  # type: ignore[misc]
            for k, v in raw.items():
                found[k.decode()] = max(found.get(k.decode(), 0), int(v))
        if self._floor is not None:
            for symbol, seq in (await self._floor()).items():
                found[symbol] = max(found.get(symbol, 0), seq)
        return found

    async def load_seq(self) -> None:
        """Continue every symbol's sequence where the engine's input left it."""
        found = await self._stored_seq()
        self.router = Router(
            self._feeds.main, self._feeds.backup, self._feeds.router, found, self._clock()
        )
        newest = await self._client.xrevrange(candidates_key(self._stream), count=1)
        if newest:
            entry_id = newest[0][0]
            self._last_id = entry_id.decode() if isinstance(entry_id, bytes) else entry_id

    def follow(self, feeds: FeedsPolicy) -> None:
        """The policy in force: another pair of providers, or other limits."""
        self._feeds = feeds
        self.router.config = feeds.router
        for event in self.router.choose(feeds.main, feeds.backup, self._clock()):
            self._report(event)

    def _report(self, event: FeedEvent) -> None:
        if not self.leader:
            return  # the leader reports it
        log.warning("feed %s %s: %s (%s)", event.symbol, event.kind, event.active, event.detail)
        self._queue.put_nowait(event)

    async def hold(self) -> None:
        """Renew the lease (leader), or take it once it has lapsed (standby).
        At most every third of the lease, so a lapse needs three missed
        renewals."""
        now, lease = self._clock(), self._feeds.lease_ms
        if self._held_at is not None and now - self._held_at < lease // 3:
            return
        self._held_at = now
        key = lease_key(self._stream)
        if self.leader:
            renewed = await self._renew_script(keys=[key], args=[self.name, lease])
            if not renewed:
                self.leader = False
                log.warning("router %s lost the lease: standby", self.name)
            return
        if await self._client.set(key, self.name, nx=True, px=lease):
            self.router.resume(await self._stored_seq())
            self.leader = True
            log.warning("router %s holds the lease: leader", self.name)

    async def _forward(self, update: PriceUpdate) -> None:
        written = await self._forward_script(
            keys=[lease_key(self._stream), router_seq_key(self._stream), self._stream],
            args=[self.name, update.symbol, str(update.seq), encode_input(update)["input"]],
        )
        if written:
            self.forwarded += 1
            return
        self.leader = False  # the lease lapsed: a standby writes from here
        log.warning("router %s lost the lease while writing: standby", self.name)

    async def step(self) -> None:
        """Hold the lease, read candidates (waiting up to READ_BLOCK_MS),
        forward when leader, then check for failovers and publish the state
        now and then."""
        await self.hold()
        found = await self._client.xread(
            {candidates_key(self._stream): self._last_id}, count=500, block=READ_BLOCK_MS
        )
        for _, entries in found or []:
            for entry_id, fields in entries:
                self._last_id = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
                try:
                    candidate = decode_candidate(fields)
                except (ValueError, TypeError, KeyError) as exc:
                    log.warning("unreadable candidate: %s", exc)
                    continue
                await self.offer(candidate)
        now = self._clock()
        for event in self.router.tick(now, self._symbols):
            self._report(event)
        if self.leader and now - self._published >= PUBLISH_EVERY_MS:
            self._published = now
            await self.publish(now)

    async def offer(self, candidate: Candidate) -> None:
        update, events = self.router.offer(candidate)
        for event in events:
            self._report(event)
        if update is not None and self.leader:
            await self._forward(update)

    async def publish(self, now: int) -> None:
        view = {
            "main": self.router.main,
            "backup": self.router.backup,
            "leader": self.name,
            "at": now,
            "symbols": self.router.view(),
        }
        await self._client.set(feeds_key(self._stream), json.dumps(view))

    async def recording(self) -> None:
        """Keep and notify each event, apart from the price path."""
        while True:
            event = await self._queue.get()
            try:
                await self._sink.record(event)
            except Exception:
                log.exception("feed event not recorded: %s %s", event.symbol, event.kind)

    async def run(
        self, stop: asyncio.Event, policy: Callable[[], Awaitable[FeedsPolicy]] | None = None
    ) -> None:
        await self.load_seq()
        recorder = asyncio.create_task(self.recording())

        async def following() -> None:
            assert policy is not None
            while True:
                await asyncio.sleep(POLICY_EVERY_S)
                try:
                    self.follow(await policy())
                except Exception:
                    log.exception("policy not read; the providers stay as they were")

        follower = asyncio.create_task(following()) if policy is not None else None
        try:
            while not stop.is_set():
                await self.step()
        finally:
            for task in (recorder, follower):
                if task is not None:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            while not self._queue.empty():  # what is left, before stopping
                with contextlib.suppress(Exception):
                    await self._sink.record(self._queue.get_nowait())


async def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    config = ServiceConfig.from_env(os.environ)
    if config.price_source != "twelve_data":
        raise SystemExit("PROPFIRM_PRICE_SOURCE must be twelve_data to route licensed prices")
    start_metrics("router")
    base = load_policy(config.policy_path)

    async def feeds() -> FeedsPolicy:
        return (await policy_in_force(config.database_url, config.settings_schema, base)).feeds

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    pool = await asyncpg.create_pool(config.database_url, min_size=1, max_size=2)
    client = avalkey.Valkey.from_url(config.valkey_url)
    try:
        desk = StaffDesk(pool, config.staff_schema, load_duties())
        sink = FeedEventStore(pool, config.settings_schema, desk)
        names = tuple(SYMBOLS)
        service = RouterService(
            client,
            config.stream,
            await feeds(),
            sink,
            symbols=names,
            floor=lambda: last_price_seqs(pool, config.schema, names),
        )
        log.info("router: main %s, backup %s", service.router.main, service.router.backup)
        await service.run(stop, feeds)
    finally:
        await client.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(_main())
