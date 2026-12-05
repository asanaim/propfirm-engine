import { useEffect, useMemo, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import { ApiError } from "../api/client";
import type { LeaderboardRow, Me, Order, Payout, Referrals } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatCents, formatDate, formatSize } from "../lib/money";
import { Link } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

/** Pages a trader keeps, as FTMO's client area: profile, billing with
printable invoices, certificates for each stage passed and each payout,
and the public leaderboard. */

const PRODUCTS: Record<string, string> = { lite: tk("Lite"), classic: tk("Classic"), "one-step": "1-Step", instant: tk("Instant") };
const STAGES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };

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
  if (me.status === "error") return <Notice tone="error">{me.error}</Notice>;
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
          ? t("Your funded accounts can appear on the public leaderboard, as your first name, the initial of your last name and your country.")
          : t("You are hidden from the public leaderboard.")}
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
          <LeaderboardSwitch />
          {m.accounts.length > 0 ? <StatementSwitch /> : null}
          {m.accounts.length > 0 ? <TestimonialCard /> : null}
          <ReferralsCard />
          <Card title={t("Billing and certificates")}>
            <p>{t("{link}: your orders and invoices. {link2}: one for each stage you pass and each payout.", { link: <Link href="/billing">{t("Billing")}</Link>, link2: <Link href="/certificates">{t("Certificates")}</Link> })}</p>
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

export function BillingPage() {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("Billing")} back="/billing" me={me}>
      {(m) => {
        const paid = m.orders.filter(isInvoiced);
        const total = paid.reduce((sum, o) => sum + o.price_cents, 0);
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
                      <th scope="col">{t("Invoice")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {m.orders.map((o) => (
                      <tr key={o.ord}>
                        <th scope="row">{o.ord}</th>
                        <td>{formatDate(o.created_at)}</td>
                        <td>
                          {productName(o.product_id)} {formatSize(o.size_cents)}
                        </td>
                        <td>{formatCents(o.price_cents)}</td>
                        <td>{ORDER_STATUS[o.status] ?? o.status}</td>
                        <td>{isInvoiced(o) ? <Link href={`/billing/${o.ord}`}>{t("Invoice")}</Link> : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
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

// --- certificates -----------------------------------------------------------------

export interface Certificate {
  id: string; // PRG… or PO…
  kind: "pass" | "payout";
  title: string;
  acc: string;
  detail: string;
  at: number;
}

/** A certificate for each stage passed and each payout paid, newest first. */
export function certificates(me: Pick<Me, "progressions">, payouts: readonly Payout[]): Certificate[] {
  const passes: Certificate[] = me.progressions.map((p) => ({
    id: p.prg,
    kind: "pass",
    title: `${STAGES[p.from_stage] ?? p.from_stage} passed`,
    acc: p.from_acc,
    detail: `${productName(p.product_id)} ${formatSize(p.size_cents)}`,
    at: p.passed_at,
  }));
  const paid: Certificate[] = payouts
    .filter((p) => p.status === "paid" && p.paid_at !== null)
    .map((p) => ({ id: p.po, kind: "payout", title: tk("Payout"), acc: p.acc, detail: formatCents(p.trader_amount_cents), at: p.paid_at ?? 0 }));
  return [...passes, ...paid].sort((a, b) => b.at - a.at || a.id.localeCompare(b.id));
}

function usePayouts(me: Me | null): Payout[] | null {
  const api = useApi();
  const [payouts, setPayouts] = useState<Payout[] | null>(null);
  const funded = useMemo(() => (me === null ? [] : me.accounts.filter((a) => a.stage === "funded").map((a) => a.acc)), [me]);
  useEffect(() => {
    if (me === null) return;
    let live = true;
    Promise.all(funded.map((acc) => api.get<Payout[]>(`/accounts/${acc}/payouts`).catch(() => [] as Payout[]))).then(
      (lists) => {
        if (live) setPayouts(lists.flat());
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, me, funded]);
  return payouts;
}

function CertificateList({ me }: { me: Me }) {
  const t = useT();
  const payouts = usePayouts(me);
  if (payouts === null) return <Loading />;
  const list = certificates(me, payouts);
  return (
    <div className="page">
      <h1>{t("Certificates")}</h1>
      {list.length === 0 ? (
        <Card>
          <p>{t("Pass a stage or receive a payout and its certificate appears here.")}</p>
        </Card>
      ) : (
        <div className="cert-grid">
          {list.map((c) => (
            <Link key={c.id} className="cert-tile" href={`/certificates/${c.id}`}>
              <span className="cert-kind">{c.kind === "pass" ? t("Stage passed") : t("Payout")}</span>
              <strong>{t(c.title)}</strong>
              <span>
                {t(c.detail)} · {c.acc}
              </span>
              <span className="muted">{formatDate(c.at)}</span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

export function CertificatesPage() {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("Certificates")} back="/certificates" me={me}>
      {(m) => <CertificateList me={m} />}
    </Gate>
  );
}

function CertificateView({ me, id }: { me: Me; id: string }) {
  const t = useT();
  const payouts = usePayouts(me);
  if (payouts === null) return <Loading />;
  const c = certificates(me, payouts).find((x) => x.id === id);
  if (c === undefined) return <Notice tone="error">{t("No such certificate.")}</Notice>;
  return (
    <div className="page printable">
      <div className="print-actions">
        <Link href="/certificates">{t("All certificates")}</Link>
        <Button variant="secondary" onClick={() => { window.print(); }}>
          {t("Print or save as PDF")}
        </Button>
      </div>
      <article className="certificate" aria-labelledby="cert-title">
        <img src="/brand/logo.svg" alt="" className="certificate-logo" />
        <p className="certificate-kicker">{c.kind === "pass" ? t("Certificate of achievement") : t("Certificate of payout")}</p>
        <h1 id="cert-title">{me.full_name}</h1>
        <p className="certificate-line">
          {c.kind === "pass" ? (
            <>{t("passed {strong} of the {detail} evaluation", { strong: <strong>{c.title.replace(" passed", "")}</strong>, detail: c.detail })}</>
          ) : (
            <>{t("received a payout of {strong}", { strong: <strong>{t(c.detail)}</strong> })}</>
          )}
        </p>
        <p className="certificate-meta">{t("Account {acc} · {at} · Reference {id}", { acc: c.acc, at: formatDate(c.at), id: c.id })}</p>
      </article>
    </div>
  );
}

export function CertificatePage({ id }: { id: string }) {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("Certificate")} back={`/certificates/${id}`} me={me}>
      {(m) => <CertificateView me={m} id={id} />}
    </Gate>
  );
}

// --- leaderboard ------------------------------------------------------------------

export function LeaderboardPage() {
  const t = useT();
  const api = useApi();
  const [rows, setRows] = useState<LeaderboardRow[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let live = true;
    api.get<{ rows: LeaderboardRow[] }>("/leaderboard").then(
      (r) => {
        if (live) setRows(r.rows);
      },
      () => {
        if (live) setError(true);
      },
    );
    return () => {
      live = false;
    };
  }, [api]);
  return (
    <div className="page">
      <h1>{t("Leaderboard")}</h1>
      <p className="muted">
        {t("Funded traders ranked by their gain on the starting balance, updated every minute. Names show the first name and an initial; traders can hide themselves in their profile.")}
      </p>
      {error ? <Notice tone="error">{t("The leaderboard could not be loaded.")}</Notice> : null}
      {rows === null && !error ? <Loading /> : null}
      {rows !== null && rows.length === 0 ? (
        <Card>
          <p>{t("No funded traders on the board yet.")}</p>
        </Card>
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
                <th scope="col">{t("Gain")}</th>
                <th scope="col">{t("Profit")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.rank}>
                  <td>{r.rank}</td>
                  <th scope="row">{r.name}</th>
                  <td>{countryName(r.country)}</td>
                  <td>
                    {productName(r.product_id)} {formatSize(r.size_cents)}
                  </td>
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
