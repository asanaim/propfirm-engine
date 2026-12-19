import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { PlacedOrder, Product, Referrals, RetakeOffer, Stage, TrialOffer } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { ApiError } from "../api/client";
import { Problem } from "../components/Problem";
import { Button, Card, Loading, Notice } from "../components/ui";
import { HelpMeChoose } from "./HelpMeChoose";
import { storedLanding } from "../lib/landing";
import { lossKindLabel } from "../lib/lossLimit";
import { formatCents, formatPercent, formatSize } from "../lib/money";
import { Link, navigate } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { outsideLink, SANDBOX_PAYMENT } from "../lib/links";


/** The split ladder in a line, or null for a product without one (Instant). */
/** A method paid by hand (D-14.24): how to pay, and the reference to quote.
The account opens once two members of staff have seen the money. */
export function ManualPayment({ order }: { order: Pick<PlacedOrder, "ord" | "price_cents" | "pay_instructions" | "pay_reference"> }) {
  const t = useT();
  return (
    <div className="manual-payment">
      <p>{t("Pay {price} as follows, quoting the reference exactly:", { price: formatCents(order.price_cents) })}</p>
      {order.pay_instructions ? <p className="manual-instructions">{order.pay_instructions}</p> : null}
      <p>{t("Reference: {strong}", { strong: <strong className="mono">{order.pay_reference ?? order.ord}</strong> })}</p>
      <Notice>{t("Your account opens once we have seen the payment, usually within one business day.")}</Notice>
    </div>
  );
}

export function ladderText(p: { split_after_payouts?: number | null; split_percent_after_payouts?: string | null }): string | null {
  if (p.split_after_payouts === null || p.split_after_payouts === undefined || !p.split_percent_after_payouts) return null;
  return `${p.split_percent_after_payouts} % after ${p.split_after_payouts.toString()} paid payouts, more with scaling`;
}

export function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  const suffix = teen ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${suffix}`;
}

const STAGE_NAMES: Record<Stage["stage"], string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };

function StageRules({ stage }: { stage: Stage }) {
  const t = useT();
  return (
    <div className="stage">
      <h4>{t(STAGE_NAMES[stage.stage])}</h4>
      <dl className="facts">
        {stage.profit_target_percent !== null && (
          <>
            <dt>{t("Profit target")}</dt>
            <dd>{formatPercent(stage.profit_target_percent)}</dd>
          </>
        )}
        <dt>{t("Daily loss limit")}</dt>
        <dd>{formatPercent(stage.daily_loss_percent)}</dd>
        <dt>{t("Maximum loss")}</dt>
        <dd>
          <span className="nowrap">{formatPercent(stage.max_loss_percent)}</span> ({t(lossKindLabel(stage.max_loss_kind))})
        </dd>
        <dt>{t("Minimum trading days")}</dt>
        <dd>{stage.min_trading_days}</dd>
        <dt>{t("Consistency")}</dt>
        <dd>
          {stage.consistency_percent === null ? (
            "none"
          ) : (
            <>{t("best day at most {span}", { span: <span className="nowrap">{formatPercent(stage.consistency_percent)}</span> })}</>
          )}
        </dd>
      </dl>
    </div>
  );
}

/** What each add-on does (D-13.18). */
export const ADDON_TEXT: Record<string, string> = {
  split90: "90 % profit split from your first payout",
  swing: "Swing: hold over news and weekends (leverage up to 1:30)",
  swapfree: tk("No swap on the first 5 nights of each position"),
};

/** `percent` (exact text, "15" or "12.5") of `cents`, rounded down, as the
server prices it. Whole numbers only, so the result is exact. */
export function percentOf(cents: number, percent: string): number {
  const [whole = "", part = ""] = percent.split(".");
  const scale = 10 ** part.length;
  return Math.floor((cents * Number(whole + part)) / (100 * scale));
}

/** The server's price for an order before it is placed (`POST /me/quote`, D-15.77). */
export interface Quote {
  list_price_cents: number;
  discount_kind: string;
  discount_percent: string | null;
  discount_cents: number;
  addon_cents: number;
  price_cents: number;
}

/** A discount code as typed: capitals, digits and hyphens only. */
export function cleanCode(text: string): string {
  return text.toUpperCase().replace(/[^A-Z0-9-]/g, "").slice(0, 32);
}

function ProductCard({ product, onBuy, busy, code }: { product: Product; onBuy: (size: number, addons: string[], code: string | null, price: number | undefined) => void; busy: boolean; code: string | null }) {
  const t = useT();
  const api = useApi();
  const first = product.sizes[0]?.size_cents ?? 0;
  const [size, setSize] = useState(first);
  const [chosen, setChosen] = useState<string[]>([]);
  // the code's effect on this card: the server's quote, or why it does not apply
  const [quoted, setQuoted] = useState<{ key: string; quote: Quote | null; refused: string | null } | null>(null);
  const list = product.sizes.find((s) => s.size_cents === size)?.price_cents;
  const offered = product.addons ?? [];
  const key = `${code ?? ""}|${String(size)}|${chosen.join(",")}`;
  useEffect(() => {
    if (code === null) return;
    let live = true;
    api.post<Quote>("/me/quote", { product_id: product.id, size_cents: size, code, ...(chosen.length > 0 ? { addons: chosen } : {}) }).then(
      (quote) => {
        if (live) setQuoted({ key, quote, refused: null });
      },
      (e: unknown) => {
        if (!live) return;
        const reason = e instanceof ApiError ? e.code : null;
        const text = reason === "unknown_code" ? t("This code is not valid.") : reason === "code_used" ? t("You have used this code already.") : t("This code does not apply to this account.");
        setQuoted({ key, quote: null, refused: text });
      },
    );
    return () => {
      live = false;
    };
  }, [api, code, key, product.id, size, chosen, t]);
  const own = code !== null && quoted?.key === key ? quoted : null;
  const computed = list === undefined ? undefined : list + offered.filter((a) => chosen.includes(a.id)).reduce((sum, a) => sum + percentOf(list, a.price_percent), 0);
  const price = own?.quote?.price_cents ?? computed;
  const applies = own?.quote !== null && own?.quote !== undefined && own.quote.discount_kind === "code";
  const id = `size-${product.id}`;
  return (
    <Card
      title={product.name}
      actions={
        <Button
          busy={busy}
          onClick={() => {
            onBuy(size, chosen, applies ? code : null, price);
          }}
        >{t("Buy {size} for {price}", { size: formatSize(size), price: price === undefined ? "—" : formatCents(price) })}</Button>
      }
    >
      {own === null ? null : applies && own.quote !== null ? (
        <p className="code-applied">{t("Code {code}: {percent} % off, {amount} saved.", { code: code ?? "", percent: own.quote.discount_percent ?? "0", amount: formatCents(own.quote.discount_cents) })}</p>
      ) : (
        <p className="muted">{own.refused ?? t("This code does not apply to this account.")}</p>
      )}
      <div className="product-choose">
        <p className="split">{t("{profit_split_percent} % profit split", { profit_split_percent: product.profit_split_percent })}</p>
        {ladderText(product) === null ? null : <p className="split-ladder muted">{ladderText(product)}</p>}
        {product.retake_discount_percent ? (
          <p className="muted">{t("After a breach: one retake of the same size at {retake_discount_percent} % off.", { retake_discount_percent: product.retake_discount_percent })}</p>
        ) : null}
        {product.fee_refund_with_payout !== null && (
          <p className="muted">{t("Fee refunded with your {ordinal} payout.", { ordinal: ordinal(product.fee_refund_with_payout) })}</p>
        )}
        <fieldset className="segmented">
          <legend>{t("Account size")}</legend>
          {product.sizes.map((s) => (
            <label key={s.size_cents} className="segment">
              <input
                type="radio"
                name={id}
                value={s.size_cents}
                checked={s.size_cents === size}
                onChange={() => {
                  setSize(s.size_cents);
                }}
              />
              <span>{formatSize(s.size_cents)}</span>
            </label>
          ))}
        </fieldset>
      </div>
      <div className="product-detail">
        <div className="stages">
          {product.stages.map((stage) => (
            <StageRules key={stage.rsv_id} stage={stage} />
          ))}
        </div>
        {offered.length > 0 ? (
          <fieldset className="addons product-addons">
            <legend>{t("Add-ons")}</legend>
            {offered.map((a) => (
              <label key={a.id} className="addon">
                <input
                  type="checkbox"
                  checked={chosen.includes(a.id)}
                  onChange={(e) => {
                    setChosen(e.target.checked ? [...chosen, a.id] : chosen.filter((c) => c !== a.id));
                  }}
                />
                <span>
                  {ADDON_TEXT[a.id] ?? a.id} <span className="muted nowrap">+{a.price_percent} %</span>
                </span>
              </label>
            ))}
          </fieldset>
        ) : null}
      </div>
    </Card>
  );
}

/** A purchase chosen and not yet confirmed (D-15.79). */
export interface Choice {
  product: Product;
  size: number;
  addons: string[];
  code: string | null;
  /** the price the card showed (the server's quote with a code); the order says the final one */
  price: number | undefined;
}

/** The summary before an order (build plan section 9, part A, line 13;
D-15.79): what is bought, for how much, and two boxes the trader ticks
before paying. */
export function CheckoutSummary({ choice, busy, onConfirm, onCancel }: { choice: Choice; busy: boolean; onConfirm: () => void; onCancel: () => void }) {
  const t = useT();
  const [policies, setPolicies] = useState(false);
  const [simulated, setSimulated] = useState(false);
  const { product } = choice;
  return (
    <section className="card checkout-summary" aria-label={t("Order summary")}>
      <h2>{t("Order summary")}</h2>
      <dl className="facts">
        <dt>{t("Challenge")}</dt>
        <dd>
          {formatSize(choice.size)} {product.name}
        </dd>
        {choice.addons.length > 0 ? (
          <>
            <dt>{t("Add-ons")}</dt>
            <dd>{choice.addons.map((a) => ADDON_TEXT[a] ?? a).join("; ")}</dd>
          </>
        ) : null}
        {choice.code !== null ? (
          <>
            <dt>{t("Discount code")}</dt>
            <dd>{choice.code}</dd>
          </>
        ) : null}
        <dt>{t("Price")}</dt>
        <dd>{choice.price === undefined ? "—" : formatCents(choice.price)}</dd>
        <dt>{t("Profit split")}</dt>
        <dd>{t("{profit_split_percent} %", { profit_split_percent: product.profit_split_percent })}</dd>
      </dl>
      <label className="field check">
        <input
          type="checkbox"
          checked={policies}
          onChange={(e) => {
            setPolicies(e.target.checked);
          }}
        />
        <span>
          {t("I have read and agree to the {policies}, including how refunds are given.", { policies: <PolicyNames /> })}
        </span>
      </label>
      <label className="field check">
        <input
          type="checkbox"
          checked={simulated}
          onChange={(e) => {
            setSimulated(e.target.checked);
          }}
        />
        <span>{t("I understand that challenge and funded accounts trade simulated money, and that the fee pays for an evaluation: it is not a deposit or an investment.")}</span>
      </label>
      <div className="actions">
        <Button busy={busy} disabled={!policies || !simulated} onClick={onConfirm}>
          {t("Confirm and pay {price}", { price: choice.price === undefined ? "" : formatCents(choice.price) })}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          {t("Change")}
        </Button>
      </div>
    </section>
  );
}

/** The policies in force, as links, for the first box. */
function PolicyNames() {
  const t = useT();
  const api = useApi();
  const [pages, setPages] = useState<{ slug: string; title: string }[] | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ slug: string; title: string }[]>("/policies").then(
      (found) => {
        if (live) setPages(found);
      },
      () => {
        if (live) setPages([]);
      },
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (pages === null || pages.length === 0) return <>{t("firm's terms and policies")}</>;
  return (
    <>
      {pages.map((p, i) => (
        <span key={p.slug}>
          {i > 0 ? ", " : ""}
          <Link href={`/legal/${p.slug}`}>{t(p.title)}</Link>
        </span>
      ))}
    </>
  );
}

/** A way to pay, as the firm attached it (rule AC13). */
export interface PayMethod {
  method_id: string;
  name: string;
  min_cents: number;
  max_cents: number; // 0: no maximum
  fixed_charge_cents: number;
  percent_charge: string;
  instructions: string;
}

export function ShopPage() {
  const t = useT();
  const api = useApi();
  const auth = useAuth();
  const me = useMe();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [order, setOrder] = useState<PlacedOrder | null>(null);
  const [paid, setPaid] = useState(false);
  const [methods, setMethods] = useState<PayMethod[]>([]);
  const [method, setMethod] = useState<string | null>(null);
  const [retakes, setRetakes] = useState<RetakeOffer[]>([]);
  const [trial, setTrial] = useState<TrialOffer | null>(null);
  const [trialAcc, setTrialAcc] = useState<string | null>(null);
  // a partner's usable commission pays a whole challenge (D-15.59)
  const [usable, setUsable] = useState(0);
  const [withCommission, setWithCommission] = useState(false);
  const ready = me.status === "ready";
  // a discount code (D-15.77): typed, or from a link's ?code=; applied when
  // the trader presses Apply, each card then asks the server for its price
  const [codeText, setCodeText] = useState(() => cleanCode(new URLSearchParams(window.location.search).get("code") ?? ""));
  const [entered, setEntered] = useState<string | null>(() => (codeText.length >= 3 ? codeText : null));
  const applied = ready ? entered : null;

  useEffect(() => {
    api.get<Product[]>("/catalogue").then(setProducts, setError);
    api.get<TrialOffer>("/trial").then(setTrial, () => {
      setTrial(null); // no trial shown when the offer cannot be read
    });
    api.get<PayMethod[]>("/payment-methods").then(
      (found) => {
        setMethods(found);
        setMethod(found[0]?.method_id ?? null);
      },
      () => {
        setMethods([]); // none attached: the checkout's own way to pay
      },
    );
  }, [api]);

  useEffect(() => {
    if (!ready) return;
    api.get<RetakeOffer[]>("/me/retakes").then(setRetakes, () => {
      setRetakes([]); // no offer shown when the list cannot be read
    });
    api.get<Referrals>("/me/referrals").then(
      (r) => {
        setUsable(r.on && r.spend && !r.stopped && !r.held ? Math.max(r.usable_cents, 0) : 0);
      },
      () => {
        setUsable(0); // no commission choice when it cannot be read
      },
    );
  }, [api, ready, order]);
  const commission = withCommission && usable > 0;

  // the purchase chosen, shown in the summary until confirmed (D-15.79)
  const [choice, setChoice] = useState<Choice | null>(null);
  const [only, setOnly] = useState<string | null>(null); // D-15.80: a product filter; null shows all side by side
  const choose = async (next: Choice) => {
    if (auth.status !== "signed_in") {
      await auth.signIn("/shop");
      return;
    }
    if (me.status === "unregistered") {
      navigate("/");
      return;
    }
    setOrder(null);
    setChoice(next);
    window.requestAnimationFrame(() => {
      try {
        document.querySelector(".checkout-summary")?.scrollIntoView({ block: "center" });
      } catch {
        // a page without scrolling (tests): nothing to do
      }
    });
  };
  const listPrice = (product: Product, size: number) => product.sizes.find((s) => s.size_cents === size)?.price_cents;

  const buy = async (product: Product, size: number, addons: string[] = [], code: string | null = null) => {
    if (auth.status !== "signed_in") {
      await auth.signIn("/shop");
      return;
    }
    if (me.status === "unregistered") {
      navigate("/");
      return;
    }
    setBusy(product.id);
    setError(null);
    setPaid(false);
    try {
      const landing = storedLanding(); // where the visit came from (D-15.52)
      const body = { product_id: product.id, size_cents: size, ...(addons.length > 0 ? { addons } : {}), ...(code === null ? {} : { code }), ...(commission ? { commission: true } : method === null ? {} : { method }), ...(landing === null ? {} : { landing }), consent: true }; // D-15.80: only the summary's confirm, both boxes ticked, reaches here
      setOrder(await api.post<PlacedOrder>("/orders", body));
      setChoice(null);
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(null);
    }
  };

  const startTrial = async () => {
    if (auth.status !== "signed_in") {
      await auth.signIn("/shop");
      return;
    }
    if (me.status === "unregistered") {
      navigate("/");
      return;
    }
    setBusy("trial");
    setError(null);
    try {
      const landing = storedLanding();
      const started = await api.post<PlacedOrder>("/me/trial", landing === null ? undefined : { landing });
      setTrialAcc(started.acc);
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(null);
    }
  };

  const pay = async (placed: PlacedOrder) => {
    setError(null);
    if (!SANDBOX_PAYMENT.test(placed.pay_url)) return; // only the API's own sandbox route
    try {
      await api.post(placed.pay_url); // sandbox: completes the payment
      setPaid(true);
      me.reload();
    } catch (reason) {
      setError(reason);
    }
  };

  return (
    <div className="page shop">
      <h1>{t("Challenges")}</h1>
      <p className="lead">{t("Pass the evaluation, then trade a funded account and keep most of the profit.")}</p>
      {error !== null && <Problem error={error} />}
      {methods.length > 0 && !commission && (
        <fieldset className="segmented pay-methods" aria-label={t("Pay with")}>
          <legend className="visually-hidden">{t("Pay with")}</legend>
          {methods.map((m) => (
            <label key={m.method_id} className="segment">
              <input
                type="radio"
                name="pay-method"
                checked={method === m.method_id}
                onChange={() => {
                  setMethod(m.method_id);
                }}
              />
              <span>{m.name}</span>
            </label>
          ))}
        </fieldset>
      )}
      {usable > 0 && (
        <label className="field check">
          <input
            type="checkbox"
            checked={withCommission}
            onChange={(e) => {
              setWithCommission(e.target.checked);
            }}
          />{" "}
          {t("Pay with my commission ({usable} usable)", { usable: formatCents(usable) })}
        </label>
      )}
      {choice !== null && (
        <CheckoutSummary
          key={`${choice.product.id}-${String(choice.size)}-${choice.addons.join(",")}-${choice.code ?? ""}`}
          choice={choice}
          busy={busy === choice.product.id}
          onConfirm={() => void buy(choice.product, choice.size, choice.addons, choice.code)}
          onCancel={() => {
            setChoice(null);
          }}
        />
      )}
      {order !== null && (
        <Card title={`Order ${order.ord}`}>
          <p>
            {formatSize(order.size_cents)} {order.product_id}: {formatCents(order.price_cents)}
          </p>
          {order.paid_with === "commission" ? (
            <Notice tone="ok">{t("Paid with your commission. Your account opens in a moment under Accounts.")}</Notice>
          ) : paid ? (
            <Notice tone="ok">{t("Payment received. Your account opens in a moment under Accounts.")}</Notice>
          ) : SANDBOX_PAYMENT.test(order.pay_url) ? (
            <Button onClick={() => void pay(order)}>{t("Complete payment (sandbox)")}</Button>
          ) : order.pay_url === "" ? (
            <ManualPayment order={order} />
          ) : outsideLink(order.pay_url) === null ? (
            <Notice tone="error">{t("The payment link could not be used. Please contact support.")}</Notice>
          ) : (
            <a className="button button-primary" href={order.pay_url} rel="noopener noreferrer">
              {t("Go to payment")}
            </a>
          )}
        </Card>
      )}
      {retakes.map((r) => {
        const product = (products ?? []).find((p) => p.id === r.product_id);
        if (product === undefined) return null;
        return (
          <Card
            key={r.of_ord}
            title={`Retake ${formatSize(r.size_cents)} ${product.name}`}
            actions={
              <Button busy={busy === product.id} onClick={() => void choose({ product, size: r.size_cents, addons: [], code: null, price: r.price_cents })}>{t("Retake for {price}", { price: formatCents(r.price_cents) })}</Button>
            }
          >
            <p>{t("{s} {discount_percent} % off after your breach.", { s: <s className="muted">{formatCents(r.list_price_cents)}</s>, discount_percent: r.discount_percent })}</p>
          </Card>
        );
      })}
      {/* "Help me choose" (plan section 10, line 8; D-15.51) above the products */}
      {products !== null && products.length > 0 ? (
        <HelpMeChoose
          products={products}
          busy={busy !== null}
          onBuy={(product, size) => void choose({ product, size, addons: [], code: null, price: listPrice(product, size) })}
        />
      ) : null}
      {ready ? (
        <form
          className="code-form"
          onSubmit={(e) => {
            e.preventDefault();
            setEntered(codeText.length >= 3 ? codeText : null);
          }}
        >
          <label className="field">
            <span>{t("Discount code")}</span>
            <input
              type="text"
              value={codeText}
              autoComplete="off"
              spellCheck={false}
              maxLength={32}
              onChange={(e) => {
                setCodeText(cleanCode(e.target.value));
              }}
            />
          </label>
          <Button type="submit" variant="secondary" disabled={codeText.length > 0 && codeText.length < 3}>
            {t("Apply")}
          </Button>
          {entered !== null && (
            <Button
              variant="secondary"
              onClick={() => {
                setEntered(null);
                setCodeText("");
              }}
            >
              {t("Remove code")}
            </Button>
          )}
        </form>
      ) : null}
      {products === null && error === null ? (
        <Loading />
      ) : (
        <>
          {(products ?? []).length > 1 && (
            <fieldset className="segmented product-filter">
              <legend className="visually-hidden">{t("Show")}</legend>
              {[null, ...(products ?? []).map((p) => p.id)].map((id) => (
                <label key={id ?? "all"} className="segment">
                  <input
                    type="radio"
                    name="product-filter"
                    checked={only === id}
                    onChange={() => {
                      setOnly(id);
                    }}
                  />
                  <span>{id === null ? t("All challenges") : ((products ?? []).find((p) => p.id === id)?.name ?? id)}</span>
                </label>
              ))}
            </fieldset>
          )}
        <div className="grid products">
          {(products ?? []).filter((p) => only === null || p.id === only).map((p) => (
            <ProductCard key={p.id} product={p} busy={busy === p.id} code={applied} onBuy={(size, addons, code, price) => void choose({ product: p, size, addons, code, price })} />
          ))}
        </div>
        </>
      )}
      {/* the free trial under the products (owner, 28 Nov) */}
      {trial?.on === true ? (
        <Card
          title={t("Free trial")}
          actions={
            trialAcc === null ? (
              <Button busy={busy === "trial"} variant="secondary" onClick={() => void startTrial()}>
                {t("Start free trial")}
              </Button>
            ) : (
              <Button
                onClick={() => {
                  navigate(`/accounts/${trialAcc}/access`);
                }}
              >
                {t("Open your trial")}
              </Button>
            )
          }
        >
          <p>{t("{size} {product}, stage 1 rules, {days} days. Free, one per trader. Practice only: no payout and no next stage.", { size: formatSize(trial.size_cents), product: (products ?? []).find((p) => p.id === trial.product_id)?.name ?? trial.product_id, days: trial.days })}</p>
        </Card>
      ) : null}
    </div>
  );
}
