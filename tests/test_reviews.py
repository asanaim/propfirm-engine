"""The review request after a paid payout or an account that ended in a
breach (plan section 11, line 4; D-15.56, D-15.57): which occasion is asked
about, when it stops showing, the pause after an answer, the trader's
choice, and the policy section."""

import tomllib
from typing import Any

import pytest

from propfirm.customers.reviews import ANSWERS, DAY_MS, KINDS, Answer, Occasion, asked, due
from propfirm.policy import DEFAULT_POLICY, Policy, PolicyError, ReviewsPolicy, parse_policy

NOW = 1_800_000_000_000
SHOW, GAP = 14, 90


def _paid(po: str, days_ago: float, cents: int = 50_000) -> Occasion:
    return Occasion("payout", po, NOW - int(days_ago * DAY_MS), cents)


def _ended(acc: str, days_ago: float) -> Occasion:
    return Occasion("account", acc, NOW - int(days_ago * DAY_MS))


def _answer(po: str, days_ago: float) -> Answer:
    return Answer(po, NOW - int(days_ago * DAY_MS))


# --- which payout, and when -----------------------------------------------------------


def test_no_paid_payout_asks_nothing() -> None:
    assert due([], [], NOW, SHOW, GAP) is None


def test_a_payout_paid_today_is_asked_about() -> None:
    paid = _paid("PO00000001", 0)
    assert due([paid], [], NOW, SHOW, GAP) == paid


def test_the_latest_paid_payout_is_the_one_asked_about() -> None:
    older, newer = _paid("PO00000001", 5), _paid("PO00000002", 1)
    assert due([newer, older], [], NOW, SHOW, GAP) == newer
    assert due([older, newer], [], NOW, SHOW, GAP) == newer


def test_a_tie_on_the_paid_time_goes_to_the_larger_number() -> None:
    a, b = _paid("PO00000001", 1), _paid("PO00000002", 1)
    assert due([b, a], [], NOW, SHOW, GAP) == b
    assert due([a, b], [], NOW, SHOW, GAP) == b


def test_the_request_shows_for_show_days_and_then_stops() -> None:
    edge = _paid("PO00000001", SHOW)  # exactly show_days ago: still shown
    assert due([edge], [], NOW, SHOW, GAP) == edge
    late = Occasion("payout", "PO00000001", NOW - SHOW * DAY_MS - 1, 50_000)
    assert due([late], [], NOW, SHOW, GAP) is None


def test_a_payout_paid_after_now_is_not_asked_about() -> None:
    ahead = Occasion("payout", "PO00000001", NOW + 1, 50_000)
    assert due([ahead], [], NOW, SHOW, GAP) is None


def test_an_answered_payout_is_never_asked_about_again() -> None:
    for answer in ANSWERS:
        assert answer in ("opened", "dismissed")
    paid = _paid("PO00000001", 1)
    assert due([paid], [_answer("PO00000001", 1)], NOW, SHOW, 0) is None


def test_no_new_request_within_gap_days_of_any_answer() -> None:
    newer = _paid("PO00000002", 1)
    recent = _answer("PO00000001", 30)
    assert due([newer], [recent], NOW, SHOW, GAP) is None
    old = _answer("PO00000001", GAP)  # exactly gap_days ago: the pause is over
    assert due([newer], [old], NOW, SHOW, GAP) == newer
    assert due([newer], [recent], NOW, SHOW, 0) == newer  # no pause at all


def test_an_older_unanswered_payout_is_not_asked_once_a_newer_one_is_answered() -> None:
    older, newer = _paid("PO00000001", 3), _paid("PO00000002", 1)
    assert due([older, newer], [_answer("PO00000002", 0.5)], NOW, SHOW, 0) is None


def test_the_same_inputs_give_the_same_answer() -> None:
    paid = [_paid(f"PO{n:08d}", n % 10) for n in range(1, 30)]
    answers = [_answer("PO00000005", 200)]
    first = due(paid, answers, NOW, SHOW, GAP)
    assert all(due(list(reversed(paid)), answers, NOW, SHOW, GAP) == first for _ in range(3))


def test_an_account_that_ended_is_asked_about() -> None:
    ended = _ended("ACC00000001", 0)
    assert due([ended], [], NOW, SHOW, GAP) == ended
    assert ended.kind in KINDS and ended.amount_cents is None


def test_the_latest_occasion_wins_whatever_its_kind() -> None:
    paid, ended = _paid("PO00000001", 3), _ended("ACC00000002", 1)
    assert due([paid, ended], [], NOW, SHOW, GAP) == ended
    later = _paid("PO00000003", 0.5)
    assert due([ended, later, paid], [], NOW, SHOW, GAP) == later


def test_an_answered_account_is_never_asked_about_again() -> None:
    ended = _ended("ACC00000001", 1)
    assert due([ended], [_answer("ACC00000001", 1)], NOW, SHOW, 0) is None


def test_an_answer_about_a_payout_pauses_requests_about_accounts() -> None:
    ended = _ended("ACC00000002", 1)
    assert due([ended], [_answer("PO00000001", 10)], NOW, SHOW, GAP) is None


def test_the_trader_choice_beats_the_default() -> None:
    assert asked(None, True) and not asked(None, False)
    assert asked(True, False) and not asked(False, True)


# --- the policy section ------------------------------------------------------------------


def _with_reviews(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("reviews", None)
    if section is not None:
        data["reviews"] = section
    return parse_policy(data)


FULL = {"url": "", "show_days": 14, "gap_days": 90, "ask_default": True}
PAGE = "https://www.trustpilot.com/evaluate/pipridge.com"


def test_the_policy_file_asks_nobody_until_an_owner_sets_the_page() -> None:
    assert _with_reviews(None).reviews == ReviewsPolicy()
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    read = parse_policy(data).reviews
    assert read == ReviewsPolicy() and read.url == "" and not read.on and read.ask_default


def test_the_section_is_read() -> None:
    section = {**FULL, "url": PAGE, "show_days": 7, "gap_days": 0, "ask_default": False}
    read = _with_reviews(section).reviews
    assert read == ReviewsPolicy(url=PAGE, show_days=7, gap_days=0, ask_default=False)
    assert read.on


@pytest.mark.parametrize(
    "url",
    [
        PAGE,
        "https://g.page/r/pipridge/review",
        "https://www.example.co.uk/",
        "https://reviews.example.com",
    ],
)
def test_a_plain_https_page_is_taken(url: str) -> None:
    assert ReviewsPolicy(url=url).on


@pytest.mark.parametrize(
    "url",
    [
        "http://www.trustpilot.com/evaluate/pipridge.com",  # not https
        "https://www.trustpilot.com/evaluate/pipridge.com?utm_source=portal",  # a query
        "https://www.trustpilot.com/evaluate#x",  # a fragment
        "https://user:pw@example.com/review",  # credentials  # pragma: allowlist secret
        "https://localhost/review",  # no domain
        "https://example.com/a b",  # a space
        "javascript:alert(1)",
        " https://example.com/review",
        "https://example.com/" + "a" * 200,  # too long
    ],
)
def test_any_other_address_is_refused(url: str) -> None:
    with pytest.raises(PolicyError):
        ReviewsPolicy(url=url)


@pytest.mark.parametrize(
    "change",
    [
        {"show_days": 0},
        {"show_days": 61},
        {"gap_days": -1},
        {"gap_days": 366},
        {"url": 5},
        {"ask_default": "yes"},
        {"reward": "none"},  # unknown key
    ],
)
def test_a_bad_section_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_reviews({**FULL, **change})


def test_a_missing_key_is_refused() -> None:
    partial = dict(FULL)
    del partial["gap_days"]
    with pytest.raises(PolicyError):
        _with_reviews(partial)
