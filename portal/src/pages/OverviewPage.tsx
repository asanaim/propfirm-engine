import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { AccountRecord, LiveAccount, Me, PlacedOrder, Product, TrialOffer } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Loading, Notice } from "../components/ui";
import { Ridge } from "../components/Ridge";
import { Terrain } from "../components/Terrain";
import { formatCents, formatPercent, formatSize } from "../lib/money";
import { Ring } from "../components/Gauges";
import { countdown, ImpactMark, type NewsEvent } from "./NewsPage";
import { useReveal, useTilt } from "../lib/motion";
import { Link, navigate } from "../router";
import { Problem } from "../components/Problem";
import { storedLanding } from "../lib/landing";
import { RegisterForm } from "./RegisterForm";
import { ClosedPage, useSiteStatus } from "../components/SiteStatus";
import { useSitePath, useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { outsideLink, SANDBOX_PAYMENT } from "../lib/links";
import { ManualPayment } from "./ShopPage";

export function OverviewPage() {
  const t = useT();
  const auth = useAuth();
  const me = useMe();
  const site = useSiteStatus();
  if (auth.status === "loading" || me.status === "loading") return <Loading />;
  if (me.status === "anonymous") {
    if (site.status.maintenance) {
      return (
        <div className="page narrow">
          <ClosedPage kind="maintenance" page={site.pages.maintenance} />
          <button type="button" className="button button-secondary" onClick={() => void auth.signIn("/")}>
            {t("Sign in")}
          </button>
        </div>
      );
    }
    return <Landing onSignIn={() => void auth.signIn("/")} onSignUp={() => void auth.signUp("/")} registering={site.status.registering} />;
  }
  if (me.status === "unregistered") {
    if (!site.status.registering) {
      // rule AC17: no new traders while closed or under maintenance
      const kind = site.status.maintenance ? "maintenance" : "registration_closed";
      return (
        <div className="page narrow">
          <ClosedPage kind={kind} page={site.pages[kind]} />
        </div>
      );
    }
    return (
      <div className="page narrow">
        <h1>{t("Welcome")}</h1>
        <RegisterForm onDone={me.reload} />
      </div>
    );
  }
  if (me.status === "error") return <Notice tone="error">{t(me.error)}</Notice>;
  return <Home me={me.me} mfa={auth.session?.mfa ?? false} />;
}

type Step = { text: string; href: string; action: string };

/** The one thing to do next, most urgent first. An order waiting for
payment is not one: the unpaid order reminder above it brings the trader
back to that order's own payment (D-15.61). */
export function nextStep(me: Me, live: Record<string, LiveAccount | undefined>): Step {
  const onboarding = me.onboardings.find((o) => ["verification", "verification_declined", "contract", "signature"].includes(o.status));
  if (onboarding) return { text: tk("You passed. Finish your funded onboarding to get your funded account."), href: "/funded", action: tk("Continue onboarding") };
  const passed = me.accounts.find((a) => live[a.acc]?.status === "passed");
  if (passed) return { text: `${passed.acc} passed its stage. Your next account is being prepared.`, href: "/accounts", action: tk("See accounts") };
  const active = me.accounts.map((a) => live[a.acc]).find((l) => l?.status === "active");
  if (active) {
    const target = active.target_balance_cents;
    const text =
      target === null
        ? `${active.account_id} is funded: trade within the loss limits and request a payout of your share.`
        : `${active.account_id}: ${formatCents(Math.max(0, target - active.balance_cents))} to the profit target.`;
    return { text, href: `/accounts/${active.account_id}`, action: tk("Open the account") };
  }
  return { text: "Start with a challenge: pass the evaluation and trade a funded account.", href: "/shop", action: tk("Choose a challenge") };
}

const STAGE_NAMES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };

function AccountTile({ record, live }: { record: AccountRecord; live: LiveAccount | undefined }) {
  const t = useT();
  if (live === undefined) {
    return (
      <li className="acct">
        <p className="acct-head">
          <strong>{record.acc}</strong>
        </p>
        <Loading label={t("Connecting")} />
      </li>
    );
  }
  const target = live.target_balance_cents;
  const initial = live.initial_balance_cents;
  const progress = target !== null && target > initial ? (live.balance_cents - initial) / (target - initial) : 0;
  const room = live.max_loss_limit_cents > 0 ? (live.equity_cents - live.max_floor_cents) / live.max_loss_limit_cents : 0;
  const roomTone = room > 0.5 ? "ok" : room > 0.2 ? "warn" : "danger";
  return (
    <li className="acct">
      <p className="acct-head">
        <strong>{record.acc}</strong>
        <span className={`badge badge-${live.status}`}>{live.status}</span>
      </p>
      <p className="muted">
        {formatSize(record.size_cents)} {record.product_id} · {t(STAGE_NAMES[live.rules.stage] ?? live.rules.stage)}
      </p>
      <p className="acct-balance">{formatCents(live.equity_cents)}</p>
      <div className="acct-rings">
        {target !== null && (
          <figure>
            <Ring value={progress} label={`${record.acc}: profit target reached`} tone="ok" size={72}>
              {Math.round(Math.min(1, Math.max(0, progress)) * 100)}%
            </Ring>
            <figcaption>{t("Target")}</figcaption>
          </figure>
        )}
        <figure>
          <Ring value={room} label={`${record.acc}: maximum loss room left`} tone={roomTone} size={72}>
            {Math.round(Math.min(1, Math.max(0, room)) * 100)}%
          </Ring>
          <figcaption>{t("Loss room")}</figcaption>
        </figure>
        <figure>
          <Ring value={live.rules.min_trading_days > 0 ? live.trading_days / live.rules.min_trading_days : 1} label={`${record.acc}: trading days`} tone="neutral" size={72}>
            {live.trading_days}/{live.rules.min_trading_days}
          </Ring>
          <figcaption>{t("Days")}</figcaption>
        </figure>
      </div>
      <Link className="button button-secondary" href={`/accounts/${record.acc}`}>{t("Open {acc}", { acc: record.acc })}</Link>
    </li>
  );
}

function UpcomingNews() {
  const t = useT();
  const api = useApi();
  const [events, setEvents] = useState<NewsEvent[] | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    api.get<NewsEvent[]>("/calendar").then(setEvents, () => {
      setEvents([]);
    });
    const t = window.setInterval(() => {
      setNow(Date.now());
    }, 30_000);
    return () => {
      window.clearInterval(t);
    };
  }, [api]);
  const next = (events ?? []).filter((e) => e.end_ts > now).slice(0, 3);
  return (
    <Card title={t("Restricted news next")} actions={<Link href="/news">{t("Full calendar")}</Link>}>
      {events === null ? (
        <Loading />
      ) : next.length === 0 ? (
        <p className="muted">{t("Nothing scheduled.")}</p>
      ) : (
        <ul className="mini-news">
          {next.map((e) => (
            <li key={e.event_id} className={e.restricted === false ? undefined : "restricted"}>
              <ImpactMark impact={e.impact} />
              <span>
                <strong>{e.title ?? e.event_id}</strong>
                <span className="muted">{t("in {countdown} · {join}", { countdown: countdown(e.start_ts - now), join: e.symbols.join(", ") })}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">{t("Binds funded accounts only.")}</p>
    </Card>
  );
}

/** A marketing message the firm approved (D-15.54): its words are staff's,
shown as written. */
export interface MarketingMessage {
  id: number;
  title: string;
  body: string;
  link: string;
  at: number;
}

const DISMISSED_KEY = "pipridge.messages.dismissed";

function readDismissed(): number[] {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(DISMISSED_KEY) ?? "[]");
    return Array.isArray(value) ? value.filter((v): v is number => typeof v === "number") : [];
  } catch {
    return [];
  }
}

function saveDismissed(ids: number[]) {
  try {
    window.localStorage.setItem(DISMISSED_KEY, JSON.stringify(ids.slice(-50)));
  } catch {
    // private mode: dismissed for this visit only
  }
}

/** Offers and news on the home page (plan section 11, line 3; D-15.54):
none while the trader turned portal notices off. Dismissed ones stay
hidden in this browser. */
export function MarketingNotices() {
  const t = useT();
  const api = useApi();
  const [messages, setMessages] = useState<MarketingMessage[]>([]);
  const [hidden, setHidden] = useState<number[]>(readDismissed);
  useEffect(() => {
    let live = true;
    api.get<MarketingMessage[]>("/me/messages").then(
      (r) => {
        if (live && Array.isArray(r)) setMessages(r);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  const shown = messages.filter((m) => !hidden.includes(m.id));
  if (shown.length === 0) return null;
  return (
    <section className="marketing-notices" aria-label={t("Offers and news")}>
      {shown.map((m) => (
        <Notice key={m.id} tone="info">
          <strong>{m.title}</strong>
          <p>{m.body}</p>
          <p>
            {m.link === "/" ? null : <Link href={m.link}>{t("Open")}</Link>}{" "}
            <button
              type="button"
              className="button button-secondary"
              onClick={() => {
                const next = [...hidden, m.id];
                setHidden(next);
                saveDismissed(next);
              }}
            >
              {t("Dismiss")}
            </button>
          </p>
        </Notice>
      ))}
      <p className="muted small">{t("Turn these off on your {link}.", { link: <Link href="/profile">{t("profile page")}</Link> })}</p>
    </section>
  );
}

/** A request for a review after a paid payout or an account that ended in
a breach (D-15.56, D-15.57): the firm's review page, the same for every
trader, with nothing about the trader in it. */
export interface ReviewRequest {
  kind: "payout" | "account";
  ref: string;
  at: number;
  amount_cents: number | null;
  url: string;
}

/** The review request on the home page (plan section 11, line 4; D-15.56,
D-15.57): shown after a payout is paid or an account ends, honest reviews
asked for, nothing offered. Opening the page or choosing "Not now" is
recorded, so it is not asked again for that payout or account; "Don't ask
again" turns requests off, as on the profile page. */
export function ReviewNotice() {
  const t = useT();
  const api = useApi();
  const [request, setRequest] = useState<ReviewRequest | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ request: ReviewRequest | null }>("/me/review-request").then(
      ({ request: r }) => {
        if (live && r && typeof r.url === "string" && r.url.startsWith("https://")) setRequest(r);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (request === null) return null;
  const hide = () => {
    // after the click, so the review page still opens from the link
    window.setTimeout(() => {
      setRequest(null);
    }, 0);
  };
  const answer = (value: "opened" | "dismissed") => {
    hide();
    api.post(`/me/review-request/${request.ref}`, { answer: value }).catch(() => undefined);
  };
  const stop = () => {
    hide();
    api.put("/me/review-choice", { wanted: false }).catch(() => undefined);
  };
  const heading =
    request.kind === "payout" && request.amount_cents !== null
      ? t("Your payout of {amount} was paid.", { amount: formatCents(request.amount_cents) })
      : t("Your account {acc} has ended.", { acc: request.ref });
  return (
    <Notice tone="info">
      <strong>{heading}</strong>
      <p>{t("Would you tell other traders how it went? An honest review helps them, good or bad. Nothing is offered for it.")}</p>
      <p>
        <a
          className="button"
          href={request.url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={() => {
            answer("opened");
          }}
        >
          {t("Write a review")}
        </a>{" "}
        <button
          type="button"
          className="button button-secondary"
          onClick={() => {
            answer("dismissed");
          }}
        >
          {t("Not now")}
        </button>{" "}
        <button
          type="button"
          className="button button-secondary"
          onClick={() => {
            stop();
          }}
        >
          {t("Don't ask again")}
        </button>
      </p>
    </Notice>
  );
}

/** An order the trader placed and has not paid (D-15.61), with where to pay
it: the provider's page, or a method paid by hand. */
export interface UnpaidOrder {
  ord: string;
  product_id: string;
  size_cents: number;
  price_cents: number;
  created_at: number;
  provider: string;
  pay_url: string;
  pay_instructions?: string;
  pay_reference?: string;
}

/** The payment link is usable here: the API's own sandbox route, a method
paid by hand (no link, with instructions), or an https page. */
function payable(o: UnpaidOrder): boolean {
  if (SANDBOX_PAYMENT.test(o.pay_url)) return true;
  if (o.pay_url === "") return typeof o.pay_instructions === "string" && o.pay_instructions !== "";
  return outsideLink(o.pay_url) !== null;
}

/** The unpaid order reminder on the home page (plan section 11, line 5;
D-15.61): shown on the next sign in after an order was placed and not paid,
no email. It brings the trader back to the same order and its payment; "Not
now" is recorded, so it is not shown again for that order. */
export function UnpaidNotice() {
  const t = useT();
  const api = useApi();
  const [order, setOrder] = useState<UnpaidOrder | null>(null);
  const [paid, setPaid] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    api.get<{ order: UnpaidOrder | null }>("/me/unpaid-order").then(
      ({ order: o }) => {
        if (live && o && payable(o)) setOrder(o);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (paid) return <Notice tone="ok">{t("Payment received. Your account opens in a moment under Accounts.")}</Notice>;
  if (order === null) return null;
  const notNow = () => {
    setOrder(null);
    api.post(`/me/unpaid-order/${order.ord}/not-now`).catch(() => undefined);
  };
  const paySandbox = async () => {
    setFailed(false);
    try {
      await api.post(order.pay_url); // sandbox: completes the payment
      setOrder(null);
      setPaid(true);
    } catch {
      setFailed(true);
    }
  };
  const later = (
    <button type="button" className="button button-secondary" onClick={notNow}>
      {t("Not now")}
    </button>
  );
  return (
    <Notice tone="info">
      <strong>{t("Your {size} {product} order {ord} is waiting for payment.", { size: formatSize(order.size_cents), product: order.product_id, ord: order.ord })}</strong>
      {failed && <p>{t("The payment could not be completed. Please try again.")}</p>}
      {SANDBOX_PAYMENT.test(order.pay_url) ? (
        <p>
          <Button onClick={() => void paySandbox()}>{t("Complete payment (sandbox)")}</Button> {later}
        </p>
      ) : order.pay_url === "" ? (
        <>
          <ManualPayment order={order} />
          <p>{later}</p>
        </>
      ) : (
        <p>
          <a className="button button-primary" href={order.pay_url} rel="noopener noreferrer">
            {t("Go to payment")}
          </a>{" "}
          {later}
        </p>
      )}
    </Notice>
  );
}

/** The signed-in home: the next thing to do, each account at a glance, the
next restricted releases. */
function Home({ me, mfa }: { me: Me; mfa: boolean }) {
  const t = useT();
  const api = useApi();
  const [live, setLive] = useState<Record<string, LiveAccount | undefined>>({});
  const accounts = [...me.accounts].sort((a, b) => b.created_at - a.created_at).slice(0, 6);
  const ids = accounts.map((a) => a.acc).join(",");
  useEffect(() => {
    let on = true;
    for (const acc of ids.split(",").filter(Boolean)) {
      api.get<LiveAccount>(`/accounts/${acc}`).then(
        (a) => {
          if (on) setLive((m) => ({ ...m, [acc]: a }));
        },
        () => undefined,
      );
    }
    return () => {
      on = false;
    };
  }, [api, ids]);
  const step = nextStep(me, live);
  const first = me.full_name.split(" ")[0] ?? me.full_name;
  return (
    <div className="page home">
      <h1>{t("Hello, {first}", { first })}</h1>
      <section className="next-step" aria-label={t("Next step")}>
        <p>{t(step.text)}</p>
        <Link className="button button-primary" href={step.href}>
          {step.action}
        </Link>
      </section>
      {!mfa && (
        <Notice tone="info">{t("Two-factor authentication is off for this sign-in. {link} before you request a payout.", { link: <Link href="/security">{t("Turn it on")}</Link> })}</Notice>
      )}
      <UnpaidNotice />
      <ReviewNotice />
      <MarketingNotices />
      <div className="home-grid">
        <section aria-labelledby="accounts-title">
          <div className="section-head">
            <h2 id="accounts-title">{t("Your accounts")}</h2>
            <Link href="/accounts">{t("All accounts")}</Link>
          </div>
          {accounts.length === 0 ? (
            <FirstAccount />
          ) : (
            <ul className="acct-list">
              {accounts.map((a) => (
                <AccountTile key={a.acc} record={a} live={live[a.acc]} />
              ))}
            </ul>
          )}
        </section>
        <UpcomingNews />
      </div>
    </div>
  );
}

/** A trader with no account yet (plan section 9, part A, line 14 and part
C; D-15.81): two ways in, side by side. The free trial (when on) opens at
once and leads to its access page; the challenge leads to the shop. */
export function FirstAccount() {
  const t = useT();
  const api = useApi();
  const [trial, setTrial] = useState<TrialOffer | null>(null);
  const [from, setFrom] = useState<number | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let on = true;
    api.get<TrialOffer>("/trial").then(
      (offer) => {
        if (on) setTrial(offer);
      },
      () => undefined,
    );
    api.get<Product[]>("/catalogue").then(
      (products) => {
        const prices = products.map(cheapest).filter((p): p is number => p !== undefined);
        if (on && prices.length > 0) setFrom(Math.min(...prices));
      },
      () => undefined,
    );
    return () => {
      on = false;
    };
  }, [api]);
  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const landing = storedLanding(); // where the visit came from (D-15.52)
      const opened = await api.post<PlacedOrder>("/me/trial", landing === null ? undefined : { landing });
      navigate(opened.acc === null ? "/accounts" : `/accounts/${opened.acc}/access`);
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="first-account">
      {error !== null && <Problem error={error} />}
      {trial?.on === true && (
        <Card
          title={t("Free trial")}
          actions={
            <Button busy={busy} variant="secondary" onClick={() => void start()}>
              {t("Start free trial")}
            </Button>
          }
        >
          <p>{t("{size}, stage 1 rules, {days} days. Free, one per trader. Practice only: no payout and no next stage.", { size: formatSize(trial.size_cents), days: trial.days })}</p>
        </Card>
      )}
      <Card
        title={t("Challenge")}
        actions={
          <Link className="button button-primary" href="/shop">
            {t("Choose a challenge")}
          </Link>
        }
      >
        <p>{from === undefined ? t("Pass the evaluation, then trade a funded account and request payouts of your share.") : t("From {price}. Pass the evaluation, then trade a funded account and request payouts of your share.", { price: formatCents(from) })}</p>
      </Card>
    </div>
  );
}

const STEPS: { title: string; text: string }[] = [
  { title: tk("Choose a challenge"), text: tk("Pick the evaluation and account size that suit how you trade.") },
  { title: tk("Pass the evaluation"), text: tk("Reach the profit target without breaking the daily or maximum loss.") },
  { title: tk("Trade a funded account"), text: tk("Same rules, simulated capital, no evaluation target.") },
  { title: tk("Get paid"), text: tk("Request a payout of your share of the profit.") },
];

function cheapest(p: Product): number | undefined {
  const prices = p.sizes.map((s) => s.price_cents);
  return prices.length === 0 ? undefined : Math.min(...prices);
}

/** A challenge card that tilts under the pointer, with a sheen that follows it. */
function Tile({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLLIElement>(null);
  useTilt(ref, 7);
  return (
    <li ref={ref} className="tile" data-reveal="">
      {children}
    </li>
  );
}

/** One home page section as the firm's editors approved it (rule AC07); its
figures already filled from the products in force (AC08). */
export interface SiteSection {
  fields: Record<string, string>;
  items: Record<string, string>[];
}
export type Site = Partial<Record<"hero" | "challenges" | "how" | "faq" | "stats" | "testimonials" | "partners", SiteSection>>;

/** The signed-out home page: what a challenge is, what it costs, how it works. */
function Landing({ onSignIn, onSignUp, registering }: { onSignIn: () => void; onSignUp: () => void; registering: boolean }) {
  const t = useT();
  const api = useApi();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [site, setSite] = useState<Site>({});
  const sitePath = useSitePath();
  useEffect(() => {
    api.get<Product[]>("/catalogue").then(setProducts, () => {
      setProducts([]);
    });
    api.get<Site>(sitePath).then(setSite, () => {
      setSite({}); // the page's own words
    });
  }, [api, sitePath]);
  const hero = site.hero?.fields;
  const how = site.how;
  const steps = how !== undefined && how.items.length > 0 ? how.items.map((i) => ({ title: i.title ?? "", text: i.text ?? "" })) : STEPS;
  // the questions the firm approved (rule AC07, D-15.38), else the page's own
  const faq = site.faq;
  const questions = faq !== undefined && faq.items.length > 0 ? faq.items.map((i) => ({ q: i.question ?? "", a: i.answer ?? "" })) : FAQ;
  const first = products?.[0]?.stages[0];
  const page = useRef<HTMLDivElement>(null);
  const heroArea = useRef<HTMLElement>(null);
  useReveal(page, [products]);
  const [webgl, setWebgl] = useState(true);
  const noWebgl = useCallback(() => {
    setWebgl(false);
  }, []);
  const split = products?.reduce((best, p) => Math.max(best, Number(p.profit_split_percent)), 0);
  return (
    <div className="landing" ref={page}>
      <section className="hero" aria-labelledby="hero-title" ref={heroArea}>
        {webgl ? <Terrain area={heroArea} onUnavailable={noWebgl} /> : null}
        <h1 id="hero-title">
          {hero?.title_line_1 ?? t("Trade the evaluation.")}
          <br />
          {hero?.title_line_2 ?? `Keep ${split === undefined || split === 0 ? "most" : `${split.toString()} %`} of the profit.`}
        </h1>
        <p className="lead">
          {hero?.lead ?? t("Prove your trading on a simulated account. Pass, and trade a funded account with a share of every profit.")}
        </p>
        <div className="row">
          {registering ? (
            <button type="button" className="button button-primary button-large" onClick={onSignUp}>
              {t("Get started")}
            </button>
          ) : null}
          <Link className={`button button-large ${registering ? "button-secondary" : "button-primary"}`} href="/shop">
            {hero?.button ?? t("Choose a challenge")}
          </Link>
        </div>
        <p className="hero-signin muted">{t("Already a trader? {button}", { button: <button type="button" className="link-button" onClick={onSignIn}>
            {t("Sign in")}
          </button> })}</p>
        <Ridge
          target={first?.profit_target_percent === null || first === undefined ? undefined : formatPercent(first.profit_target_percent)}
          maxLoss={first === undefined ? undefined : formatPercent(first.max_loss_percent)}
          area={heroArea}
          layers={!webgl}
        />
      </section>

      {site.stats !== undefined && site.stats.items.length > 0 ? (
        <section className="stats" aria-labelledby="stats-title" data-reveal="">
          <h2 id="stats-title" className="visually-hidden">
            {site.stats.fields.heading ?? t("In numbers")}
          </h2>
          <ul>
            {site.stats.items.map((i) => (
              <li key={`${i.label ?? ""}${i.value ?? ""}`}>
                <strong>{i.value}</strong>
                <span className="muted">{i.label}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {products !== null && products.length > 0 && (
        <section className="tiles" id="challenges" aria-labelledby="tiles-title">
          <h2 id="tiles-title" data-reveal="">
            {site.challenges?.fields.heading ?? t("Challenges")}
          </h2>
          <ul className="tile-list" aria-label={t("Challenges: swipe for more on a phone")}>
            {products.map((p) => {
              const from = cheapest(p);
              const evaluations = p.stages.filter((st) => st.stage !== "funded").length;
              return (
                <Tile key={p.id}>
                  <h3>{p.name}</h3>
                  <p className="tile-split">{t("{profit_split_percent} % profit split", { profit_split_percent: p.profit_split_percent })}</p>
                  <p className="muted">
                    {evaluations === 0
                      ? t("Funded from the start")
                      : evaluations === 1
                        ? t("One evaluation stage")
                        : `${evaluations.toString()} evaluation stages`}
                  </p>
                  <p className="tile-price">{from === undefined ? "" : `From ${formatCents(from)}`}</p>
                  <Link className="button button-primary" href="/shop">{t("Choose {name}", { name: p.name })}</Link>
                </Tile>
              );
            })}
          </ul>
        </section>
      )}

      <section className="how" id="how" aria-labelledby="how-title">
        <h2 id="how-title" data-reveal="">
          {how?.fields.heading ?? t("How it works")}
        </h2>
        <ol className="how-steps">
          {steps.map((s) => (
            <li key={s.title} data-reveal="">
              <h3>{t(s.title)}</h3>
              <p className="muted">{t(s.text)}</p>
            </li>
          ))}
        </ol>
        <p className="muted small">{how?.fields.footnote ?? t("All trading here is simulated. Each challenge's rules are shown before you buy.")}</p>
      </section>

      {site.testimonials !== undefined && site.testimonials.items.length > 0 ? (
        <section className="testimonials" aria-labelledby="testimonials-title" data-reveal="">
          <h2 id="testimonials-title">{site.testimonials.fields.heading ?? t("Traders say")}</h2>
          <ul>
            {site.testimonials.items.map((t) => (
              <li key={t.id}>
                <blockquote>{t.quote}</blockquote>
                <p>
                  <strong>{t.name}</strong> <span className="muted">{t.country}</span>
                </p>
                <p className="verified muted">{t.verified}</p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {site.partners !== undefined && site.partners.items.length > 0 ? (
        <section className="partners" aria-labelledby="partners-title" data-reveal="">
          <h2 id="partners-title">{site.partners.fields.heading ?? t("Partners")}</h2>
          <ul>
            {site.partners.items.map((p) => (
              <li key={p.name}>
                <img src={p.logo} alt={p.name} loading="lazy" />
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="faq" id="faq" aria-labelledby="faq-title">
        <h2 id="faq-title" data-reveal="">
          {site.faq?.fields.heading ?? t("Questions traders ask")}
        </h2>
        <div className="faq-list">
          {questions.map((q, n) => (
            <details key={`${n.toString()}:${q.q}`} data-reveal="">
              <summary>{q.q}</summary>
              <p className="muted">{q.a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="closing" aria-labelledby="closing-title" data-reveal="">
        <h2 id="closing-title">{t("Start your challenge today")}</h2>
        <p className="muted">{t("Pick an evaluation, trade it on a simulated account, and earn a share of the profit on a funded account.")}</p>
        <div className="row">
          {registering ? (
            <button type="button" className="button button-primary button-large" onClick={onSignUp}>
              {t("Get started")}
            </button>
          ) : null}
          <Link className="button button-secondary button-large" href="/shop">
            {t("See the challenges")}
          </Link>
        </div>
      </section>
    </div>
  );
}

/** Plain answers that hold for every product; figures live on each
challenge's own rules (rule AC08: no typed figures). */
const FAQ: { q: string; a: string }[] = [
  {
    q: tk("Is the trading real?"),
    a: "No. Every account here, in the evaluation and when funded, is simulated. You trade real market prices without risking your own money beyond the challenge fee.",
  },
  {
    q: tk("How do I join?"),
    a: tk("Press Get started, create your account with your email and a password, and add an authenticator app. Then choose a challenge and pay for it."),
  },
  {
    q: tk("What are the rules?"),
    a: "Each challenge shows its profit target, daily loss limit and maximum loss before you buy, and your account page shows them while you trade. The trading day resets at 17:00 New York time.",
  },
  {
    q: tk("What happens when I pass?"),
    a: tk("We check your identity with our provider (a photo ID and a selfie), review the account, and you sign the funded agreement. Then your funded account opens."),
  },
  {
    q: tk("How am I paid?"),
    a: tk("From a funded account you request a payout of your share of the profit. It is sent to your USDT wallet on the TRON network (TRC-20)."),
  },
  {
    q: tk("Can I trade during news?"),
    a: tk("On funded accounts, trading around the restricted high-impact releases shown in the economic calendar is not allowed. Evaluations are not restricted."),
  },
];
