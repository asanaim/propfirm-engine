"""Retry timing (M0; blueprint section 8).

A retryable failure is tried again after about 1, 4 and 16 minutes, each
with up to 10% jitter either way so many jobs failing together do not
retry together; after the third retry fails the job goes to the dead
letter state. The jitter comes from a random source the runner is given
(seeded in tests), never from the clock.
"""

import random
from typing import Final

DELAYS_MS: Final = (60_000, 240_000, 960_000)
MAX_ATTEMPTS: Final = 1 + len(DELAYS_MS)
JITTER_DIVISOR: Final = 10  # up to a tenth of the delay, either way


def delay_ms(attempt: int, rng: random.Random) -> int | None:
    """The wait before the next attempt after attempt `attempt` (1 based)
    failed, or None when no attempt is left."""
    if attempt < 1:
        raise ValueError("attempts count from 1")
    if attempt > len(DELAYS_MS):
        return None
    base = DELAYS_MS[attempt - 1]
    spread = base // JITTER_DIVISOR
    return base + rng.randint(-spread, spread)
