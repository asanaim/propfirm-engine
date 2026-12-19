"""M13 (D-15.134): open account streams per sign-in are capped, and a
stream gives its slot back when it ends."""

import asyncio
from typing import Any

import httpx

from propfirm.api.app import Deps, create_app
from propfirm.api.stream_slots import MARGIN_MS, StreamSlots
from propfirm.policy import FixedPolicy, load_policy
from tests.auth_rig import bearer, verifier
from tests.test_market_api import CUSTOMERS, ChangingLive
from tests.test_service import FakeGateway, FakeHistory

T0 = 1_766_000_000_000


class ZPipe:
    def __init__(self, store: ZStore) -> None:
        self.store = store
        self.ops: list[tuple[str, tuple[Any, ...]]] = []

    def zremrangebyscore(self, key: str, low: str, high: int) -> None:
        self.ops.append(("zremrangebyscore", (key, high)))

    def zadd(self, key: str, members: dict[str, int]) -> None:
        self.ops.append(("zadd", (key, members)))

    def zcard(self, key: str) -> None:
        self.ops.append(("zcard", (key,)))

    def pexpire(self, key: str, ms: int) -> None:
        self.ops.append(("pexpire", (key, ms)))

    async def execute(self) -> list[Any]:
        if self.store.fail:
            raise ConnectionError("valkey down")
        out: list[Any] = []
        for op, args in self.ops:
            sets = self.store.sets
            if op == "zremrangebyscore":
                key, high = args
                kept = {m: s for m, s in sets.get(key, {}).items() if s > high}
                out.append(len(sets.get(key, {})) - len(kept))
                sets[key] = kept
            elif op == "zadd":
                key, members = args
                sets.setdefault(key, {}).update(members)
                out.append(len(members))
            elif op == "zcard":
                out.append(len(sets.get(args[0], {})))
            else:
                out.append(True)
        return out


class ZStore:
    def __init__(self, fail: bool = False) -> None:
        self.sets: dict[str, dict[str, int]] = {}
        self.fail = fail

    def pipeline(self, transaction: bool = True) -> ZPipe:
        return ZPipe(self)

    async def zrem(self, name: str, *values: str) -> int:
        if self.fail:
            raise ConnectionError("valkey down")
        found = self.sets.get(name, {})
        return sum(1 for v in values if found.pop(v, None) is not None)


def test_the_slots_refuse_over_the_cap_and_lapse_by_themselves() -> None:
    async def go() -> None:
        store = ZStore()
        slots = StreamSlots(store, "t", per_subject=2)
        life = 300_000
        assert await slots.take("user-1", "s1", T0, life)
        assert await slots.take("user-1", "s2", T0, life)
        assert not await slots.take("user-1", "s3", T0, life)  # over: given back
        assert set(store.sets["t:streams:user-1"]) == {"s1", "s2"}
        assert await slots.take("user-2", "s4", T0, life)  # another login's own slots
        await slots.give_back("user-1", "s1")
        assert await slots.take("user-1", "s5", T0, life)
        # a process that died without giving back: its slots lapse
        assert await slots.take("user-1", "s6", T0 + life + MARGIN_MS + 1, life)
        assert await StreamSlots(store, "t", per_subject=0).take("user-1", "s7", T0, life)
        down = StreamSlots(ZStore(fail=True), "t", per_subject=1)
        assert await down.take("user-1", "s8", T0, life)  # fail open
        await down.give_back("user-1", "s8")

    asyncio.run(go())


def _deps(slots: StreamSlots) -> Deps:
    return Deps(
        ChangingLive(),
        FakeHistory(),
        FakeGateway(),
        verifier(),
        CUSTOMERS,
        policy=FixedPolicy(load_policy()),
        stream_poll_s=0.01,
        stream_max_s=0.05,
        streams=slots,
        clock=lambda: T0,
    )


def test_the_stream_answers_429_over_the_cap_and_frees_its_slot_at_the_end() -> None:
    store = ZStore()
    slots = StreamSlots(store, "t", per_subject=2)
    key = "t:streams:user-1"

    async def go() -> None:
        assert await slots.take("user-1", "held-1", T0, 300_000)
        assert await slots.take("user-1", "held-2", T0, 300_000)
        transport = httpx.ASGITransport(app=create_app(_deps(slots)))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            over = await client.get("/accounts/A/stream", headers=bearer("user-1", ("trader",)))
            assert over.status_code == 429
            assert over.json()["detail"]["code"] == "too_many_streams"
            assert set(store.sets[key]) == {"held-1", "held-2"}  # the refused one kept none
            await slots.give_back("user-1", "held-2")
            ok = await client.get("/accounts/A/stream", headers=bearer("user-1", ("trader",)))
            assert ok.status_code == 200 and ok.text.endswith("event: end\ndata: {}\n\n")
            assert set(store.sets[key]) == {"held-1"}  # given back when it ended

    asyncio.run(go())
