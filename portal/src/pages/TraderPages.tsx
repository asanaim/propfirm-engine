import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import { ApiError } from "../api/client";
import type { LeaderboardRow, LeaderboardSize, Me, Order, Payout, Referrals } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatCents, formatDate, formatSize } from "../lib/money";
import { Link } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { browserPush, PushDenied, type PushBrowser } from "../lib/push";
import { WalletCard } from "./PayoutsPage";
import { PreferencesCard } from "./Preferences";
import { PayOrder } from "./PayOrder";

/** Pages a trader keeps, as FTMO's client area: profile, billing with
printable invoices, certificates for each stage passed and each payout,
and the public leaderboard. */

const PRODUCTS: Record<string, string> = { lite: tk("Lite"), classic: tk("Classic"), "one-step": "1-Step", instant: tk("Instant") };

export function productName(id: string): string {
  return PRODUCTS[id] ?? id;
}

export function countryName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

/** Basis points (hundredths of a percent) as signed text: 812 -> "+8.12%". */
export function gainText(bp: number): string {
  const sign = bp > 0 ? "+" : bp < 0 ? "-" : "";
  const abs = Math.abs(bp);
  return `${sign}${Math.floor(abs / 100).toString()}.${(abs % 100).toString().padStart(2, "0")}%`;
}

/** Signed in and registered, or the page's own message. */
export function Gate({ title, back, me, children }: { title: string; back: string; me: ReturnType<typeof useMe>; children: (me: Me) => React.ReactNode }) {
  const t = useT();
  const auth = useAuth();
  if (me.status === "loading") return <Loading />;
  if (me.status === "anonymous") {
    return (
      <div className="page">
        <h1>{title}</h1>
        <Button onClick={() => void auth.signIn(back)}>{t("Sign in")}</Button>
      </div>
    );
  }
  if (me.status === "unregistered") {
    return (
      <div className="page">
        <h1>{title}</h1>
        <Notice>{t("Create your trader profile first on the {link}.", { link: <Link href="/">{t("overview")}</Link> })}</Notice>
      </div>
    );
  }
  if (me.status === "error") return <Notice tone="error">{t(me.error)}</Notice>;
  return <>{children(me.me)}</>;
}

// --- profile --------------------------------------------------------------------

const IDENTITY: Record<string, string> = {
  verification: tk("Waiting for your identity check"),
  verification_declined: tk("Identity check declined"),
  checks: tk("Being checked"),
  review: tk("In review"),
  rejected: tk("Not approved"),
  contract: tk("Verified"),
  signature: tk("Verified"),
  signed: tk("Verified"),
  provisioned: tk("Verified"),
  failed: tk("Verified"),
};

/** The identity check state from the latest funded onboarding. */
export function identityState(me: Pick<Me, "onboardings">): string {
  const latest = [...me.onboardings].sort((a, b) => b.onb.localeCompare(a.onb))[0];
  return latest === undefined ? "Not needed yet: it comes with your first funded account" : (IDENTITY[latest.status] ?? latest.status);
}

interface MyTestimonial {
  id: number;
  quote: string;
  name: string;
  country: string;
  created_at: number;
  withdrawn_at: number | null;
}

/** Write a testimonial with consent, or withdraw it (rule AC09). The editors
choose which are shown; a withdrawn one leaves the site at once. */
export function TestimonialCard() {
  const t = useT();
  const api = useApi();
  const [mine, setMine] = useState<MyTestimonial[] | null>(null);
  const [consent, setConsent] = useState<{ wording: string; version: string } | null>(null);
  const [quote, setQuote] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  useEffect(() => {
    let live = true;
    api.get<MyTestimonial[]>("/me/testimonials").then(
      (r) => {
        if (live) setMine(r);
      },
      () => undefined,
    );
    api.get<{ wording: string; version: string }>("/testimonials/consent").then(
      (r) => {
        if (live) setConsent(r);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, round]);
  if (mine === null || consent === null) return null;
  const current = mine.find((t) => t.withdrawn_at === null);
  const act = async (run: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await run();
      setQuote("");
      setAgreed(false);
      setRound((r) => r + 1);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : t("Not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  if (current !== undefined) {
    return (
      <Card
        title={t("Your testimonial")}
        actions={
          <Button variant="secondary" disabled={busy} onClick={() => void act(() => api.post(`/me/testimonials/${String(current.id)}/withdraw`))}>
            {t("Withdraw")}
          </Button>
        }
      >
        <blockquote className="testimonial-own">{current.quote}</blockquote>
        <p className="muted">{t("Shown as {name}, {country_name}, if the editors choose it. Withdrawing takes it off the site at once.", { name: current.name, country_name: countryName(current.country) })}</p>
        {error !== null ? <Notice tone="error">{error}</Notice> : null}
      </Card>
    );
  }
  const length = quote.trim().length;
  return (
    <Card
      title={t("Write a testimonial")}
      actions={
        <Button disabled={busy || !agreed || length < 20} onClick={() => void act(() => api.post("/me/testimonials", { quote, consent: consent.version }))}>
          {t("Send")}
        </Button>
      }
    >
      <label className="field">
        <span>{t("In your own words, without amounts or percentages")}</span>
        <textarea
          rows={4}
          maxLength={500}
          value={quote}
          onChange={(e) => {
            setQuote(e.target.value);
          }}
        />
        <span className="muted">{t("{length} of 500 characters (at least 20)", { length })}</span>
      </label>
      <label className="addon">
        <input
          type="checkbox"
          checked={agreed}
          onChange={(e) => {
            setAgreed(e.target.checked);
          }}
        />
        <span>{consent.wording}</span>
      </label>
      {error !== null ? <Notice tone="error">{error}</Notice> : null}
    </Card>
  );
}

/** The weekly account statement by email (D-15.10): on until turned off. */
export function StatementSwitch() {
  const t = useT();
  const api = useApi();
  const [wanted, setWanted] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ wanted: boolean }>("/me/statements").then(
      (r) => {
        if (live) setWanted(r.wanted);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (wanted === null) return null;
  const change = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.put<{ wanted: boolean }>("/me/statements", { wanted: !wanted });
      setWanted(r.wanted);
    } catch {
      setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card
      title={t("Weekly statement")}
      actions={
        <Button variant="secondary" disabled={busy} onClick={() => void change()}>
          {wanted ? t("Turn off") : t("Turn on")}
        </Button>
      }
    >
      <p>
        {wanted
          ? t("Every Saturday we email you an analysis of each open account: the week's result, the room to your loss limits and the target still to make.")
          : t("You do not receive the weekly statement.")}
      </p>
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

/** Browser notifications in this browser (rule AC12, D-15.42): shown only
once the firm has switched push on. */
export function PushSwitch({ browser = browserPush }: { browser?: PushBrowser }) {
  const t = useT();
  const api = useApi();
  const [key, setKey] = useState<string | null>(null);
  const [on, setOn] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ key: string | null }>("/me/push").then(
      (r) => {
        if (!live || r.key === null) return;
        const found = r.key;
        const here = browser.supported() ? browser.current().catch(() => null) : Promise.resolve(null);
        void here.then((address) => {
          if (!live) return;
          setKey(found);
          setOn(address !== null);
        });
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, browser]);
  if (key === null || on === null) return null;
  const title = t("Browser notifications");
  if (!browser.supported()) {
    return (
      <Card title={title}>
        <p>{t("This browser cannot show notifications. On some phones, add the portal to your home screen first, then open it from there.")}</p>
      </Card>
    );
  }
  const turnOn = async () => {
    const address = await browser.subscribe(key);
    try {
      await api.post("/me/push", address);
    } catch (e) {
      await browser.unsubscribe().catch(() => null);
      throw e;
    }
  };
  const turnOff = async () => {
    const endpoint = await browser.unsubscribe();
    if (endpoint !== null) await api.post("/me/push/off", { endpoint });
  };
  const change = async () => {
    setBusy(true);
    setError(null);
    try {
      if (on) await turnOff();
      else await turnOn();
      browser.setOffHere(on);
      setOn(!on);
    } catch (e) {
      if (e instanceof PushDenied) setError(t("This browser blocks notifications from the portal. Allow them in the browser's site settings, then try again."));
      else if (e instanceof ApiError && e.code === "too_many") setError(t("Notifications are on in 10 browsers already. Turn them off in one of them first."));
      else setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card
      title={title}
      actions={
        <Button variant="secondary" disabled={busy} onClick={() => void change()}>
          {on ? t("Turn off") : t("Turn on")}
        </Button>
      }
    >
      <p>
        {on
          ? t("This browser shows a notification when we email you about your accounts, payouts or tickets, and an early warning when an account nears a loss limit. Emails are still sent.")
          : t("Turn on to see a notification in this browser when we email you about your accounts, payouts or tickets, and an early warning when an account nears a loss limit.")}
      </p>
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

function LeaderboardSwitch() {
  const t = useT();
  const api = useApi();
  const [visible, setVisible] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ visible: boolean }>("/me/leaderboard").then(
      (r) => {
        if (live) setVisible(r.visible);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (visible === null) return null;
  const change = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.put<{ visible: boolean }>("/me/leaderboard", { visible: !visible });
      setVisible(r.visible);
    } catch {
      setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card
      title={t("Leaderboard")}
      actions={
        <Button variant="secondary" disabled={busy} onClick={() => void change()}>
          {visible ? t("Hide me") : t("Show me")}
        </Button>
      }
    >
      <p>
        {visible
          ? t("Your funded accounts can appear on the public leaderboard, with your first name, the initial of your last name and your country. Your paid payouts can appear on the proof page, with your first name and initial.")
          : t("You are hidden from the public leaderboard and the proof page's payout list.")}
      </p>
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

type MarketingChannel = "notice" | "push" | "email";

interface MarketingChoices {
  on: boolean;
  email_offered: boolean;
  choices: Record<MarketingChannel, boolean>;
  wording: Record<MarketingChannel, string>;
  version: string;
}

const MARKETING_TITLES: Record<MarketingChannel, string> = {
  notice: tk("On the portal's home page"),
  push: tk("As browser notifications"),
  email: tk("By email"),
};

/** Offers and news, each channel on or off, kept with the wording shown
(plan section 11, line 3; rule AC25; D-15.54). Email appears only while the
firm sends marketing emails. */
export function MarketingSwitch() {
  const t = useT();
  const api = useApi();
  const [m, setM] = useState<MarketingChoices | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<MarketingChoices>("/me/marketing").then(
      (r) => {
        if (live) setM(r);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (m === null || !m.on) return null;
  const channels: MarketingChannel[] = m.email_offered ? ["notice", "push", "email"] : ["notice", "push"];
  const change = async (channel: MarketingChannel) => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.put<{ choices: Record<MarketingChannel, boolean> }>("/me/marketing", {
        channel,
        on: !m.choices[channel],
        version: m.version,
      });
      setM({ ...m, choices: r.choices });
    } catch {
      setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={t("Offers and news")}>
      <p>{t("Messages about new products and offers, apart from the notices about your accounts, payouts and tickets.")}</p>
      <ul className="choice-list">
        {channels.map((c) => (
          <li key={c}>
            <strong>{t(MARKETING_TITLES[c])}</strong>{" "}
            <span className="muted">{m.choices[c] ? t("On") : t("Off")}</span>
            <p className="muted small">{m.wording[c]}</p>
            <Button variant="secondary" disabled={busy} onClick={() => void change(c)}>
              {m.choices[c] ? t("Turn off") : t("Turn on")}
            </Button>
          </li>
        ))}
      </ul>
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

/** Whether the trader is asked for a review after a paid payout or an
account that ended (D-15.57). Shown only while the firm asks for reviews. */
export function ReviewSwitch() {
  const t = useT();
  const api = useApi();
  const [r, setR] = useState<{ offered: boolean; wanted: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ offered: boolean; wanted: boolean }>("/me/review-choice").then(
      (got) => {
        if (live) setR(got);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (r === null || !r.offered) return null;
  const change = async () => {
    setBusy(true);
    setError(null);
    try {
      const got = await api.put<{ wanted: boolean }>("/me/review-choice", { wanted: !r.wanted });
      setR({ ...r, wanted: got.wanted });
    } catch {
      setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={t("Review requests")}>
      <p>{t("After a payout is paid or an account ends, we may ask you for an honest review on a public review site. Nothing is offered for it.")}</p>
      <p>
        <strong>{r.wanted ? t("On") : t("Off")}</strong>{" "}
        <Button variant="secondary" disabled={busy} onClick={() => void change()}>
          {r.wanted ? t("Turn off") : t("Turn on")}
        </Button>
      </p>
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

/** The trader's referral link and what it has earned (D-14.15). */
export function ReferralsCard() {
  const t = useT();
  const api = useApi();
  const [r, setR] = useState<Referrals | null>(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    api.get<Referrals>("/me/referrals").then(setR, () => {
      setR(null); // not shown when it cannot be read
    });
  }, [api]);
  if (r === null || !r.on || r.code === null) return null;
  const link = `${window.location.origin}/?ref=${r.code}`;
  return (
    <Card title={t("Refer a trader")}>
      <p>{t("Share your link. When a new trader signs up with it, you earn {commission_percent} % of what they pay for their first account, available {holdback_days} days after they pay.", { commission_percent: r.commission_percent, holdback_days: r.holdback_days })}</p>
      <p className="referral-link">
        <code>{link}</code>{" "}
        <Button
          variant="secondary"
          onClick={() => {
            void navigator.clipboard.writeText(link).then(
              () => {
                setCopied(true);
              },
              () => {
                setCopied(false);
              },
            );
          }}
        >
          {copied ? t("Copied") : t("Copy link")}
        </Button>
      </p>
      <dl className="facts">
        <dt>{t("Traders referred")}</dt>
        <dd>{r.referred}</dd>
        <dt>{t("Earned")}</dt>
        <dd>{formatCents(r.accrued_cents)}</dd>
        <dt>{t("Available")}</dt>
        <dd>{formatCents(r.available_cents)}</dd>
      </dl>
      <p>
        <Link href="/partner">{t("Open the partner area")}</Link>
      </p>
    </Card>
  );
}

/** Personal tokens for the read-only trader API (plan section 10, line 6;
D-15.65): a program reads the trader's accounts, objectives, closed trades
and payouts with one. A new token is shown once; the platform keeps only
its hash. Shown only while the API is switched on. */
export interface ApiToken {
  tok: string;
  name: string;
  hint: string;
  created_at: number;
  expires_at: number;
  revoked_at: number | null;
  last_used_day: number | null;
  state: "active" | "expired" | "revoked";
}

interface ApiTokens {
  on: boolean;
  max_tokens: number;
  days: number;
  per_minute: number;
  tokens: ApiToken[];
}

const TOKEN_STATES: Record<ApiToken["state"], string> = {
  active: tk("Active"),
  expired: tk("Expired"),
  revoked: tk("Revoked"),
};

export function ApiTokensCard() {
  const t = useT();
  const api = useApi();
  const [k, setK] = useState<ApiTokens | null>(null);
  const [name, setName] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<ApiTokens>("/me/api-tokens").then(
      (got) => {
        if (live) setK(got);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (k === null || !k.on) return null;
  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      const made = await api.post<ApiToken & { token: string }>("/me/api-tokens", { name: name.trim() });
      const { token, ...record } = made;
      setK({ ...k, tokens: [record, ...k.tokens] });
      setShown(token);
      setCopied(false);
      setName("");
    } catch (e) {
      setError(
        e instanceof ApiError && e.code === "too_many"
          ? t("You hold {max_tokens} live tokens, the most allowed. Revoke one first.", { max_tokens: k.max_tokens })
          : t("The token was not made. Try again."),
      );
    } finally {
      setBusy(false);
    }
  };
  const revoke = async (tok: string) => {
    setBusy(true);
    setError(null);
    try {
      const got = await api.post<ApiToken>(`/me/api-tokens/${tok}/revoke`, {});
      setK({ ...k, tokens: k.tokens.map((x) => (x.tok === tok ? got : x)) });
    } catch {
      setError(t("The token was not revoked. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={t("API tokens")}>
      <p>{t("A program you run can read your accounts, objectives, closed trades and payouts with a token. It cannot trade, pay or change anything. Prices are not included.")}</p>
      <p className="muted small">
        {t("A token lasts {days} days, makes up to {per_minute} requests a minute, and you can hold {max_tokens}. Send it as: Authorization: Bearer followed by the token.", { days: k.days, per_minute: k.per_minute, max_tokens: k.max_tokens })}
      </p>
      {shown === null ? null : (
        <Notice tone="ok">
          <p>{t("Copy your token now. It is not shown again.")}</p>
          <p className="referral-link">
            <code>{shown}</code>{" "}
            <Button
              variant="secondary"
              onClick={() => {
                void navigator.clipboard.writeText(shown).then(
                  () => {
                    setCopied(true);
                  },
                  () => {
                    setCopied(false);
                  },
                );
              }}
            >
              {copied ? t("Copied") : t("Copy token")}
            </Button>{" "}
            <Button
              variant="quiet"
              onClick={() => {
                setShown(null);
              }}
            >
              {t("Done")}
            </Button>
          </p>
        </Notice>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void make();
        }}
      >
        <label>
          {t("Token name")}{" "}
          <input value={name} maxLength={40} onChange={(e) => {
              setName(e.target.value);
            }} />
        </label>{" "}
        <Button type="submit" disabled={busy || name.trim() === ""}>
          {t("Make a token")}
        </Button>
      </form>
      {k.tokens.length === 0 ? null : (
        <ul className="choice-list">
          {k.tokens.map((x) => (
            <li key={x.tok}>
              <strong>{x.name}</strong> <code>{x.hint}…</code>{" "}
              <span className="muted">{t(TOKEN_STATES[x.state])}</span>
              <p className="muted small">
                {t("Made {made}, ends {ends}. Last used: {used}.", {
                  made: formatDate(x.created_at),
                  ends: formatDate(x.expires_at),
                  used: x.last_used_day === null ? t("never") : formatDate(x.last_used_day),
                })}
              </p>
              {x.state === "active" ? (
                <Button variant="secondary" disabled={busy} onClick={() => void revoke(x.tok)}>
                  {t("Revoke")}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

export function ProfilePage() {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("Profile")} back="/profile" me={me}>
      {(m) => (
        <div className="page narrow">
          <h1>{t("Profile")}</h1>
          <Card title={t("Personal details")}>
            <dl className="facts">
              <dt>{t("Name")}</dt>
              <dd>{m.full_name}</dd>
              <dt>{t("Email")}</dt>
              <dd>{m.email}</dd>
              <dt>{t("Date of birth")}</dt>
              <dd>{m.date_of_birth}</dd>
              <dt>{t("Country of residence")}</dt>
              <dd>{countryName(m.residence_country)}</dd>
              <dt>{t("Client number")}</dt>
              <dd>{m.cif}</dd>
              <dt>{t("Member since")}</dt>
              <dd>{formatDate(m.created_at)}</dd>
              <dt>{t("Identity check")}</dt>
              <dd>{identityState(m)}</dd>
            </dl>
            <p className="muted">
              {t("Your name, date of birth and country must match your identity documents, so they are not changed here. To correct one, write to support.")}
            </p>
          </Card>
          <Card title={t("Sign-in and security")}>
            <p>{t("Password, email for sign-in and the authenticator app are managed on the security page.")}</p>
            <Link className="button button-secondary" href="/security">
              {t("Security")}
            </Link>
          </Card>
          <PreferencesCard />
          <WalletCard />
          <LeaderboardSwitch />
          {m.accounts.length > 0 ? <StatementSwitch /> : null}
          <PushSwitch />
          <MarketingSwitch />
          <ReviewSwitch />
          {m.accounts.length > 0 ? <TestimonialCard /> : null}
          <ReferralsCard />
          {m.accounts.length > 0 ? <ApiTokensCard /> : null}
          <Card title={t("Billing and certificates")}>
            <p>{t("{link}: your orders and invoices. {link2}: your certificates, signed agreements and invoices.", { link: <Link href="/billing">{t("Billing")}</Link>, link2: <Link href="/documents">{t("Documents")}</Link> })}</p>
          </Card>
        </div>
      )}
    </Gate>
  );
}

// --- billing --------------------------------------------------------------------

const ORDER_STATUS: Record<string, string> = { pending: tk("Awaiting payment"), paid: tk("Paid"), provisioned: tk("Paid"), failed: tk("Failed") };

export function isInvoiced(o: Pick<Order, "paid_at">): boolean {
  return o.paid_at !== null;
}

const BILLING_FILTERS: [string, string, (o: Order) => boolean][] = [
  ["all", tk("All"), () => true],
  ["paid", tk("Paid"), (o) => o.status === "paid" || o.status === "provisioned"],
  ["pending", tk("Awaiting payment"), (o) => o.status === "pending"],
  ["failed", tk("Failed"), (o) => o.status === "failed"],
];

/** Billing (D-15.87): every order with a status filter, an invoice for each
paid one, and a pay button on one awaiting payment. */
export function BillingPage() {
  const t = useT();
  const me = useMe();
  const [filter, setFilter] = useState("all");
  return (
    <Gate title={t("Billing")} back="/billing" me={me}>
      {(m) => {
        const paid = m.orders.filter(isInvoiced);
        const total = paid.reduce((sum, o) => sum + o.price_cents, 0);
        const chosen = BILLING_FILTERS.find(([key]) => key === filter);
        const shown = chosen === undefined ? m.orders : m.orders.filter(chosen[2]);
        return (
          <div className="page">
            <h1>{t("Billing")}</h1>
            <p className="muted">{paid.length === 1
              ? t("{count} paid order, {total} in all. Open an invoice to print it or save it as a PDF.", { count: paid.length.toString(), total: formatCents(total) })
              : t("{count} paid orders, {total} in all. Open an invoice to print it or save it as a PDF.", { count: paid.length.toString(), total: formatCents(total) })}</p>
            {m.orders.length === 0 ? (
              <Card>
                <p>{t("No orders yet.")}</p>
                <Link className="button button-primary" href="/shop">
                  {t("Choose a challenge")}
                </Link>
              </Card>
            ) : (
              <>
                <fieldset className="segmented">
                  <legend className="visually-hidden">{t("Show orders")}</legend>
                  {BILLING_FILTERS.map(([key, label, keep]) => (
                    <label key={key} className="segment">
                      <input type="radio" name="billing-filter" checked={filter === key} onChange={() => { setFilter(key); }} />
                      <span>
                        {t(label)} ({m.orders.filter(keep).length})
                      </span>
                    </label>
                  ))}
                </fieldset>
                {shown.length === 0 ? (
                  <p className="muted">{t("No order with this status.")}</p>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <caption className="visually-hidden">{t("Your orders")}</caption>
                      <thead>
                        <tr>
                          <th scope="col">{t("Order")}</th>
                          <th scope="col">{t("Date")}</th>
                          <th scope="col">{t("Item")}</th>
                          <th scope="col">{t("Price")}</th>
                          <th scope="col">{t("Status")}</th>
                          <th scope="col">{t("Invoice or payment")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {shown.map((o) => (
                          <tr key={o.ord}>
                            <th scope="row">{o.ord}</th>
                            <td>{formatDate(o.created_at)}</td>
                            <td>
                              {productName(o.product_id)} {formatSize(o.size_cents)}
                            </td>
                            <td>{formatCents(o.price_cents)}</td>
                            <td>{t(ORDER_STATUS[o.status] ?? o.status)}</td>
                            <td>{isInvoiced(o) ? <Link href={`/billing/${o.ord}`}>{t("Invoice")}</Link> : o.status === "pending" ? <PayOrder ord={o.ord} onPaid={me.reload} /> : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </div>
        );
      }}
    </Gate>
  );
}

/** The seller's details as set under General in the back office. */
function useContact(): Record<string, string> {
  const api = useApi();
  const [contact, setContact] = useState<Record<string, string>>({});
  useEffect(() => {
    let live = true;
    api.get<Record<string, { fields: Record<string, string> } | undefined>>("/site").then(
      (s) => {
        if (live) setContact(s.contact?.fields ?? {});
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  return contact;
}

export function InvoicePage({ ord }: { ord: string }) {
  const t = useT();
  const me = useMe();
  const contact = useContact();
  return (
    <Gate title={t("Invoice")} back={`/billing/${ord}`} me={me}>
      {(m) => {
        const o = m.orders.find((x) => x.ord === ord);
        if (o === undefined || !isInvoiced(o)) return <Notice tone="error">{t("No invoice for this order.")}</Notice>;
        const discount = o.list_price_cents - o.price_cents;
        return (
          <div className="page narrow printable">
            <div className="print-actions">
              <Link href="/billing">{t("Back to billing")}</Link>
              <Button variant="secondary" onClick={() => { window.print(); }}>
                {t("Print or save as PDF")}
              </Button>
            </div>
            <article className="invoice" aria-labelledby="invoice-title">
              <header>
                <h1 id="invoice-title">{t("Invoice {ord}", { ord: o.ord })}</h1>
                <p>{t("Paid {date}", { date: formatDate(o.paid_at ?? o.created_at) })}</p>
              </header>
              <div className="invoice-parties">
                <div>
                  <h2>{t("From")}</h2>
                  <p>{contact.company_name ?? "pipridge"}</p>
                  {contact.address ? <p>{contact.address}</p> : null}
                  {contact.support_email ? <p>{contact.support_email}</p> : null}
                </div>
                <div>
                  <h2>{t("To")}</h2>
                  <p>{m.full_name}</p>
                  <p>{m.email}</p>
                  <p>{countryName(m.residence_country)}</p>
                  <p>{t("Client {cif}", { cif: m.cif })}</p>
                </div>
              </div>
              <table>
                <thead>
                  <tr>
                    <th scope="col">{t("Item")}</th>
                    <th scope="col">{t("Amount")}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>{t("{product} challenge, {size} account", { product: productName(o.product_id), size: formatSize(o.size_cents) })}</td>
                    <td>{formatCents(o.list_price_cents)}</td>
                  </tr>
                  {discount > 0 ? (
                    <tr>
                      <td>{o.discount_code ? t("Discount (code {code})", { code: o.discount_code }) : t("Discount")}</td>
                      <td>-{formatCents(discount)}</td>
                    </tr>
                  ) : null}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">{t("Total paid (USD)")}</th>
                    <td>{formatCents(o.price_cents)}</td>
                  </tr>
                </tfoot>
              </table>
              <p className="muted">{t("A fee for a trading evaluation on simulated accounts. Not a deposit; no investment.")}</p>
            </article>
          </div>
        );
      }}
    </Gate>
  );
}

/** A paid payout's statement (D-15.88), printable like an invoice: who
paid whom, the account, the trader's share, the method's charge, what was
sent and the transfer's reference. */
export function PayoutStatementPage({ po }: { po: string }) {
  const t = useT();
  const me = useMe();
  const api = useApi();
  const contact = useContact();
  const [found, setFound] = useState<Payout | null | undefined>(undefined);
  useEffect(() => {
    if (me.status !== "ready") return;
    let live = true;
    api.get<{ payouts: Payout[] }>("/me/payouts").then(
      (got) => {
        if (live) setFound(got.payouts.find((p) => p.po === po && p.status === "paid") ?? null);
      },
      () => {
        if (live) setFound(null);
      },
    );
    return () => {
      live = false;
    };
  }, [api, po, me.status]);
  return (
    <Gate title={t("Payout statement")} back={`/payouts/${po}`} me={me}>
      {(m) => {
        if (found === undefined) return <Loading />;
        if (found === null) return <Notice tone="error">{t("No statement for this payout.")}</Notice>;
        const p = found;
        const charge = p.charge_cents ?? 0;
        return (
          <div className="page narrow printable">
            <div className="print-actions">
              <Link href="/payouts">{t("Back to payouts")}</Link>
              <Button variant="secondary" onClick={() => { window.print(); }}>
                {t("Print or save as PDF")}
              </Button>
            </div>
            <article className="invoice" aria-labelledby="statement-title">
              <header>
                <h1 id="statement-title">{t("Payout statement {po}", { po: p.po })}</h1>
                <p>{t("Paid {date}", { date: formatDate(p.paid_at ?? p.requested_at) })}</p>
              </header>
              <div className="invoice-parties">
                <div>
                  <h2>{t("From")}</h2>
                  <p>{contact.company_name ?? "pipridge"}</p>
                  {contact.address ? <p>{contact.address}</p> : null}
                  {contact.support_email ? <p>{contact.support_email}</p> : null}
                </div>
                <div>
                  <h2>{t("To")}</h2>
                  <p>{m.full_name}</p>
                  <p>{m.email}</p>
                  <p>{countryName(m.residence_country)}</p>
                  <p>{t("Client {cif}", { cif: m.cif })}</p>
                </div>
              </div>
              <table>
                <thead>
                  <tr>
                    <th scope="col">{t("Item")}</th>
                    <th scope="col">{t("Amount")}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>{t("Your share of the profit on account {acc}, requested {date}", { acc: p.acc, date: formatDate(p.requested_at) })}</td>
                    <td>{formatCents(p.trader_amount_cents)}</td>
                  </tr>
                  {charge > 0 ? (
                    <tr>
                      <td>{t("Withdrawal method charge")}</td>
                      <td>-{formatCents(charge)}</td>
                    </tr>
                  ) : null}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">{t("Sent to you (USD)")}</th>
                    <td>{formatCents(p.net_cents ?? p.trader_amount_cents - charge)}</td>
                  </tr>
                </tfoot>
              </table>
              {p.provider_ref !== null ? <p>{t("Transfer reference: {ref}", { ref: <span className="mono">{p.provider_ref}</span> })}</p> : null}
              <p className="muted">{t("A reward under the trader agreement for results on a simulated account. Not a return on any deposit or investment.")}</p>
            </article>
          </div>
        );
      }}
    </Gate>
  );
}

// --- leaderboard ------------------------------------------------------------------

/** The public leaderboard (D-15.85, as FTMO's): all sizes together or one
tab per account size, each ranked on its own; the first three set apart
above the table. */
export function LeaderboardPage() {
  const t = useT();
  const api = useApi();
  const [board, setBoard] = useState<{ rows: LeaderboardRow[]; sizes?: LeaderboardSize[] } | null>(null);
  const [error, setError] = useState(false);
  const [size, setSize] = useState<number | null>(null); // null: all sizes
  useEffect(() => {
    let live = true;
    api.get<{ rows: LeaderboardRow[]; sizes?: LeaderboardSize[] }>("/leaderboard").then(
      (r) => {
        if (live) setBoard(r);
      },
      () => {
        if (live) setError(true);
      },
    );
    return () => {
      live = false;
    };
  }, [api]);
  const sizes = board?.sizes ?? [];
  const rows = board === null ? null : size === null ? board.rows : (sizes.find((s) => s.size_cents === size)?.rows ?? []);
  const podium = (rows ?? []).filter((r) => r.rank <= 3);
  return (
    <div className="page">
      <h1>{t("Leaderboard")}</h1>
      <p className="muted">
        {t("Funded traders ranked by their gain on the starting balance, updated every minute. Names show the first name and an initial; traders can hide themselves in their profile.")}
      </p>
      {error ? <Notice tone="error">{t("The leaderboard could not be loaded.")}</Notice> : null}
      {rows === null && !error ? <Loading /> : null}
      {sizes.length > 0 ? (
        <fieldset className="segmented">
          <legend className="visually-hidden">{t("Account size")}</legend>
          {[null, ...sizes.map((s) => s.size_cents)].map((value) => (
            <label key={value ?? "all"} className="segment">
              <input
                type="radio"
                name="leaderboard-size"
                checked={size === value}
                onChange={() => {
                  setSize(value);
                }}
              />
              <span>{value === null ? t("All sizes") : formatSize(value)}</span>
            </label>
          ))}
        </fieldset>
      ) : null}
      {rows !== null && rows.length === 0 ? (
        <Card>
          <p>{t("No funded traders on the board yet.")}</p>
        </Card>
      ) : null}
      {podium.length > 0 ? (
        <ol className="podium" aria-label={t("Top three")}>
          {podium.map((r) => (
            <li key={r.rank} className={`podium-${String(r.rank)}`}>
              <span className="podium-rank">{r.rank}</span>
              <strong>{r.name}</strong>
              <span className="muted">
                {countryName(r.country)} · {productName(r.product_id)} {formatSize(r.size_cents)}
              </span>
              <span className={r.gain_basis_points >= 0 ? "gain-up" : "gain-down"}>{gainText(r.gain_basis_points)}</span>
              <span>{formatCents(r.gain_cents)}</span>
            </li>
          ))}
        </ol>
      ) : null}
      {rows !== null && rows.length > 0 ? (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Leaderboard")}</caption>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">{t("Trader")}</th>
                <th scope="col">{t("Country")}</th>
                <th scope="col">{t("Account")}</th>
                <th scope="col">{t("Equity")}</th>
                <th scope="col">{t("Gain")}</th>
                <th scope="col">{t("Profit")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.rank} className={r.rank <= 3 ? "top-three" : undefined}>
                  <td>{r.rank}</td>
                  <th scope="row">{r.name}</th>
                  <td>{countryName(r.country)}</td>
                  <td>
                    {productName(r.product_id)} {formatSize(r.size_cents)}
                  </td>
                  <td>{r.equity_cents === undefined ? "—" : formatCents(r.equity_cents)}</td>
                  <td className={r.gain_basis_points >= 0 ? "gain-up" : "gain-down"}>{gainText(r.gain_basis_points)}</td>
                  <td>{formatCents(r.gain_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
