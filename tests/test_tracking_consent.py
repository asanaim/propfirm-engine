"""The consent banner before the portal keeps where a visit came from (owner
decision 12 Dec 2026, "Banner, tags and codes"; D-15.58)."""

import asyncio
import dataclasses
import tomllib

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.policy import (
    DEFAULT_POLICY,
    EU_AND_UK,
    FixedPolicy,
    Policy,
    PolicyError,
    TrackingPolicy,
    load_policy,
    parse_policy,
)
from tests.auth_rig import FakeCustomers, verifier
from tests.test_settings import Engine

BASE = load_policy()


# --- the policy -------------------------------------------------------------------------


def test_the_eu_27_and_the_uk_are_asked() -> None:
    assert len(EU_AND_UK) == 28
    assert len(set(EU_AND_UK)) == 28
    assert {"DE", "FR", "IE", "GR", "GB"} <= set(EU_AND_UK)
    assert not {"CH", "NO", "US", "BD", "AE", "UK", "EL"} & set(EU_AND_UK)


def test_the_policy_file_asks_the_eu_and_uk_and_unknown_visitors() -> None:
    assert BASE.tracking == TrackingPolicy()
    assert BASE.tracking.ask_countries == frozenset(EU_AND_UK)
    assert BASE.tracking.on and BASE.tracking.ask_unknown
    assert BASE.tracking.remember_days == 180


@pytest.mark.parametrize(
    ("country", "asked"),
    [("DE", True), ("GB", True), ("IE", True), ("US", False), ("PK", False), (None, True)],
)
def test_who_is_asked(country: str | None, asked: bool) -> None:
    assert TrackingPolicy().asks(country) is asked


def test_switched_off_asks_no_one() -> None:
    off = TrackingPolicy(on=False)
    assert not off.asks("DE")
    assert not off.asks(None)


def test_an_unknown_country_can_be_left_unasked() -> None:
    assert not TrackingPolicy(ask_unknown=False).asks(None)
    assert TrackingPolicy(ask_unknown=False).asks("FR")


@pytest.mark.parametrize("bad", ["de", "DEU", "", "D1"])
def test_a_country_is_two_capital_letters(bad: str) -> None:
    with pytest.raises(PolicyError, match="ask_countries"):
        TrackingPolicy(ask_countries=frozenset({"DE", bad}))


@pytest.mark.parametrize("days", [0, 396])
def test_the_choice_is_kept_1_to_395_days(days: int) -> None:
    with pytest.raises(PolicyError, match="remember_days"):
        TrackingPolicy(remember_days=days)


def _file_with(section: str) -> str:
    """The policy file with its `[tracking]` table replaced by `section`."""
    text = DEFAULT_POLICY.read_text()
    start = text.index("[tracking]")
    end = text.index("\n[", start + 1)
    return text[:start] + section + text[end:]


def test_the_section_is_read_from_the_file() -> None:
    text = _file_with(
        '[tracking]\non = true\nask_countries = ["FR"]\nask_unknown = false\nremember_days = 30\n'
    )
    tracking = parse_policy(tomllib.loads(text)).tracking
    assert tracking == TrackingPolicy(
        ask_countries=frozenset({"FR"}), ask_unknown=False, remember_days=30
    )


def test_an_unknown_key_is_refused() -> None:
    text = _file_with(
        '[tracking]\non = true\nask_countries = ["FR"]\nask_unknown = true\n'
        "remember_days = 30\nask_all = true\n"
    )
    with pytest.raises(PolicyError, match="unknown keys"):
        parse_policy(tomllib.loads(text))


def test_a_file_without_the_section_takes_the_default() -> None:
    text = _file_with("")
    assert parse_policy(tomllib.loads(text)).tracking == TrackingPolicy()


# --- through the API --------------------------------------------------------------------


def get_tracking(
    policy: Policy | None, headers: dict[str, str], country_header: str | None = "X-Country"
) -> httpx.Response:
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=None if policy is None else FixedPolicy(policy),
        country_header=country_header,
    )

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(deps))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get("/site/tracking", headers=headers)  # signed out

    return asyncio.run(go())


def test_an_eu_visitor_is_asked() -> None:
    response = get_tracking(BASE, {"X-Country": "de"})
    assert response.status_code == 200, response.text
    assert response.json() == {"ask": True, "remember_days": 180}
    assert response.headers["cache-control"] == "no-store"


def test_a_visitor_elsewhere_is_not_asked() -> None:
    assert get_tracking(BASE, {"X-Country": "US"}).json()["ask"] is False


def test_with_no_country_the_policy_decides() -> None:
    assert get_tracking(BASE, {}).json()["ask"] is True
    assert get_tracking(BASE, {"X-Country": "not a country"}).json()["ask"] is True
    relaxed = dataclasses.replace(BASE, tracking=TrackingPolicy(ask_unknown=False))
    assert get_tracking(relaxed, {}).json()["ask"] is False


def test_without_a_trusted_proxy_the_browser_cannot_name_its_country() -> None:
    # no header is trusted, so a header the browser sends is ignored
    assert get_tracking(BASE, {"X-Country": "US"}, country_header=None).json()["ask"] is True


def test_the_switch_asks_no_one() -> None:
    off = dataclasses.replace(BASE, tracking=TrackingPolicy(on=False))
    assert get_tracking(off, {"X-Country": "FR"}).json()["ask"] is False


def test_without_a_policy_the_default_applies() -> None:
    assert get_tracking(None, {"X-Country": "FR"}).json() == {"ask": True, "remember_days": 180}
    assert get_tracking(None, {"X-Country": "US"}).json()["ask"] is False
