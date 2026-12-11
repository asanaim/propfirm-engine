"""The public proof page (build plan step 6; D-15.45): payout times read
from the records and rounded against the firm, the rule versions in force,
the policy section that switches it, and the page's public address."""

import asyncio
import dataclasses
import tomllib
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.customers.proof import (
    HOUR_MS,
    PaidPayout,
    PayoutTimes,
    hours_up,
    payout_list,
    payout_times,
    public_tx,
    rule_versions,
)
from propfirm.policy import (
    DEFAULT_POLICY,
    FixedPolicy,
    Policy,
    PolicyError,
    ProofPolicy,
    load_policy,
    parse_policy,
)
from propfirm.seo import PAGES, body_html, public, sitemap_xml
from propfirm.settings.site import PUBLIC_PATH
from tests.auth_rig import FakeCustomers, verifier
from tests.test_settings import Engine

BASE = load_policy()
T0 = 1_790_000_000_000
DAY_MS = 86_400_000


# --- times ----------------------------------------------------------------------------


def test_hours_are_rounded_up() -> None:
    assert [hours_up(ms) for ms in (0, 1, HOUR_MS, HOUR_MS + 1, 25 * HOUR_MS)] == [0, 1, 1, 2, 25]
    with pytest.raises(ValueError, match="never negative"):
        hours_up(-1)


def test_no_time_from_too_few_payouts() -> None:
    assert payout_times([HOUR_MS] * 4, min_payouts=5) is None
    assert payout_times([], min_payouts=1) is None
    assert payout_times([HOUR_MS] * 5, min_payouts=5) == PayoutTimes(5, 1, 1)


def test_the_middle_of_an_even_count_is_the_slower_one() -> None:
    # 1, 2, 3 and 10 hours: an average of the middle two would say 2.5
    took = [10 * HOUR_MS, 2 * HOUR_MS, HOUR_MS, 3 * HOUR_MS]
    assert payout_times(took, min_payouts=1) == PayoutTimes(4, 3, 10)
    # an odd count: the middle one; a part hour counts as a whole one
    assert payout_times([HOUR_MS, 5 * HOUR_MS + 1, 9 * HOUR_MS], 1) == PayoutTimes(3, 6, 9)


def test_each_product_lists_the_rule_version_of_each_stage() -> None:
    listed = rule_versions(BASE)
    assert [p["product"] for p in listed] == [p.id for p in BASE.products]
    first = BASE.products[0]
    assert listed[0]["name"] == first.name
    assert listed[0]["stages"] == [
        {"stage": r.stage.value, "rsv_id": r.rsv_id} for r in first.rule_sets
    ]


# --- the payout list (D-15.46) ---------------------------------------------------------

TRON_TX = "a" * 63 + "F"
EVM_TX = "0x" + "0123456789abcdef" * 4


def test_only_a_chain_hash_is_published() -> None:
    assert public_tx(TRON_TX) == TRON_TX
    assert public_tx(EVM_TX) == EVM_TX
    assert public_tx(f" {TRON_TX}\n") == TRON_TX  # as typed by staff
    for ref in (None, "", "t1", "sandbox-tx-x", TRON_TX[:-1], TRON_TX + "0", "0x" + TRON_TX[:63]):
        assert public_tx(ref) is None
    assert public_tx("g" * 64) is None  # not hex
    assert public_tx(f"{TRON_TX} <script>") is None


def test_a_row_names_the_trader_by_first_name_and_initial_only() -> None:
    paid = [
        PaidPayout(T0, "Ada Byron Lovelace", 123_456, "USDT", "TRC20", TRON_TX),
        PaidPayout(T0 - 1, "Grace", 5_000, "USDT", "ERC20", "staff note"),
    ]
    assert payout_list(paid) == [
        {
            "paid_at": T0,
            "name": "Ada L.",
            "amount_cents": 123_456,
            "currency": "USDT",
            "network": "TRC20",
            "tx": TRON_TX,
        },
        {
            "paid_at": T0 - 1,
            "name": "Grace",
            "amount_cents": 5_000,
            "currency": "USDT",
            "network": "ERC20",
            "tx": None,
        },
    ]
    assert payout_list([]) == []


# --- the policy section ---------------------------------------------------------------


def test_the_policy_file_publishes_the_page() -> None:
    assert BASE.proof == ProofPolicy(
        on=True, window_days=90, min_payouts=5, show_reserve=True, list_size=20, report_months=12
    )


def _with_proof(proof: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("proof", None)
    if proof is not None:
        data["proof"] = proof
    return parse_policy(data)


def test_without_the_section_the_defaults_apply() -> None:
    assert _with_proof(None).proof == ProofPolicy()


def test_the_section_is_checked() -> None:
    whole = {
        "on": False,
        "window_days": 30,
        "min_payouts": 10,
        "show_reserve": False,
        "list_size": 0,
        "report_months": 0,
    }
    assert _with_proof(whole).proof == ProofPolicy(False, 30, 10, False, 0, 0)
    with pytest.raises(PolicyError):
        _with_proof(whole | {"window_days": 0})
    with pytest.raises(PolicyError):
        _with_proof(whole | {"list_size": -1})
    with pytest.raises(PolicyError, match="0 to 100"):
        _with_proof(whole | {"list_size": 101})
    with pytest.raises(PolicyError, match="0 to 36"):
        _with_proof(whole | {"report_months": 37})
    with pytest.raises(PolicyError):
        _with_proof(whole | {"report_months": -1})
    with pytest.raises(PolicyError):
        _with_proof({"on": True})  # every key, or none of the section
    with pytest.raises(PolicyError, match="at least 1"):
        ProofPolicy(min_payouts=0)


# --- the public endpoint --------------------------------------------------------------


class PaidPayouts:
    def __init__(self, took: list[int], paid: list[PaidPayout] | None = None) -> None:
        self.took = took
        self.paid = paid or []
        self.asked: list[int] = []
        self.listed: list[tuple[int, int]] = []

    async def durations(self, since: int) -> list[int]:
        self.asked.append(since)
        return self.took

    async def latest(self, since: int, limit: int) -> list[PaidPayout]:
        self.listed.append((since, limit))
        return self.paid[:limit]


def proof_page(policy: Policy, paid: PaidPayouts | None, at: list[int]) -> list[dict[str, Any]]:
    """GET /site/proof once for each time in `at`, signed out, on one app."""
    now = [0]
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=FixedPolicy(policy),
        proof=paid,
        clock=lambda: now[0],
    )
    app = create_app(deps)

    async def go() -> list[dict[str, Any]]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            out = []
            for t in at:
                now[0] = t
                r = await client.get("/site/proof")
                assert r.status_code == 200, r.text
                out.append(r.json())
            return out

    return asyncio.run(go())


def test_the_page_reads_the_records_and_rounds_against_the_firm() -> None:
    paid = PaidPayouts([HOUR_MS + 1, 2 * HOUR_MS, 30 * HOUR_MS, 3 * HOUR_MS, 4 * HOUR_MS])
    (page,) = proof_page(BASE, paid, [T0])
    assert paid.asked == [T0 - 90 * DAY_MS]  # the window
    assert page == {
        "on": True,
        "as_of": T0,
        "window_days": 90,
        "min_payouts": 5,
        "payout_times": {"count": 5, "median_hours": 3, "slowest_hours": 30},
        "payouts_delayed": False,
        "payouts_delayed_since": None,
        "reserve": None,  # coverage is not configured here: nothing published
        "rule_versions": rule_versions(BASE),
        "payouts": [],
        "monthly_reports": None,  # no records wired here
    }
    assert paid.listed == [(T0 - 90 * DAY_MS, 20)]


def test_too_few_payouts_show_no_time() -> None:
    (page,) = proof_page(BASE, PaidPayouts([HOUR_MS] * 4), [T0])
    assert page["payout_times"] is None and page["min_payouts"] == 5


def test_the_page_is_read_from_the_records_at_most_once_a_minute() -> None:
    paid = PaidPayouts([HOUR_MS] * 5)
    pages = proof_page(BASE, paid, [T0, T0 + 59_999, T0 + 60_000])
    assert len(paid.asked) == 2
    assert [p["as_of"] for p in pages] == [T0, T0, T0 + 60_000]


def test_the_page_lists_the_last_payouts_paid() -> None:
    paid = PaidPayouts(
        [HOUR_MS] * 5,
        [
            PaidPayout(T0 - k, f"Trader Number{k}", 100_00, "USDT", "TRC20", TRON_TX)
            for k in range(3)
        ],
    )
    listed = dataclasses.replace(BASE, proof=dataclasses.replace(BASE.proof, list_size=2))
    (page,) = proof_page(listed, paid, [T0])
    assert paid.listed == [(T0 - 90 * DAY_MS, 2)]
    assert [(r["paid_at"], r["name"], r["tx"]) for r in page["payouts"]] == [
        (T0, "Trader N.", TRON_TX),
        (T0 - 1, "Trader N.", TRON_TX),
    ]


def test_with_no_list_size_no_list_is_read_or_published() -> None:
    paid = PaidPayouts([HOUR_MS] * 5, [PaidPayout(T0, "Ada L", 1, "USDT", "TRC20", None)])
    none = dataclasses.replace(BASE, proof=dataclasses.replace(BASE.proof, list_size=0))
    (page,) = proof_page(none, paid, [T0])
    assert page["payouts"] is None and paid.listed == []
    assert page["payout_times"] is not None  # the times are still published


def test_switched_off_the_page_publishes_nothing() -> None:
    off = dataclasses.replace(BASE, proof=ProofPolicy(on=False))
    paid = PaidPayouts([HOUR_MS] * 5)
    assert proof_page(off, paid, [T0]) == [{"on": False}]
    assert paid.asked == [] and paid.listed == []


# --- the public address ---------------------------------------------------------------


def test_the_page_is_public_and_in_the_sitemap() -> None:
    assert public("/proof", []) and PUBLIC_PATH.match("/proof")
    assert PAGES["/proof"][0] == "Proof from our records | pipridge"
    assert body_html("/proof", {}, [], "80", None, []) == (
        '<main class="prerendered"><h1>Proof from our records</h1>'
        "<p>How long our payouts took, how well our reserve covers what we owe traders and "
        "the rule versions in force, read from our records.</p></main>"
    )
    assert "/proof<" in sitemap_xml("https://example.com", [])
