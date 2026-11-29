"""The weekly account statement (D-15.10): the week, and each account's lines."""

import datetime as dt

from propfirm.customers.statements import account_lines, period_end, period_text, signed


def ms(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    when = dt.datetime(year, month, day, hour, minute, tzinfo=dt.UTC)
    return int(when.timestamp() * 1000)


END = ms(2026, 11, 28)  # Saturday 00:00 UTC
DAY = 86_400_000


def test_the_week_ends_on_saturday_utc() -> None:
    assert period_end(ms(2026, 11, 28)) == END
    assert period_end(ms(2026, 11, 29, 9)) == END  # Sunday
    assert period_end(ms(2026, 12, 4, 23, 59)) == END  # Friday night
    assert period_end(ms(2026, 12, 5)) == ms(2026, 12, 5)
    assert period_text(END) == "21 Nov to 27 Nov 2026"
    assert [signed(5), signed(0), signed(-5)] == ["+$0.05", "$0.00", "-$0.05"]


VIEW = {
    "status": "active",
    "balance_cents": 1_041_250,
    "equity_cents": 1_040_000,
    "daily_floor_cents": 970_000,
    "max_floor_cents": 900_000,
    "target_balance_cents": 1_100_000,
    "trading_days": 9,
    "consistency_ok": True,
    # a day before the week, three in it (17:00 New York starts), one after
    "day_pnl": [
        [END - 8 * DAY, 99_999],
        [END - 6 * DAY, 30_000],
        [END - 5 * DAY, -5_000],
        [END - 2 * DAY, 20_000],
        [END + DAY, 77_777],
    ],
}
RECORD = {"acc": "ACC00000002", "product_id": "lite", "size_cents": 1_000_000, "stage": "s1"}


def test_an_account_in_a_week() -> None:
    assert account_lines(RECORD, VIEW, END) == [
        "ACC00000002  Lite $10,000, Stage 1",
        "  Balance $10,412.50, equity $10,400.00",
        "  This week: +$450.00 over 3 trading days",
        "  Best day: 60% of the week's profit",
        "  Room to the daily loss floor $700.00, to the maximum $1,400.00",
        "  Profit target: $587.50 to go",
        "  Trading days so far: 9",
    ]


def test_a_quiet_or_losing_week_and_the_rules() -> None:
    quiet = VIEW | {"day_pnl": [], "target_balance_cents": None, "consistency_ok": False}
    lines = account_lines(RECORD | {"stage": "funded"}, quiet | {"status": "passed"}, END)
    assert lines[0] == "ACC00000002  Lite $10,000, Funded (passed, in review)"
    assert "  This week: $0.00 over 0 trading days" in lines
    assert not any("Best day" in x or "target" in x for x in lines)
    assert lines[-1].startswith("  Consistency rule: not met yet")
    losing = VIEW | {"day_pnl": [[END - DAY, -1_000]], "balance_cents": 1_200_000}
    lines = account_lines(RECORD, losing, END)
    assert "  This week: -$10.00 over 1 trading day" in lines
    assert "  Profit target reached" in lines and not any("Best day" in x for x in lines)
