"""The "Help me choose" questions on the challenges page (build plan
section 10, line 8; D-15.51).

Three questions lead to one product and one size:
1. how many evaluation stages the trader wants before a funded account
   (two, one, or none: straight to funded);
2. whether a few big days carry most of the trader's profit, which a
   product with the consistency rule (the best day at most a share of the
   profit) would hold back;
3. the most the trader wants to spend, from the budgets in the policy file,
   or no limit.

The answer is read from the products and sizes on sale (switched off ones
are never picked) and their list prices, so it follows the catalogue with
no list of its own to keep:
- the product: among those on sale, the one whose number of evaluation
  stages is nearest the answer; on a tie the one with more stages (the
  lower fee), then the lower starting price, then the id. A trader whose
  profit comes from a few big days is only offered products without the
  consistency rule, while one is on sale;
- the size: the largest on sale whose list price is within the budget. When
  no size of that product fits, the next product in the same order that has
  one; when none fits at all, the first product's cheapest size, marked as
  over the budget.

Every pick says why it differs from the answers (`reasons`):
- `best_day_rule`: a product without the consistency rule was picked;
- `stages`: no product on sale has the number of stages asked for;
- `budget`: another product was picked to stay within the budget;
- `over_budget`: nothing on sale is within the budget.

Advice only: the pick goes into the same order as any other, which checks
the allocation cap and the one Instant rule as usual. Nothing here is a
rule, decides anything or is recorded, so replays are unchanged. No
rounding: prices are compared in whole cents.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from propfirm.policy import CataloguePolicy, ChooserPolicy, ProductPolicy
from propfirm.rules.products import Stage

NO_LIMIT = 0  # the budget answer "no limit"


@dataclass(frozen=True, slots=True)
class Pick:
    """The product and size for one set of answers."""

    stages: int
    big_days: bool
    budget_cents: int  # NO_LIMIT: no limit
    product_id: str
    size_cents: int
    price_cents: int
    reasons: tuple[str, ...]


def evaluation_stages(product: ProductPolicy) -> int:
    """How many evaluation stages come before the funded account."""
    return sum(1 for r in product.rule_sets if r.stage is not Stage.FUNDED)


def has_consistency_rule(product: ProductPolicy) -> bool:
    """Whether any stage of the product limits the best day's share."""
    return any(r.consistency is not None for r in product.rule_sets)


def _within(price_cents: int, budget_cents: int) -> bool:
    return budget_cents == NO_LIMIT or price_cents <= budget_cents


def _order(
    products: Sequence[ProductPolicy], catalogue: CataloguePolicy, stages: int
) -> list[ProductPolicy]:
    """Nearest number of stages first; then more stages, the lower starting
    price and the id, so the order never depends on the file's order."""

    def key(p: ProductPolicy) -> tuple[int, int, int, str]:
        n = evaluation_stages(p)
        return (abs(n - stages), -n, min(c for _, c in catalogue.sizes(p)), p.id)

    return sorted(products, key=key)


def choose(
    products: Sequence[ProductPolicy],
    catalogue: CataloguePolicy,
    stages: int,
    big_days: bool,
    budget_cents: int,
) -> Pick | None:
    """The product and size for the answers; None when nothing is on sale."""
    on_sale = [p for p in products if catalogue.on_sale(p)]
    if not on_sale:
        return None
    reasons: list[str] = []
    unfiltered = _order(on_sale, catalogue, stages)
    candidates = on_sale
    if big_days:
        without = [p for p in on_sale if not has_consistency_rule(p)]
        if without:
            candidates = without
    order = _order(candidates, catalogue, stages)
    if order[0].id != unfiltered[0].id:
        reasons.append("best_day_rule")
    elif evaluation_stages(order[0]) != stages:
        reasons.append("stages")
    for i, product in enumerate(order):
        fits = [(s, c) for s, c in catalogue.sizes(product) if _within(c, budget_cents)]
        if fits:
            size, price = max(fits)
            if i > 0:
                reasons.append("budget")
            return Pick(stages, big_days, budget_cents, product.id, size, price, tuple(reasons))
    first = order[0]
    price, size = min((c, s) for s, c in catalogue.sizes(first))
    reasons.append("over_budget")
    return Pick(stages, big_days, budget_cents, first.id, size, price, tuple(reasons))


def chooser_view(
    products: Sequence[ProductPolicy], catalogue: CataloguePolicy, rules: ChooserPolicy
) -> dict[str, Any]:
    """Every answer the page offers with its pick, so the page answers at
    once and the server is asked once: the stage counts on sale (most
    first), the budgets (then no limit), and one pick per combination."""
    on_sale = [p for p in products if catalogue.on_sale(p)]
    if not rules.on or not on_sale:
        return {"on": False, "stages": [], "budgets_cents": [], "picks": []}
    stage_options = sorted({evaluation_stages(p) for p in on_sale}, reverse=True)
    budgets = [*rules.budgets_cents, NO_LIMIT]
    picks = []
    for stages in stage_options:
        for big_days in (False, True):
            for budget in budgets:
                pick = choose(on_sale, catalogue, stages, big_days, budget)
                assert pick is not None  # something is on sale
                picks.append(
                    {
                        "stages": pick.stages,
                        "big_days": pick.big_days,
                        "budget_cents": pick.budget_cents,
                        "product_id": pick.product_id,
                        "size_cents": pick.size_cents,
                        "price_cents": pick.price_cents,
                        "reasons": list(pick.reasons),
                    }
                )
    return {
        "on": True,
        "stages": stage_options,
        "budgets_cents": list(rules.budgets_cents),
        "picks": picks,
    }
