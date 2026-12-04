"""Rule AC03: trading condition changes wait for their published notice."""

from dataclasses import replace
from fractions import Fraction

import pytest

from propfirm.journal.inputs import UpdateTrading
from propfirm.journal.machine import CODEC, Machine
from propfirm.policy import Policy, PolicyError, load_policy
from propfirm.service.setup import held_for_notice, policy_changes, setup_from_policy
from propfirm.settings.overlay import SettingChange, from_json, to_json, trading_notices
from propfirm.settings.trading_notice import DAY_MS, TradingNotice, short_notice
from propfirm.trading.instruments import InstrumentSpec

POLICY = load_policy()
T0 = 1_800_000_000_000
NEXT = "trading-next"


def machine() -> Machine:
    m = Machine(CODEC.encode(setup_from_policy(POLICY)), {1: bytes(32)})
    m.use_price_key(1)
    return m


def changed(**fields: object) -> Policy:
    first, *rest = POLICY.trading.instruments
    spec: InstrumentSpec = replace(first, **fields)  # type: ignore[arg-type]
    trading = replace(POLICY.trading, config_version=NEXT, instruments=(spec, *rest))
    return replace(POLICY, trading=trading)


def updates(policy: Policy, ts: int, announced: dict[str, int]) -> list[UpdateTrading]:
    items = policy_changes(policy, machine(), ts, announced)
    return [i for i in items if isinstance(i, UpdateTrading)]


def test_the_shipped_policy_gives_three_days() -> None:
    assert POLICY.trading.notice_days == 3


def test_a_leverage_change_waits_for_its_notice_and_its_day() -> None:
    later = changed(leverage=Fraction(30))
    assert updates(later, T0, {}) == [] and held_for_notice(later, machine(), T0, {})
    assert updates(later, T0, {"another": T0}) == []
    assert updates(later, T0 - 1, {NEXT: T0}) == []
    assert len(updates(later, T0, {NEXT: T0})) == 1


def test_swaps_and_holiday_closures_need_no_notice() -> None:
    first = POLICY.trading.instruments[0]
    assert first.hours is not None
    holiday = replace(first.hours, closures=((T0, T0 + DAY_MS),))
    assert len(updates(changed(hours=holiday), T0, {})) == 1
    assert len(updates(changed(swap=None), T0, {})) == 1


def test_a_weekly_session_change_needs_notice() -> None:
    first = POLICY.trading.instruments[0]
    assert first.hours is not None
    shorter = replace(first.hours, close_minute=first.hours.close_minute - 60)
    assert updates(changed(hours=shorter), T0, {}) == []


def test_notice_days_zero_switches_the_gate_off() -> None:
    later = changed(leverage=Fraction(30))
    off = replace(later, trading=replace(later.trading, notice_days=0))
    assert len(updates(off, T0, {})) == 1


def test_a_notice_is_dated_far_enough_ahead_and_keeps_its_form() -> None:
    notice = TradingNotice(NEXT, T0 + 3 * DAY_MS, "Forex leverage becomes 1:30.")
    assert not short_notice(notice, T0, 3) and short_notice(notice, T0 + 1, 3)
    assert from_json(*to_json(notice)) == notice
    again = replace(notice, effective_at=T0 + 9 * DAY_MS)
    log = [SettingChange(i, n, "a", None, "r", T0) for i, n in ((1, notice), (2, again))]
    assert trading_notices(log) == {NEXT: again}
    with pytest.raises(PolicyError):
        TradingNotice(NEXT, T0, "  ")
