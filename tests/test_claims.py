"""Claims on the public site (rule AC09; D-15.6): live figures rounded down,
evidence for typed ones, testimonials chosen by number, partners only with
permission on file."""

import pytest

from propfirm.customers.claims import verified_label
from propfirm.policy import PolicyError
from propfirm.settings.site import SiteSection, rendered, round_down_figure, round_down_money


def test_live_figures_never_overstate() -> None:
    assert [round_down_figure(n) for n in (0, 1, 99, 100, 1_234, 99_999, 1_050_000)] == [
        "",
        "1",
        "99",
        "100+",
        "1,200+",
        "99,000+",
        "1,000,000+",
    ]
    assert round_down_money(1_234_567) == "$12,000+"  # $12,345.67
    assert round_down_money(9_999) == "$99"
    assert round_down_money(99) == ""  # under a dollar: nothing to show


def stats(*items: dict[str, str]) -> SiteSection:
    return SiteSection("stats", {"heading": "In numbers"}, items)


def test_a_typed_figure_needs_evidence_a_live_one_does_not() -> None:
    stats({"label": "Traders", "value": "{traders}", "evidence": ""})
    stats({"label": "Paid out", "value": "$1M+", "evidence": "payouts ledger export, 1 Nov"})
    with pytest.raises(PolicyError, match="needs its evidence"):
        stats({"label": "Paid out", "value": "$1M+", "evidence": ""})
    with pytest.raises(PolicyError):
        stats({"label": "Traders", "value": "{visitors}", "evidence": ""})


def test_a_live_figure_with_nothing_to_count_is_not_shown() -> None:
    section = stats(
        {"label": "Traders", "value": "{traders}", "evidence": ""},
        {"label": "Paid out", "value": "{paid_out}", "evidence": ""},
        {"label": "Rating", "value": "4.8/5", "evidence": "survey of 2026"},
    )
    shown = rendered(section, {"traders": "1,200+", "paid_out": ""})
    assert shown["items"] == [
        {"label": "Traders", "value": "1,200+"},
        {"label": "Rating", "value": "4.8/5"},
    ]
    # a live token with no value at all (claims not wired) is not shown either
    assert rendered(section, {})["items"] == [{"label": "Rating", "value": "4.8/5"}]


def test_testimonials_are_chosen_by_number() -> None:
    SiteSection("testimonials", {"heading": "Traders say"}, ({"testimonial": "12"},))
    for bad in ("0", "x", "12 ", "1234567890"):
        with pytest.raises(PolicyError):
            SiteSection("testimonials", {"heading": "Traders say"}, ({"testimonial": bad},))


def test_a_partner_needs_its_permission_which_stays_private() -> None:
    item = {
        "name": "Example Broker",
        "logo": "/partners/example.svg",
        "permission": "signed letter, drive/legal/partners/example.pdf",
        "permission_date": "2026-11-20",
    }
    section = SiteSection("partners", {"heading": "Partners"}, (item,))
    assert rendered(section, {})["items"] == [
        {"name": "Example Broker", "logo": "/partners/example.svg"}
    ]
    for key, bad in (
        ("permission", ""),
        ("permission_date", "20 Nov"),
        ("permission_date", "2026-13-01"),
        ("logo", "https://elsewhere.example/logo.svg"),
    ):
        with pytest.raises(PolicyError):
            SiteSection("partners", {"heading": "Partners"}, (item | {key: bad},))


def test_the_verified_label_says_only_what_the_records_show() -> None:
    assert verified_label(False, 0) == "Verified: on a challenge"
    assert verified_label(True, 0) == "Verified: funded trader"
    assert verified_label(True, 1) == "Verified: paid out"
    assert verified_label(True, 3) == "Verified: paid out 3 times"
