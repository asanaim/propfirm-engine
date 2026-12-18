"""Every realized result reaches the account's daily figures (audit M6,
D-15.128): a breach close-out, a news breach close-out and a close made
before a market break inside a day reset. The days then sum to what the
balance moved, as the void and expiry close-outs already did."""

from propfirm.rules.events import AccountStatus
from propfirm.rules.products import PRODUCTS
from propfirm.trading.events import CloseReason, PositionClosed
from propfirm.trading.orders import Side
from tests.engine_rig import USD_100K
from tests.rules_rig import RulesRig, ny
from tests.test_market_break import FLAT_BY, FOREX, FUNDED, SIZE
from tests.test_news_rule import BEFORE, INSIDE
from tests.test_news_rule import rig as news_rig


def realized(rig: RulesRig, initial: int) -> tuple[int, int]:
    """(the days' sum, what the balance moved)."""
    days = sum(cents for _, cents in rig.sup.day_pnl("A"))
    return days, rig.engine.balance("A") - initial


def test_a_breach_close_out_is_in_the_days() -> None:
    start = ny(2026, 12, 1, 10)
    rig = RulesRig(PRODUCTS["lite"][0], SIZE, start)  # daily loss: 3 %, $3,000
    rig.price(110_000, start)
    rig.order(Side.BUY, 1_000, start)  # 10 lots: $10 a point
    events = rig.price(110_000 - 400, start + 1_000)
    assert rig.sup.status("A") is AccountStatus.BREACHED
    closed = [e for e in events if isinstance(e, PositionClosed)]
    assert [c.reason for c in closed] == [CloseReason.BREACH]
    days, moved = realized(rig, SIZE)
    assert days == moved < 0


def test_a_news_breach_close_out_is_in_the_days() -> None:
    r = news_rig()
    r.order(Side.BUY, 100, BEFORE, sl=109_800)
    r.order(Side.BUY, 10, BEFORE, "EUR/GBP")  # closed by the breach
    r.price(85_000, INSIDE, "EUR/GBP")
    r.price(130_000, INSIDE, "GBP/USD")
    events = r.price(109_700, INSIDE)  # the stop fills inside the window
    reasons = [e.reason for e in events if isinstance(e, PositionClosed)]
    assert reasons == [CloseReason.STOP_LOSS, CloseReason.BREACH]
    days, moved = realized(r, USD_100K)
    assert days == moved


def test_a_close_before_a_market_break_inside_a_reset_is_in_the_days() -> None:
    monday = ny(2026, 11, 16, 9, 0)
    rig = RulesRig(FUNDED, SIZE, monday, hours=FOREX)
    rig.price(110_000, monday)
    rig.order(Side.BUY, 100, monday)
    rig.price(110_300, monday + 60_000)
    # one step from Monday to Saturday: the Friday close is made while the
    # day resets are rolled
    (closed,) = [e for e in rig.sup.advance(ny(2026, 11, 21, 12)) if isinstance(e, PositionClosed)]
    assert closed.ts == FLAT_BY and closed.pnl_cents != 0
    days, moved = realized(rig, SIZE)
    assert days == moved
