"""Rule AC03: a symbol being removed goes to close only first."""

from dataclasses import replace

from propfirm.trading.events import (
    OrderCancelled,
    OrderPlaced,
    PositionClosed,
    PositionOpened,
    RejectReason,
)
from propfirm.trading.orders import OrderType, Side
from tests.engine_rig import T0, Rig, instruments, one, rejected

CLOSING = RejectReason.SYMBOL_CLOSE_ONLY


def test_close_only_cancels_entries_refuses_new_ones_and_lets_positions_close() -> None:
    rig = Rig()
    rig.price("EUR/USD", 110_000)
    one(rig.order("held", Side.BUY, volume=100), PositionOpened)
    one(
        rig.order("wait", Side.BUY, order_type=OrderType.LIMIT, volume=100, level=109_000),
        OrderPlaced,
    )
    rig.engine.place_trailing_entry("trail", "A", "EUR/USD", Side.BUY, 100, 50, 10, T0)
    rig.engine.set_trailing_stop("tstop", "A", "held", 500, 10, T0)
    spec = replace(instruments()["EUR/USD"], close_only=True)
    events = rig.engine.reconfigure("rsv-test-2", (spec,), None, T0)
    cancelled = [e for e in events if isinstance(e, OrderCancelled)]
    assert [(e.order_id, e.reason) for e in cancelled] == [("wait", CLOSING), ("trail", CLOSING)]
    assert [o.order_id for o, _ in rig.engine.trailing_orders("A")] == ["tstop"]
    assert rejected(rig.order("new", Side.SELL, volume=100)) is CLOSING
    again = rig.engine.place_trailing_entry("t2", "A", "EUR/USD", Side.BUY, 100, 50, 10, T0)
    assert rejected(again) is CLOSING
    one(rig.engine.close_position("A", "held", T0), PositionClosed)
