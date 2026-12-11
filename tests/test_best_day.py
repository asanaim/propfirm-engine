"""The best day rule meter (build plan section 10, line 5; D-15.49): the
best day's share of the profit the consistency rule reads, the days and the
symbols that carry it, the policy section that sets it, and the API route."""

import asyncio
import dataclasses
import tomllib
from fractions import Fraction
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.customers.best_day import (
    best_day_meter,
    is_met,
    period_days,
    share_percent_up,
    symbol_pnl,
)
from propfirm.policy import (
    DEFAULT_POLICY,
    BestDayPolicy,
    FixedPolicy,
    Policy,
    PolicyError,
    load_policy,
    parse_policy,
)
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_service import FakeGateway, FakeHistory

DAY = 86_400_000
D1, D2, D3, D4 = (1_796_940_000_000 + i * DAY for i in range(4))  # 17:00 New York starts


def rules(percent: str | None = "50", *, at_pass: bool = True) -> dict[str, Any]:
    return {"stage": "s1", "consistency_percent": percent, "consistency_at_pass": at_pass}


def live(
    day_pnl: list[list[int]],
    *,
    percent: str | None = "50",
    at_pass: bool = True,
    target: int | None = 10_600_000,
    paid: list[int] | None = None,
) -> dict[str, Any]:
    return {
        "account_id": "A",
        "rules": rules(percent, at_pass=at_pass),
        "target_balance_cents": target,
        "day_pnl": day_pnl,
        "payout_day_pnl": paid,
    }


def closed(seq: int, symbol: str, pnl: int) -> dict[str, Any]:
    return {"seq": seq, "idx": 0, "type": "PositionClosed", "symbol": symbol, "pnl_cents": pnl}


def commission(seq: int, symbol: str, cents: int) -> dict[str, Any]:
    return {
        "seq": seq,
        "idx": 1,
        "type": "CommissionCharged",
        "symbol": symbol,
        "commission_cents": cents,
    }


def swap(seq: int, symbol: str, cents: int) -> dict[str, Any]:
    return {"seq": seq, "idx": 0, "type": "SwapCharged", "symbol": symbol, "swap_cents": cents}


def payout(seq: int) -> dict[str, Any]:
    return {"seq": seq, "idx": 0, "type": "PayoutDebited", "amount_cents": 1}


# --- the share, the rule and the period ----------------------------------------------------


def test_a_share_is_rounded_up_to_a_whole_percent() -> None:
    assert share_percent_up(1, 3) == 34  # 33.33 %: up
    assert share_percent_up(1, 2) == 50
    assert share_percent_up(500_001, 1_000_000) == 51  # 50.0001 %: up, past the limit
    assert share_percent_up(1_000_000, 1_000_000) == 100
    assert share_percent_up(0, 100) is None  # no share of nothing
    assert share_percent_up(5, 0) is None
    assert share_percent_up(5, -10) is None  # a share of a loss means nothing
    assert share_percent_up(-5, 10) is None


def test_the_rule_is_judged_on_the_exact_share() -> None:
    half = Fraction(1, 2)
    assert is_met(500_000, 1_000_000, half)
    assert not is_met(500_001, 1_000_000, half)
    assert not is_met(0, 0, half)  # a profit is needed
    assert not is_met(-5, -10, half)


@pytest.mark.parametrize("total", [1, 2, 3, 7, 99, 100, 101, 1_000_001])
def test_the_share_shown_is_at_the_limit_exactly_when_the_rule_is_met(total: int) -> None:
    # rounding up never shows a day under the limit that breaks the rule
    for best in range(1, min(total, 2_000) + 1):
        shown = share_percent_up(best, total)
        assert shown is not None
        assert (shown <= 50) == is_met(best, total, Fraction(1, 2))


def test_the_period_is_every_day_or_from_the_payout() -> None:
    days = [[D3, 300], [D1, 100], [D2, 200]]
    assert period_days(days, None) == [(D1, 100), (D2, 200), (D3, 300)]
    # paid on D2 after 150 of its 200: the day keeps only the 50 after it
    assert period_days(days, [D2, 150]) == [(D2, 50), (D3, 300)]


def test_symbols_add_closes_less_commission_and_swaps_after_the_last_payout() -> None:
    events = [
        closed(1, "EUR/USD", 9_000),  # before the payout
        payout(2),
        commission(3, "EUR/USD", 50),
        closed(4, "EUR/USD", 1_000),
        swap(5, "XAU/USD", 30),
        closed(6, "XAU/USD", 2_000),
        {"seq": 7, "idx": 0, "type": "PositionOpened", "symbol": "GBP/USD"},
        closed(8, "GBP/USD", -400),
    ]
    assert symbol_pnl(events) == {"EUR/USD": 950, "XAU/USD": 1_970, "GBP/USD": -400}
    assert symbol_pnl(events[:1]) == {"EUR/USD": 9_000}  # no payout: all of it
    # the journal order counts, not the order they came in
    assert symbol_pnl(list(reversed(events))) == symbol_pnl(events)


def test_malformed_events_are_left_out() -> None:
    events = [
        closed(1, "EUR/USD", 100),
        {"seq": 2, "idx": 0, "type": "PositionClosed", "symbol": "EUR/USD", "pnl_cents": True},
        {"seq": 3, "idx": 0, "type": "PositionClosed", "pnl_cents": 5},
        {"seq": 4, "idx": 0, "type": "PositionClosed", "symbol": "EUR/USD", "pnl_cents": 1.5},
    ]
    assert symbol_pnl(events) == {"EUR/USD": 100}


# --- the meter -------------------------------------------------------------------------------


def test_an_evaluation_meter() -> None:
    account = live([[D1, 100_000], [D2, 250_000], [D3, -50_000]])
    events = [
        closed(1, "EUR/USD", 100_000),
        closed(2, "XAU/USD", 200_000),
        closed(3, "EUR/USD", 50_000),
        closed(4, "EUR/USD", -50_000),
    ]
    meter = best_day_meter(account, events, BestDayPolicy())
    assert meter == {
        "limit_percent": "50",
        "applies": "pass",
        "since_day": D1,
        "total_cents": 300_000,
        "best_day": D2,
        "best_cents": 250_000,
        "best_share_percent": 84,  # 83.33 %: up
        "met": False,
        "trading_days": 3,
        "days": [
            {"day": D2, "cents": 250_000, "share_percent": 84},
            {"day": D1, "cents": 100_000, "share_percent": 34},
            {"day": D3, "cents": -50_000, "share_percent": None},
        ],
        "symbols": [
            {"symbol": "XAU/USD", "cents": 200_000, "share_percent": 67},
            {"symbol": "EUR/USD", "cents": 100_000, "share_percent": 34},
        ],
    }
    # the days and the symbols add up to the profit the rule reads
    assert meter is not None
    assert sum(r["cents"] for r in meter["days"]) == meter["total_cents"]
    assert sum(r["cents"] for r in meter["symbols"]) == meter["total_cents"]


def test_met_when_the_best_day_is_at_most_the_limit() -> None:
    meter = best_day_meter(live([[D1, 100], [D2, 100]]), [], BestDayPolicy())
    assert meter is not None
    assert meter["met"] and meter["best_share_percent"] == 50
    assert meter["best_day"] == D1  # a tie: the earlier day


def test_a_funded_meter_reads_the_period_since_the_payout() -> None:
    account = live(
        [[D1, 900_000], [D2, 300_000], [D3, 100_000], [D4, 200_000]],
        at_pass=False,
        target=None,
        paid=[D2, 250_000],
    )
    events = [
        closed(1, "EUR/USD", 900_000),
        closed(2, "EUR/USD", 250_000),
        payout(3),
        closed(4, "EUR/USD", 50_000),
        closed(5, "GBP/USD", 100_000),
        closed(6, "XAU/USD", 200_000),
    ]
    meter = best_day_meter(account, events, BestDayPolicy())
    assert meter is not None
    assert meter["applies"] == "payout"
    assert meter["since_day"] == D2
    assert meter["total_cents"] == 350_000  # 50,000 after the payout on D2, then D3 and D4
    assert meter["best_day"] == D4 and meter["best_share_percent"] == 58  # 57.14 %: up
    assert not meter["met"]
    assert [r["day"] for r in meter["days"]] == [D4, D3, D2]
    assert meter["symbols"][0] == {"symbol": "XAU/USD", "cents": 200_000, "share_percent": 58}
    assert sum(r["cents"] for r in meter["symbols"]) == meter["total_cents"]


def test_a_funded_account_before_its_first_payout_reads_every_day() -> None:
    account = live([[D1, 100], [D2, 300]], at_pass=False, target=None)
    meter = best_day_meter(account, [], BestDayPolicy())
    assert meter is not None
    assert meter["applies"] == "payout" and meter["total_cents"] == 400


def test_a_stage_where_the_rule_is_not_needed_to_pass() -> None:
    meter = best_day_meter(live([[D1, 100]], at_pass=False), [], BestDayPolicy())
    assert meter is not None and meter["applies"] == "none"


def test_no_trading_yet() -> None:
    meter = best_day_meter(live([]), [closed(1, "EUR/USD", 5)], BestDayPolicy())
    assert meter is not None
    assert meter["total_cents"] == 0 and meter["best_day"] is None
    assert meter["best_share_percent"] is None and not meter["met"]
    assert meter["days"] == [] and meter["symbols"] == [] and meter["since_day"] is None


def test_the_lists_are_cut_to_the_policy_rows() -> None:
    days = [[D1 + i * DAY, 100 + i] for i in range(8)]
    events = [closed(i, f"S{i}", 100 + i) for i in range(8)]
    meter = best_day_meter(live(days), events, BestDayPolicy(rows=3))
    assert meter is not None
    assert [r["cents"] for r in meter["days"]] == [107, 106, 105]
    assert [r["symbol"] for r in meter["symbols"]] == ["S7", "S6", "S5"]
    assert meter["trading_days"] == 8


@pytest.mark.parametrize(
    "account",
    [
        live([[D1, 100]], percent=None),  # no consistency rule (2 Step)
        live([[D1, 100]], percent=""),
        {"account_id": "A"},  # an older engine: no figures
        {**live([[D1, 100]]), "day_pnl": None},
        {**live([[D1, 100]]), "day_pnl": [[D1, 1.5]]},
        {**live([[D1, 100]]), "day_pnl": [[D1, True]]},
        {**live([[D1, 100]]), "payout_day_pnl": [D1]},
        {**live([[D1, 100]]), "rules": {"consistency_percent": "half"}},
    ],
)
def test_no_meter_without_the_rule_or_the_figures(account: dict[str, Any]) -> None:
    assert best_day_meter(account, [], BestDayPolicy()) is None


def test_no_meter_when_switched_off() -> None:
    assert best_day_meter(live([[D1, 100]]), [], BestDayPolicy(on=False)) is None


# --- the policy section ----------------------------------------------------------------------


def _with_best_day(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("best_day", None)
    if section is not None:
        data["best_day"] = section
    return parse_policy(data)


def test_the_policy_file_shows_five_rows() -> None:
    assert load_policy().best_day == BestDayPolicy(on=True, rows=5)


def test_without_the_section_the_defaults_apply() -> None:
    assert _with_best_day(None).best_day == BestDayPolicy()


def test_the_section_is_read() -> None:
    assert _with_best_day({"on": False, "rows": 20}).best_day == BestDayPolicy(on=False, rows=20)


@pytest.mark.parametrize(
    "section",
    [
        {"on": True},  # rows missing
        {"rows": 5},  # on missing
        {"on": True, "rows": 0},
        {"on": True, "rows": 21},
        {"on": True, "rows": 5.0},
        {"on": True, "rows": True},
        {"on": "yes", "rows": 5},
        {"on": True, "rows": 5, "email": True},  # unknown key
    ],
)
def test_a_bad_section_is_refused(section: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_best_day(section)


# --- through the API ----------------------------------------------------------------------


CUSTOMERS = FakeCustomers(
    cifs={"user-1": "CIF00000001", "user-2": "CIF00000002"}, owners={"A": "CIF00000001"}
)


class OneLive:
    def __init__(self, account: dict[str, Any]) -> None:
        self._account = account

    async def head(self) -> dict[str, Any] | None:
        return {"seq": 1}

    async def account(self, account_id: str) -> dict[str, Any] | None:
        return self._account if account_id == "A" else None

    async def quotes(self) -> dict[str, dict[str, Any]]:
        return {}

    async def news(self) -> list[dict[str, Any]]:
        return []


class EventHistory(FakeHistory):
    """The account's journal events, served in pages after a sequence."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        super().__init__()
        self.events, self.pages = events, 0

    async def account_events(
        self, account_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        self.pages += 1
        later = [e for e in self.events if e["seq"] > after_seq] if account_id == "A" else []
        return later[:limit]


def get(
    url: str,
    account: dict[str, Any],
    history: FakeHistory,
    policy: Policy | None,
    user: str = "user-1",
) -> httpx.Response:
    deps = Deps(
        OneLive(account),
        history,
        FakeGateway(),
        verifier(),
        CUSTOMERS,
        policy=None if policy is None else FixedPolicy(policy),
    )

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(deps))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get(url, headers=bearer(user, ("trader",)))

    return asyncio.run(go())


def test_the_route_reads_every_page_of_the_journal() -> None:
    # 2,500 closes of 1 cent on two symbols: three pages of 1,000
    events = [closed(i, "EUR/USD" if i % 2 else "XAU/USD", 1) for i in range(1, 2_501)]
    history = EventHistory(events)
    account = live([[D1, 1_000], [D2, 1_500]])
    response = get("/accounts/A/best-day", account, history, load_policy())
    assert response.status_code == 200
    meter = response.json()["meter"]
    assert history.pages == 3
    assert meter["best_share_percent"] == 60 and not meter["met"]
    assert meter["symbols"] == [
        {"symbol": "EUR/USD", "cents": 1_250, "share_percent": 50},
        {"symbol": "XAU/USD", "cents": 1_250, "share_percent": 50},
    ]


def test_the_route_sends_no_meter_without_the_rule_or_when_off() -> None:
    history = EventHistory([])
    no_rule = live([[D1, 100]], percent=None)
    assert get("/accounts/A/best-day", no_rule, history, load_policy()).json() == {"meter": None}
    assert history.pages == 0  # the journal is not read for nothing
    off = dataclasses.replace(load_policy(), best_day=BestDayPolicy(on=False))
    assert get("/accounts/A/best-day", live([[D1, 100]]), history, off).json() == {"meter": None}
    # no policy loaded: the defaults, since the meter only shapes a view
    found = get("/accounts/A/best-day", live([[D1, 100]]), history, None).json()["meter"]
    assert found["met"] is False and found["best_share_percent"] == 100


def test_the_route_is_for_the_owner() -> None:
    history = EventHistory([])
    account = live([[D1, 100]])
    assert get("/accounts/B/best-day", account, history, load_policy()).status_code in (403, 404)
    other = get("/accounts/A/best-day", account, history, load_policy(), user="user-2")
    assert other.status_code in (403, 404)
