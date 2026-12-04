"""Rule AC03: trading condition changes wait for their published notice."""

import asyncio
import tomllib
from dataclasses import replace
from fractions import Fraction

import pytest

from propfirm.journal.conditions import changes_in_words, conditions_digest, described
from propfirm.journal.inputs import UpdateTrading
from propfirm.journal.machine import CODEC, Machine
from propfirm.policy import DEFAULT_POLICY, Policy, PolicyError, load_policy, parse_policy
from propfirm.service.feeder import follow_hours, hours_in_force
from propfirm.service.live import hours_view
from propfirm.service.setup import held_for_notice, policy_changes, setup_from_policy
from propfirm.settings.overlay import SettingChange, from_json, to_json, trading_notices
from propfirm.settings.trading_notice import DAY_MS, TradingNotice, short_notice
from propfirm.trading.hours import TradingHours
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


def at(policy: Policy, ts: int) -> dict[str, tuple[int, str]]:
    """A notice of exactly `policy`'s conditions, due at `ts`."""
    trading = policy.trading
    return {trading.config_version: (ts, conditions_digest(trading.instruments))}


def updates(policy: Policy, ts: int, announced: dict[str, tuple[int, str]]) -> list[UpdateTrading]:
    items = policy_changes(policy, machine(), ts, announced)
    return [i for i in items if isinstance(i, UpdateTrading)]


def test_the_shipped_policy_gives_three_days() -> None:
    assert POLICY.trading.notice_days == 3


def test_a_leverage_change_waits_for_its_notice_and_its_day() -> None:
    later = changed(leverage=Fraction(30))
    assert updates(later, T0, {}) == [] and held_for_notice(later, machine(), T0, {})
    assert updates(later, T0, {"another": at(later, T0)[NEXT]}) == []
    assert updates(later, T0 - 1, at(later, T0)) == []
    assert len(updates(later, T0, at(later, T0))) == 1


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
    with pytest.raises(PolicyError):
        TradingNotice(NEXT, T0, "")  # neither a note nor changes
    computed = TradingNotice(NEXT, T0, "", "digest", ("Leverage 1:30 becomes 1:20: XAU/USD",))
    assert computed.bound and not notice.bound
    assert from_json(*to_json(computed)) == computed


def test_a_file_edited_after_the_notice_waits_for_a_new_one() -> None:
    announced = at(changed(leverage=Fraction(30)), T0)
    edited = changed(leverage=Fraction(10))
    assert updates(edited, T0, announced) == []
    # swaps and holidays are not part of what was announced
    assert len(updates(changed(leverage=Fraction(30), swap=None), T0, announced)) == 1


def test_the_changes_are_written_out_from_the_settings() -> None:
    in_force = {s.name: described(s) for s in POLICY.trading.instruments}
    first = POLICY.trading.instruments[0]
    assert changes_in_words(in_force, POLICY.trading.instruments) == ()
    (leverage,) = changes_in_words(in_force, changed(leverage=Fraction(30)).trading.instruments)
    assert leverage == f"Leverage 1:100 becomes 1:30: {first.name}"
    (closing,) = changes_in_words(in_force, changed(close_only=True).trading.instruments)
    assert closing.startswith("Close only") and closing.endswith(first.name)


def test_closing_a_symbol_needs_notice() -> None:
    assert updates(changed(close_only=True), T0, {}) == []


def test_the_policy_file_lists_close_only_symbols() -> None:
    raw = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    raw["trading"]["close_only"] = ["XAU/USD"]
    flags = {s.name: s.close_only for s in parse_policy(raw).trading.instruments}
    assert flags["XAU/USD"] and sum(flags.values()) == 1
    raw["trading"]["close_only"] = ["XAU/EUR"]
    with pytest.raises(PolicyError, match="unknown symbol"):
        parse_policy(raw)


def test_the_development_feed_follows_the_hours_in_force() -> None:
    published = hours_view(machine())
    first = POLICY.trading.instruments[0]
    assert hours_in_force(published.encode())[first.name] == first.hours
    assert hours_in_force(None) == {}


def test_commission_and_lot_changes_read_as_numbers() -> None:
    in_force = {s.name: described(s) for s in POLICY.trading.instruments}
    first = POLICY.trading.instruments[0]
    (caps,) = changes_in_words(
        in_force, changed(max_order_volume_per_100k=1_250).trading.instruments
    )
    assert "becomes 12.50: " + first.name in caps
    in_force[first.name]["commission"] = "1/400"
    (fee,) = changes_in_words(in_force, POLICY.trading.instruments)
    assert fee.startswith("Commission 0.25 % of position value becomes 0 %")


def test_the_feed_takes_up_new_hours_while_running() -> None:
    first = POLICY.trading.instruments[0]

    class Published:
        async def get(self, key: str) -> bytes:
            stop.set()
            return hours_view(machine()).encode()

    stop = asyncio.Event()
    hours: dict[str, TradingHours | None] = {first.name: None}
    asyncio.run(follow_hours(Published(), "live", hours, stop))  # type: ignore[arg-type]
    assert hours[first.name] == first.hours
