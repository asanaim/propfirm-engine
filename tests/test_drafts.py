"""Newsletter drafts from the records (D-15.9)."""

import datetime as dt

from propfirm.customers.drafts import market_week, news_week, unfinished, week_start
from propfirm.policy import load_policy
from propfirm.rules.calendar import DEFAULT_NEWS_DIR, load_calendars

CALENDARS = load_calendars(DEFAULT_NEWS_DIR)
SYMBOLS = [i.symbol for i in load_policy().trading.instruments]
WEEK = week_start(dt.date(2026, 12, 2))  # Monday 30 Nov 2026


def test_a_week_starts_on_monday_utc() -> None:
    assert int(dt.datetime(2026, 11, 30, tzinfo=dt.UTC).timestamp() * 1000) == WEEK
    assert week_start(dt.date(2026, 11, 30)) == WEEK
    assert week_start(dt.date(2026, 12, 6)) == WEEK  # Sunday ends it


def test_the_news_week_lists_each_release_with_its_window() -> None:
    draft = news_week(CALENDARS, {}, SYMBOLS, WEEK)
    assert draft.subject == "Restricted news, week of 30 Nov 2026"
    lines = draft.body.splitlines()
    day = lines.index("Wednesday 2 Dec")
    gdp = lines.index("  00:30 UTC  AUD  Australia GDP q/q", day)
    assert lines[gdp + 1].startswith("    AUD/") and lines[gdp + 1].endswith("00:28 to 00:32 UTC")
    assert any("Oil  Crude Oil Inventories (EIA)" in line for line in lines)
    assert "Evaluations are not restricted." in draft.body
    assert not unfinished(draft.body)  # ready to send once a person agrees


def test_a_title_from_the_risk_desk_wins() -> None:
    draft = news_week(CALENDARS, {"2026-12-02-au-gdp": "AU GDP"}, SYMBOLS, WEEK)
    assert "  00:30 UTC  AUD  AU GDP" in draft.body


def test_a_quiet_week_says_so() -> None:
    far = week_start(dt.date(2030, 1, 1))
    assert "No release is restricted this week." in news_week(CALENDARS, {}, SYMBOLS, far).body


def test_the_market_summary_is_a_skeleton_until_written() -> None:
    draft = market_week(CALENDARS, {}, SYMBOLS, WEEK)
    assert draft.subject == "The week in markets, 30 Nov 2026"
    assert unfinished(draft.body)
    assert "Wednesday 2 Dec" in draft.body and "not investment advice" in draft.body
    assert "$" not in draft.body  # no prices are passed on
