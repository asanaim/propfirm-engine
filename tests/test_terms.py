"""Rule AC03: an order keeps the program and money terms it was bought on."""

from dataclasses import replace
from fractions import Fraction

from propfirm.customers.lifecycle import plan_for
from propfirm.customers.lifecycle_store import Plan
from propfirm.customers.store import AccountRecord
from propfirm.customers.terms import terms_from_json, terms_json, terms_of, under_terms
from propfirm.policy import load_policy
from propfirm.rules.products import Stage
from propfirm.settings.overlay import SettingChange, apply_changes, stage_limits

POLICY = load_policy()


def test_terms_survive_storage_exactly() -> None:
    for product in POLICY.products:
        terms = terms_of(POLICY, product)
        assert terms_from_json(terms_json(terms)) == terms


def test_a_later_change_of_money_terms_leaves_a_bought_order_alone() -> None:
    lite = POLICY.product("lite")
    terms = terms_of(POLICY, lite)
    worse = replace(lite, profit_split=Fraction(1, 2), fee_refund_with_payout=0)
    later = replace(
        POLICY,
        payouts=replace(POLICY.payouts, interval_days=90, minimum_cents=999_999),
        scaling=replace(POLICY.scaling, split_after=Fraction(1, 2)),
        addons=replace(POLICY.addons, split=Fraction(1, 2)),
    )
    policy, product = under_terms(later, worse, terms)
    assert product == lite
    assert policy.payouts == POLICY.payouts
    assert policy.scaling.split_after == POLICY.scaling.split_after
    assert policy.addons.split == POLICY.addons.split
    # process and security switches stay those in force
    stricter = replace(later, payouts=replace(later.payouts, approvals_required=5))
    assert under_terms(stricter, worse, terms)[0].payouts.approvals_required == 5


def test_without_a_copy_the_terms_in_force_apply() -> None:
    lite = POLICY.product("lite")
    assert under_terms(POLICY, lite, None) == (POLICY, lite)


def test_later_stages_keep_the_version_bought() -> None:
    terms = terms_of(POLICY, POLICY.product("lite"))
    change = SettingChange(
        4, stage_limits("lite", "s2", "4", "3", "5", "static"), "admin-1", None, "offer", 1
    )
    later = apply_changes(POLICY, [change])
    passed = AccountRecord(
        "ACC00000001", "CIF00000001", "ORD00000001", "lite", "lite-s1-v3", 1_000_000, 0, "s1"
    )
    assert plan_for(later, passed, terms) == Plan(Stage.S2, "lite-s2-v3")
    assert plan_for(later, passed) == Plan(Stage.S2, "lite-s2-v3-a4")  # no copy


def test_the_scaling_plan_bought_stays_with_the_order() -> None:
    lite = POLICY.product("lite")
    terms = terms_of(POLICY, lite)
    harder = replace(
        POLICY,
        scaling=replace(
            POLICY.scaling,
            review_days=999,
            min_net_profit=Fraction(1, 2),
            min_paid_payouts=99,
            step=Fraction(1, 100),
            max_allocation_cents=1,
        ),
    )
    assert under_terms(harder, lite, terms)[0].scaling == POLICY.scaling


def test_a_copy_written_before_the_scaling_plan_was_kept_still_reads() -> None:
    lite = POLICY.product("lite")
    old = terms_json(terms_of(POLICY, lite))
    for name in (
        "review_days",
        "min_net_profit",
        "min_paid_payouts",
        "scaling_step",
        "max_allocation_cents",
    ):
        del old[name]
    later = replace(POLICY, scaling=replace(POLICY.scaling, review_days=999))
    assert under_terms(later, lite, terms_from_json(old))[0].scaling.review_days == 999
