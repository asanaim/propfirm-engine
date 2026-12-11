"""Marketing messages as a channel of their own (plan section 11, line 3;
rule AC25; D-15.54): the choices, the message checks and the policy section."""

import tomllib
from types import SimpleNamespace
from typing import Any

import pytest

from propfirm.customers.marketing import (
    CHANNELS,
    EMAIL_FOOTER,
    LINKS,
    WORDING,
    WORDING_VERSION,
    MarketingRefused,
    check_message,
    wanted,
)
from propfirm.customers.notifications import NOTICE_KINDS, PUSH_ONLY, WRITTEN
from propfirm.customers.push import PAGES
from propfirm.policy import DEFAULT_POLICY, MarketingPolicy, Policy, PolicyError, parse_policy

OPT_IN = MarketingPolicy()
OPT_OUT = MarketingPolicy(notice_default=True, push_default=True)


# --- the choices -------------------------------------------------------------------------


def test_notice_and_push_are_off_until_the_trader_turns_them_on() -> None:
    # opt in, owner decision 11 Dec 2026 (D-15.55)
    assert not wanted("notice", None, OPT_IN) and not wanted("push", None, OPT_IN)
    assert wanted("notice", True, OPT_IN) and wanted("push", True, OPT_IN)
    assert not wanted("notice", False, OPT_IN) and not wanted("push", False, OPT_IN)


def test_the_defaults_are_the_operators_to_set() -> None:
    assert wanted("notice", None, OPT_OUT) and wanted("push", None, OPT_OUT)
    assert not wanted("notice", False, OPT_OUT) and not wanted("push", False, OPT_OUT)


def test_email_is_never_on_by_default_even_with_the_switch_on() -> None:
    switched = MarketingPolicy(email=True)
    assert not wanted("email", None, OPT_OUT) and not wanted("email", None, switched)
    assert wanted("email", True, switched)


def test_an_unknown_channel_is_refused() -> None:
    with pytest.raises(ValueError):
        wanted("sms", None, OPT_OUT)


def test_the_wording_is_kept_by_version() -> None:
    assert set(WORDING) == set(CHANNELS) == {"notice", "push", "email"}
    assert len(WORDING_VERSION) == 12 and int(WORDING_VERSION, 16) >= 0
    assert "turn this off" in WORDING["email"]


# --- the messages ------------------------------------------------------------------------


def test_a_finished_message_to_a_portal_page_passes() -> None:
    check_message("Two new account sizes", "The 1-Step now comes in two new sizes.", "/shop")
    assert all(link.startswith("/") and not link.startswith("//") for link in LINKS)
    assert "/profile" not in LINKS and "/payouts" not in LINKS


@pytest.mark.parametrize(
    ("title", "body", "link", "code"),
    [
        ("Hi", "The 1-Step now comes in two new sizes.", "/shop", "title"),
        ("x" * 81, "The 1-Step now comes in two new sizes.", "/shop", "title"),
        ("New sizes", "Short.", "/shop", "body"),
        ("New sizes", "y" * 601, "/shop", "body"),
        ("New sizes", "The 1-Step now comes in [[sizes]].", "/shop", "unfinished"),
        ("[[title]]", "The 1-Step now comes in two new sizes.", "/shop", "unfinished"),
        ("New sizes", "The 1-Step now comes in two new sizes.", "https://x.io", "link"),
        ("New sizes", "The 1-Step now comes in two new sizes.", "/payouts", "link"),
        ("New sizes", "Read more at https://example.com today.", "/shop", "link"),
        ("New sizes", "Read more at www.example.com today.", "/shop", "link"),
    ],
)
def test_a_message_is_refused(title: str, body: str, link: str, code: str) -> None:
    with pytest.raises(MarketingRefused) as caught:
        check_message(title, body, link)
    assert caught.value.code == code


def test_the_push_row_opens_home_and_is_never_emailed() -> None:
    assert {"marketing", "marketing_email"} <= set(NOTICE_KINDS)
    assert "marketing" in PUSH_ONLY and "marketing_email" not in PUSH_ONLY
    assert PAGES["marketing"] == "/" and "marketing_email" not in PAGES
    assert {"marketing", "marketing_email"} == WRITTEN


def test_the_email_footer_names_the_way_out() -> None:
    text = EMAIL_FOOTER.format(portal="https://portal.example")
    assert "https://portal.example/profile" in text


# --- the policy section ------------------------------------------------------------------


def _with_marketing(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("marketing", None)
    if section is not None:
        data["marketing"] = section
    return parse_policy(data)


FULL = {
    "on": True,
    "notice_default": False,
    "push_default": False,
    "email": False,
    "keep_days": 30,
}


def test_the_policy_file_holds_the_defaults_and_email_stays_off() -> None:
    assert _with_marketing(None).marketing == MarketingPolicy()
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    read = parse_policy(data).marketing
    assert read == MarketingPolicy() and read.email is False
    assert not read.notice_default and not read.push_default  # opt in (D-15.55)


def test_the_section_is_read() -> None:
    read = _with_marketing({**FULL, "push_default": True, "keep_days": 7}).marketing
    assert read == MarketingPolicy(push_default=True, keep_days=7)


@pytest.mark.parametrize(
    "change",
    [
        {"keep_days": 0},
        {"keep_days": 91},
        {"email": "no"},
        {"on": 1},
        {"sms": False},  # unknown key
    ],
)
def test_a_bad_section_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_marketing({**FULL, **change})


def test_a_missing_key_is_refused() -> None:
    partial = dict(FULL)
    del partial["email"]
    with pytest.raises(PolicyError):
        _with_marketing(partial)


def test_wanted_reads_any_section_shape() -> None:
    loose = SimpleNamespace(notice_default=False, push_default=True)
    assert not wanted("notice", None, loose) and wanted("push", None, loose)
