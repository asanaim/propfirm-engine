"""Early warnings before a breach (build plan section 10, line 4; D-15.48):
the share of each loss limit used, the level reached, the policy section
that sets the levels, and the API's account views that carry them."""

import asyncio
import dataclasses
import json
import tomllib
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.customers.loss_warnings import (
    level_reached,
    loss_warnings,
    used_percent_down,
    with_warnings,
)
from propfirm.policy import (
    DEFAULT_POLICY,
    FixedPolicy,
    Policy,
    PolicyError,
    WarningsPolicy,
    load_policy,
    parse_policy,
)
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_service import FakeGateway, FakeHistory

LEVELS = (50, 75, 90)


def live(equity: int, *, status: str = "active") -> dict[str, Any]:
    """A 100K account: daily limit 5,000 (floor 95,000), maximum 10,000
    (floor 90,000), in cents."""
    return {
        "account_id": "A",
        "status": status,
        "equity_cents": equity,
        "daily_floor_cents": 9_500_000,
        "daily_loss_limit_cents": 500_000,
        "max_floor_cents": 9_000_000,
        "max_loss_limit_cents": 1_000_000,
    }


# --- the share used and the level --------------------------------------------------------


def test_the_share_used_is_rounded_down() -> None:
    # limit 5,000; floor 95,000
    assert used_percent_down(10_000_000, 9_500_000, 500_000) == 0  # at the day's start
    assert used_percent_down(10_100_000, 9_500_000, 500_000) == 0  # in profit
    assert used_percent_down(9_750_000, 9_500_000, 500_000) == 50
    assert used_percent_down(9_625_001, 9_500_000, 500_000) == 74  # 74.9998 %: down
    assert used_percent_down(9_500_000, 9_500_000, 500_000) == 100  # at the floor
    assert used_percent_down(9_400_000, 9_500_000, 500_000) == 100  # past it
    assert used_percent_down(1, 0, 0) == 0  # no limit


def test_a_level_is_reached_by_the_exact_share() -> None:
    assert level_reached(10_000_000, 9_500_000, 500_000, LEVELS) is None
    assert level_reached(9_750_001, 9_500_000, 500_000, LEVELS) is None  # 49.9998 %
    assert level_reached(9_750_000, 9_500_000, 500_000, LEVELS) == 50
    assert level_reached(9_625_001, 9_500_000, 500_000, LEVELS) == 50
    assert level_reached(9_625_000, 9_500_000, 500_000, LEVELS) == 75
    assert level_reached(9_550_000, 9_500_000, 500_000, LEVELS) == 90
    assert level_reached(9_400_000, 9_500_000, 500_000, LEVELS) == 90  # past the floor
    assert level_reached(9_500_000, 9_500_000, 0, LEVELS) is None
    # a shown percent never sits below the level it warns of
    for equity in range(9_500_000, 10_000_001, 997):
        level = level_reached(equity, 9_500_000, 500_000, LEVELS)
        if level is not None:
            assert used_percent_down(equity, 9_500_000, 500_000) >= level


def test_the_view_covers_both_limits() -> None:
    # equity 96,000: 4,000 of the daily 5,000 used (80 %), 4,000 of 10,000 (40 %)
    assert loss_warnings(live(9_600_000), WarningsPolicy()) == {
        "levels": [50, 75, 90],
        "daily": {"used_percent": 80, "level": 75},
        "max": {"used_percent": 40, "level": None},
    }
    # equity 93,000: the day's limit is gone (a new day started lower), 70 % of the maximum
    deep = {**live(9_300_000), "daily_floor_cents": 8_800_000}
    found = loss_warnings(deep, WarningsPolicy())
    assert found is not None and found["max"] == {"used_percent": 70, "level": 50}
    calm = loss_warnings(live(10_000_000), WarningsPolicy())
    assert calm is not None
    assert calm["daily"] == {"used_percent": 0, "level": None}


def test_a_trailing_floor_counts_from_where_it_stands() -> None:
    # Instant: the maximum floor follows the high point, 104,000 - 10,000
    account = {**live(10_000_000), "max_floor_cents": 9_400_000}
    found = loss_warnings(account, WarningsPolicy())
    assert found is not None and found["max"] == {"used_percent": 40, "level": None}


def test_no_warning_on_an_account_whose_limits_no_longer_apply() -> None:
    for status in ("breached", "passed", "voided", "expired"):
        found = loss_warnings(live(9_500_000, status=status), WarningsPolicy())
        assert found is not None
        assert found["daily"] == {"used_percent": 100, "level": None}
        assert found["max"]["level"] is None


def test_off_or_without_the_figures_there_is_no_view() -> None:
    assert loss_warnings(live(9_600_000), WarningsPolicy(on=False)) is None
    assert loss_warnings({"account_id": "A", "status": "active"}, WarningsPolicy()) is None
    assert loss_warnings({**live(9_600_000), "equity_cents": True}, WarningsPolicy()) is None
    assert loss_warnings({**live(9_600_000), "max_floor_cents": None}, WarningsPolicy()) is None
    no_status = {k: v for k, v in live(1).items() if k != "status"}
    assert loss_warnings(no_status, WarningsPolicy()) is None


def test_levels_of_the_policy_are_used() -> None:
    found = loss_warnings(live(9_600_000), WarningsPolicy(levels=(30, 85)))
    assert found is not None
    assert found["levels"] == [30, 85]
    assert (found["daily"]["level"], found["max"]["level"]) == (30, 30)


def test_the_cached_account_is_left_as_it_is() -> None:
    account = live(9_600_000)
    out = with_warnings(account, WarningsPolicy())
    assert "loss_warnings" not in account and out["loss_warnings"]["daily"]["level"] == 75
    assert {k: v for k, v in out.items() if k != "loss_warnings"} == account


# --- the policy section ------------------------------------------------------------------


def _with_warnings(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("warnings", None)
    if section is not None:
        data["warnings"] = section
    return parse_policy(data)


def test_the_policy_file_warns_at_50_75_and_90() -> None:
    assert load_policy().warnings == WarningsPolicy(on=True, levels=(50, 75, 90))


def test_without_the_section_the_defaults_apply() -> None:
    assert _with_warnings(None).warnings == WarningsPolicy()


def test_the_section_is_read() -> None:
    assert _with_warnings({"on": False, "levels": [80]}).warnings == WarningsPolicy(
        on=False, levels=(80,)
    )


@pytest.mark.parametrize(
    "section",
    [
        {"on": True},  # levels missing
        {"levels": [50]},  # on missing
        {"on": True, "levels": []},
        {"on": True, "levels": [10, 20, 30, 40, 50, 60]},  # more than five
        {"on": True, "levels": [0, 50]},
        {"on": True, "levels": [50, 100]},  # 100 is the breach itself
        {"on": True, "levels": [75, 50]},  # not rising
        {"on": True, "levels": [50, 50]},
        {"on": True, "levels": [50.5]},
        {"on": "yes", "levels": [50]},
        {"on": True, "levels": [50], "email": True},  # unknown key
    ],
)
def test_a_bad_section_is_refused(section: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_warnings(section)


# --- through the API ----------------------------------------------------------------------


CUSTOMERS = FakeCustomers(cifs={"user-1": "CIF00000001"}, owners={"A": "CIF00000001"})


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


def get(url: str, account: dict[str, Any], policy: Policy | None) -> httpx.Response:
    deps = Deps(
        OneLive(account),
        FakeHistory(),
        FakeGateway(),
        verifier(),
        CUSTOMERS,
        policy=None if policy is None else FixedPolicy(policy),
        stream_poll_s=0.01,
        stream_max_s=0.05,
    )

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(deps))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get(url, headers=bearer("user-1", ("trader",)))

    return asyncio.run(go())


def test_the_account_carries_its_warnings() -> None:
    policy = load_policy()
    found = get("/accounts/A", live(9_600_000), policy).json()
    assert found["equity_cents"] == 9_600_000
    assert found["loss_warnings"]["daily"] == {"used_percent": 80, "level": 75}
    off = dataclasses.replace(policy, warnings=WarningsPolicy(on=False))
    assert get("/accounts/A", live(9_600_000), off).json()["loss_warnings"] is None
    # no policy loaded: the default levels, since they only shape a notice
    assert get("/accounts/A", live(9_600_000), None).json()["loss_warnings"]["levels"] == [
        50,
        75,
        90,
    ]


def test_the_stream_carries_them_too() -> None:
    response = get("/accounts/A/stream", live(9_550_000), load_policy())
    blocks = [b for b in response.text.strip().split("\n\n") if b.startswith("event: account")]
    data = json.loads(blocks[0].split("data: ", 1)[1])
    assert data["loss_warnings"]["daily"] == {"used_percent": 90, "level": 90}
    assert data["loss_warnings"]["max"] == {"used_percent": 45, "level": None}
