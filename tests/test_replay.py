"""The breach replay in the portal (D-15.60): the window around a breach, the
fills and limit figures it shows, the policy section that sets it, the API
route that adds the one minute prices, and the breach notice that offers it."""

import asyncio
import dataclasses
import tomllib
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.customers.notifications import breach_notice
from propfirm.customers.replay import (
    MINUTE_MS,
    bars_in,
    bars_request,
    breach_replay,
    last_breach,
    replay_window,
)
from propfirm.policy import (
    DEFAULT_POLICY,
    FixedPolicy,
    Policy,
    PolicyError,
    ReplayPolicy,
    load_policy,
    parse_policy,
)
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_best_day import OneLive
from tests.test_service import FakeGateway, FakeHistory

T = 1_796_949_960_000  # the breach, ms UTC (a whole minute)
M = MINUTE_MS


def opened(
    seq: int, ts: int, pid: str, symbol: str = "EUR/USD", price: int = 110_000
) -> dict[str, Any]:
    return {
        "seq": seq,
        "idx": 0,
        "type": "PositionOpened",
        "ts": ts,
        "account_id": "A",
        "position_id": pid,
        "symbol": symbol,
        "side": "buy",
        "volume": 100,
        "order_type": "market",
        "price": price,
        "price_seq": seq,
    }


def closed(
    seq: int,
    ts: int,
    pid: str,
    symbol: str = "EUR/USD",
    price: int = 109_000,
    pnl: int = -100_000,
    reason: str = "breach",
    idx: int = 1,
) -> dict[str, Any]:
    return {
        "seq": seq,
        "idx": idx,
        "type": "PositionClosed",
        "ts": ts,
        "account_id": "A",
        "position_id": pid,
        "close_id": f"{pid}-c",
        "symbol": symbol,
        "side": "buy",
        "volume": 100,
        "open_price": 110_000,
        "close_price": price,
        "pnl_cents": pnl,
        "remaining_volume": 0,
        "reason": reason,
    }


def breached(seq: int, ts: int = T, reasons: tuple[str, ...] = ("daily_loss",)) -> dict[str, Any]:
    return {
        "seq": seq,
        "idx": 0,
        "type": "AccountBreached",
        "ts": ts,
        "account_id": "A",
        "reasons": list(reasons),
        "equity_cents": 9_699_000,
        "daily_floor_cents": 9_700_000,
        "max_floor_cents": 9_400_000,
        "rsv_id": "lite-s1-v2",
    }


def day_started(seq: int, ts: int, base: int = 10_000_000) -> dict[str, Any]:
    return {
        "seq": seq,
        "idx": 0,
        "type": "DayStarted",
        "ts": ts,
        "account_id": "A",
        "base_cents": base,
        "daily_floor_cents": base - 300_000,
        "max_floor_cents": 9_400_000,
        "rsv_id": "lite-s1-v2",
    }


# --- the window --------------------------------------------------------------------------


def test_the_window_runs_from_before_to_after_the_breach() -> None:
    policy = ReplayPolicy(minutes_before=60, max_minutes=720, minutes_after=10)
    assert replay_window(T, None, policy) == (T - 60 * M, T + 10 * M)


def test_an_earlier_opening_moves_the_start_back_but_not_past_the_most() -> None:
    policy = ReplayPolicy(minutes_before=60, max_minutes=720, minutes_after=10)
    assert replay_window(T, T - 200 * M, policy) == (T - 200 * M, T + 10 * M)
    assert replay_window(T, T - 2_000 * M, policy) == (T - 720 * M, T + 10 * M)
    # a later opening never shortens it
    assert replay_window(T, T - 5 * M, policy) == (T - 60 * M, T + 10 * M)


def test_the_bars_asked_cover_the_window_by_the_minute() -> None:
    start, end = T - 60 * M + 30_000, T + 10 * M + 1
    limit, before = bars_request(start, end)
    assert before == T + 11 * M  # bars starting before the minute after the end
    assert limit == 71  # T-60m .. T+10m, one bar each
    bars = [{"time": T + i * M, "open": 1, "high": 1, "low": 1, "close": 1} for i in range(-62, 12)]
    kept = bars_in(bars, start, end)
    assert kept[0]["time"] == T - 60 * M  # the minute the start falls in
    assert kept[-1]["time"] == T + 10 * M
    assert len(kept) == limit


# --- the replay --------------------------------------------------------------------------


def test_no_replay_without_a_breach_or_when_off() -> None:
    events = [opened(1, T - M, "p1"), closed(2, T, "p1", reason="client")]
    assert breach_replay(events, ReplayPolicy()) is None
    assert breach_replay([*events, breached(3)], ReplayPolicy(on=False)) is None
    assert last_breach(events) is None


def test_the_replay_carries_the_limits_the_day_and_the_fills() -> None:
    events = [
        day_started(1, T - 600 * M, base=10_000_000),
        opened(2, T - 500 * M, "old"),  # closed long before the window
        closed(3, T - 400 * M, "old", reason="client", pnl=5_000),
        day_started(4, T - 120 * M, base=10_005_000),
        opened(5, T - 30 * M, "p1"),
        opened(6, T - 20 * M, "p2", symbol="XAU/USD", price=260_000),
        breached(7),
        closed(7, T, "p1", idx=1),
        closed(7, T, "p2", symbol="XAU/USD", price=258_000, pnl=-200_000, idx=2),
        day_started(8, T + 60 * M, base=9_699_000),  # after the breach: not its day
    ]
    found = breach_replay(events, ReplayPolicy())
    assert found is not None
    assert found["breach"] == {
        "ts": T,
        "reasons": ["daily_loss"],
        "equity_cents": 9_699_000,
        "daily_floor_cents": 9_700_000,
        "max_floor_cents": 9_400_000,
        "rsv_id": "lite-s1-v2",
    }
    assert found["day"] == {
        "ts": T - 120 * M,
        "base_cents": 10_005_000,
        "daily_floor_cents": 9_705_000,
        "max_floor_cents": 9_400_000,
    }
    assert found["window"] == {"start": T - 60 * M, "end": T + 10 * M}
    assert found["interval"] == "1m"
    assert found["symbols"] == ["EUR/USD", "XAU/USD"]
    assert [(t["fill"], t["position_id"]) for t in found["trades"]] == [
        ("open", "p1"),
        ("open", "p2"),
        ("close", "p1"),
        ("close", "p2"),
    ]
    assert found["trades"][3] == {
        "ts": T,
        "fill": "close",
        "position_id": "p2",
        "symbol": "XAU/USD",
        "side": "buy",
        "volume": 100,
        "price": 258_000,
        "pnl_cents": -200_000,
        "reason": "breach",
    }
    assert found["trades"][0]["pnl_cents"] is None and found["trades"][0]["price"] == 110_000


def test_an_older_position_closed_at_the_breach_widens_the_window() -> None:
    events = [
        opened(1, T - 300 * M, "p1"),
        opened(2, T - 250 * M, "p2"),  # still open at the breach? no: closed below
        closed(3, T - 100 * M, "p2", reason="client", pnl=1_000),  # in the wider window
        breached(4),
        closed(4, T, "p1"),
    ]
    found = breach_replay(events, ReplayPolicy())
    assert found is not None
    assert found["window"]["start"] == T - 300 * M
    # the close of p2 falls in the wider window, so its opening is listed too
    assert [(t["fill"], t["position_id"]) for t in found["trades"]] == [
        ("open", "p1"),
        ("open", "p2"),
        ("close", "p2"),
        ("close", "p1"),
    ]


def test_an_opening_older_than_the_most_is_listed_outside_the_window() -> None:
    events = [opened(1, T - 2_000 * M, "p1"), breached(2), closed(2, T, "p1")]
    found = breach_replay(events, ReplayPolicy(max_minutes=720))
    assert found is not None
    assert found["window"]["start"] == T - 720 * M
    assert [t["ts"] for t in found["trades"]] == [T - 2_000 * M, T]


def test_a_news_breach_with_no_day_recorded() -> None:
    events = [opened(1, T - M, "p1"), breached(2, reasons=("news",)), closed(2, T, "p1")]
    found = breach_replay(events, ReplayPolicy())
    assert found is not None
    assert found["day"] is None and found["breach"]["reasons"] == ["news"]


# --- the policy section ------------------------------------------------------------------


def _with_replay(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("replay", None)
    if section is not None:
        data["replay"] = section
    return parse_policy(data)


def test_the_policy_file_shows_an_hour_before_and_ten_minutes_after() -> None:
    assert load_policy().replay == ReplayPolicy(
        on=True, minutes_before=60, max_minutes=720, minutes_after=10
    )


def test_without_the_section_the_defaults_apply() -> None:
    assert _with_replay(None).replay == ReplayPolicy()


def test_the_section_is_read() -> None:
    section = {"on": False, "minutes_before": 30, "max_minutes": 900, "minutes_after": 0}
    assert _with_replay(section).replay == ReplayPolicy(False, 30, 900, 0)


GOOD = {"on": True, "minutes_before": 60, "max_minutes": 720, "minutes_after": 10}


@pytest.mark.parametrize(
    "change",
    [
        {"on": "yes"},
        {"minutes_before": 0},
        {"minutes_before": 721},  # more than max_minutes
        {"max_minutes": 0},
        {"max_minutes": 901},
        {"minutes_after": -1},
        {"minutes_after": 61},
        {"minutes_after": 1.5},
        {"download": True},  # unknown key
    ],
)
def test_a_bad_section_is_refused(change: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_replay({**GOOD, **change})


@pytest.mark.parametrize("missing", list(GOOD))
def test_every_key_is_needed(missing: str) -> None:
    with pytest.raises(PolicyError):
        _with_replay({k: v for k, v in GOOD.items() if k != missing})


def test_the_longest_window_fits_one_request_for_bars() -> None:
    # the /bars reader takes at most 1,000 bars; the longest window is 962
    policy = ReplayPolicy(minutes_before=900, max_minutes=900, minutes_after=60)
    start, end = replay_window(T + 59_999, None, policy)
    assert bars_request(start, end)[0] <= 1_000


# --- through the API ---------------------------------------------------------------------


CUSTOMERS = FakeCustomers(
    cifs={"user-1": "CIF00000001", "user-2": "CIF00000002"}, owners={"A": "CIF00000001"}
)
ACCOUNT = {"account_id": "A", "status": "breached"}


class ReplayHistory(FakeHistory):
    """The account's journal events in pages, and one minute bars."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        super().__init__()
        self.events, self.pages = events, 0

    async def account_events(
        self, account_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        self.pages += 1
        later = [e for e in self.events if e["seq"] > after_seq] if account_id == "A" else []
        return later[:limit]

    async def bars(
        self, symbol: str, interval: str, limit: int = 300, before: int | None = None
    ) -> list[dict[str, int]]:
        self.asked.append((symbol, interval, limit, before))
        assert before is not None
        first = before - limit * M
        return [
            {"time": t, "open": 5, "high": 6, "low": 4, "close": 5, "updates": 2}
            for t in range(first - 2 * M, before, M)  # two more than asked: trimmed
        ]


def get(
    url: str,
    history: FakeHistory,
    policy: Policy | None,
    user: str = "user-1",
) -> httpx.Response:
    deps = Deps(
        OneLive(ACCOUNT),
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


def test_the_route_adds_the_prices_of_the_symbols_traded() -> None:
    events = [
        opened(1, T - 30 * M, "p1"),
        opened(2, T - 20 * M, "p2", symbol="XAU/USD", price=260_000),
        breached(3),
        closed(3, T, "p1", idx=1),
        closed(3, T, "p2", symbol="XAU/USD", price=258_000, idx=2),
    ]
    history = ReplayHistory(events)
    policy = load_policy()
    response = get("/accounts/A/replay", history, policy)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    replay = response.json()["replay"]
    assert "symbols" not in replay
    digits = {i.name: i.digits for i in policy.trading.instruments}
    assert [(p["symbol"], p["digits"]) for p in replay["prices"]] == [
        ("EUR/USD", digits["EUR/USD"]),
        ("XAU/USD", digits["XAU/USD"]),
    ]
    assert history.asked == [
        ("EUR/USD", "1m", 71, T + 11 * M),
        ("XAU/USD", "1m", 71, T + 11 * M),
    ]
    bars = replay["prices"][0]["bars"]
    assert bars[0]["time"] == T - 60 * M and bars[-1]["time"] == T + 10 * M and len(bars) == 71
    assert len(replay["trades"]) == 4


def test_the_route_reads_every_page_of_the_journal() -> None:
    # the breach is on the third page of 1,000
    events = [day_started(i, T - 900 * M + i) for i in range(1, 2_500)]
    events += [opened(2_500, T - M, "p1"), breached(2_501), closed(2_501, T, "p1")]
    history = ReplayHistory(events)
    replay = get("/accounts/A/replay", history, load_policy()).json()["replay"]
    assert history.pages == 3
    assert replay["day"]["ts"] == T - 900 * M + 2_499


def test_the_route_sends_no_replay_without_a_breach_or_when_off() -> None:
    history = ReplayHistory([opened(1, T - M, "p1"), closed(2, T, "p1", reason="client")])
    assert get("/accounts/A/replay", history, load_policy()).json() == {"replay": None}
    assert history.asked == []  # no prices read for nothing
    off = dataclasses.replace(load_policy(), replay=ReplayPolicy(on=False))
    history = ReplayHistory([opened(1, T - M, "p1"), breached(2), closed(2, T, "p1")])
    assert get("/accounts/A/replay", history, off).json() == {"replay": None}
    assert history.pages == 0  # the journal is not read when off


def test_a_symbol_no_longer_listed_has_no_prices() -> None:
    events = [opened(1, T - M, "p1", symbol="ABC/USD"), breached(2), closed(2, T, "p1", "ABC/USD")]
    history = ReplayHistory(events)
    replay = get("/accounts/A/replay", history, load_policy()).json()["replay"]
    assert replay["prices"] == [{"symbol": "ABC/USD", "digits": None, "bars": []}]
    assert history.asked == []


def test_the_route_is_for_the_owner() -> None:
    history = ReplayHistory([breached(1)])
    assert get("/accounts/B/replay", history, load_policy()).status_code in (403, 404)
    other = get("/accounts/A/replay", history, load_policy(), user="user-2")
    assert other.status_code in (403, 404)


def test_the_route_needs_the_policy() -> None:
    assert get("/accounts/A/replay", ReplayHistory([]), None).status_code == 503


# --- the breach notice -------------------------------------------------------------------


def test_the_breach_notice_offers_the_replay_on_screen() -> None:
    notice = breach_notice("ada@example.com", "Ada", "ACC00000001", ("daily_loss",), T)
    assert "replay the prices, your trades" in " ".join(notice.body.split())
    assert "http" not in notice.body  # the email carries no link or prices
