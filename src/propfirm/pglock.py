"""Advisory locks: one holder at a time for a check-then-act that spans an
outside call (the engine gateway, a KYC provider) or several stores.

`exclusive(pool, space, key)` holds a PostgreSQL session advisory lock on
(space, hashtext(key)) for the block, on its own connection. A hash
collision between two keys only makes them wait for each other."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

# lock spaces (the first int of the two-int advisory lock key)
CORRECTION = 1  # a bad-price correction's approve or reject
APPRENTICE_PROPOSAL = 2  # an apprentice proposal's approve or reject
ONBOARDING_KYC = 3  # opening an identity check for an onboarding
INSTANT_CAP = 4  # the Amber Instant cap check and the order it allows
PARTNER_KYC = 5  # opening a partner's identity check (D-15.145)


@asynccontextmanager
async def exclusive(pool: asyncpg.Pool, space: int, key: str) -> AsyncIterator[None]:
    async with pool.acquire() as conn:
        await conn.execute("SELECT pg_advisory_lock($1, hashtext($2))", space, key)
        try:
            yield
        finally:
            await conn.execute("SELECT pg_advisory_unlock($1, hashtext($2))", space, key)
