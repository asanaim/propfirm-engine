"""Which ways traders sign in: email, Google, Apple (rule AC26, D-15.44).

An admin switches each on or off, a second admin or owner approves (AC00),
at least one stays on, and the API refuses a portal sign-in made a way
that is switched off. The Office is not affected.
"""

import asyncio
import json
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.policy import PolicyError
from propfirm.settings.overlay import SettingChange, from_json, sign_in_in_force, to_json
from propfirm.settings.service import Settings
from propfirm.settings.sign_in import METHODS, SignIn, method_of
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_app_binding import CLIENTS
from tests.test_settings import (
    BASE,
    OWNERS,
    T0,
    Engine,
    MemoryAcceptances,
    MemoryProposals,
    MemoryRecords,
    _approve,
    api,
)

# --- the setting -------------------------------------------------------------------------


def test_all_three_ways_are_on_until_an_admin_changes_them() -> None:
    assert METHODS == ("email", "google", "apple")
    assert SignIn().on == frozenset(METHODS)
    assert sign_in_in_force([]) == SignIn()


def test_at_least_one_way_stays_on_and_only_known_ways_are_taken() -> None:
    with pytest.raises(PolicyError, match="at least one"):
        SignIn(frozenset())
    with pytest.raises(PolicyError, match="unknown"):
        SignIn(frozenset({"email", "github"}))
    with pytest.raises(PolicyError):
        SignIn({"email"})  # type: ignore[arg-type]
    with pytest.raises(PolicyError, match="twice"):
        from_json("sign_in", {"on": ["email", "email"]})
    with pytest.raises(PolicyError):
        from_json("sign_in", {"on": "email"})
    with pytest.raises(PolicyError):
        from_json("sign_in", {"on": [{"x": 1}]})


def test_the_setting_round_trips_in_the_offices_order() -> None:
    setting = SignIn(frozenset({"apple", "email"}))
    kind, value = to_json(setting)
    assert (kind, value) == ("sign_in", {"on": ["email", "apple"]})
    assert from_json(kind, json.loads(json.dumps(value))) == setting


def test_a_token_without_an_outside_sign_in_counts_as_email() -> None:
    only_google = SignIn(frozenset({"google"}))
    assert method_of(None) == "email"
    assert not only_google.allows(None)
    assert only_google.allows("google")
    assert not only_google.allows("apple")
    assert not SignIn().allows("github")  # an outside sign-in nobody set up


def test_the_latest_approved_change_is_in_force() -> None:
    first = SettingChange(1, SignIn(frozenset({"email"})), "a", None, "x", T0)
    second = SettingChange(2, SignIn(frozenset({"email", "apple"})), "a", None, "x", T0)
    assert sign_in_in_force([second, first]).on == frozenset({"email", "apple"})


# --- the Office's switch -----------------------------------------------------------------


def _staffed() -> dict[str, Any]:
    records = MemoryRecords()
    return {"records": records, "proposals": MemoryProposals(records), "tiers": OWNERS}


def _switch(kw: dict[str, Any], on: list[str]) -> None:
    put = api("PUT", "/admin/sign-in", {"on": on, "reason": "x"}, user="admin-1", **kw)
    assert put.status_code == 200, put.text
    _approve(kw, put.json()["proposal"]["id"])


def test_a_way_changes_only_once_a_second_person_approves() -> None:
    kw = _staffed()
    listed = api("GET", "/admin/sign-in", **kw)
    assert listed.status_code == 200, listed.text
    assert listed.json() == {
        "methods": [{"id": m, "on": True} for m in ("email", "google", "apple")]
    }
    put = api("PUT", "/admin/sign-in", {"on": ["email", "google"], "reason": "no Apple yet"},
              user="admin-1", **kw)  # fmt: skip
    assert put.status_code == 200, put.text
    status = api("GET", "/site/status", signed_in=False, **kw).json()
    assert status["sign_in"] == ["email", "google", "apple"]  # not yet approved
    pid = put.json()["proposal"]["id"]
    own = api("POST", f"/admin/settings/proposals/{pid}/approve", {"reason": "x"},
              user="admin-1", **kw)  # fmt: skip
    assert own.json()["detail"]["code"] == "four_eyes"
    _approve(kw, pid)
    assert api("GET", "/site/status", signed_in=False, **kw).json()["sign_in"] == [
        "email",
        "google",
    ]
    methods = api("GET", "/admin/sign-in", **kw).json()["methods"]
    assert [m["on"] for m in methods] == [True, True, False]


def test_switching_every_way_off_or_an_unknown_way_is_refused() -> None:
    kw = _staffed()
    for on in ([], ["github"], ["email", "email"]):
        refused = api("PUT", "/admin/sign-in", {"on": on, "reason": "x"}, user="admin-1", **kw)
        assert refused.status_code == 422, (on, refused.text)
    trader = api("PUT", "/admin/sign-in", {"on": ["email"], "reason": "x"}, roles=("trader",),
                 user="t-1", **kw)  # fmt: skip
    assert trader.status_code in (401, 403)


# --- the API holds the switch ------------------------------------------------------------


def _get(kw: dict[str, Any], azp: str, idp: str | None, roles: tuple[str, ...]) -> httpx.Response:
    records = kw["records"]
    settings = Settings(BASE, records, Engine(), proposals=kw["proposals"],
                        acceptances=MemoryAcceptances())  # fmt: skip
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=settings,
        settings=settings,
        clock=lambda: T0,
        app_clients=CLIENTS,
    )

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(deps), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get(
                "/accounts/ACC00000001", headers=bearer("u1", roles, azp=azp, idp=idp)
            )

    return asyncio.run(go())


def code(response: httpx.Response) -> str | None:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return None
    return detail.get("code") if isinstance(detail, dict) else None


def test_a_portal_sign_in_made_a_way_switched_off_is_refused() -> None:
    kw = _staffed()
    assert code(_get(kw, "portal", None, ("trader",))) != "sign_in_method_off"
    _switch(kw, ["google", "apple"])  # email off
    refused = _get(kw, "portal", None, ("trader",))
    assert (refused.status_code, code(refused)) == (403, "sign_in_method_off")
    assert refused.json()["detail"]["method"] == "email"
    assert code(_get(kw, "portal", "google", ("trader",))) != "sign_in_method_off"
    assert code(_get(kw, "portal", "github", ("trader",))) == "sign_in_method_off"
    _switch(kw, ["email"])  # Apple and Google off
    assert code(_get(kw, "portal", "apple", ("trader",))) == "sign_in_method_off"
    assert code(_get(kw, "portal", None, ("trader",))) != "sign_in_method_off"


def test_the_office_is_not_affected_by_the_traders_switch() -> None:
    kw = _staffed()
    _switch(kw, ["google"])  # email off for traders
    office = _get(kw, "backoffice", None, ("staff",))
    assert code(office) != "sign_in_method_off"
