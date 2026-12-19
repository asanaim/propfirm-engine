"""Concurrent account streams per signed-in user (D-15.134).

Each `/accounts/{id}/stream` lives up to `stream_max_s` and reads Valkey
every `stream_poll_s`, so without a cap one login could hold thousands and
slow everyone's orders. A stream takes a slot here before it starts and
gives it back when it ends: at most `per_subject` open at once (default 5),
the next answered 429.

The slots are a Valkey sorted set per login (member: the stream's id;
score: when the slot lapses, ms UTC), shared by every API process. A slot
lapses `stream_max_s` plus a margin after it was taken, so a process that
dies without giving its slots back frees them by itself. If Valkey cannot
be reached the stream starts: like the edge limit, the cap never takes the
API down with it.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

MARGIN_MS = 30_000  # beyond the stream's own end: the slot's lapse


class Store(Protocol):
    def pipeline(self, transaction: bool = True) -> Any: ...

    async def zrem(self, name: str, *values: str) -> Any: ...


class StreamSlots:
    def __init__(self, store: Store, prefix: str, per_subject: int = 5) -> None:
        self._store = store
        self._prefix = prefix
        self.per_subject = per_subject

    def _key(self, subject: str) -> str:
        return f"{self._prefix}:streams:{subject}"

    async def take(self, subject: str, stream_id: str, now: int, life_ms: int) -> bool:
        """One more open stream for `subject`; False when its slots are full.
        Lapsed slots are dropped first. Taking then counting in one
        transaction means two streams racing for the last slot cannot both
        keep it: the one counted over the cap gives its slot back."""
        if self.per_subject <= 0:
            return True
        key = self._key(subject)
        lapse = now + life_ms + MARGIN_MS
        try:
            pipe = self._store.pipeline(transaction=True)
            pipe.zremrangebyscore(key, "-inf", now)
            pipe.zadd(key, {stream_id: lapse})
            pipe.zcard(key)
            pipe.pexpire(key, life_ms + MARGIN_MS)
            got = await pipe.execute()
            if int(got[2]) <= self.per_subject:
                return True
            await self._store.zrem(key, stream_id)
            return False
        except Exception:  # fail open: the cap never takes the API down
            logging.getLogger(__name__).exception("stream slot not checked")
            return True

    async def give_back(self, subject: str, stream_id: str) -> None:
        if self.per_subject <= 0:
            return
        try:
            await self._store.zrem(self._key(subject), stream_id)
        except Exception:
            logging.getLogger(__name__).exception("stream slot not given back")
