"""The partner quality report's pure parts and the commission stop switch
(build plan section 11, line 6; D-15.62)."""

from dataclasses import replace

import pytest

from propfirm.customers.partners import (
    QualityLine,
    StopEvent,
    StopState,
    payout_ratio_bp,
    sorted_quality,
    stop_state,
    stopped_at,
)


def ev(kind: str, by: str, ts: int, reason: str = "why") -> StopEvent:
    return StopEvent(kind, by, reason, ts)


def test_the_switch_reads_from_its_events() -> None:
    assert stop_state([]) == StopState(False)
    stopped = stop_state([ev("stopped", "a", 10, "chargebacks")])
    assert stopped == StopState(True, 10, "a", "chargebacks")
    asked = stop_state([ev("stopped", "a", 10), ev("resume_asked", "b", 20, "fine")])
    assert (asked.stopped, asked.since, asked.asked_by, asked.ask_reason) == (True, 10, "b", "fine")
    history = [ev("stopped", "a", 10), ev("resume_asked", "b", 20), ev("resumed", "a", 30)]
    assert stop_state(history) == StopState(False)
    # stopped again after a resume
    assert stop_state([*history, ev("stopped", "c", 40)]).since == 40


@pytest.mark.parametrize(
    "events",
    [
        [ev("stopped", "a", 1), ev("stopped", "b", 2)],
        [ev("resume_asked", "a", 1)],
        [ev("stopped", "a", 1), ev("resumed", "b", 2)],
        [ev("stopped", "a", 1), ev("resume_asked", "b", 2), ev("resume_asked", "c", 3)],
        [ev("stopped", "a", 1), ev("resume_asked", "b", 2), ev("resumed", "b", 3)],
        [ev("paused", "a", 1)],
    ],
)
def test_a_history_no_switch_has_is_refused(events: list[StopEvent]) -> None:
    with pytest.raises(ValueError):
        stop_state(events)


def test_stopped_at_covers_the_stop_up_to_the_resume() -> None:
    history = [ev("stopped", "a", 10), ev("resume_asked", "b", 15), ev("resumed", "c", 30)]
    assert [stopped_at(history, t) for t in (9, 10, 29, 30)] == [False, True, True, False]
    open_again = [*history, ev("stopped", "a", 50)]
    assert [stopped_at(open_again, t) for t in (40, 50, 10**15)] == [False, True, True]
    assert stopped_at([], 10) is False


def test_the_payout_ratio_rounds_down_to_the_basis_point() -> None:
    assert payout_ratio_bp(3_000, 9_000) == 3_333  # 33.333... %
    assert payout_ratio_bp(2, 3) == 6_666  # 66.66... %, never 6,667
    assert payout_ratio_bp(18_000, 9_000) == 20_000  # paid out twice what was sold
    assert payout_ratio_bp(0, 9_000) == 0
    assert payout_ratio_bp(5_000, 0) is None  # nothing left of the sales
    assert payout_ratio_bp(5_000, -100) is None


BASE = QualityLine(
    cif="CIF00000001",
    name="A",
    code="ABCDEFGH",
    referred=1,
    buyers=1,
    orders=1,
    sales_cents=10_000,
    refunds=0,
    refunded_cents=0,
    chargebacks=0,
    chargeback_cents=0,
    chargebacks_lost=0,
    lost_cents=0,
    detector_hits=0,
    payouts=0,
    payouts_cents=0,
    net_sales_cents=10_000,
    payout_ratio_bp=0,
    earned_cents=1_000,
    taken_back_cents=0,
    cohort_alarm=False,
    stop=StopState(False),
)


def test_the_report_puts_the_costliest_partner_first() -> None:
    cheap = replace(BASE, cif="CIF00000001", payout_ratio_bp=1_000)
    costly = replace(BASE, cif="CIF00000002", payout_ratio_bp=12_000)
    unsold = replace(BASE, cif="CIF00000003", payout_ratio_bp=None, sales_cents=0)
    big = replace(BASE, cif="CIF00000004", payout_ratio_bp=1_000, sales_cents=50_000)
    tie = replace(BASE, cif="CIF00000000", payout_ratio_bp=1_000)
    got = sorted_quality([unsold, cheap, big, costly, tie])
    assert [x.cif for x in got] == [
        "CIF00000002",
        "CIF00000004",
        "CIF00000000",
        "CIF00000001",
        "CIF00000003",
    ]
