"""The Twelve Data price connector (P2 step 6): live prices into the engine.

    python -m propfirm.service.twelvedata

Holds one WebSocket connection (Twelve Data allows 3 per key; more close
the earlier ones), subscribes the configured symbols, sends a heartbeat
every 10 seconds, and publishes each price to the engine's input stream as a
`PriceUpdate`: integer points (a price with more decimals than the symbol's
`digits` is refused and counted), the source time from Twelve Data's UNIX
seconds, the receive time from this machine's clock (the edge: the delay
guard compares the two, step 4).

Sequence numbers continue across restarts: the last one per symbol is kept
in Valkey (`<stream>:seq:twelve_data`) and written in the same transaction
as the update, so a crash never reuses one (at worst a gap, which the engine
reports and applies).

The trial (C10) counts per UTC day and symbol: prices, refusals, the most
decimal places seen, receive-minus-source delay buckets and the longest
silence; `scripts/c10_report.py` prints them. These counters hold no prices
(no licensed data).

Environment: PROPFIRM_PRICE_SOURCE=twelve_data (required: synthetic and
licensed prices never mix), TWELVE_DATA_API_KEY (secret; never logged),
PROPFIRM_TWELVE_DATA_SYMBOLS (the map, default
config/market/twelve_data.toml), PROPFIRM_FEED_SYMBOLS (comma-separated
subset; default all), PROPFIRM_FEED_ROUTED=1 (offer prices to the price
router, rule AC24, instead of the engine's input), TWELVE_DATA_URL (tests
only).
"""

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Protocol
from urllib.parse import urlencode

import asyncpg
import httpx
import valkey.asyncio as avalkey
from websockets.asyncio.client import connect as ws_connect

from propfirm.journal.postgres import last_price_seqs
from propfirm.journal.stream import encode_input
from propfirm.market.router import Candidate, encode_candidate
from propfirm.market.sequence import SeqFloor
from propfirm.market.symbols import SYMBOLS, AssetClass
from propfirm.market.twelvedata import (
    HEARTBEAT_SECONDS,
    REST_URL,
    URL,
    Heartbeat,
    Other,
    Price,
    SubscribeStatus,
    SymbolMap,
    TwelveDataError,
    heartbeat,
    load_symbol_map,
    parse,
    parse_rest_prices,
    places,
    rest_price_path,
    subscribe,
    to_points,
)
from propfirm.market.types import PriceUpdate
from propfirm.policy import RestFillPolicy, load_policy
from propfirm.service.config import ServiceConfig
from propfirm.service.feeder import follow_hours, now_ms
from propfirm.service.metrics import start as start_metrics
from propfirm.service.router import CANDIDATES_MAXLEN, candidates_key, router_seq_key
from propfirm.trading.hours import TradingHours

log = logging.getLogger("propfirm.twelvedata")

DEFAULT_MAP = Path(__file__).resolve().parents[3] / "config" / "market" / "twelve_data.toml"
SILENT_SECONDS = 3 * HEARTBEAT_SECONDS  # nothing at all received: reconnect
BACKOFF_SECONDS = (5, 10, 20, 40, 60)  # between connection attempts
DELAY_BUCKETS_MS = (1_000, 2_000, 5_000, 10_000, 30_000)  # receive - source, "le" buckets
FLUSH_SECONDS = 60


class Socket(Protocol):
    async def send(self, message: str) -> None: ...
    async def recv(self) -> str | bytes: ...


Connect = Callable[[], contextlib.AbstractAsyncContextManager[Socket]]


# --- the trial's counters (pure) -----------------------------------------------------------


def day_of(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).date().isoformat()


@dataclass
class TrialStats:
    """Per UTC day and symbol. `drain` returns what to add (counts) and to
    raise (maxima) since the last drain."""

    counts: dict[tuple[str, str], int] = field(default_factory=dict)  # (day, field) -> n
    maxima: dict[tuple[str, str], int] = field(default_factory=dict)
    _last_seen: dict[str, int] = field(default_factory=dict)  # symbol -> receive ms

    def _add(self, day: str, name: str, n: int = 1) -> None:
        self.counts[(day, name)] = self.counts.get((day, name), 0) + n

    def _max(self, day: str, name: str, value: int) -> None:
        if value > self.maxima.get((day, name), -1):
            self.maxima[(day, name)] = value

    def price(self, symbol: str, receive_ms: int, source_ms: int, decimals: int, ok: bool) -> None:
        day = day_of(receive_ms)
        self._add(day, f"prices:{symbol}")
        if not ok:
            self._add(day, f"refused:{symbol}")
        self._max(day, f"places:{symbol}", decimals)
        delay = receive_ms - source_ms
        bucket = next((f"le{b}" for b in DELAY_BUCKETS_MS if delay <= b), "gt30000")
        self._add(day, f"delay_{bucket}:{symbol}")
        self._max(day, f"delay_max:{symbol}", max(delay, 0))
        last = self._last_seen.get(symbol)
        if last is not None:
            self._max(day, f"silence_max_ms:{symbol}", receive_ms - last)
        self._last_seen[symbol] = receive_ms

    def event(self, receive_ms: int, name: str) -> None:
        self._add(day_of(receive_ms), name)

    def drain(self) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], int]]:
        counts, maxima = self.counts, self.maxima
        self.counts, self.maxima = {}, {}
        return counts, maxima


def stats_key(stream: str, day: str) -> str:
    return f"{stream}:trial:twelve_data:{day}"


# --- the connector ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Converted:
    update: PriceUpdate | None  # None: refused
    symbol: str
    decimals: int


class Fetch(Protocol):
    async def __call__(self, path: str) -> str: ...


@dataclass(slots=True)
class RestFill:
    """Fill symbols the websocket has gone silent on from REST (rule AC24,
    D-15.16). `open_now(name, ts)`: whether its market is open."""

    policy: RestFillPolicy
    fetch: Fetch
    open_now: Callable[[str, int], bool]
    same: dict[str, tuple[Decimal, int]] = field(default_factory=dict)

    def due(self, seen: Mapping[str, int], started: int, now: int) -> tuple[str, ...]:
        """Symbols silent on the websocket for `after_ms`, open, and not
        stalled (the same price `same_limit` polls running)."""
        out = []
        for name in self.policy.symbols:
            if now - seen.get(name, started) < self.policy.after_ms:
                continue
            if not self.open_now(name, now):
                continue
            repeated = self.same.get(name)
            if repeated is not None and repeated[1] >= self.policy.same_limit:
                continue
            out.append(name)
        return tuple(out)

    def note(self, name: str, price: Decimal) -> bool:
        """Count a REST price; False once it has stayed the same too long."""
        before = self.same.get(name)
        n = before[1] + 1 if before is not None and before[0] == price else 1
        self.same[name] = (price, n)
        return n < self.policy.same_limit

    def heard(self, name: str) -> None:
        """The websocket priced it again: the stall count starts over."""
        self.same.pop(name, None)


class Connector:
    def __init__(
        self,
        client: avalkey.Valkey,
        stream: str,
        symbols: SymbolMap,
        connect: Connect,
        clock: Callable[[], int] = now_ms,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        routed: bool = False,
        fill: RestFill | None = None,
        floor: SeqFloor | None = None,
    ) -> None:
        """`routed`: offer prices to the price router (rule AC24) instead of
        writing them to the engine's input. `fill`: REST prices for symbols
        the websocket is silent on (D-15.16)."""
        self._routed = routed
        self._fill = fill
        self._floor = floor  # the journal's last sequences (audit pass 4, D01)
        self._seen: dict[str, int] = {}  # websocket receive time per symbol
        self._started = clock()
        self.filled = 0
        self._client = client
        self._stream = stream
        self._map = symbols
        self._from_source = symbols.from_source
        self._connect = connect
        self._clock = clock
        self._sleep = sleep
        self._seq: dict[str, int] = {}
        self.stats = TrialStats()
        self.published = 0
        self.refused = 0

    @property
    def seq_key(self) -> str:
        return f"{self._stream}:seq:twelve_data"

    async def load_seq(self) -> None:
        """Where the engine's input left each symbol: this connector's own
        numbers, or the router's when it ran before (rule AC24)."""
        self._seq = {}
        for key in (self.seq_key, router_seq_key(self._stream)):
            raw: Mapping[bytes, bytes] = await self._client.hgetall(key)  # type: ignore[misc]
            for k, v in raw.items():
                self._seq[k.decode()] = max(self._seq.get(k.decode(), 0), int(v))
        if self._floor is not None:
            for symbol, seq in (await self._floor()).items():
                self._seq[symbol] = max(self._seq.get(symbol, 0), seq)

    def convert(self, p: Price, receive_ms: int) -> Converted | None:
        """None: not one of ours (ignored)."""
        name = self._from_source.get(p.source_symbol)
        if name is None:
            return None
        decimals = places(p.price)
        points = to_points(p.price, SYMBOLS[name])
        if points is None or points < 1:
            return Converted(None, name, decimals)
        seq = self._seq.get(name, 0) + 1
        update = PriceUpdate(name, seq, p.ts_s * 1000, receive_ms, points)
        return Converted(update, name, decimals)

    async def publish(self, update: PriceUpdate) -> None:
        """The sequence number and the update together, or neither; routed,
        the price alone to the router, which numbers it."""
        if self._routed:
            c = Candidate(
                "twelve_data", update.symbol, update.source_ts, update.receive_ts, update.price
            )
            await self._client.xadd(
                candidates_key(self._stream),
                encode_candidate(c),
                maxlen=CANDIDATES_MAXLEN,
                approximate=True,
            )
            self._seq[update.symbol] = update.seq
            self.published += 1
            return
        pipe = self._client.pipeline(transaction=True)
        pipe.hset(self.seq_key, update.symbol, str(update.seq))
        pipe.xadd(self._stream, encode_input(update))
        await pipe.execute()
        self._seq[update.symbol] = update.seq
        self.published += 1

    async def handle(self, text: str | bytes) -> None:
        now = self._clock()
        try:
            event = parse(text)
        except TwelveDataError as exc:
            log.warning("unreadable message: %s", exc)
            self.stats.event(now, "unreadable")
            return
        match event:
            case Price():
                converted = self.convert(event, now)
                if converted is None:
                    self.stats.event(now, f"unknown_symbol:{event.source_symbol}")
                    return
                ok = converted.update is not None
                self.stats.price(converted.symbol, now, event.ts_s * 1000, converted.decimals, ok)
                if converted.update is None:
                    self.refused += 1
                    return
                self._seen[converted.symbol] = now
                if self._fill is not None:
                    self._fill.heard(converted.symbol)
                await self.publish(converted.update)
            case SubscribeStatus():
                log.info("subscribed %d, failed %s", len(event.success), list(event.fails))
                for s in event.fails:
                    self.stats.event(now, f"subscribe_failed:{s}")
                if not event.ok:
                    self.stats.event(now, "subscribe_not_ok")
            case Heartbeat():
                if not event.ok:
                    self.stats.event(now, "heartbeat_not_ok")
            case Other():
                log.info("event %s", event.event)
                self.stats.event(now, f"event:{event.event}")

    async def flush(self) -> None:
        counts, maxima = self.stats.drain()
        if not counts and not maxima:
            return
        pipe = self._client.pipeline(transaction=True)
        for (day, name), n in counts.items():
            pipe.hincrby(stats_key(self._stream, day), name, n)
        await pipe.execute()
        for (day, name), value in maxima.items():  # one writer: read, compare, write
            key = stats_key(self._stream, day)
            old = await self._client.hget(key, name)  # type: ignore[misc]
            if old is None or int(old) < value:
                await self._client.hset(key, name, str(value))  # type: ignore[misc]

    async def fill_once(self) -> int:
        """One REST poll of the symbols due; the number of prices published."""
        fill = self._fill
        if fill is None:
            return 0
        now = self._clock()
        due = fill.due(self._seen, self._started, now)
        if not due:
            return 0
        by_dp: dict[int, list[str]] = {}
        for name in due:
            by_dp.setdefault(SYMBOLS[name].digits, []).append(self._map.to_source[name])
        published = 0
        for dp, sources in sorted(by_dp.items()):
            asked = tuple(sorted(sources))
            try:
                prices = parse_rest_prices(await fill.fetch(rest_price_path(asked, dp)), asked)
            except Exception as exc:  # network or vendor error: the next poll tries again
                log.warning("REST fill failed: %s", _safe(exc))
                self.stats.event(now, "rest_fill_error")
                continue
            received = self._clock()
            for source, price in sorted(prices.items()):
                converted = self.convert(Price(source, received // 1000, price), received)
                if converted is None or converted.update is None:
                    self.refused += 1
                    continue
                if not fill.note(converted.symbol, price):
                    log.warning("REST fill stopped for %s: price unchanged", converted.symbol)
                    self.stats.event(received, f"rest_fill_stalled:{converted.symbol}")
                    continue
                await self.publish(converted.update)
                self.stats.event(received, "rest_fill")
                published += 1
        self.filled += published
        return published

    async def filling(self, stop: asyncio.Event) -> None:
        assert self._fill is not None
        every = self._fill.policy.every_ms / 1000
        while not stop.is_set():
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(every):
                    await stop.wait()
            if not stop.is_set():
                await self.fill_once()

    async def session(self, stop: asyncio.Event) -> None:
        """One connection until it fails, goes silent or `stop`."""
        async with self._connect() as ws:
            await ws.send(subscribe(self._map))
            self.stats.event(self._clock(), "connected")

            async def beat() -> None:
                while True:
                    await self._sleep(HEARTBEAT_SECONDS)
                    await ws.send(heartbeat())

            beating = asyncio.create_task(beat())
            try:
                while not stop.is_set():
                    try:
                        async with asyncio.timeout(SILENT_SECONDS):
                            message = await _recv_or_stop(ws, stop)
                    except TimeoutError:
                        log.warning("nothing received for %d s: reconnecting", SILENT_SECONDS)
                        self.stats.event(self._clock(), "silent_reconnect")
                        break
                    if message is None:
                        break
                    await self.handle(message)
            finally:
                beating.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await beating

    async def run(self, stop: asyncio.Event) -> None:
        await self.load_seq()
        attempt = 0

        async def flushing() -> None:
            while True:
                await asyncio.sleep(FLUSH_SECONDS)
                await self.flush()

        flusher = asyncio.create_task(flushing())
        filler = asyncio.create_task(self.filling(stop)) if self._fill is not None else None
        try:
            while not stop.is_set():
                before = self.published + self.refused
                try:
                    await self.session(stop)
                    attempt += 1
                except (OSError, TimeoutError) as exc:  # includes a dropped connection
                    attempt += 1
                    log.warning("connection failed: %s", _safe(exc))
                    self.stats.event(self._clock(), "network_error")
                except Exception as exc:  # websockets' own errors; never echo the URL (key)
                    attempt += 1
                    log.warning("connection closed: %s", _safe(exc))
                    self.stats.event(self._clock(), "closed_by_server")
                if self.published + self.refused > before:
                    attempt = 0  # prices came: the next try is quick
                if stop.is_set():
                    break
                wait = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)] if attempt else 1
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(wait):
                        await stop.wait()
        finally:
            for task in (flusher, filler):
                if task is not None:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
            await self.flush()


async def _recv_or_stop(ws: Socket, stop: asyncio.Event) -> str | bytes | None:
    recv = asyncio.ensure_future(ws.recv())
    stopped = asyncio.ensure_future(stop.wait())
    done, _ = await asyncio.wait({recv, stopped}, return_when=asyncio.FIRST_COMPLETED)
    if recv in done:
        stopped.cancel()
        return recv.result()
    recv.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await recv
    return None


def _safe(exc: BaseException) -> str:
    """The error's kind only: messages may carry the URL, and so the key."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return type(exc).__name__ + ("" if status is None else f" (HTTP {status})")


def connector_url(key: str, base: str = URL) -> str:
    return f"{base}?{urlencode({'apikey': key})}"


def websocket(url: str) -> Connect:
    def open_() -> contextlib.AbstractAsyncContextManager[Socket]:
        return _opened(url)

    return open_


@contextlib.asynccontextmanager
async def _opened(url: str) -> AsyncIterator[Socket]:
    # websockets' own pings stay on (20 s); Twelve Data's heartbeat is extra
    async with ws_connect(url, open_timeout=15, close_timeout=5, max_size=2**20) as ws:
        yield ws


async def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    config = ServiceConfig.from_env(os.environ)
    if config.price_source != "twelve_data":
        raise SystemExit("PROPFIRM_PRICE_SOURCE must be twelve_data to run the connector")
    start_metrics("twelvedata")
    key = os.environ.get("TWELVE_DATA_API_KEY", "")
    if not key:
        raise SystemExit("TWELVE_DATA_API_KEY is required")
    path = Path(os.environ.get("PROPFIRM_TWELVE_DATA_SYMBOLS", "") or DEFAULT_MAP)
    full = load_symbol_map(path)
    names = tuple(s for s in os.environ.get("PROPFIRM_FEED_SYMBOLS", "").split(",") if s)
    symbols = full.subset(names) if names else full
    url = connector_url(key, os.environ.get("TWELVE_DATA_URL", "") or URL)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    routed = os.environ.get("PROPFIRM_FEED_ROUTED", "") == "1"  # rule AC24
    policy = load_policy(config.policy_path).feeds.rest_fill
    hours: dict[str, TradingHours | None] = {}
    client = avalkey.Valkey.from_url(config.valkey_url)
    pool = await asyncpg.create_pool(config.database_url, min_size=1, max_size=1)
    http = httpx.AsyncClient(
        base_url=os.environ.get("TWELVE_DATA_REST_URL", "") or REST_URL,
        headers={"Authorization": f"apikey {key}"},
        timeout=4.0,
    )
    follower = asyncio.create_task(follow_hours(client, config.live_prefix, hours, stop))
    try:

        async def fetch(path: str) -> str:
            answer = await http.get(path)
            answer.raise_for_status()
            return answer.text

        fill = RestFill(
            policy.subset(tuple(symbols.to_source)), fetch, lambda n, ts: open_now(hours, n, ts)
        )
        names = tuple(symbols.to_source)
        connector = Connector(
            client,
            config.stream,
            symbols,
            websocket(url),
            routed=routed,
            fill=fill,
            floor=lambda: last_price_seqs(pool, config.schema, names),
        )
        log.info(
            "Twelve Data: %d symbols, REST fill for %s",
            len(symbols.to_source),
            ", ".join(fill.policy.symbols) or "none",
        )
        await connector.run(stop)
    finally:
        follower.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await follower
        await http.aclose()
        await client.aclose()
        await pool.close()


def open_now(hours: Mapping[str, TradingHours | None], name: str, ts: int) -> bool:
    """Whether `name` trades at `ts` by the hours the engine applies. Before
    the engine has published them, crypto only (it trades all week): a REST
    price must never make a closed market look open (D-15.16)."""
    if name not in hours:
        return not hours and SYMBOLS[name].asset_class is AssetClass.CRYPTO
    found = hours[name]
    return found is None or found.is_open(ts)


if __name__ == "__main__":
    asyncio.run(_main())
