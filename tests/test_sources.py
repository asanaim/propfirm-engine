"""Where an order came from (build plan section 11, line 1; D-15.52): the
cleaning of link tags and hosts, the channel rules, the report's order and
the policy section."""

import tomllib
from typing import Any

import pytest

from propfirm.customers.sources import (
    CHANNELS,
    Landing,
    OrderSource,
    SourceLine,
    classify,
    host,
    host_matches,
    landing,
    month_span,
    sorted_lines,
    tag,
)
from propfirm.policy import DEFAULT_POLICY, Policy, PolicyError, SourcesPolicy, parse_policy

RULES = SourcesPolicy()


# --- cleaning ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("google", "google"),
        ("  Google ", "google"),
        ("Black Friday", "black_friday"),
        ("black  friday\t2026", "black_friday_2026"),
        ("spring-sale.v2+eu", "spring-sale.v2+eu"),
        ("a" * 64, "a" * 64),
        ("a" * 65, None),
        ("", None),
        ("   ", None),
        ("_lead", None),
        ("<script>", None),
        ("ünicode", None),
        ("a/b", None),
        (None, None),
    ],
)
def test_a_tag_is_kept_lower_case_or_dropped(given: str | None, kept: str | None) -> None:
    assert tag(given) == kept


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("www.google.co.uk", "google.co.uk"),
        ("WWW.Facebook.COM.", "facebook.com"),
        ("t.co", "t.co"),
        ("localhost", "localhost"),
        ("...", None),
        ("not a host", None),
        ("-bad.com", None),
        ("bad-.com", None),
        ("a..b", None),
        ("https://google.com", None),
        ("google.com:443", None),
        ("a" * 64 + ".com", None),
        ("", None),
        (None, None),
    ],
)
def test_a_host_is_kept_lower_case_or_dropped(given: str | None, kept: str | None) -> None:
    assert host(given) == kept


def test_a_landing_cleans_every_value() -> None:
    assert landing(" Newsletter", "EMAIL", "Dec Sale", "www.Example.org") == Landing(
        "newsletter", "email", "dec_sale", "example.org"
    )
    assert landing("<b>", None, "x" * 100, "?") == Landing()


@pytest.mark.parametrize(
    ("name", "entry", "matches"),
    [
        ("facebook.com", "facebook.com", True),
        ("m.facebook.com", "facebook.com", True),
        ("notfacebook.com", "facebook.com", False),
        ("facebook.com.evil.io", "facebook.com", False),
        ("google.co.uk", "google", True),
        ("news.google.com", "google", True),
        ("googleads.example", "google", False),
        ("t.co", "t.co", True),
        ("bit.co", "t.co", False),
    ],
)
def test_host_entries_match_domains_or_labels(name: str, entry: str, matches: bool) -> None:
    assert host_matches(name, entry) is matches


# --- the channel ------------------------------------------------------------------------


def channel(seen: Landing | None, partner: str | None = None) -> str:
    return classify(RULES, seen, partner).channel


def test_a_referred_customer_is_always_the_partners() -> None:
    seen = Landing("google", "cpc", "bf", "google.com")
    assert classify(RULES, seen, "AB23CD45") == OrderSource(
        "partner", "AB23CD45", "google", "cpc", "bf", "google.com"
    )
    assert channel(None, "AB23CD45") == "partner"


@pytest.mark.parametrize(
    ("seen", "expected"),
    [
        (Landing(medium="cpc"), "paid"),
        (Landing(medium="display", referrer_host="facebook.com"), "paid"),  # medium first
        (Landing(medium="newsletter"), "email"),
        (Landing(medium="social"), "social"),
        (Landing(referrer_host="google.de"), "search"),
        (Landing(referrer_host="duckduckgo.com"), "search"),
        (Landing(referrer_host="l.instagram.com"), "social"),
        (Landing(referrer_host="t.co"), "social"),
        (Landing(source="podcast"), "other"),
        (Landing(medium="affiliate"), "other"),
        (Landing(campaign="winter"), "other"),
        (Landing(referrer_host="forexforum.example"), "other"),
        (Landing(), "direct"),
        (None, "direct"),
    ],
)
def test_the_first_rule_that_applies_names_the_channel(seen: Landing | None, expected: str) -> None:
    assert channel(seen) == expected
    assert expected in CHANNELS


def test_the_channel_follows_the_policy_lists() -> None:
    rules = SourcesPolicy(paid_mediums=("ads",), search_hosts=("ecosia.org",))
    assert classify(rules, Landing(medium="cpc"), None).channel == "other"
    assert classify(rules, Landing(medium="ads"), None).channel == "paid"
    assert classify(rules, Landing(referrer_host="ecosia.com"), None).channel == "other"
    assert classify(rules, Landing(referrer_host="ecosia.org"), None).channel == "search"
    assert classify(rules, Landing(referrer_host="de.ecosia.org"), None).channel == "search"


# --- the report -------------------------------------------------------------------------


def test_month_span_is_whole_utc_months() -> None:
    assert month_span("2026-12", "2026-12") == (1_796_083_200_000, 1_798_761_600_000)
    start, end = month_span("2026-11", "2027-01")
    assert (start, end) == (1_793_491_200_000, 1_801_440_000_000)
    assert month_span("2028-02", "2028-02")[1] - month_span("2028-02", "2028-02")[0] == (
        29 * 86_400_000
    )
    with pytest.raises(ValueError, match="before"):
        month_span("2026-02", "2026-01")


def test_the_report_reads_most_paid_first_and_the_same_every_time() -> None:
    def line(ch: str, partner: str | None, placed: int, paid: int, cents: int) -> SourceLine:
        return SourceLine(ch, partner, None, None, placed, paid, cents)

    lines = [
        line("direct", None, 3, 0, 0),
        line("partner", "BBBBBBBB", 2, 1, 8_900),
        line("search", None, 5, 2, 17_800),
        line("partner", "AAAAAAAA", 2, 1, 8_900),
        line("email", None, 1, 0, 0),
    ]
    assert [(x.channel, x.partner) for x in sorted_lines(lines)] == [
        ("search", None),
        ("partner", "AAAAAAAA"),
        ("partner", "BBBBBBBB"),
        ("direct", None),
        ("email", None),
    ]
    assert sorted_lines(list(reversed(lines))) == sorted_lines(lines)


# --- the policy section -----------------------------------------------------------------


def _with_sources(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("sources", None)
    if section is not None:
        data["sources"] = section
    return parse_policy(data)


FULL = {
    "paid_mediums": ["cpc"],
    "email_mediums": ["email"],
    "social_mediums": ["social"],
    "search_hosts": ["google"],
    "social_hosts": ["x.com"],
}


def test_the_policy_file_holds_the_defaults() -> None:
    assert _with_sources(None).sources == SourcesPolicy()
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    assert parse_policy(data).sources == SourcesPolicy()


def test_the_section_is_read() -> None:
    assert _with_sources(FULL).sources == SourcesPolicy(
        ("cpc",), ("email",), ("social",), ("google",), ("x.com",)
    )
    assert _with_sources({**FULL, "paid_mediums": []}).sources.paid_mediums == ()


@pytest.mark.parametrize(
    "change",
    [
        {"paid_mediums": ["CPC"]},
        {"paid_mediums": ["paid ads"]},
        {"email_mediums": ["cpc"]},  # also paid
        {"paid_mediums": ["cpc", "cpc"]},
        {"search_hosts": ["Google"]},
        {"search_hosts": ["https://google.com"]},
        {"social_hosts": ["google"]},  # also search
        {"search_hosts": "google"},
        {"search_hosts": [1]},
        {"partner_hosts": ["x.com"]},  # unknown key
    ],
)
def test_a_bad_section_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_sources({**FULL, **change})


def test_a_missing_key_is_refused() -> None:
    partial = dict(FULL)
    del partial["social_hosts"]
    with pytest.raises(PolicyError):
        _with_sources(partial)
