"""The unpaid order reminder (plan section 11, line 5; D-15.61): which order
the portal reminds the trader of, when it stops, and the policy section."""

import tomllib
from fractions import Fraction
from typing import Any

import pytest

from propfirm.customers.commission import PROVIDER as COMMISSION
from propfirm.customers.store import OrderRecord
from propfirm.customers.unpaid import DAY_MS, due
from propfirm.policy import (
    DEFAULT_POLICY,
    MAX_UNPAID_REMIND_DAYS,
    Policy,
    PolicyError,
    UnpaidPolicy,
    parse_policy,
)

NOW = 1_800_000_000_000
DAYS = 7


def _order(
    ord_id: str, days_ago: float, status: str = "pending", provider: str = "sandbox"
) -> OrderRecord:
    return OrderRecord(
        ord=ord_id,
        cif="CIF00000001",
        product_id="lite",
        size_cents=1_000_000,
        list_price_cents=5_500,
        discount_kind="none",
        discount=Fraction(0),
        discount_code=None,
        price_cents=5_500,
        rsv_id="lite-s1-v3",
        status=status,
        provider=provider,
        provider_ref="",
        acc=None,
        failure=None,
        created_at=NOW - int(days_ago * DAY_MS),
        paid_at=None,
        provisioned_at=None,
    )


# --- which order, and when ------------------------------------------------------------------


def test_no_orders_no_reminder() -> None:
    assert due([], set(), NOW, DAYS) is None


def test_a_pending_order_is_reminded() -> None:
    order = _order("ORD00000001", 1)
    assert due([order], set(), NOW, DAYS) == order


def test_the_latest_pending_order_is_the_one() -> None:
    older, newer = _order("ORD00000001", 3), _order("ORD00000002", 1)
    assert due([newer, older], set(), NOW, DAYS) == newer


def test_a_tie_on_time_goes_to_the_larger_order_number() -> None:
    a, b = _order("ORD00000001", 1), _order("ORD00000002", 1)
    assert due([b, a], set(), NOW, DAYS) == b
    assert due([a, b], set(), NOW, DAYS) == b


def test_the_window_ends_after_remind_days() -> None:
    assert due([_order("ORD00000001", DAYS)], set(), NOW, DAYS) is not None  # on the edge
    assert due([_order("ORD00000001", DAYS + 0.001)], set(), NOW, DAYS) is None


def test_an_order_in_the_future_is_not_counted() -> None:
    assert due([_order("ORD00000001", -0.001)], set(), NOW, DAYS) is None


@pytest.mark.parametrize("status", ["paid", "provisioned", "failed"])
def test_only_a_pending_order_is_reminded(status: str) -> None:
    assert due([_order("ORD00000001", 1, status)], set(), NOW, DAYS) is None


def test_an_order_paid_with_commission_is_never_reminded() -> None:
    assert due([_order("ORD00000001", 1, provider=COMMISSION)], set(), NOW, DAYS) is None
    plain = _order("ORD00000001", 2)
    commission = _order("ORD00000002", 1, provider=COMMISSION)
    assert due([plain, commission], set(), NOW, DAYS) == plain


def test_a_set_aside_order_is_not_reminded_and_an_older_one_does_not_take_its_place() -> None:
    older, newer = _order("ORD00000001", 3), _order("ORD00000002", 1)
    assert due([older, newer], {"ORD00000002"}, NOW, DAYS) is None
    assert due([older, newer], {"ORD00000001"}, NOW, DAYS) == newer


@pytest.mark.parametrize("status", ["paid", "provisioned"])
def test_a_later_bought_order_ends_the_reminder(status: str) -> None:
    pending, bought = _order("ORD00000001", 3), _order("ORD00000002", 1, status)
    assert due([pending, bought], set(), NOW, DAYS) is None


def test_an_earlier_bought_or_a_later_failed_order_does_not() -> None:
    bought = _order("ORD00000001", 5, "provisioned")
    pending = _order("ORD00000002", 3)
    failed = _order("ORD00000003", 1, "failed")
    assert due([bought, pending, failed], set(), NOW, DAYS) == pending


# --- the policy section ---------------------------------------------------------------------


def _with_unpaid(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("unpaid", None)
    if section is not None:
        data["unpaid"] = section
    return parse_policy(data)


def test_the_policy_file_reminds_for_seven_days() -> None:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    assert parse_policy(data).unpaid == UnpaidPolicy(on=True, remind_days=7)
    assert _with_unpaid(None).unpaid == UnpaidPolicy()


def test_the_section_is_read() -> None:
    read = _with_unpaid({"on": False, "remind_days": 3}).unpaid
    assert read == UnpaidPolicy(on=False, remind_days=3)


@pytest.mark.parametrize("days", [0, -1, MAX_UNPAID_REMIND_DAYS + 1])
def test_a_window_out_of_range_is_refused(days: int) -> None:
    with pytest.raises(PolicyError):
        UnpaidPolicy(remind_days=days)
    with pytest.raises(PolicyError):
        _with_unpaid({"on": True, "remind_days": days})


@pytest.mark.parametrize("section", [{"on": "yes", "remind_days": 7}, {"on": True, "days": 7}])
def test_a_bad_section_is_refused(section: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_unpaid(section)


def test_the_longest_window_is_taken() -> None:
    assert UnpaidPolicy(remind_days=MAX_UNPAID_REMIND_DAYS).remind_days == 30
    assert _with_unpaid({"on": True, "remind_days": 30}).unpaid.remind_days == 30
