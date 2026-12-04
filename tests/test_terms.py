"""Rule AC03: an order keeps the program and money terms it was bought on."""

from dataclasses import replace
from fractions import Fraction

from propfirm.customers.funding import funded_terms
from propfirm.customers.lifecycle import plan_for
from propfirm.customers.lifecycle_store import Plan
from propfirm.customers.store import AccountRecord
from propfirm.customers.terms import (
    favours_trader,
    terms_from_json,
    terms_json,
    terms_of,
    under_terms,
)
from propfirm.policy import Policy, load_policy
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


def _generous(policy: Policy) -> Policy:
    """`policy` with `[catalogue] favourable_to_existing` on (D-15.13)."""
    return replace(policy, catalogue=replace(policy.catalogue, favourable_to_existing=True))


def test_only_a_change_purely_in_the_traders_favour_counts() -> None:
    lite = POLICY.product("lite")
    bought = terms_of(POLICY, lite)
    assert not favours_trader(bought, bought)  # nothing changed
    better = replace(bought, profit_split=Fraction(9, 10), interval_days=7)
    assert favours_trader(bought, better)
    assert not favours_trader(bought, replace(better, minimum_cents=bought.minimum_cents + 1))
    assert not favours_trader(bought, replace(better, basis="equity"))  # direction not plain
    assert favours_trader(bought, replace(bought, flat_required=False)) == bought.flat_required
    # a fee refund given sooner, or at all, is better; taken away is worse
    refund = replace(bought, fee_refund_with_payout=3)
    assert favours_trader(bought, refund) == (bought.fee_refund_with_payout != 3)
    assert not favours_trader(refund, replace(refund, fee_refund_with_payout=0))
    assert favours_trader(refund, replace(refund, fee_refund_with_payout=1))
    # a payout cap: 0 is none, so adding one is worse and raising one better
    capped = replace(bought, maximum_cents=1_000_000)
    assert not favours_trader(replace(bought, maximum_cents=0), capped)
    assert favours_trader(capped, replace(capped, maximum_cents=0))
    assert favours_trader(capped, replace(capped, maximum_cents=2_000_000))
    assert not favours_trader(capped, replace(capped, maximum_cents=500_000))
    # a stage: a lower target is better, a tighter loss limit is worse
    s2 = bought.stages[1]
    assert s2.profit_target is not None
    easier = replace(s2, rsv_id="lite-s2-v9", profit_target=s2.profit_target - Fraction(1, 100))
    stages = (bought.stages[0], easier, *bought.stages[2:])
    assert favours_trader(bought, replace(bought, stages=stages))
    tighter = replace(easier, max_loss=s2.max_loss - Fraction(1, 100))
    mixed = (bought.stages[0], tighter, *bought.stages[2:])
    assert not favours_trader(bought, replace(bought, stages=mixed))
    assert not favours_trader(bought, replace(bought, stages=bought.stages[:2]))


def test_the_better_terms_reach_existing_orders_only_when_switched_on() -> None:
    lite = POLICY.product("lite")
    terms = terms_of(POLICY, lite)
    better = replace(lite, profit_split=Fraction(9, 10))
    assert under_terms(POLICY, better, terms)[1] == lite  # off: the copy
    on = _generous(POLICY)
    assert under_terms(on, better, terms)[1] == better
    assert under_terms(on, better, terms, favourable=False)[1] == lite
    worse = replace(better, fee_refund_with_payout=0)
    if terms.fee_refund_with_payout:
        assert under_terms(on, worse, terms)[1] == lite
    slower = replace(on, payouts=replace(on.payouts, interval_days=on.payouts.interval_days + 1))
    assert under_terms(slower, better, terms)[1] == lite  # better split, slower payouts


def test_a_later_stage_takes_an_easier_target_only_when_switched_on() -> None:
    terms = terms_of(POLICY, POLICY.product("lite"))
    passed = AccountRecord(
        "ACC00000001", "CIF00000001", "ORD00000001", "lite", "lite-s1-v3", 1_000_000, 0, "s1"
    )
    easier = stage_limits("lite", "s2", "5", "3", "6", "static")
    mixed = stage_limits("lite", "s2", "4", "3", "5", "static")  # easier target, tighter floor
    for limits, moves in ((easier, True), (mixed, False)):
        later = _generous(apply_changes(POLICY, [SettingChange(4, limits, "a", None, "r", 1)]))
        plan = plan_for(later, passed, terms)
        assert (plan.to_rsv_id != "lite-s2-v3") == moves, plan
        assert plan_for(replace(later, catalogue=POLICY.catalogue), passed, terms) == Plan(
            Stage.S2, "lite-s2-v3"
        )


def test_the_shipped_policy_keeps_every_order_on_its_terms() -> None:
    assert POLICY.catalogue.favourable_to_existing is False


def test_a_funded_account_opens_on_the_rule_set_named_at_the_pass() -> None:
    """D-15.13: the better funded rule set when it reached the order, and the
    bought one for a pass named before the change."""
    lite = POLICY.product("lite")
    terms = terms_of(POLICY, lite)
    funded = lite.rule_sets[-1]
    wider = replace(funded, rsv_id="lite-funded-v9", max_loss=funded.max_loss + Fraction(1, 100))
    better = replace(lite, rule_sets=(*lite.rule_sets[:-1], wider))
    on = _generous(POLICY)
    found = funded_terms(on, better, terms, "lite-funded-v9")
    assert found is not None and found[2] == wider and found[1] == better
    found = funded_terms(on, better, terms, funded.rsv_id)
    assert found is not None and found[2] == funded and found[1] == lite
    assert funded_terms(POLICY, better, terms, "lite-funded-v9") is None  # off: the copy only
    assert funded_terms(on, better, terms, "lite-funded-v1") is None
