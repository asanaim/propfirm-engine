"""Rule AC24: the price router between the providers' connectors and the
engine's input, against Valkey and PostgreSQL."""

import asyncio
import json
import uuid

import asyncpg
import pytest
import valkey.asyncio as avalkey

from propfirm.journal.stream import decode_input
from propfirm.market.router import Candidate, FeedEvent, FeedEventKind, encode_candidate
from propfirm.market.twelvedata import Price, SymbolMap, parse
from propfirm.market.types import PriceUpdate
from propfirm.policy import FeedsPolicy, load_policy
from propfirm.service.router import (
    FeedEventStore,
    FeedReader,
    RouterService,
    candidates_key,
    feeds_key,
    lease_key,
    router_seq_key,
)
from propfirm.service.twelvedata import Connector
from propfirm.settings.store import SettingsStore

pytestmark = pytest.mark.integration

T = 1_800_000_000_000
EUR = "EUR/USD"


class Sink:
    def __init__(self) -> None:
        self.events: list[FeedEvent] = []

    async def record(self, event: FeedEvent) -> None:
        self.events.append(event)


class Notices:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.closed: list[str] = []
        # what the router asks for beyond the text (audit L34): each notice's
        # kind and urgency, each close's reason and kind
        self.flags: list[tuple[str, bool]] = []
        self.reasons: list[tuple[str, str | None]] = []

    async def notify(
        self, audience: str, kind: str, ref: str, title: str, body: str, ts: int,
        urgent: bool = False,
    ) -> int:  # fmt: skip
        self.sent.append((audience, ref, title))
        self.flags.append((kind, urgent))
        return len(self.sent)

    async def close(self, ref: str, reason: str, ts: int, kind: str | None = None) -> int:
        self.closed.append(ref)
        self.reasons.append((reason, kind))
        return 1


async def _engine_prices(client: avalkey.Valkey, stream: str) -> list[PriceUpdate]:
    out = []
    for _, fields in await client.xrange(stream):
        item = decode_input(fields)
        assert isinstance(item, PriceUpdate)
        out.append(item)
    return out


def test_the_router_forwards_the_main_and_fails_over_with_its_own_numbers(valkey_url: str) -> None:
    stream = f"test:inputs:{uuid.uuid4().hex}"
    clock = [T]

    async def go() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            # the connector numbered EUR/USD up to 7 before the router ran
            await client.hset(f"{stream}:seq:twelve_data", EUR, "7")
            sink = Sink()
            feeds = FeedsPolicy("twelve_data", "oanda")
            service = RouterService(client, stream, feeds, sink, lambda: clock[0], (EUR,))
            stale = Candidate("twelve_data", EUR, T - 9_000, T - 9_000, 107_000)
            await client.xadd(candidates_key(stream), encode_candidate(stale))
            await service.load_seq()  # reading from the newest candidate on
            for c in (
                Candidate("twelve_data", EUR, T - 5, T, 108_000),
                Candidate("oanda", EUR, T - 5, T + 1, 108_001, 108_000, 108_002),
            ):
                await client.xadd(candidates_key(stream), encode_candidate(c))
            await service.step()
            clock[0] = T + 10_500
            await client.xadd(
                candidates_key(stream),
                encode_candidate(
                    Candidate("oanda", EUR, T + 10_000, T + 10_400, 108_003, 108_002, 108_004)
                ),
            )
            await service.step()  # failover at T + 10,500
            await client.xadd(
                candidates_key(stream),
                encode_candidate(
                    Candidate("oanda", EUR, T + 10_600, T + 10_700, 108_005, 108_004, 108_006)
                ),
            )
            await service.step()
            prices = await _engine_prices(client, stream)
            assert [(p.seq, p.price, p.bid) for p in prices] == [
                (8, 108_000, None), (9, 108_005, 108_004)
            ]  # fmt: skip
            assert await client.hget(router_seq_key(stream), EUR) == b"9"
            await service.publish(clock[0])
            state = json.loads(await client.get(feeds_key(stream)))
            assert state["symbols"][EUR]["active"] == "oanda" and state["backup"] == "oanda"
            recorder = asyncio.create_task(service.recording())
            await asyncio.sleep(0.05)
            recorder.cancel()
            assert [e.kind for e in sink.events] == [FeedEventKind.FAILOVER]
            service.follow(FeedsPolicy("twelve_data", "none"))  # an approved change
            assert service.router.view()[EUR]["active"] == "twelve_data"
        finally:
            await client.delete(stream, candidates_key(stream), router_seq_key(stream),
                                feeds_key(stream), f"{stream}:seq:twelve_data")  # fmt: skip
            await client.aclose()

    asyncio.run(go())


def test_a_routed_connector_offers_prices_and_numbers_after_the_router(valkey_url: str) -> None:
    stream = f"test:inputs:{uuid.uuid4().hex}"

    async def go() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            m = SymbolMap({EUR: EUR})

            def never() -> object:
                raise AssertionError("no connection in this test")

            routed = Connector(client, stream, m, never, routed=True)  # type: ignore[arg-type]
            await routed.publish(PriceUpdate(EUR, 1, T, T + 3, 108_000))
            assert await client.xlen(stream) == 0
            ((_, fields),) = await client.xrange(candidates_key(stream))
            assert fields[b"c"].startswith(b'["twelve_data", "EUR/USD"')
            # back on the direct path: it continues after the router's numbers
            await client.hset(router_seq_key(stream), EUR, "41")
            direct = Connector(client, stream, m, never)  # type: ignore[arg-type]
            await direct.load_seq()
            converted = direct.convert(_price(), T)
            assert converted is not None and converted.update is not None
            assert converted.update.seq == 42
        finally:
            await client.delete(stream, candidates_key(stream), router_seq_key(stream))
            await client.aclose()

    asyncio.run(go())


def _price() -> Price:
    found = parse('{"event":"price","symbol":"EUR/USD","timestamp":1800000000,"price":1.08215}')
    assert isinstance(found, Price)
    return found


def test_feed_events_are_kept_without_prices_and_notify_the_risk_desk(
    database_url: str, pg_schema: str, valkey_url: str
) -> None:
    async def go() -> None:
        pool = await asyncpg.create_pool(database_url)
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            await SettingsStore.open(pool, pg_schema)  # migration 17
            notices = Notices()
            store = FeedEventStore(pool, pg_schema, notices)
            for kind in (FeedEventKind.FAILOVER, FeedEventKind.RESTORED):
                await store.record(FeedEvent(EUR, kind, "oanda", T, "detail"))
            assert notices.sent == [
                ("news.desk", "price-feed:EUR/USD", "Price feed failover: EUR/USD now on oanda")
            ]
            assert notices.closed == ["price-feed:EUR/USD"]
            # a failover reaches the desk as urgent; its close names the kind
            assert notices.flags == [("price_feed", True)]
            assert notices.reasons == [("detail", "price_feed")]
            reader = FeedReader(client, f"test:{uuid.uuid4().hex}", store)
            assert await reader.state() is None
            latest = await reader.events()
            assert [e["kind"] for e in latest] == ["restored", "failover"]
            with pytest.raises(asyncpg.PostgresError):
                await pool.execute(f"DELETE FROM {pg_schema}.feed_events")
        finally:
            await pool.close()
            await client.aclose()

    asyncio.run(go())


def test_the_shipped_policy_has_no_backup_until_the_owner_chooses_one() -> None:
    feeds = load_policy().feeds
    assert (feeds.main, feeds.backup) == ("twelve_data", "none")


def test_a_standby_takes_over_and_a_leader_past_its_lease_cannot_write(valkey_url: str) -> None:
    """D-15.16: one writer at a time, and the sequence stays contiguous."""
    stream = f"test:inputs:{uuid.uuid4().hex}"
    clock = [T]
    feeds = FeedsPolicy("twelve_data", "oanda")

    def price(at: int, value: int) -> Candidate:
        return Candidate("twelve_data", EUR, at - 5, at, value)

    async def go() -> None:
        client = avalkey.Valkey.from_url(valkey_url)
        try:
            a = RouterService(client, stream, feeds, Sink(), lambda: clock[0], (EUR,), name="a")
            b = RouterService(client, stream, feeds, Sink(), lambda: clock[0], (EUR,), name="b")
            for r in (a, b):
                await r.load_seq()
            await a.hold()
            await b.hold()
            assert (a.leader, b.leader) == (True, False)
            for n in range(3):
                for r in (a, b):  # both read every candidate
                    await r.offer(price(T + n, 108_000 + n))
            assert (a.forwarded, b.forwarded) == (3, 0)
            # a stalls past its lease: it lapses and b takes over
            await client.delete(lease_key(stream))
            clock[0] += feeds.lease_ms
            await b.hold()
            assert b.leader
            await b.offer(price(T + 10, 108_010))
            # a wakes and writes before noticing: refused in Valkey
            await a.offer(price(T + 10, 108_010))
            assert not a.leader and a.forwarded == 3
            await a.hold()
            assert not a.leader  # b renews; a stays standby
            prices = await _engine_prices(client, stream)
            assert [p.seq for p in prices] == [1, 2, 3, 4]
            assert prices[-1].price == 108_010
        finally:
            await client.delete(stream, router_seq_key(stream), lease_key(stream))
            await client.aclose()

    asyncio.run(go())
