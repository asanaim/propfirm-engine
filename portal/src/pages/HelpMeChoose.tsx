import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { Chooser, ChooserPick, Product } from "../api/types";
import { useT } from "../components/Language";
import { Button, Card } from "../components/ui";
import { tk } from "../lib/i18n";
import { formatCents, formatSize } from "../lib/money";

/** The words for a number of evaluation stages before the funded account. */
const STAGE_WORDS: Record<number, string> = {
  2: tk("Two stages"),
  1: tk("One stage"),
  0: tk("None, funded now"),
};

/** Why a pick differs from the answers (D-15.51). */
const REASON_WORDS: Record<ChooserPick["reasons"][number], string> = {
  best_day_rule: tk("It has no best day rule, so a few big days count in full."),
  stages: tk("No challenge with that many stages is on sale, so this is the nearest."),
  budget: tk("It is the nearest challenge with a size within your budget."),
  over_budget: tk("Nothing on sale is within your budget, so this is the lowest price for your other answers."),
};

/** Find the pick for a complete set of answers. */
export function pickFor(chooser: Chooser, stages: number, bigDays: boolean, budget: number): ChooserPick | undefined {
  return chooser.picks.find((p) => p.stages === stages && p.big_days === bigDays && p.budget_cents === budget);
}

/** "Help me choose" on the challenges page (build plan section 10, line 8; D-15.51):
three questions lead to one product and size on sale, worked out by the API for every
set of answers, so an answer shows at once. Hidden when switched off or unreadable. */
export function HelpMeChoose({
  products,
  busy,
  onBuy,
}: {
  products: Product[];
  busy: boolean;
  onBuy: (product: Product, size: number) => void;
}) {
  const t = useT();
  const api = useApi();
  const [chooser, setChooser] = useState<Chooser | null>(null);
  const [stages, setStages] = useState<number | null>(null);
  const [bigDays, setBigDays] = useState<boolean | null>(null);
  const [budget, setBudget] = useState<number | null>(null);

  useEffect(() => {
    api.get<Chooser>("/site/chooser").then(setChooser, () => {
      setChooser(null); // no questions when they cannot be read
    });
  }, [api]);

  if (chooser === null || !chooser.on || chooser.picks.length === 0) return null;
  const pick = stages === null || bigDays === null || budget === null ? undefined : pickFor(chooser, stages, bigDays, budget);
  const product = pick === undefined ? undefined : products.find((p) => p.id === pick.product_id);
  const budgets = [...chooser.budgets_cents, 0];

  return (
    <Card
      title={t("Help me choose")}
      actions={
        pick !== undefined && product !== undefined ? (
          <Button
            busy={busy}
            onClick={() => {
              onBuy(product, pick.size_cents);
            }}
          >
            {t("Buy {size} for {price}", { size: formatSize(pick.size_cents), price: formatCents(pick.price_cents) })}
          </Button>
        ) : undefined
      }
    >
      <div className="chooser">
        <fieldset className="segmented">
          <legend>{t("Stages before a funded account")}</legend>
          {chooser.stages.map((n) => {
            const words = STAGE_WORDS[n];
            return (
              <label key={n} className="segment">
                <input
                  type="radio"
                  name="chooser-stages"
                  checked={stages === n}
                  onChange={() => {
                    setStages(n);
                  }}
                />
                <span>{words === undefined ? String(n) : t(words)}</span>
              </label>
            );
          })}
        </fieldset>
        <fieldset className="segmented">
          <legend>{t("Does most of your profit come from a few big days?")}</legend>
          {[true, false].map((yes) => (
            <label key={String(yes)} className="segment">
              <input
                type="radio"
                name="chooser-big-days"
                checked={bigDays === yes}
                onChange={() => {
                  setBigDays(yes);
                }}
              />
              <span>{yes ? t("Yes") : t("No")}</span>
            </label>
          ))}
        </fieldset>
        <fieldset className="segmented">
          <legend>{t("Most you want to spend")}</legend>
          {budgets.map((b) => (
            <label key={b} className="segment">
              <input
                type="radio"
                name="chooser-budget"
                checked={budget === b}
                onChange={() => {
                  setBudget(b);
                }}
              />
              <span>{b === 0 ? t("No limit") : t("Up to {amount}", { amount: formatCents(b) })}</span>
            </label>
          ))}
        </fieldset>
      </div>
      {pick !== undefined && product !== undefined ? (
        <div className="chooser-pick" role="status">
          <p>
            {t("Our pick: {strong}", { strong: <strong>{`${formatSize(pick.size_cents)} ${product.name}`}</strong> })}
          </p>
          {pick.reasons.map((r) => (
            <p key={r} className="muted">
              {t(REASON_WORDS[r])}
            </p>
          ))}
        </div>
      ) : null}
    </Card>
  );
}
