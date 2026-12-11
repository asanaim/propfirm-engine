"""Early warnings before a breach (build plan section 10, line 4; D-15.48).

The portal warns a trader once the share of the daily or the maximum loss
limit used reaches a level of the policy's `[warnings]` (50, 75 and 90
percent by default). The share is read from the live account the engine
publishes: used = limit - (equity - floor), so 0 percent at the start of
the day (daily) or at the highest point the floor follows (maximum), and
100 percent at the floor, where the account breaches.

A portal notice only: nothing here is a rule, decides anything or is
recorded, and the engine never reads it, so replays are unchanged. The
warning is worked out each time the account is read, from the figures the
trader already sees.

Rounding (named, explicit): `used_percent` is rounded down to a whole
percent, and a level is reached by the exact share (used * 100 >= level *
limit), so a shown percent never sits below the level it warns of.
"""

from collections.abc import Mapping
from typing import Any, TypeIs

from propfirm.policy import WarningsPolicy

LIMITS = (
    # (name in the view, floor field, limit field) of the live account
    ("daily", "daily_floor_cents", "daily_loss_limit_cents"),
    ("max", "max_floor_cents", "max_loss_limit_cents"),
)


def used_percent_down(equity: int, floor: int, limit: int) -> int:
    """The share of the limit used, in whole percent rounded down, 0 to 100."""
    if limit <= 0:
        return 0
    used = min(limit, max(0, limit - (equity - floor)))
    return used * 100 // limit


def level_reached(equity: int, floor: int, limit: int, levels: tuple[int, ...]) -> int | None:
    """The highest level the exact share used has reached, or None."""
    if limit <= 0:
        return None
    used = min(limit, max(0, limit - (equity - floor)))
    reached = [level for level in levels if used * 100 >= level * limit]
    return max(reached) if reached else None


def loss_warnings(account: Mapping[str, Any], policy: WarningsPolicy) -> dict[str, Any] | None:
    """The warning view of one live account: the levels in force and, for
    the daily and the maximum loss limit, the share used and the level
    reached (None below the first level, and on an account that is not
    active, whose limits no longer apply). None when warnings are off or the
    account lacks the figures (an older engine)."""
    if not policy.on:
        return None
    equity = account.get("equity_cents")
    if not _whole(equity) or account.get("status") is None:
        return None
    active = account["status"] == "active"
    out: dict[str, Any] = {"levels": list(policy.levels)}
    for name, floor_field, limit_field in LIMITS:
        floor, limit = account.get(floor_field), account.get(limit_field)
        if not (_whole(floor) and _whole(limit)):
            return None
        out[name] = {
            "used_percent": used_percent_down(equity, floor, limit),
            "level": level_reached(equity, floor, limit, policy.levels) if active else None,
        }
    return out


def with_warnings(account: dict[str, Any], policy: WarningsPolicy) -> dict[str, Any]:
    """The live account with its `loss_warnings` (a new dict; the cache is
    left as it is)."""
    return {**account, "loss_warnings": loss_warnings(account, policy)}


def _whole(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool)
