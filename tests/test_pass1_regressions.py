"""Regressions from the first external audit pass (Dec 2026), unit level:
D01 portal tokens on shared read endpoints, D04 scenario prices, D05 the
audit shipper and a replaced log, D10 add-ons switched off. Database paths
are in tests/integration/test_pass1_regressions.py."""

import asyncio
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.audit.chain import GENESIS, AuditRecord, link
from propfirm.customers.exposure import MIN_FACTOR, moved_by, sigma_bp, symbol_scenarios
from propfirm.journal.anchor import FileAnchorStore
from propfirm.settings.offering import Offering
from propfirm.settings.overlay import SettingChange, apply_changes
from propfirm.settings.service import Settings
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_app_binding import CLIENTS, wrong_app
from tests.test_audit import T0, FakeStore, ListSink, auditor, chain
from tests.test_settings import BASE, Engine, MemoryAcceptances, MemoryRecords

# --- D01: a trader's portal token reads the trader's own account ------------------------


def get(url: str, roles: tuple[str, ...], azp: str | None) -> httpx.Response:
    settings = Settings(BASE, MemoryRecords(), Engine(), acceptances=MemoryAcceptances())
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(cifs={"u1": "CIF00000001"}, owners={"ACC00000001": "CIF00000001"}),
        policy=settings,
        settings=settings,
        clock=lambda: T0,
        app_clients=CLIENTS,
    )

    async def go() -> httpx.Response:
        # past the access check the rig has no live view: a 500 there is fine
        transport = httpx.ASGITransport(app=create_app(deps), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get(url, headers=bearer("u1", roles, azp=azp))

    return asyncio.run(go())


READS = [
    "/accounts/ACC00000001",
    "/accounts/ACC00000001/payouts",
    "/accounts/ACC00000001/history",
    "/inputs/1-0",
]


@pytest.mark.parametrize("url", READS)
def test_a_portal_token_is_read_as_a_trader_not_refused(url: str) -> None:
    assert not wrong_app(get(url, ("trader",), "portal"))


@pytest.mark.parametrize("url", READS)
def test_a_token_from_neither_app_is_still_refused(url: str) -> None:
    assert wrong_app(get(url, ("trader",), "someone-else"))


def test_another_traders_account_stays_unknown() -> None:
    assert get("/accounts/ACC00000002", ("trader",), "portal").status_code == 404


# --- D04: a scenario never takes a price to zero or below ------------------------------


def test_a_three_sigma_fall_is_floored_above_zero() -> None:
    sigma = sigma_bp([100, 150, 100])
    assert sigma == 5893  # a 33.34 % daily sigma or more makes -3 sd below -100 %
    down = next(s for s in symbol_scenarios("BTC/USD", sigma, 1000) if s.name.endswith("-3 sd"))
    move = down.moves["BTC/USD"]
    assert 1 + move < 0 and moved_by(move) == MIN_FACTOR > 0


@pytest.mark.parametrize(
    ("move", "factor"),
    [
        (Fraction(-1), MIN_FACTOR),  # a stress or bloc setting of 10000 bp: no zero rate
        (Fraction(-2), MIN_FACTOR),
        (Fraction(-9_999, 10_000), MIN_FACTOR),
        (Fraction(-1, 2), Fraction(1, 2)),
        (Fraction(3), Fraction(4)),
    ],
)
def test_moved_by(move: Fraction, factor: Fraction) -> None:
    assert moved_by(move) == factor


# --- D05: a replaced log is never shipped to the SIEM ----------------------------------


def forged(rows: list[AuditRecord]) -> list[AuditRecord]:
    """A different, internally consistent log."""
    out, prev = [], GENESIS
    for r in rows:
        e = replace(r.event, ip="")
        h = link(prev, r.seq, e)
        out.append(AuditRecord(r.seq, e, prev, h))
        prev = h
    return out


def test_a_replaced_log_sends_only_the_alert(tmp_path: Path) -> None:
    store = FakeStore(chain(4))
    anchors = FileAnchorStore(tmp_path / "anchors.jsonl")
    now = [T0]
    asyncio.run(auditor(store, anchors, [], now).run_once())  # anchors record 4
    store.rows = forged(store.rows)
    sink = ListSink()
    status = asyncio.run(auditor(store, anchors, [sink], now).run_once())  # after a restart
    assert status.broken_seq == 4 and status.verified_seq == 0
    assert [r.event.action for r in sink.got] == ["audit.chain_broken"]


def test_a_replaced_log_while_running_ships_nothing_new(tmp_path: Path) -> None:
    store = FakeStore(chain(2))
    anchors = FileAnchorStore(tmp_path / "anchors.jsonl")
    now = [T0]
    sink = ListSink()
    a = auditor(store, anchors, [sink], now)
    asyncio.run(a.run_once())  # verified, anchored and shipped to 2
    longer = chain(5)
    store.rows = longer[:2] + forged(longer)[2:]  # 3..5 forged on top of a good 1..2
    asyncio.run(a.run_once())
    assert [r.seq for r in sink.got if r.event.action != "audit.chain_broken"] == [1, 2]


def test_an_unreadable_anchor_store_still_ships_the_checked_records(tmp_path: Path) -> None:
    store = FakeStore(chain(3))
    anchors = FileAnchorStore(tmp_path / "anchors.jsonl")
    (tmp_path / "anchors.jsonl").mkdir()  # cannot be read as a file: an outage
    sink = ListSink()
    status = asyncio.run(auditor(store, anchors, [sink], [T0]).run_once())
    # an outage, reported, not a break (audit M10, D-15.131)
    assert status.broken_seq is None and status.verified_seq == 3
    assert status.anchor_error is not None and "unreadable" in status.anchor_error
    assert [r.seq for r in sink.got] == [1, 2, 3]


# --- D10: switched-off add-ons survive a retired product -------------------------------


def test_add_ons_stay_off_when_a_switched_off_product_is_retired() -> None:
    addon = next(o.id for o in BASE.addons.offers)
    change = SettingChange(
        id=1,
        setting=Offering(frozenset({"retired-product"}), frozenset(), frozenset({addon})),
        author="admin-a",
        author_email=None,
        reason="add-on off",
        ts=1,
    )
    assert addon in apply_changes(BASE, [change]).addons.off
