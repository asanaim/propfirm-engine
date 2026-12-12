"""Partner commission used (D-15.59): the cash out's history, what may be
used, the policy switches and the operator ledger's entries."""

import tomllib
from typing import Any

import pytest

from propfirm.customers.books import (
    CASH,
    COMMISSIONS_PAYABLE,
    commission_paid_entry,
    fee_income,
    order_entry,
    refund_entry,
    refunds,
)
from propfirm.customers.commission import cashout_status, usable_of
from propfirm.policy import DEFAULT_POLICY, PolicyError, load_policy, parse_policy

RAW: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))


def postings(entry: object) -> dict[str, int]:
    return {p.account: p.amount for p in entry.postings}  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("kinds", "status"),
    [
        (["requested"], "requested"),
        (["requested", "proposed"], "requested"),
        (["requested", "proposed", "proposal_rejected", "proposed"], "requested"),
        (["requested", "proposed", "approved"], "approved"),
        (["requested", "proposed", "denied"], "denied"),
        (["requested", "cancelled"], "cancelled"),
        (["requested", "proposed", "approved", "send_failed", "sent"], "sent"),
        (["requested", "proposed", "approved", "sent", "paid"], "paid"),
    ],
)
def test_a_cash_out_status_follows_its_events(kinds: list[str], status: str) -> None:
    assert cashout_status(kinds) == status


@pytest.mark.parametrize(
    "kinds",
    [
        [],
        ["proposed"],
        ["requested", "requested"],
        ["requested", "sent"],  # never sent before it is approved
        ["requested", "proposed", "approved", "cancelled"],  # too late to cancel
        ["requested", "proposed", "denied", "approved"],
        ["requested", "proposed", "approved", "paid"],  # paid only once sent
        ["requested", "proposed", "approved", "sent", "send_failed"],
        ["requested", "cancelled", "proposed"],
        ["requested", "spent"],
    ],
)
def test_an_impossible_history_is_refused(kinds: list[str]) -> None:
    with pytest.raises(ValueError):
        cashout_status(kinds)


def test_usable_is_available_less_what_was_used() -> None:
    assert usable_of(10_000, 5_500, 0) == 4_500
    assert usable_of(10_000, 5_500, 4_500) == 0
    # a clawback after a use leaves it below zero until new commission comes
    assert usable_of(0, 5_500, 0) == -5_500


def test_the_shipped_policy_spends_and_does_not_cash_out_yet() -> None:
    referrals = load_policy().referrals
    assert (referrals.spend, referrals.cashout, referrals.cashout_min_cents) == (True, False, 5_000)


def test_the_switches_are_optional_and_the_minimum_is_checked() -> None:
    data = {**RAW, "referrals": dict(RAW["referrals"])}
    for key in ("spend", "cashout", "cashout_min_cents"):
        data["referrals"].pop(key)
    referrals = parse_policy(data).referrals
    assert (referrals.spend, referrals.cashout, referrals.cashout_min_cents) == (
        False,
        False,
        5_000,
    )
    data["referrals"]["cashout_min_cents"] = 99  # at least one dollar
    with pytest.raises(PolicyError):
        parse_policy(data)
    data["referrals"]["cashout_min_cents"] = 2_500
    assert parse_policy(data).referrals.cashout_min_cents == 2_500


ORDER = {
    "ord": "ORD7",
    "product_id": "lite",
    "list_price_cents": 5_500,
    "discount": "0",
    "price_cents": 5_500,
    "paid_at": 9,
}


def test_an_order_paid_with_commission_settles_what_the_firm_owes() -> None:
    assert postings(order_entry({**ORDER, "provider": "commission"})) == {
        COMMISSIONS_PAYABLE: 5_500,
        fee_income("lite"): -5_500,
    }
    assert postings(order_entry({**ORDER, "provider": "nowpayments"})) == {
        CASH: 5_500,
        fee_income("lite"): -5_500,
    }


def test_its_refund_is_owed_again_as_commission() -> None:
    row = {
        "rfd": "RFD1",
        "ord": "ORD7",
        "product_id": "lite",
        "amount_cents": 5_500,
        "decided_at": 12,
    }
    assert postings(refund_entry({**row, "provider": "commission"})) == {
        refunds("lite"): 5_500,
        COMMISSIONS_PAYABLE: -5_500,
    }
    assert postings(refund_entry({**row, "provider": "nowpayments"})) == {
        refunds("lite"): 5_500,
        CASH: -5_500,
    }


def test_a_paid_cash_out_moves_cash_to_the_partner() -> None:
    e = commission_paid_entry({"cco": "CCO00000001", "amount_cents": 6_000, "ts": 30})
    assert (e.entry_id, e.occurred_at, e.kind, e.reference) == (
        "commission-paid:CCO00000001",
        30,
        "commission_paid",
        "CCO00000001",
    )
    assert postings(e) == {COMMISSIONS_PAYABLE: 6_000, CASH: -6_000}
