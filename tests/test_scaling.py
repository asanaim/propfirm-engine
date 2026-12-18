"""Scaling (build plan step 2, line 4; D-14.8): the check and the engine step."""

from dataclasses import replace
from typing import cast

import pytest

from propfirm.customers.scaling import DAY_MS, Period, check, step_size
from propfirm.journal.inputs import Advance, Checkpoint, OpenAccount, ScaleAccount
from propfirm.journal.machine import CODEC, Machine, StoredRecord
from propfirm.policy import load_policy
from propfirm.rules.events import AccountScaled, DayStarted
from propfirm.rules.products import PRODUCTS
from propfirm.rules.supervisor import RuleSupervisor
from tests.engine_rig import USD_100K, one
from tests.journal_rig import TEST_KEY, engine_setup
from tests.rules_rig import RulesRig, ny

SCALING = load_policy().scaling
T0 = ny(2026, 11, 17, 10, 0)


def period(**changes: object) -> Period:
    base = Period(
        acc="ACC00000001",
        size_cents=10_000_000,
        since=0,
        start_balance_cents=10_000_000,
        balance_cents=11_000_000,  # +10 %
        taken_cents=0,
        paid_payouts=3,
        risk_class=None,
        active=True,
        trader_allocation_cents=10_000_000,
        steps=0,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_a_step_is_due_when_all_four_conditions_hold() -> None:
    v = check(SCALING, period(), 60 * DAY_MS)
    assert v.due and v.add_cents == 2_000_000  # 20 % of the starting balance
    assert [n for n, ok, _ in v.checks if not ok] == []


@pytest.mark.parametrize(
    ("changes", "now", "failing"),
    [
        ({}, 59 * DAY_MS, "period"),
        ({"balance_cents": 10_999_999}, 60 * DAY_MS, "net_profit"),
        ({"paid_payouts": 2}, 60 * DAY_MS, "paid_payouts"),
        ({"risk_class": "C"}, 60 * DAY_MS, "class"),
        ({"active": False}, 60 * DAY_MS, "active"),
        ({"trader_allocation_cents": 38_000_001}, 60 * DAY_MS, "allocation"),
    ],
)
def test_each_condition_alone_stops_a_step(changes: dict, now: int, failing: str) -> None:  # type: ignore[type-arg]
    v = check(SCALING, period(**changes), now)
    assert not v.due
    assert [n for n, ok, _ in v.checks if not ok] == [failing]


def test_profit_paid_out_counts_toward_the_step() -> None:
    v = check(SCALING, period(balance_cents=10_200_000, taken_cents=800_000), 60 * DAY_MS)
    assert v.due  # 2,000 left in the account plus 8,000 debited by payouts


def test_class_b_and_unclassed_scale_and_steps_round_down() -> None:
    assert check(SCALING, period(risk_class="B"), 60 * DAY_MS).due
    assert step_size(SCALING, 1_000_001) == 200_000


def test_the_engine_adds_the_allocation_and_moves_the_floors() -> None:
    funded = PRODUCTS["lite"][-1]
    r = RulesRig(funded, USD_100K, T0)
    r.price(110_000, T0)
    state = r.sup._state("A")
    events = r.sup.scale("A", 2_000_000, "SCL00000001", T0 + 1)
    scaled = one(events, AccountScaled)
    assert (scaled.add_cents, scaled.initial_balance_cents) == (2_000_000, USD_100K + 2_000_000)
    assert r.engine.balance("A") == USD_100K + 2_000_000
    assert (state.initial_balance, state.day_base, state.high_water) == (
        USD_100K + 2_000_000,
        USD_100K + 2_000_000,
        USD_100K + 2_000_000,
    )
    assert r.sup.scaling_refusal("A", "SCL00000001") == "duplicate_scaling"
    item = ScaleAccount("A", 2_000_000, "SCL00000002", T0 + 2)
    assert CODEC.decode(CODEC.encode(item)) == item
    with pytest.raises(ValueError):
        ScaleAccount("A", 0, "SCL00000003", 1)


def test_a_step_moves_the_enforced_loss_limits_to_the_new_size() -> None:
    """Audit H1: the limits the engine enforces after a step are those of the
    new starting balance, the same the live view shows (D-14.8, D8)."""
    funded = PRODUCTS["lite"][-1]
    r = RulesRig(funded, USD_100K, T0)
    r.price(110_000, T0)
    r.sup.scale("A", 2_000_000, "SCL00000001", T0 + 1)
    size = USD_100K + 2_000_000
    daily = funded.amount(funded.daily_loss, size)
    loss = funded.amount(funded.max_loss, size)
    assert r.sup.limits("A") == (daily, loss)
    state = r.sup._state("A")
    assert (state.daily_limit, state.max_loss) == (daily, loss)
    assert r.sup.floors("A")[0] == state.day_base - daily
    _, reset_floor = r.sup.next_reset("A")
    assert reset_floor == max(r.engine.balance("A"), r.engine.equity("A")) - daily


def test_a_restored_scaled_account_keeps_the_same_floors() -> None:
    """Audit H1: a state taken after a step and restored decides as the live
    one does, so a snapshot taken after scaling replays."""
    funded = PRODUCTS["lite"][-1]
    r = RulesRig(funded, USD_100K, T0)
    r.price(110_000, T0)
    r.sup.scale("A", 2_000_000, "SCL00000001", T0 + 1)
    fresh = RuleSupervisor(r.engine)
    fresh.restore(r.sup.state())
    assert fresh.floors("A") == r.sup.floors("A")
    assert fresh.limits("A") == r.sup.limits("A")


def test_a_checkpoint_after_a_step_replays_across_the_reset() -> None:
    """Audit H1, end to end: scale, checkpoint, cross the 17:00 New York
    reset; resuming from the checkpoint replays the live record."""
    funded = PRODUCTS["lite"][-1]
    setup_text = CODEC.encode(engine_setup())
    live = Machine(setup_text, {1: TEST_KEY})
    t = ny(2026, 10, 28, 10, 0)
    rows: list[StoredRecord] = []
    for item in (
        OpenAccount("A", funded.rsv_id, USD_100K, t),
        ScaleAccount("A", 2_000_000, "SCL00000001", t + 1_000),
        Checkpoint(t + 2_000),
        Advance(ny(2026, 10, 28, 17, 1)),
    ):
        rows.append(live.apply(f"{len(rows) + 1}-0", item))
    checkpoint = rows[2].record
    snapshot = live._snapshot
    assert snapshot is not None
    entries = [e for row in rows[:3] for e in row.record.entries]
    resumed = Machine.resume(setup_text, {1: TEST_KEY}, snapshot, checkpoint, entries)
    resumed.replay(rows[3])  # raised ReplayDivergenceError before the fix
    (started,) = cast(tuple[DayStarted, ...], CODEC.decode(rows[3].record.events))
    assert isinstance(started, DayStarted)
    size = USD_100K + 2_000_000
    assert started.max_floor_cents == size - funded.amount(funded.max_loss, size)
