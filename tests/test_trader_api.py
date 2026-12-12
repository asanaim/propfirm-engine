"""The read-only trader API's pure parts (plan section 10, line 6; D-15.65):
token shape and naming, the per-minute limit, what each `/v1` answer holds
(no price anywhere), paging of closed trades, and the policy section."""

import copy
import tomllib
from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from propfirm.analysis import Trade
from propfirm.api.app import create_app
from propfirm.api.routes.trader_api import (
    account_view,
    objectives_view,
    page_of,
    payout_view,
    trade_view,
)
from propfirm.customers.api_tokens import (
    DAY_MS,
    HINT_CHARS,
    SHAPE,
    Throttle,
    TokenRecord,
    TokenRefused,
    clean_name,
    digest,
    new_secret,
)
from propfirm.customers.payout_store import PayoutRecord
from propfirm.customers.store import AccountRecord
from propfirm.policy import DEFAULT_POLICY, PolicyError, TraderApiPolicy, parse_policy

T0 = 1_796_000_000_000 - 1_796_000_000_000 % 60_000  # the start of a minute


def test_a_token_is_long_random_and_kept_only_as_its_hash() -> None:
    made = {new_secret() for _ in range(50)}
    assert len(made) == 50 and all(SHAPE.fullmatch(t) for t in made)
    token = next(iter(made))
    assert len(token) == 47 and token.startswith("pip_")
    assert len(digest(token)) == 64 and digest(token) == digest(token)
    assert digest(token) != digest(token[:-1] + ("A" if token[-1] != "A" else "B"))
    assert not SHAPE.fullmatch("pip_short") and not SHAPE.fullmatch("eyJ" + token[3:])


def test_a_name_is_trimmed_and_limited() -> None:
    assert clean_name("  my\t  bot ") == "my bot"
    assert clean_name("x" * 40) == "x" * 40
    for bad in ("", "   ", "x" * 41, "bad\x00name"):
        with pytest.raises(TokenRefused) as refused:
            clean_name(bad)
        assert refused.value.code == "bad_name"


def test_a_tokens_view_never_holds_the_token_and_reads_its_state() -> None:
    record = TokenRecord(
        "TOK00000001", "CIF00000001", "bot", "pip_abcd", T0, T0 + DAY_MS, None, None, None
    )
    view = record.view(T0)
    assert set(view) == {
        "tok",
        "name",
        "hint",
        "created_at",
        "expires_at",
        "revoked_at",
        "last_used_day",
        "state",
    }
    assert len(view["hint"]) == HINT_CHARS
    assert record.state(T0) == "active"
    assert record.state(T0 + DAY_MS) == "expired"  # the expiry instant is past
    revoked = replace(record, revoked_at=T0 + 1, revoked_by="trader")
    assert revoked.state(T0 + 2) == "revoked" and revoked.state(T0 + DAY_MS) == "revoked"


def test_the_throttle_allows_per_minute_and_then_says_how_long_to_wait() -> None:
    throttle = Throttle()
    assert [throttle.allow("TOK1", T0 + i, 3) for i in range(3)] == [0, 0, 0]
    assert throttle.allow("TOK1", T0 + 20_500, 3) == 40  # 39.5 s left, rounded up
    assert throttle.allow("TOK1", T0 + 59_999, 3) == 1
    assert throttle.allow("TOK2", T0 + 10, 3) == 0  # each token has its own count
    assert throttle.allow("TOK1", T0 + 60_000, 3) == 0  # a new minute
    refused_twice = Throttle()
    assert refused_twice.allow("TOK1", T0, 1) == 0
    assert refused_twice.allow("TOK1", T0 + 1, 1) > 0
    assert refused_twice.allow("TOK1", T0 + 2, 1) > 0  # a refusal is not counted twice
    assert refused_twice.allow("TOK1", T0 + 60_000, 1) == 0


LIVE: dict[str, Any] = {
    "status": "active",
    "rsv_id": "lite-s1-v3",
    "balance_cents": 1_010_000,
    "equity_cents": 1_005_000,
    "initial_balance_cents": 1_000_000,
    "target_balance_cents": 1_100_000,
    "daily_loss_limit_cents": 50_000,
    "daily_floor_cents": 960_000,
    "max_loss_limit_cents": 100_000,
    "max_floor_cents": 900_000,
    "next_reset_ts": T0 + DAY_MS,
    "next_daily_floor_cents": 959_500,
    "trading_days": 2,
    "consistency_ok": True,
    "engine_ts": T0,
    "positions": [{"open_price": 110_000, "current_price": 110_050}],
    "rules": {
        "stage": "s1",
        "target_basis": "balance",
        "max_loss_kind": "static",
        "min_trading_days": 4,
        "consistency_percent": None,
    },
}


def test_objectives_show_room_and_what_is_left_without_positions_or_prices() -> None:
    view = objectives_view("ACC00000001", LIVE)
    assert view["profit_target"] == {
        "target_balance_cents": 1_100_000,
        "basis": "balance",
        "left_cents": 90_000,
    }
    assert view["daily_loss"]["room_cents"] == 45_000
    assert view["max_loss"]["room_cents"] == 105_000
    assert view["trading_days"] == {"done": 2, "required": 4}
    assert "positions" not in view and "price" not in str(view)
    on_equity = {**LIVE, "rules": {**LIVE["rules"], "target_basis": "equity"}}
    assert objectives_view("ACC00000001", on_equity)["profit_target"]["left_cents"] == 95_000
    met = {**LIVE, "balance_cents": 1_200_000}
    assert objectives_view("ACC00000001", met)["profit_target"]["left_cents"] == 0
    funded = {**LIVE, "target_balance_cents": None}
    assert objectives_view("ACC00000001", funded)["profit_target"] is None


def test_an_account_a_trade_and_a_payout_carry_no_price_or_private_reference() -> None:
    account = AccountRecord(
        "ACC00000001", "CIF00000001", "ORD00000001", "lite", "lite-s1-v3", 1_000_000, T0, "s1"
    )
    assert account_view(account, None)["status"] is None
    assert account_view(account, LIVE)["status"] == "active"
    assert "cif" not in account_view(account, LIVE) and "ord" not in account_view(account, LIVE)
    trade = Trade("ACC00000001", "POS1", "EUR/USD", T0, T0 + 5_000, 10, 1_234, "client")
    assert trade_view(trade) == {
        "position_id": "POS1",
        "symbol": "EUR/USD",
        "opened_at": T0,
        "closed_at": T0 + 5_000,
        "volume": 10,
        "result_cents": 1_234,
        "reason": "client",
    }
    payout = PayoutRecord(
        "PO00000001",
        "ACC00000001",
        "CIF00000001",
        "ORD00000001",
        "WAL00000001",
        T0,
        10_000,
        10_000,
        "paid",
        2,
        T0,
        T0 + 1,
        "provider-ref",
        None,
        "usdt-trc20",
        100,
    )
    view = payout_view(payout)
    assert (view["net_cents"], view["charge_cents"], view["status"]) == (9_900, 100, "paid")
    for private in ("wal", "provider_ref", "approvals", "method_id", "cif", "ord"):
        assert private not in view


def test_trades_page_in_closing_order_within_the_window() -> None:
    trades = [Trade("A", f"P{i}", "EUR/USD", T0, T0 + i, 1, i) for i in range(10)]
    assert page_of(trades, 0, None, 0, 4) == (trades[:4], 4)
    assert page_of(trades, 0, None, 8, 4) == (trades[8:], None)
    assert page_of(trades, T0 + 3, T0 + 6, 0, 10) == (trades[3:6], None)
    assert page_of(trades, T0 + 3, T0 + 6, 2, 2) == (trades[5:6], None)
    assert page_of(trades, T0 + 100, None, 0, 5) == ([], None)


def test_the_policy_section_and_its_limits() -> None:
    with DEFAULT_POLICY.open("rb") as f:
        data = tomllib.load(f)
    assert parse_policy(data).trader_api == TraderApiPolicy()
    changed = copy.deepcopy(data)
    changed["trader_api"] = {"on": False, "max_tokens": 2, "days": 30, "per_minute": 10}
    assert parse_policy(changed).trader_api == TraderApiPolicy(False, 2, 30, 10)
    for key, value in (("max_tokens", 21), ("days", 366), ("per_minute", 601), ("days", 0)):
        wrong = copy.deepcopy(data)
        wrong["trader_api"][key] = value
        with pytest.raises(PolicyError, match="trader_api"):
            parse_policy(wrong)
    unknown = copy.deepcopy(data)
    unknown["trader_api"]["write"] = True
    with pytest.raises(PolicyError):
        parse_policy(unknown)


def test_v1_reads_are_published_and_refuse_a_request_without_a_token() -> None:
    client = TestClient(create_app())
    published = client.get("/v1/openapi.json").json()
    for path in (
        "/v1/accounts",
        "/v1/accounts/{acc}",
        "/v1/accounts/{acc}/trades",
        "/v1/accounts/{acc}/payouts",
    ):
        assert set(published["paths"][path]) == {"get"}, path  # reads only
    assert "/me/api-tokens" in published["paths"]
    assert "pip_" in published["info"]["description"]
