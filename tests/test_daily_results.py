"""The account page's statistics and daily results (build plan section 9,
part A, line 1; D-15.67): the statistics tiles, one row per trading day for
the summary table and the month calendar, and the API route."""

from typing import Any

from propfirm.analysis import Trade
from propfirm.customers.daily_results import (
    account_results,
    closing_date,
    daily_rows,
    statistics,
)
from tests.test_best_day import EventHistory, get

HOUR = 3_600_000
DAY = 86_400_000
D1 = 1_796_940_000_000  # Thursday 10 Dec 2026, 17:00 New York (22:00 UTC)
D2, D3 = D1 + DAY, D1 + 2 * DAY


def opened(seq: int, pid: str, ts: int, volume: int, acc: str = "A") -> dict[str, Any]:
    return {
        "seq": seq,
        "type": "PositionOpened",
        "account_id": acc,
        "position_id": pid,
        "ts": ts,
        "volume": volume,
    }


def commission(seq: int, pid: str, cents: int) -> dict[str, Any]:
    return {"seq": seq, "type": "CommissionCharged", "position_id": pid, "commission_cents": cents}


def closed(
    seq: int, pid: str, ts: int, volume: int, pnl: int, remaining: int = 0, acc: str = "A"
) -> dict[str, Any]:
    return {
        "seq": seq,
        "type": "PositionClosed",
        "account_id": acc,
        "position_id": pid,
        "symbol": "EUR/USD",
        "ts": ts,
        "volume": volume,
        "remaining_volume": remaining,
        "pnl_cents": pnl,
        "reason": "client",
    }


def trade(closed_at: int, result: int, volume: int = 100) -> Trade:
    return Trade(
        "A", f"P{closed_at}{result}", "EUR/USD", closed_at - HOUR, closed_at, volume, result
    )


# --- the day's name ---------------------------------------------------------------------------


def test_a_day_is_named_by_the_new_york_date_it_closes_on() -> None:
    assert closing_date(D1) == "2026-12-11"  # Thursday 17:00 to Friday 17:00
    assert closing_date(D2) == "2026-12-12"


def test_the_name_holds_across_the_clock_changes() -> None:
    # 31 Oct 2026 17:00 New York (summer time, 21:00 UTC) to 1 Nov 17:00 (winter)
    assert closing_date(1_793_480_400_000) == "2026-11-01"
    # 7 Mar 2026 17:00 New York (winter time, 22:00 UTC) to 8 Mar 17:00 (summer)
    assert closing_date(1_772_920_800_000) == "2026-03-08"


# --- the statistics ---------------------------------------------------------------------------


def test_the_statistics_add_the_lots_to_the_analysis_summary() -> None:
    stats = statistics([trade(D1 + HOUR, 3_000, 150), trade(D1 + 2 * HOUR, -1_000, 50)])
    assert stats["trades"] == 2 and stats["wins"] == 1 and stats["losses"] == 1
    assert stats["win_rate_percent"] == "50.00"
    assert stats["net_cents"] == 2_000
    assert stats["reward_to_risk"] == "3.00"
    assert stats["lots"] == 200  # hundredths: 2 lots


def test_no_trades() -> None:
    stats = statistics([])
    assert stats["trades"] == 0 and stats["lots"] == 0 and stats["win_rate_percent"] is None


# --- the days ---------------------------------------------------------------------------------


def test_closes_are_counted_in_the_trading_day_they_fall_in() -> None:
    # 16:59 New York is the day before the reset; 17:00 the next day
    before = D2 - 60_000
    rows = daily_rows([trade(D1 + HOUR, 500), trade(before, -200), trade(D2, 700)], {})
    assert [(r["day"], r["trades"]) for r in rows] == [(D1, 2), (D2, 1)]
    assert rows[0] == {
        "day": D1,
        "date": "2026-12-11",
        "trades": 2,
        "wins": 1,
        "losses": 1,
        "lots": 200,
        "result_cents": 300,  # no daily figure: the closes' results
    }


def test_the_result_is_the_engines_daily_figure() -> None:
    # the engine's figure also holds the swaps and the commissions of opens
    rows = daily_rows([trade(D1 + HOUR, 500)], {D1: 450, D3: -80})
    assert [(r["date"], r["trades"], r["result_cents"]) for r in rows] == [
        ("2026-12-11", 1, 450),
        ("2026-12-13", 0, -80),  # a swap or an open's commission, no close
    ]


def test_same_inputs_same_rows() -> None:
    trades = [trade(D1 + HOUR * i, 100 * i - 300) for i in range(1, 30)]
    assert daily_rows(trades, {D1: 1}) == daily_rows(list(reversed(trades)), {D1: 1})


# --- from the journal and the live view -------------------------------------------------------


def events() -> list[dict[str, Any]]:
    return [
        opened(1, "P1", D1 + HOUR, 200),
        commission(2, "P1", 700),
        closed(3, "P1", D1 + 2 * HOUR, 100, 2_000, remaining=100),
        closed(4, "P1", D2 + HOUR, 100, -500),
        opened(5, "Q1", D2 + HOUR, 50, acc="B"),
        closed(6, "Q1", D2 + 2 * HOUR, 50, 9_999, acc="B"),
    ]


def test_an_account_from_its_events_and_daily_figures() -> None:
    found = account_results({"account_id": "A", "day_pnl": [[D1, 1_300], [D2, -850]]}, events())
    # the commission is split over the two closes by volume: 350 each
    assert found["stats"]["trades"] == 2
    assert found["stats"]["net_cents"] == 2_000 - 350 + (-500 - 350)
    assert found["stats"]["lots"] == 200
    assert [(r["date"], r["trades"], r["lots"], r["result_cents"]) for r in found["days"]] == [
        ("2026-12-11", 1, 100, 1_300),
        ("2026-12-12", 1, 100, -850),
    ]


def test_malformed_daily_figures_are_left_out() -> None:
    account = {"account_id": "A", "day_pnl": [[D1, "x"], [D2], "bad", [True, 5], [D2, -850]]}
    found = account_results(account, events())
    assert [r["result_cents"] for r in found["days"]] == [2_000 - 350, -850]
    assert account_results({"account_id": "A", "day_pnl": None}, [])["days"] == []


# --- through the API --------------------------------------------------------------------------


def test_the_route_reads_every_page_of_the_journal() -> None:
    many = [closed(i, f"P{i}", D1 + i * 1_000, 1, 1) for i in range(1, 2_501)]
    history = EventHistory(many)
    response = get("/accounts/A/days", {"account_id": "A", "day_pnl": [[D1, 2_500]]}, history, None)
    assert response.status_code == 200
    body = response.json()
    assert history.pages == 3
    assert body["stats"]["trades"] == 2_500 and body["stats"]["lots"] == 2_500
    assert body["days"] == [
        {
            "day": D1,
            "date": "2026-12-11",
            "trades": 2_500,
            "wins": 2_500,
            "losses": 0,
            "lots": 2_500,
            "result_cents": 2_500,
        }
    ]


def test_the_route_is_for_the_owner() -> None:
    history = EventHistory([])
    account = {"account_id": "A", "day_pnl": []}
    assert get("/accounts/B/days", account, history, None).status_code in (403, 404)
    assert get("/accounts/A/days", account, history, None, user="user-2").status_code in (403, 404)
