"""The partner area's commission statement (D-15.53) and the owner's 15 %
ceiling on the referral commission (build plan section 11, 14 Nov 2026)."""

from fractions import Fraction
from typing import Any

import pytest

from propfirm.customers.referrals import statement_of
from propfirm.policy import COMMISSION_CEILING, PolicyError, parse_policy
from tests.test_policy import edited

DAY = 86_400_000
NOW = 100 * DAY


def accrued(ord_id: str, cents: int, ts: int, available_at: int) -> dict[str, Any]:
    return {
        "ord": ord_id,
        "kind": "accrued",
        "amount_cents": cents,
        "available_at": available_at,
        "ts": ts,
    }


def clawback(ord_id: str, cents: int, ts: int) -> dict[str, Any]:
    # stored negative, available at once (referrals.claw_back)
    return {"ord": ord_id, "kind": "clawback", "amount_cents": -cents, "available_at": ts, "ts": ts}


def test_an_empty_ledger_is_all_zero() -> None:
    got = statement_of([], NOW)
    assert (got.bought, got.earned_cents, got.taken_back_cents) == (0, 0, 0)
    assert (got.held_cents, got.available_cents, got.net_cents, got.lines) == (0, 0, 0, ())


def test_held_until_the_holdback_ends_then_available() -> None:
    entry = accrued("ORD00000001", 550, NOW - DAY, NOW + 29 * DAY)
    held = statement_of([entry], NOW)
    assert (held.held_cents, held.available_cents, held.net_cents) == (550, 0, 550)
    assert held.lines[0]["status"] == "held"
    at_end = statement_of([entry], NOW + 29 * DAY)  # available_at itself counts
    assert (at_end.held_cents, at_end.available_cents) == (0, 550)
    assert at_end.lines[0]["status"] == "available"


def test_a_clawback_takes_back_the_whole_accrual_held_or_available() -> None:
    """The earlier balance summed every entry past its holdback, so a held
    accrual taken back showed a negative available amount. Never now."""
    held_then_taken = [
        accrued("ORD00000001", 550, NOW - 2 * DAY, NOW + 28 * DAY),
        clawback("ORD00000001", 550, NOW - DAY),
    ]
    got = statement_of(held_then_taken, NOW)
    assert (got.earned_cents, got.taken_back_cents) == (550, 550)
    assert (got.held_cents, got.available_cents, got.net_cents, got.bought) == (0, 0, 0, 1)
    assert [line["status"] for line in got.lines] == ["taken_back", "taken_back"]

    available_then_taken = [
        accrued("ORD00000002", 1_990, NOW - 40 * DAY, NOW - 10 * DAY),
        clawback("ORD00000002", 1_990, NOW - DAY),
    ]
    got = statement_of(available_then_taken, NOW)
    assert (got.available_cents, got.net_cents) == (0, 0)


def test_an_accrual_with_a_clawback_proposed_is_held_until_decided() -> None:
    """A chargeback's clawback waits for a second person (audit M18,
    D-15.121); meanwhile the commission cannot be spent or cashed out."""
    entry = {**accrued("ORD00000001", 550, NOW - 40 * DAY, NOW - 10 * DAY), "proposed": True}
    got = statement_of([entry], NOW)
    assert (got.held_cents, got.available_cents, got.net_cents) == (550, 0, 550)
    assert got.lines[0]["status"] == "held"
    rejected = statement_of([{**entry, "proposed": False}], NOW)
    assert (rejected.held_cents, rejected.available_cents) == (0, 550)


def test_totals_add_up_and_lines_are_newest_first() -> None:
    entries = [
        accrued("ORD00000001", 550, 10 * DAY, 40 * DAY),  # available
        accrued("ORD00000002", 1_990, 50 * DAY, 80 * DAY),  # available, then taken back
        clawback("ORD00000002", 1_990, 90 * DAY),
        accrued("ORD00000003", 3_990, 95 * DAY, 125 * DAY),  # held
    ]
    got = statement_of(reversed(entries), NOW)  # order in does not matter
    assert got.bought == 3
    assert got.earned_cents == 550 + 1_990 + 3_990
    assert got.taken_back_cents == 1_990
    assert (got.held_cents, got.available_cents) == (3_990, 550)
    assert got.earned_cents == got.taken_back_cents + got.held_cents + got.available_cents
    assert got.net_cents == got.held_cents + got.available_cents
    assert [(line["ord"], line["kind"], line["status"]) for line in got.lines] == [
        ("ORD00000003", "accrued", "held"),
        ("ORD00000002", "clawback", "taken_back"),
        ("ORD00000002", "accrued", "taken_back"),
        ("ORD00000001", "accrued", "available"),
    ]
    assert [line["amount_cents"] for line in got.lines] == [3_990, -1_990, 1_990, 550]
    assert set(got.lines[0]) == {"ord", "kind", "amount_cents", "available_at", "ts", "status"}


def test_a_clawback_at_the_accruals_own_time_lists_first() -> None:
    entries = [accrued("ORD00000001", 550, NOW, NOW + 30 * DAY), clawback("ORD00000001", 550, NOW)]
    assert [line["kind"] for line in statement_of(entries, NOW).lines] == ["clawback", "accrued"]


def test_the_commission_ceiling_is_15_percent() -> None:
    assert Fraction(15, 100) == COMMISSION_CEILING

    def rate(percent: str) -> dict[str, Any]:
        def change(data: dict[str, Any]) -> None:
            data["referrals"]["commission_percent"] = percent

        return edited(change)

    assert parse_policy(rate("15")).referrals.commission == COMMISSION_CEILING
    assert parse_policy(rate("12.5")).referrals.commission == Fraction(1, 8)
    for bad in ("15.01", "16", "100", "0"):
        with pytest.raises(PolicyError, match="at most 15"):
            parse_policy(rate(bad))
