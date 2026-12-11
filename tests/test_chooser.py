"""The "Help me choose" questions on the challenges page (build plan
section 10, line 8; D-15.51)."""

import asyncio
import dataclasses
import tomllib
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.customers.chooser import (
    NO_LIMIT,
    Pick,
    choose,
    chooser_view,
    evaluation_stages,
    has_consistency_rule,
)
from propfirm.policy import (
    DEFAULT_POLICY,
    CataloguePolicy,
    ChooserPolicy,
    FixedPolicy,
    Policy,
    PolicyError,
    ProductPolicy,
    load_policy,
    parse_policy,
)
from tests.auth_rig import FakeCustomers, verifier
from tests.test_settings import Engine

BASE = load_policy()
PRODUCTS = BASE.products
ON_SALE = BASE.catalogue  # Classic off (K2)


def by_id(product_id: str) -> ProductPolicy:
    return next(p for p in PRODUCTS if p.id == product_id)


def off(*, products: tuple[str, ...] = (), sizes: tuple[int, ...] = ()) -> CataloguePolicy:
    return dataclasses.replace(
        ON_SALE,
        products_off=ON_SALE.products_off | frozenset(products),
        sizes_off=ON_SALE.sizes_off | frozenset(sizes),
    )


def pick(
    stages: int,
    big_days: bool,
    budget: int,
    catalogue: CataloguePolicy = ON_SALE,
) -> Pick:
    found = choose(PRODUCTS, catalogue, stages, big_days, budget)
    assert found is not None
    return found


# --- what a product is ------------------------------------------------------------------


def test_stages_are_counted_before_the_funded_account() -> None:
    assert evaluation_stages(by_id("lite")) == 2
    assert evaluation_stages(by_id("one-step")) == 1
    assert evaluation_stages(by_id("instant")) == 0


def test_the_consistency_rule_is_read_from_the_stages() -> None:
    assert not has_consistency_rule(by_id("lite"))
    assert not has_consistency_rule(by_id("classic"))
    assert has_consistency_rule(by_id("one-step"))
    assert has_consistency_rule(by_id("instant"))


# --- the product ------------------------------------------------------------------------


@pytest.mark.parametrize(("stages", "product"), [(2, "lite"), (1, "one-step"), (0, "instant")])
def test_the_stages_asked_for_pick_the_product(stages: int, product: str) -> None:
    found = pick(stages, False, NO_LIMIT)
    assert (found.product_id, found.reasons) == (product, ())


def test_a_product_switched_off_is_never_picked() -> None:
    # Classic has two stages too, and the lowest price on 25K; it is off
    for budget in (*BASE.chooser.budgets_cents, NO_LIMIT):
        for stages in (0, 1, 2):
            for big_days in (False, True):
                assert pick(stages, big_days, budget).product_id != "classic"


def test_with_two_products_at_the_stages_the_lower_starting_price_is_picked() -> None:
    both = dataclasses.replace(ON_SALE, products_off=frozenset())  # Classic on again
    # Classic 10K costs $54, Lite 10K $55
    assert pick(2, False, NO_LIMIT, both).product_id == "classic"
    # without 10K: Lite starts at $109, Classic at $119
    no_10k = dataclasses.replace(both, sizes_off=frozenset({1000000}))
    assert pick(2, False, NO_LIMIT, no_10k).product_id == "lite"


def test_big_days_avoid_the_consistency_rule() -> None:
    for stages in (1, 0):
        found = pick(stages, True, NO_LIMIT)
        assert (found.product_id, found.reasons) == ("lite", ("best_day_rule",))
    # Lite has no consistency rule: nothing moves
    assert pick(2, True, NO_LIMIT).reasons == ()


def test_big_days_keep_the_product_when_every_product_has_the_rule() -> None:
    catalogue = off(products=("lite",))
    found = pick(1, True, NO_LIMIT, catalogue)
    assert (found.product_id, found.reasons) == ("one-step", ())


def test_stages_not_on_sale_take_the_nearest_with_more_stages() -> None:
    catalogue = off(products=("one-step",))
    found = pick(1, False, NO_LIMIT, catalogue)
    # Lite (2) and Instant (0) are both one away: the one with more stages
    assert (found.product_id, found.reasons) == ("lite", ("stages",))
    found = pick(0, False, NO_LIMIT, off(products=("instant",)))
    assert (found.product_id, found.reasons) == ("one-step", ("stages",))


# --- the size ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stages", "budget", "size", "price"),
    [
        (2, 10000, 1000000, 5500),
        (2, 25000, 5000000, 21500),
        (2, 50000, 10000000, 38900),
        (2, 100000, 20000000, 77900),
        (2, NO_LIMIT, 20000000, 77900),
        (1, 10000, 1000000, 9500),
        (1, 25000, 2500000, 19900),
        (1, 50000, 10000000, 49900),
        (1, 100000, 20000000, 99900),
        (0, 25000, 1000000, 19900),
        (0, 50000, 2500000, 47900),
    ],
)
def test_the_largest_size_within_the_budget(
    stages: int, budget: int, size: int, price: int
) -> None:
    found = pick(stages, False, budget)
    assert (found.size_cents, found.price_cents, found.reasons) == (size, price, ())


def test_a_price_equal_to_the_budget_is_within_it() -> None:
    assert pick(1, False, 9500).size_cents == 1000000
    assert pick(1, False, 9499).product_id == "lite"


def test_a_size_switched_off_is_never_picked() -> None:
    found = pick(2, False, NO_LIMIT, off(sizes=(20000000,)))
    assert (found.size_cents, found.price_cents) == (10000000, 38900)


def test_another_product_when_none_of_its_sizes_fits() -> None:
    # Instant 5K costs $109: under $100 the nearest product with a size in budget
    found = pick(0, False, 10000)
    assert (found.product_id, found.size_cents, found.reasons) == ("one-step", 1000000, ("budget",))


def test_over_budget_when_nothing_fits() -> None:
    found = pick(0, False, 5000)  # under Lite 10K's $55
    assert (found.product_id, found.size_cents, found.price_cents) == ("instant", 500000, 10900)
    assert found.reasons == ("over_budget",)


def test_reasons_add_up() -> None:
    found = pick(1, True, 5000)
    assert (found.product_id, found.reasons) == ("lite", ("best_day_rule", "over_budget"))
    found = pick(1, False, 9000, off(products=("one-step",)))
    # nearest with more stages is Lite ($55 fits), so no budget move
    assert (found.product_id, found.reasons) == ("lite", ("stages",))


def test_nothing_on_sale() -> None:
    every = frozenset(p.id for p in PRODUCTS)
    catalogue = dataclasses.replace(ON_SALE, products_off=every)
    assert choose(PRODUCTS, catalogue, 2, False, NO_LIMIT) is None


def test_the_file_order_does_not_change_the_pick() -> None:
    for stages in (0, 1, 2):
        for budget in (*BASE.chooser.budgets_cents, NO_LIMIT):
            a = choose(PRODUCTS, ON_SALE, stages, False, budget)
            b = choose(tuple(reversed(PRODUCTS)), ON_SALE, stages, False, budget)
            assert a == b


# --- every answer -----------------------------------------------------------------------


def test_the_view_holds_a_pick_for_every_answer() -> None:
    view = chooser_view(PRODUCTS, ON_SALE, BASE.chooser)
    assert view["on"] is True
    assert view["stages"] == [2, 1, 0]
    assert view["budgets_cents"] == [10000, 25000, 50000, 100000]
    assert len(view["picks"]) == 3 * 2 * 5
    keys = {(p["stages"], p["big_days"], p["budget_cents"]) for p in view["picks"]}
    assert len(keys) == 30
    first = view["picks"][0]
    assert first == {
        "stages": 2,
        "big_days": False,
        "budget_cents": 10000,
        "product_id": "lite",
        "size_cents": 1000000,
        "price_cents": 5500,
        "reasons": [],
    }


def test_the_view_offers_only_the_stages_on_sale() -> None:
    view = chooser_view(PRODUCTS, off(products=("instant",)), BASE.chooser)
    assert view["stages"] == [2, 1]
    assert {p["product_id"] for p in view["picks"]} <= {"lite", "one-step"}


@pytest.mark.parametrize(
    "rules_or_catalogue",
    ["off", "nothing on sale"],
)
def test_no_questions_when_off_or_nothing_is_on_sale(rules_or_catalogue: str) -> None:
    rules, catalogue = BASE.chooser, ON_SALE
    if rules_or_catalogue == "off":
        rules = ChooserPolicy(on=False)
    else:
        catalogue = dataclasses.replace(ON_SALE, products_off=frozenset(p.id for p in PRODUCTS))
    view = chooser_view(PRODUCTS, catalogue, rules)
    assert view == {"on": False, "stages": [], "budgets_cents": [], "picks": []}


# --- the policy section -----------------------------------------------------------------


def _with_chooser(section: dict[str, Any] | None) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data.pop("chooser", None)
    if section is not None:
        data["chooser"] = section
    return parse_policy(data)


def test_the_policy_file_offers_four_budgets() -> None:
    assert BASE.chooser == ChooserPolicy(on=True, budgets_cents=(10000, 25000, 50000, 100000))


def test_without_the_section_the_defaults_apply() -> None:
    assert _with_chooser(None).chooser == ChooserPolicy()


def test_the_section_is_read() -> None:
    read = _with_chooser({"on": False, "budgets_cents": [5000]}).chooser
    assert read == ChooserPolicy(on=False, budgets_cents=(5000,))


@pytest.mark.parametrize(
    "section",
    [
        {"on": True},  # budgets missing
        {"budgets_cents": [10000]},  # on missing
        {"on": True, "budgets_cents": []},
        {"on": True, "budgets_cents": [1, 2, 3, 4, 5, 6, 7]},
        {"on": True, "budgets_cents": [0]},
        {"on": True, "budgets_cents": [25000, 10000]},
        {"on": True, "budgets_cents": [10000, 10000]},
        {"on": True, "budgets_cents": [100.0]},
        {"on": True, "budgets_cents": [True]},
        {"on": "yes", "budgets_cents": [10000]},
        {"on": True, "budgets_cents": [10000], "size": 1},  # unknown key
    ],
)
def test_a_bad_section_is_refused(section: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        _with_chooser(section)


# --- through the API --------------------------------------------------------------------


def get_chooser(policy: Policy | None) -> httpx.Response:
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=None if policy is None else FixedPolicy(policy),
    )

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(deps))
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get("/site/chooser")  # signed out

    return asyncio.run(go())


def test_the_route_is_public_and_serves_every_pick() -> None:
    response = get_chooser(BASE)
    assert response.status_code == 200, response.text
    assert response.json() == chooser_view(PRODUCTS, ON_SALE, BASE.chooser)


def test_the_route_follows_the_switch() -> None:
    off_policy = dataclasses.replace(BASE, chooser=ChooserPolicy(on=False))
    assert get_chooser(off_policy).json()["on"] is False


def test_the_route_needs_the_policy() -> None:
    assert get_chooser(None).status_code == 503
