import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { Me, Product, Referrals, RetakeOffer, TrialOffer } from "../api/types";
import { useT } from "../components/Language";
import { Card } from "../components/ui";
import { formatCents, formatSize } from "../lib/money";
import { Link } from "../router";
import { Gate } from "./TraderPages";

/** What is on offer to this trader now (build plan section 9, part A, line
12; D-15.77): retakes of breached accounts at the retake price, the free
trial while unused, commission that pays a challenge, and where to enter a
discount code. Each opens the challenges page, where it is bought. */
export function OffersPage() {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("My offers")} back="/offers" me={me}>
      {(m) => <Offers me={m} />}
    </Gate>
  );
}

/** True while the trader has no free trial account. */
export function trialUnused(me: Pick<Me, "accounts">): boolean {
  return !me.accounts.some((a) => a.rsv_id.endsWith("-trial"));
}

function Offers({ me }: { me: Me }) {
  const t = useT();
  const api = useApi();
  const [retakes, setRetakes] = useState<RetakeOffer[]>([]);
  const [trial, setTrial] = useState<TrialOffer | null>(null);
  const [usable, setUsable] = useState(0);
  const [products, setProducts] = useState<Product[]>([]);
  useEffect(() => {
    let live = true;
    const keep = <T,>(set: (v: T) => void) => (v: T) => {
      if (live) set(v);
    };
    api.get<RetakeOffer[]>("/me/retakes").then(keep(setRetakes), () => undefined);
    api.get<TrialOffer>("/trial").then(keep(setTrial), () => undefined);
    api.get<Product[]>("/catalogue").then(keep(setProducts), () => undefined);
    api.get<Referrals>("/me/referrals").then(
      keep((r: Referrals) => {
        setUsable(r.on && r.spend && !r.stopped && !r.held ? Math.max(r.usable_cents, 0) : 0);
      }),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  const name = (id: string) => products.find((p) => p.id === id)?.name ?? id;
  const showTrial = trial?.on === true && trialUnused(me);
  const none = retakes.length === 0 && !showTrial && usable === 0;
  return (
    <div className="page narrow">
      <h1>{t("My offers")}</h1>
      {none ? <p className="muted">{t("No offers for you right now.")}</p> : null}
      {retakes.map((r) => (
        <Card key={r.of_ord} title={t("Retake {size} {product}", { size: formatSize(r.size_cents), product: name(r.product_id) })}>
          <p>{t("{price} instead of {list}: {discount_percent} % off after your breach. One retake per breach.", { price: formatCents(r.price_cents), list: formatCents(r.list_price_cents), discount_percent: r.discount_percent })}</p>
          <Link className="button button-primary" href="/shop">
            {t("Retake")}
          </Link>
        </Card>
      ))}
      {showTrial ? (
        <Card title={t("Free trial")}>
          <p>{t("{size} {product}, stage 1 rules, {days} days. Free, one per trader. Practice only: no payout and no next stage.", { size: formatSize(trial.size_cents), product: name(trial.product_id), days: trial.days })}</p>
          <Link className="button button-secondary" href="/shop">
            {t("Start free trial")}
          </Link>
        </Card>
      ) : null}
      {usable > 0 ? (
        <Card title={t("Commission to spend")}>
          <p>{t("{amount} of your partner commission can pay for a whole challenge.", { amount: formatCents(usable) })}</p>
          <Link className="button button-secondary" href="/shop">
            {t("Choose a challenge")}
          </Link>
        </Card>
      ) : null}
      <Card title={t("Discount code")}>
        <p>{t("Have a code? Enter it on the challenges page: each challenge shows its price with the code before you buy. A code applies to a first account, up to the product's limit.")}</p>
        <Link href="/shop">{t("Challenges")}</Link>
      </Card>
    </div>
  );
}
