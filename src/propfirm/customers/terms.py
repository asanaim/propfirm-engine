"""The commercial terms an order was bought on (rule AC03).

An account runs on its rule-set version, but a program has later stages,
and its money terms live outside the rule sets (the product's split and fee
refund, the payout schedule, the split add-on and the scaled split). So
each order keeps its own copy of all of them, written with the order. Later
stages, payouts and the funded agreement read that copy: a later change
binds later purchases only. A retake is a new order and takes the terms in
force.

Not part of the terms (security and process, in force for everyone):
approvals, MFA, wallet cooling off, payout networks, short-hold review.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any

from propfirm.journal.codec import Codec
from propfirm.policy import Policy, ProductPolicy, ScalingPolicy
from propfirm.rules.products import MaxLossKind, RuleSet, Stage, TargetBasis, TieRule

_RULES = Codec((RuleSet, MaxLossKind, Stage, TargetBasis, TieRule))

_SHARES = (
    "profit_split",
    "addon_split",
    "split_after",
    "split_after_payouts_value",
    "swing_leverage",
)
_NUMBERS = (
    "split_after_payouts",
    "fee_refund_with_payout",
    "split_after_step",
    "first_after_days",
    "interval_days",
    "min_trading_days",
    "minimum_cents",
    "maximum_cents",
    "swap_free_nights",
)


@dataclass(frozen=True, slots=True)
class Terms:
    profit_split: Fraction
    split_after_payouts: int
    split_after_payouts_value: Fraction | None
    fee_refund_with_payout: int
    addon_split: Fraction
    split_after_step: int
    split_after: Fraction
    first_after_days: int
    interval_days: int
    min_trading_days: int
    minimum_cents: int
    maximum_cents: int
    basis: str
    flat_required: bool
    stages: tuple[RuleSet, ...]  # the program's rule-set versions, in stage order
    swing_leverage: Fraction
    swap_free_nights: int
    # the scaling plan; None on copies written before it was kept (the one in
    # force then applies)
    review_days: int | None = None
    min_net_profit: Fraction | None = None
    min_paid_payouts: int | None = None
    scaling_step: Fraction | None = None
    max_allocation_cents: int | None = None


_SCALING_NUMBERS = ("review_days", "min_paid_payouts", "max_allocation_cents")
_SCALING_SHARES = ("min_net_profit", "scaling_step")


def terms_of(policy: Policy, product: ProductPolicy) -> Terms:
    """The terms a purchase of `product` is made on now."""
    payouts, scaling = policy.payouts, policy.scaling
    return Terms(
        profit_split=product.profit_split,
        split_after_payouts=product.split_after_payouts,
        split_after_payouts_value=product.split_after_payouts_value,
        fee_refund_with_payout=product.fee_refund_with_payout,
        addon_split=policy.addons.split,
        split_after_step=scaling.split_after_step,
        split_after=scaling.split_after,
        first_after_days=payouts.first_after_days,
        interval_days=payouts.interval_days,
        min_trading_days=payouts.min_trading_days,
        minimum_cents=payouts.minimum_cents,
        maximum_cents=payouts.maximum_cents,
        basis=payouts.basis,
        flat_required=payouts.flat_required,
        stages=product.rule_sets,
        swing_leverage=policy.addons.swing_leverage,
        swap_free_nights=policy.addons.swap_free_nights,
        review_days=scaling.review_days,
        min_net_profit=scaling.min_net_profit,
        min_paid_payouts=scaling.min_paid_payouts,
        scaling_step=scaling.step,
        max_allocation_cents=scaling.max_allocation_cents,
    )


def _plan(now: ScalingPolicy, terms: Terms) -> ScalingPolicy:
    """The scaling plan bought, with `now`'s where the copy holds none."""

    def kept[T](bought: T | None, current: T) -> T:
        return current if bought is None else bought

    return replace(
        now,
        split_after_step=terms.split_after_step,
        split_after=terms.split_after,
        review_days=kept(terms.review_days, now.review_days),
        min_net_profit=kept(terms.min_net_profit, now.min_net_profit),
        min_paid_payouts=kept(terms.min_paid_payouts, now.min_paid_payouts),
        step=kept(terms.scaling_step, now.step),
        max_allocation_cents=kept(terms.max_allocation_cents, now.max_allocation_cents),
    )


def under_terms(
    policy: Policy, product: ProductPolicy, terms: Terms | None
) -> tuple[Policy, ProductPolicy]:
    """The policy and product as they apply to an order bought on `terms`
    (None: no copy yet, so the ones in force)."""
    if terms is None:
        return policy, product
    bought = replace(
        product,
        profit_split=terms.profit_split,
        split_after_payouts=terms.split_after_payouts,
        split_after_payouts_value=terms.split_after_payouts_value,
        fee_refund_with_payout=terms.fee_refund_with_payout,
        rule_sets=terms.stages,
    )
    return (
        replace(
            policy,
            addons=replace(
                policy.addons,
                split=terms.addon_split,
                swing_leverage=terms.swing_leverage,
                swap_free_nights=terms.swap_free_nights,
            ),
            scaling=_plan(policy.scaling, terms),
            payouts=replace(
                policy.payouts,
                first_after_days=terms.first_after_days,
                interval_days=terms.interval_days,
                min_trading_days=terms.min_trading_days,
                minimum_cents=terms.minimum_cents,
                maximum_cents=terms.maximum_cents,
                basis=terms.basis,
                flat_required=terms.flat_required,
            ),
        ),
        bought,
    )


def terms_json(terms: Terms) -> dict[str, Any]:
    out: dict[str, Any] = {n: getattr(terms, n) for n in _NUMBERS}
    for name in _SHARES:
        value = getattr(terms, name)
        out[name] = None if value is None else str(value)  # exact, "4/5"
    out["basis"] = terms.basis
    out["flat_required"] = terms.flat_required
    out["stages"] = _RULES.encode(terms.stages)
    for name in _SCALING_NUMBERS:
        out[name] = getattr(terms, name)
    for name in _SCALING_SHARES:
        value = getattr(terms, name)
        out[name] = None if value is None else str(value)
    return out


def terms_from_json(value: Mapping[str, Any]) -> Terms:
    def share(name: str) -> Fraction:
        return Fraction(value[name])

    def number(name: str) -> int:
        return int(value[name])

    def optional_share(name: str) -> Fraction | None:
        found = value.get(name)
        return None if found is None else Fraction(found)

    def optional_number(name: str) -> int | None:
        found = value.get(name)
        return None if found is None else int(found)

    stages = _RULES.decode(value["stages"])
    assert isinstance(stages, tuple)
    rung = value["split_after_payouts_value"]
    return Terms(
        profit_split=share("profit_split"),
        split_after_payouts=number("split_after_payouts"),
        split_after_payouts_value=None if rung is None else Fraction(rung),
        fee_refund_with_payout=number("fee_refund_with_payout"),
        addon_split=share("addon_split"),
        split_after_step=number("split_after_step"),
        split_after=share("split_after"),
        first_after_days=number("first_after_days"),
        interval_days=number("interval_days"),
        min_trading_days=number("min_trading_days"),
        minimum_cents=number("minimum_cents"),
        maximum_cents=number("maximum_cents"),
        basis=str(value["basis"]),
        flat_required=bool(value["flat_required"]),
        stages=stages,
        swing_leverage=share("swing_leverage"),
        swap_free_nights=number("swap_free_nights"),
        review_days=optional_number("review_days"),
        min_net_profit=optional_share("min_net_profit"),
        min_paid_payouts=optional_number("min_paid_payouts"),
        scaling_step=optional_share("scaling_step"),
        max_allocation_cents=optional_number("max_allocation_cents"),
    )
