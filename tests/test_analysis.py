"""Trader's analysis: figures from a trader's own closed trades."""

import asyncio
from typing import Any

import httpx

from propfirm.analysis import Trade, account_result, analyse, trades_from
from propfirm.api.app import Deps, create_app
from propfirm.customers.store import AccountRecord
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_service import NOW, FakeGateway, FakeLive

DAY = 86_400_000
T0 = 1_791_000_000_000  # 2026-10-03 UTC


def opened(pid: str, ts: int, volume: int = 100, acc: str = "ACC00000001") -> dict[str, Any]:
    return {"type": "PositionOpened", "position_id": pid, "ts": ts, "volume": volume,
            "account_id": acc}  # fmt: skip


def closed(pid: str, ts: int, pnl: int, *, volume: int = 100, remaining: int = 0,
           symbol: str = "EUR/USD", acc: str = "ACC00000001",
           side: str = "buy") -> dict[str, Any]:  # fmt: skip
    return {"type": "PositionClosed", "position_id": pid, "close_id": f"{pid}-{ts}", "ts": ts,
            "pnl_cents": pnl, "volume": volume, "remaining_volume": remaining,
            "symbol": symbol, "account_id": acc, "side": side}  # fmt: skip


def fee(pid: str, cents: int) -> dict[str, Any]:
    return {"type": "CommissionCharged", "position_id": pid, "commission_cents": cents}


def test_a_trade_is_its_profit_less_its_share_of_the_commission() -> None:
    events = [
        opened("P1", T0, volume=100),
        fee("P1", 101),
        closed("P1", T0 + 60_000, 3_000, volume=30, remaining=70),
        closed("P1", T0 + 120_000, -500, volume=70, remaining=0),
    ]
    trades = trades_from(events)
    assert [t.result_cents for t in trades] == [3_000 - 30, -500 - 71]  # 101 split 30/71
    assert sum(t.result_cents for t in trades) == 3_000 - 500 - 101


def test_the_summary_follows_the_industry_definitions() -> None:
    trades = [
        Trade("A", "1", "EUR/USD", T0, T0 + 3_600_000, 100, 40_000),
        Trade("A", "2", "XAU/USD", T0, T0 + DAY, 100, -20_000),
        Trade("A", "3", "EUR/USD", T0, T0 + 2 * DAY, 100, 20_000),
        Trade("A", "4", "EUR/USD", T0, T0 + 40 * DAY, 100, -10_000),
    ]
    out = analyse(trades)
    s = out["summary"]
    assert s["trades"] == 4 and s["wins"] == 2 and s["losses"] == 2
    assert s["win_rate_percent"] == "50.00"
    assert s["net_cents"] == 30_000
    assert (s["avg_profit_cents"], s["avg_loss_cents"]) == (30_000, -15_000)
    assert s["reward_to_risk"] == "2.00"
    assert s["profit_factor"] == "2.00"  # 60,000 won / 30,000 lost
    assert s["expectancy_cents"] == 7_500
    assert s["sharpe_per_trade"] == "0.31"  # mean 7,500 / population sd 23,848.5
    assert [c["cents"] for c in out["cumulative"]] == [40_000, 20_000, 40_000, 30_000]
    assert out["symbols"] == [
        {"symbol": "EUR/USD", "trades": 3, "share_percent": "75.00", "net_cents": 50_000},
        {"symbol": "XAU/USD", "trades": 1, "share_percent": "25.00", "net_cents": -20_000},
    ]
    assert [(m["month"], m["trades"], m["net_cents"]) for m in out["months"]] == [
        ("2026-10", 3, 40_000),
        ("2026-11", 1, -10_000),
    ]
    assert out["months"][0]["avg_hold_minutes"] == 1_460  # (1 h + 24 h + 48 h) / 3 = 24 h 20 min


def test_each_month_carries_the_figures_its_charts_draw() -> None:
    # Plan 9 A line 3 (D-15.69): trades, win rate, reward to risk, expectancy
    # and average holding time per month, from that month's trades alone.
    oct_, nov = T0, T0 + 31 * DAY
    trades = [
        Trade("A", "1", "EUR/USD", oct_, oct_ + 600_000, 100, 30_000),  # 10 min
        Trade("A", "2", "EUR/USD", oct_, oct_ + 1_800_000, 100, -10_000),  # 30 min
        Trade("A", "3", "EUR/USD", oct_, oct_ + 2_700_000, 100, 20_000),  # 45 min
        Trade("A", "4", "GBP/USD", nov, nov + 60_000, 100, -5_000),  # 1 min
    ]
    months = analyse(trades)["months"]
    assert months == [
        {"month": "2026-10", "trades": 3, "wins": 2, "net_cents": 40_000,
         "win_rate_percent": "66.67", "reward_to_risk": "2.50", "expectancy_cents": 13_333,
         "avg_hold_minutes": 28},
        {"month": "2026-11", "trades": 1, "wins": 0, "net_cents": -5_000,
         "win_rate_percent": "0.00", "reward_to_risk": "0.00", "expectancy_cents": -5_000,
         "avg_hold_minutes": 1},
    ]  # fmt: skip
    # No win: the ratio is 0.00 as the summary's; the portal shows "None" for
    # it, as its tile does, read from `wins`.


def test_a_symbols_share_of_trades_is_rounded_half_even() -> None:
    # Three symbols with one trade each: 33.333... rounds to 33.33; the shares
    # are rounded each on its own, so they need not add up to 100 exactly.
    trades = [
        Trade("A", str(i), sym, T0, T0 + DAY, 1, 100)
        for i, sym in enumerate(["AUD/USD", "EUR/USD", "GBP/USD"])
    ]
    assert [s["share_percent"] for s in analyse(trades)["symbols"]] == ["33.33"] * 3
    # 1 of 8 is 12.5 exactly; 1 of 16 is 6.25; 1 of 1,600 is 0.0625 -> 0.06 (half even)
    many = [Trade("A", str(i), "EUR/USD", T0, T0 + DAY, 1, 100) for i in range(1_599)]
    many.append(Trade("A", "x", "XAU/USD", T0, T0 + DAY, 1, 100))
    shares = {s["symbol"]: s["share_percent"] for s in analyse(many)["symbols"]}
    assert shares == {"EUR/USD": "99.94", "XAU/USD": "0.06"}
    assert analyse([])["symbols"] == []


def test_no_trades_and_a_date_range() -> None:
    empty = analyse([])["summary"]
    assert empty["trades"] == 0 and empty["win_rate_percent"] is None
    assert empty["profit_factor"] is None and empty["sharpe_per_trade"] is None
    trades = [Trade("A", str(i), "EUR/USD", T0, T0 + i * DAY, 1, 100) for i in range(5)]
    assert analyse(trades, since=T0 + DAY, until=T0 + 3 * DAY)["summary"]["trades"] == 2
    assert analyse(trades, since=T0)["summary"]["profit_factor"] is None  # no losses


MIN = 60_000
HOUR = 3_600_000
# T0 is Saturday 3 Oct 2026, 04:00 UTC.


def test_the_reports_group_the_trades_by_open_side_hold_and_lots() -> None:
    # Plan 9 A line 4 (D-15.70): weekday and hour of the open, side, holding
    # time and lot size; only groups with trades, in their own order.
    mon = T0 + 2 * DAY
    trades = [
        Trade("A", "1", "EUR/USD", T0, T0 + 30_000, 5, 1_000, side="buy"),  # Sat 04h, 30 s
        Trade("A", "2", "EUR/USD", T0, T0 + 59_999, 10, -400, side="sell"),  # 59.999 s
        Trade("A", "3", "EUR/USD", mon, mon + MIN, 100, 600, side="buy"),  # Mon 04h, 1 min
        Trade(
            "A",
            "4",
            "EUR/USD",
            mon + 13 * HOUR,
            mon + 13 * HOUR + 7 * DAY,
            1_000,
            -200,
            side="sell",
        ),  # Mon 17h, exactly 7 days
    ]
    r = analyse(trades)["reports"]
    assert r["zone"] == "UTC"
    assert r["weekday"] == [
        {"weekday": 1, "trades": 2, "wins": 1, "win_rate_percent": "50.00", "net_cents": 400,
         "expectancy_cents": 200},
        {"weekday": 6, "trades": 2, "wins": 1, "win_rate_percent": "50.00", "net_cents": 600,
         "expectancy_cents": 300},
    ]  # fmt: skip
    assert [(h["hour"], h["trades"], h["net_cents"]) for h in r["hour"]] == [
        (4, 3, 1_200),
        (17, 1, -200),
    ]
    assert [(s["side"], s["trades"], s["net_cents"]) for s in r["side"]] == [
        ("buy", 2, 1_600),
        ("sell", 2, -600),
    ]
    assert [(h["from_seconds"], h["to_seconds"], h["trades"]) for h in r["hold"]] == [
        (0, 60, 2),
        (60, 900, 1),
        (604_800, None, 1),
    ]
    assert [(v["from_lots"], v["to_lots"], v["trades"]) for v in r["lots"]] == [
        (1, 10, 1),
        (10, 50, 1),
        (100, 500, 1),
        (1_000, None, 1),
    ]


def test_the_weekday_and_hour_follow_the_time_zone_asked() -> None:
    # Saturday 01:00 UTC is Friday 21:00 in New York (EDT) and Saturday 07:00
    # in Dhaka; the bands and sides do not move.
    at = T0 - 3 * HOUR
    t = [Trade("A", "1", "EUR/USD", at, at + HOUR, 100, 500, side="buy")]
    utc, ny = analyse(t)["reports"], analyse(t, zone="America/New_York")["reports"]
    dhaka = analyse(t, zone="Asia/Dhaka")["reports"]
    assert (utc["weekday"][0]["weekday"], utc["hour"][0]["hour"]) == (6, 1)
    assert (ny["weekday"][0]["weekday"], ny["hour"][0]["hour"]) == (5, 21)
    assert (dhaka["weekday"][0]["weekday"], dhaka["hour"][0]["hour"]) == (6, 7)
    assert ny["zone"] == "America/New_York"
    assert (ny["side"], ny["hold"], ny["lots"]) == (utc["side"], utc["hold"], utc["lots"])


def test_a_trade_with_no_side_is_left_out_of_the_side_report_only() -> None:
    t = [Trade("A", "1", "EUR/USD", T0, T0 + HOUR, 100, 500)]
    r = analyse(t)["reports"]
    assert r["side"] == [] and r["weekday"][0]["trades"] == 1 and r["hold"][0]["trades"] == 1
    empty = analyse([])["reports"]
    assert [empty[k] for k in ("weekday", "hour", "side", "hold", "lots")] == [[]] * 5


def test_the_side_comes_from_the_close() -> None:
    events = [opened("P1", T0), closed("P1", T0 + MIN, 100, side="sell")]
    assert [t.side for t in trades_from(events)] == ["sell"]


class History:
    def __init__(self, by_account: dict[str, list[dict[str, Any]]]) -> None:
        self.by_account = by_account

    async def account_events(
        self, account_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        rows = [{"seq": i + 1, **e} for i, e in enumerate(self.by_account.get(account_id, []))]
        return [r for r in rows if r["seq"] > after_seq][:limit]

    async def bars(
        self, symbol: str, interval: str, limit: int = 300, before: int | None = None
    ) -> list[dict[str, int]]:
        return []


def ask(url: str, user: str = "user-1", customers: FakeCustomers | None = None) -> httpx.Response:
    history = History({
        "ACC00000001": [opened("P1", T0), closed("P1", T0 + DAY, 5_000)],
        "ACC00000002": [opened("P2", T0, acc="ACC00000002"),
                        closed("P2", T0 + DAY, -1_000, acc="ACC00000002")],
        "ACC00000003": [opened("P3", T0, acc="ACC00000003"),
                        closed("P3", T0 + DAY, 99_999, acc="ACC00000003")],
    })  # fmt: skip
    customers = customers or FakeCustomers(
        cifs={"user-1": "CIF00000001", "user-2": "CIF00000002"},
        owners={"ACC00000001": "CIF00000001", "ACC00000002": "CIF00000001",
                "ACC00000003": "CIF00000002"},
    )  # fmt: skip
    deps = Deps(FakeLive(), history, FakeGateway(), verifier(), customers, clock=lambda: NOW)
    app = create_app(deps)

    async def go() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api"
        ) as c:
            return await c.get(url, headers=bearer(user, ("trader",)))

    return asyncio.run(go())


def test_a_trader_sees_their_own_accounts_only() -> None:
    mine = ask("/me/analysis").json()
    assert mine["accounts"] == ["ACC00000001", "ACC00000002"]
    assert mine["summary"]["net_cents"] == 4_000  # never the other trader's 99,999
    one = ask("/me/analysis?account=ACC00000002").json()
    assert one["summary"]["net_cents"] == -1_000
    assert ask("/me/analysis?account=ACC00000003").status_code == 404


def test_an_accounts_outcome_is_its_last_decisive_rule_event() -> None:
    def kinds(*names: str) -> list[dict[str, Any]]:
        return [{"type": n} for n in names]

    assert account_result([]) == "ongoing"
    assert account_result(kinds("DayStarted", "PositionClosed")) == "ongoing"
    assert account_result(kinds("DayStarted", "StagePassed")) == "passed"
    for end in ("AccountBreached", "AccountVoided", "AccountExpired"):
        assert account_result(kinds("DayStarted", end, "PositionClosed")) == "failed"
    assert account_result(kinds("AccountBreached", "AccountReinstated")) == "ongoing"
    assert account_result(kinds("AccountBreached", "AccountReinstated", "StagePassed")) == "passed"


class Mixed(FakeCustomers):
    """Three accounts of one trader: products and stages differ."""

    async def accounts_for(self, cif: str) -> list[AccountRecord]:
        made = {
            "ACC00000001": ("lite", "s1"),
            "ACC00000002": ("classic", "funded"),
            "ACC00000004": ("classic", "s2"),
        }
        return [
            AccountRecord(acc, cif, f"ORD-{acc}", p, f"{p}-{s}-v1", 1_000_000, 0, s)
            for acc, (p, s) in made.items()
            if self.owners.get(acc) == cif
        ]


def mixed(url: str) -> dict[str, Any]:
    customers = Mixed(
        cifs={"user-1": "CIF00000001", "user-2": "CIF00000002"},
        owners={"ACC00000001": "CIF00000001", "ACC00000002": "CIF00000001",
                "ACC00000003": "CIF00000002", "ACC00000004": "CIF00000001"},
    )  # fmt: skip
    response = ask(url, customers=customers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_the_filters_narrow_the_accounts_counted() -> None:
    # ACC1 lite s1 +5,000 ongoing; ACC2 classic funded -1,000 ongoing;
    # ACC4 classic s2, no trades and no rule events (ongoing)
    every = mixed("/me/analysis")
    assert every["accounts"] == ["ACC00000001", "ACC00000002", "ACC00000004"]
    assert every["choices"] == [
        {"acc": "ACC00000001", "product_id": "lite", "stage": "s1", "result": "ongoing"},
        {"acc": "ACC00000002", "product_id": "classic", "stage": "funded", "result": "ongoing"},
        {"acc": "ACC00000004", "product_id": "classic", "stage": "s2", "result": "ongoing"},
    ]
    assert every["summary"]["net_cents"] == 4_000
    classic = mixed("/me/analysis?product=classic")
    assert classic["accounts"] == ["ACC00000002", "ACC00000004"]
    assert classic["summary"]["net_cents"] == -1_000
    assert len(classic["choices"]) == 3  # the choices never narrow
    assert mixed("/me/analysis?stage=s1")["summary"]["net_cents"] == 5_000
    left = mixed("/me/analysis?exclude=ACC00000001&exclude=ACC00000004")
    assert left["accounts"] == ["ACC00000002"] and left["summary"]["net_cents"] == -1_000
    none = mixed("/me/analysis?result=passed")
    assert none["accounts"] == [] and none["summary"]["trades"] == 0
    assert mixed("/me/analysis?result=ongoing&product=lite")["accounts"] == ["ACC00000001"]


def test_the_outcome_filter_reads_each_accounts_journal() -> None:
    history = {
        "ACC00000001": [opened("P1", T0), closed("P1", T0 + DAY, 5_000),
                        {"type": "StagePassed", "ts": T0 + DAY}],
        "ACC00000002": [opened("P2", T0, acc="ACC00000002"),
                        closed("P2", T0 + DAY, -1_000, acc="ACC00000002"),
                        {"type": "AccountBreached", "ts": T0 + DAY}],
    }  # fmt: skip
    customers = FakeCustomers(
        cifs={"user-1": "CIF00000001"},
        owners={"ACC00000001": "CIF00000001", "ACC00000002": "CIF00000001"},
    )
    deps = Deps(FakeLive(), History(history), FakeGateway(), verifier(), customers,
                clock=lambda: NOW)  # fmt: skip
    app = create_app(deps)

    async def go(url: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api"
        ) as c:
            body: dict[str, Any] = (await c.get(url, headers=bearer("user-1", ("trader",)))).json()
            return body

    passed = asyncio.run(go("/me/analysis?result=passed"))
    assert passed["accounts"] == ["ACC00000001"] and passed["summary"]["net_cents"] == 5_000
    failed = asyncio.run(go("/me/analysis?result=failed"))
    assert failed["accounts"] == ["ACC00000002"] and failed["summary"]["net_cents"] == -1_000
    assert [c["result"] for c in failed["choices"]] == ["passed", "failed"]


def test_another_traders_account_cannot_be_named_or_left_out() -> None:
    assert ask("/me/analysis?exclude=ACC00000003").status_code == 404
    assert ask("/me/analysis?exclude=ACCOUNT").status_code == 404
    assert ask("/me/analysis?result=won").status_code == 422
    assert ask("/me/analysis?stage=s3").status_code == 422
    assert ask("/me/analysis?product=Lite%20X").status_code == 422


def test_the_time_zone_is_checked_and_used() -> None:
    body = ask("/me/analysis?tz=America/New_York").json()
    assert body["reports"]["zone"] == "America/New_York"
    assert ask("/me/analysis").json()["reports"]["zone"] == "UTC"
    # well formed but unknown here: read as UTC, and the answer says so
    assert ask("/me/analysis?tz=Mars/Olympus").json()["reports"]["zone"] == "UTC"
    for bad in ("../etc/passwd", "Europe/..", "/etc", "x" * 65, ""):
        assert ask(f"/me/analysis?tz={bad}").status_code == 422, bad
