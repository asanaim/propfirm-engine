"""The monthly transparency report (build plan section 10, line 3; D-15.47):
which months are reported, what each month counts, the denial grounds, and
the report on the public proof page."""

import asyncio
import dataclasses
from typing import Any, get_args

import httpx

from propfirm.api.app import DenialGround, Deps, create_app
from propfirm.customers.books import month_start
from propfirm.customers.payout_flow import DENIAL_GROUNDS
from propfirm.customers.proof import HOUR_MS
from propfirm.customers.transparency import (
    GROUNDS,
    MonthRecords,
    monthly_reports,
    previous_month,
    report_months,
    report_span,
)
from propfirm.policy import FixedPolicy, Policy, load_policy
from tests.auth_rig import FakeCustomers, verifier
from tests.test_proof import PaidPayouts
from tests.test_settings import Engine

BASE = load_policy()
MAY = month_start("2027-05")
JUNE = month_start("2027-06")
MID_JUNE = JUNE + 14 * 86_400_000


def none(first: int | None = None) -> MonthRecords:
    return MonthRecords(first, [], [], [])


# --- which months -----------------------------------------------------------------------


def test_the_previous_month_crosses_the_year() -> None:
    assert previous_month("2027-01") == "2026-12"
    assert previous_month("2027-10") == "2027-09"


def test_only_completed_months_are_reported_newest_first() -> None:
    first = month_start("2026-11")
    assert report_months(MID_JUNE, first, 3) == ["2027-05", "2027-04", "2027-03"]
    # the first millisecond of June: May is complete, June is not
    assert report_months(JUNE, first, 1) == ["2027-05"]
    assert report_months(JUNE - 1, first, 1) == ["2027-04"]


def test_no_month_before_the_first_payout_request() -> None:
    first = MAY + 3 * 86_400_000  # some day in May
    assert report_months(MID_JUNE, first, 12) == ["2027-05"]
    assert report_months(MID_JUNE, JUNE, 12) == []  # the first request is this month
    assert report_months(MID_JUNE, None, 12) == []  # no request yet
    assert report_months(MID_JUNE, 0, 0) == []  # reports switched off


def test_the_span_covers_the_months_reported() -> None:
    assert report_span(["2027-05", "2027-04", "2027-03"]) == (month_start("2027-03"), JUNE)
    assert report_span(["2026-12"]) == (month_start("2026-12"), month_start("2027-01"))


# --- what each month counts -------------------------------------------------------------


def test_each_month_counts_its_own_records() -> None:
    april = month_start("2027-04")
    records = MonthRecords(
        first_request=april,
        paid=[(MAY, 100_00), (JUNE - 1, 250_50), (april, 75_00), (JUNE, 999_00)],
        took=[(MAY + k, (k + 1) * HOUR_MS) for k in range(5)] + [(april, HOUR_MS)],
        denied=[
            (MAY, "identity"),
            (MAY + 1, "trading_rules"),
            (MAY + 2, "identity"),
            (MAY + 3, None),  # denied before grounds existed
            (MAY + 4, "unheard_of"),
            (JUNE, "other"),  # outside the months asked about
        ],
    )
    may, april_report = monthly_reports(records, ["2027-05", "2027-04"], min_payouts=5)
    assert may == {
        "month": "2027-05",
        "payouts_paid": 2,
        "amount_paid_cents": 350_50,
        "payout_times": {"count": 5, "median_hours": 3, "slowest_hours": 5},
        "payouts_denied": 5,
        # the published order, grounds with no denial left out
        "denied_by_ground": [
            {"ground": "trading_rules", "count": 1},
            {"ground": "identity", "count": 2},
            {"ground": "not_given", "count": 2},
        ],
    }
    assert april_report == {
        "month": "2027-04",
        "payouts_paid": 1,
        "amount_paid_cents": 75_00,
        "payout_times": None,  # one payout is fewer than min_payouts
        "payouts_denied": 0,
        "denied_by_ground": [],
    }


def test_times_round_against_the_firm() -> None:
    # 1 ms over an hour is two hours; the middle of an even count is the slower one
    took = [(MAY, HOUR_MS + 1), (MAY, HOUR_MS), (MAY, 10 * HOUR_MS), (MAY, 3 * HOUR_MS)]
    (may,) = monthly_reports(MonthRecords(MAY, [], took, []), ["2027-05"], min_payouts=4)
    assert may["payout_times"] == {"count": 4, "median_hours": 3, "slowest_hours": 10}


def test_a_month_with_nothing_still_reports_zeros() -> None:
    assert monthly_reports(none(MAY), ["2027-05"], 5) == [
        {
            "month": "2027-05",
            "payouts_paid": 0,
            "amount_paid_cents": 0,
            "payout_times": None,
            "payouts_denied": 0,
            "denied_by_ground": [],
        }
    ]


def test_the_grounds_the_api_takes_are_the_grounds_counted() -> None:
    assert get_args(DenialGround) == DENIAL_GROUNDS
    assert (*DENIAL_GROUNDS, "not_given") == GROUNDS


# --- on the public proof page -----------------------------------------------------------


class Records:
    def __init__(self, records: MonthRecords) -> None:
        self.records = records
        self.asked: list[tuple[int, int]] = []

    async def read(self, start: int, end: int) -> MonthRecords:
        self.asked.append((start, end))
        return self.records


def page_at(policy: Policy, records: Records | None, now: int) -> dict[str, Any]:
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=FixedPolicy(policy),
        proof=PaidPayouts([]),
        transparency=records,
        clock=lambda: now,
    )

    async def go() -> dict[str, Any]:
        transport = httpx.ASGITransport(app=create_app(deps))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            r = await client.get("/site/proof")
            assert r.status_code == 200, r.text
            out: dict[str, Any] = r.json()
            return out

    return asyncio.run(go())


def test_the_page_publishes_the_completed_months_since_the_first_request() -> None:
    records = Records(MonthRecords(MAY, [(MAY, 100_00)], [], [(MAY, "other")]))
    page = page_at(BASE, records, MID_JUNE)
    # the policy's 12 months are read; only May is on or after the first request
    assert records.asked == [(month_start("2026-06"), JUNE)]
    assert [m["month"] for m in page["monthly_reports"]] == ["2027-05"]
    assert page["monthly_reports"][0]["amount_paid_cents"] == 100_00
    assert page["monthly_reports"][0]["denied_by_ground"] == [{"ground": "other", "count": 1}]


def test_with_no_payout_requested_the_report_is_empty() -> None:
    page = page_at(BASE, Records(none()), MID_JUNE)
    assert page["monthly_reports"] == []


def test_with_report_months_0_nothing_is_read_or_published() -> None:
    off = dataclasses.replace(BASE, proof=dataclasses.replace(BASE.proof, report_months=0))
    records = Records(none(MAY))
    page = page_at(off, records, MID_JUNE)
    assert page["monthly_reports"] is None and records.asked == []


def test_switched_off_the_page_reads_no_report() -> None:
    off = dataclasses.replace(BASE, proof=dataclasses.replace(BASE.proof, on=False))
    records = Records(none(MAY))
    assert page_at(off, records, MID_JUNE) == {"on": False}
    assert records.asked == []
