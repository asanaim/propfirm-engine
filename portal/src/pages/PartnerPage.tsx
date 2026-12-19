import { type SyntheticEvent, useCallback, useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { CommissionCashout, PartnerIdentity, ReferredTrader, ReferralLine, Referrals } from "../api/types";
import { Problem } from "../components/Problem";
import { Button, Card, Loading, Notice } from "../components/ui";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { outsideLink, SANDBOX_KYC } from "../lib/links";
import { formatCents, formatDate } from "../lib/money";
import { Gate } from "./TraderPages";

const STATUS: Record<ReferralLine["status"], string> = {
  held: tk("Held"),
  available: tk("Available"),
  taken_back: tk("Taken back"),
};

const CASHOUT_STATUS: Record<CommissionCashout["status"], string> = {
  requested: tk("Waiting for review"),
  approved: tk("Approved, sending"),
  denied: tk("Declined"),
  cancelled: tk("Cancelled"),
  sent: tk("Sent"),
  paid: tk("Paid"),
};

/** Whole dollars and cents typed by the partner, in cents; null when the
text is not an amount (no rounding: at most two decimals). A comma is taken
only as a thousands separator in groups of three, so "75,50", which some
readers mean as 75.50, is refused rather than read as $7,550 (audit L19). */
export function dollarsToCents(text: string): number | null {
  const found = /^\$?\s*(\d{1,3}(?:,\d{3}){1,2}|\d{1,9})(?:\.(\d{1,2}))?$/.exec(text.trim());
  if (found === null) return null;
  const whole = Number((found[1] ?? "").replace(/,/g, ""));
  const part = found[2] === undefined ? 0 : Number(found[2].padEnd(2, "0"));
  return whole * 100 + part;
}

/** Where a referred trader stands (D-15.82). */
export function referredStatus(r: ReferredTrader): string {
  if (r.taken_back_at !== null) return tk("Commission taken back");
  if (r.earned_at !== null) return tk("Bought; commission earned");
  return tk("Signed up; no paid account yet");
}

/** The traders the partner brought (D-15.82): numbered, never named, so a
partner learns nothing about a person but whether the link worked. */
function ReferredList({ traders }: { traders: ReferredTrader[] }) {
  const t = useT();
  return (
    <Card title={t("Traders you referred")}>
      {traders.length === 0 ? (
        <p>{t("No one has signed up through your link yet.")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Traders you referred")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Trader")}</th>
                <th scope="col">{t("Signed up")}</th>
                <th scope="col">{t("Status")}</th>
                <th scope="col">{t("Commission")}</th>
              </tr>
            </thead>
            <tbody>
              {traders.map((r) => (
                <tr key={r.n}>
                  <td>{t("Trader {n}", { n: r.n })}</td>
                  <td>{formatDate(r.signed_up_at)}</td>
                  <td>{t(referredStatus(r))}</td>
                  <td>{r.commission_cents === null ? "—" : formatCents(r.commission_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

/** A text with a button that copies it. */
function CopyField({ label, value }: { label: string; value: string }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  return (
    <p className="referral-link">
      <span className="muted">{label}</span> <code>{value}</code>{" "}
      <Button
        variant="secondary"
        aria-label={t("Copy {what}", { what: label })}
        onClick={() => {
          void navigator.clipboard.writeText(value).then(
            () => {
              setCopied(true);
            },
            () => {
              setCopied(false);
            },
          );
        }}
      >
        {copied ? t("Copied") : t("Copy")}
      </Button>
    </p>
  );
}

/** The partner area (build plan section 11, line 2; D-15.53): the trader's
link (its code is part of it), the traders they brought, and the commission statement read
from the referral ledger. Commission is paid on a referred trader's first
paid account only, held for the holdback, and taken back on a full refund
or a chargeback (D-14.15, D-14.22). Available commission can pay for a
challenge in the shop, or be cashed out in USDT once that is open (D-15.59). */
export function PartnerPage() {
  const t = useT();
  const me = useMe();
  const api = useApi();
  const [r, setR] = useState<Referrals | null | "error">(null);
  const [round, setRound] = useState(0);
  const reload = useCallback(() => {
    setRound((n) => n + 1);
  }, []);
  useEffect(() => {
    let live = true;
    api.get<Referrals>("/me/referrals").then(
      (got) => {
        if (live) setR(got);
      },
      () => {
        if (live) setR("error");
      },
    );
    return () => {
      live = false;
    };
  }, [api, round]);
  return (
    <Gate title={t("Partner area")} back="/partner" me={me}>
      {() => (
        <div className="page">
          <h1>{t("Partner area")}</h1>
          {r === null ? <Loading /> : r === "error" ? <Notice tone="error">{t("The partner area cannot be read just now. Try again later.")}</Notice> : <Partner r={r} onChange={reload} />}
        </div>
      )}
    </Gate>
  );
}

function Partner({ r, onChange }: { r: Referrals; onChange: () => void }) {
  const t = useT();
  if (!r.on || r.code === null) {
    return <Notice>{t("The partner program is not open to your account.")}</Notice>;
  }
  const link = `${window.location.origin}/?ref=${r.code}`;
  return (
    <>
      {r.stopped ? (
        <Notice tone="error">{t("Your commission is stopped. Traders who pay while it is stopped earn you nothing, and you cannot spend or cash out commission. Commission you already earned is kept. Contact support to talk about it.")}</Notice>
      ) : null}
      {r.held && !r.stopped ? (
        <Notice tone="error">{t("Your commission is held while we review your account. You keep earning, but you cannot spend or cash out commission until the review ends. Contact support to talk about it.")}</Notice>
      ) : null}
      <Card title={t("Your link")}>
        <CopyField label={t("Link")} value={link} />
        <p>{t("When a new trader signs up through your link, you earn {commission_percent} % of what they pay for their first paid account, once. Free trials and later accounts earn nothing. The link counts when they sign up in the same browser visit.", { commission_percent: r.commission_percent })}</p>
        <p className="muted">{t("Commission is held for {holdback_days} days after the trader pays, then it is available. If that order is refunded in full or charged back, the commission is taken back.", { holdback_days: r.holdback_days })}</p>
      </Card>
      <Card title={t("How it works")}>
        <ol>
          <li>{t("Share your link with traders who are new to Pipridge.")}</li>
          <li>{t("They sign up through it and pay for their first challenge.")}</li>
          <li>{t("You earn {commission_percent} % of what they paid, available after {holdback_days} days, to pay for a challenge or cash out.", { commission_percent: r.commission_percent, holdback_days: r.holdback_days })}</li>
        </ol>
      </Card>
      <Card title={t("Your figures")}>
        <dl className="facts">
          <dt>{t("Traders signed up")}</dt>
          <dd>{r.referred}</dd>
          <dt>{t("Traders who bought")}</dt>
          <dd>{r.bought}</dd>
          <dt>{t("Commission earned")}</dt>
          <dd>{formatCents(r.earned_cents)}</dd>
          <dt>{t("Taken back")}</dt>
          <dd>{formatCents(r.taken_back_cents)}</dd>
          <dt>{t("Held")}</dt>
          <dd>{formatCents(r.held_cents)}</dd>
          <dt>{t("Available")}</dt>
          <dd>{formatCents(r.available_cents)}</dd>
          <dt>{t("Spent on challenges")}</dt>
          <dd>{formatCents(r.spent_cents)}</dd>
          <dt>{t("Cashed out")}</dt>
          <dd>{formatCents(r.cashed_cents)}</dd>
          <dt>{t("Usable now")}</dt>
          <dd>{formatCents(Math.max(r.usable_cents, 0))}</dd>
        </dl>
        <p className="muted">{t("Commission is kept in US dollars and does not expire.")}{" "}
          {r.spend && !r.stopped && !r.held ? t("You can pay for a whole challenge with it in the shop.") : null}</p>
      </Card>
      <CashOut r={r} onChange={onChange} />
      <ReferredList traders={r.traders} />
      <Card title={t("Commission statement")}>
        {r.entries.length === 0 ? (
          <p>{t("No commission yet. It appears here when a trader you referred pays for their first account.")}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Commission statement")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Date")}</th>
                  <th scope="col">{t("Entry")}</th>
                  <th scope="col">{t("Amount")}</th>
                  <th scope="col">{t("Status")}</th>
                  <th scope="col">{t("Available from")}</th>
                </tr>
              </thead>
              <tbody>
                {r.entries.map((e) => (
                  <tr key={`${e.ord}-${e.kind}`}>
                    <td>{formatDate(e.ts)}</td>
                    <td>{e.kind === "accrued" ? t("Commission on a first account") : t("Taken back: refund or chargeback")}</td>
                    <td>{formatCents(e.amount_cents)}</td>
                    <td>{t(STATUS[e.status])}</td>
                    <td>{e.kind === "accrued" && e.status !== "taken_back" ? formatDate(e.available_at) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {r.spends.length > 0 ? (
        <Card title={t("Challenges paid with commission")}>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Challenges paid with commission")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Date")}</th>
                  <th scope="col">{t("Order")}</th>
                  <th scope="col">{t("Amount")}</th>
                  <th scope="col">{t("Refunded as commission")}</th>
                </tr>
              </thead>
              <tbody>
                {r.spends.map((p) => (
                  <tr key={p.ord}>
                    <td>{formatDate(p.ts)}</td>
                    <td className="mono">{p.ord}</td>
                    <td>{formatCents(p.amount_cents)}</td>
                    <td>{p.returned_cents > 0 ? formatCents(p.returned_cents) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}
    </>
  );
}

/** The partner's own identity check (D-15.145): needed once before the first
cash out, run at the identity provider; only a check of the person on the
profile counts. */
export function IdentityCheck() {
  const t = useT();
  const api = useApi();
  const [state, setState] = useState<PartnerIdentity | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    api.get<PartnerIdentity>("/me/identity").then(
      (got) => {
        if (live) setState(got);
      },
      (e: unknown) => {
        if (live) setError(e);
      },
    );
    return () => {
      live = false;
    };
  }, [api]);
  const run = async (work: () => Promise<PartnerIdentity>) => {
    setBusy(true);
    setError(null);
    try {
      setState(await work());
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const start = () => run(() => api.post<PartnerIdentity>("/me/identity/verification"));
  const completeSandbox = (url: string) =>
    run(async () => {
      await api.post(url, { result: "approved" });
      return api.get<PartnerIdentity>("/me/identity");
    });
  if (state === null) return error !== null ? <Problem error={error} /> : null;
  if (state.status === "verified") return <p className="muted">{t("Your identity is verified for cash out.")}</p>;
  const url = state.verification_url;
  return (
    <section aria-label={t("Identity check")}>
      {state.status === "declined" && <Notice tone="error">{t("The identity check was declined. Use a valid passport, ID card or driving licence in your own name.")}</Notice>}
      {state.status === "not_matching" && <Notice tone="error">{t("The document checked was not of the person on your profile, so it does not count. Use your own document, or contact support if your profile needs a correction.")}</Notice>}
      {state.status === "attempts_used" ? (
        <Notice tone="error">{t("No identity check attempts are left. Please contact support.")}</Notice>
      ) : (
        <>
          <p>{t("Before your first cash out we check your identity document and a selfie once. The name and date of birth must match your profile. Attempts left: {left}.", { left: state.attempts_left })}</p>
          {error !== null && <Problem error={error} />}
          {state.status !== "pending" || url === null ? (
            <Button busy={busy} onClick={() => void start()}>
              {state.status === "none" ? t("Start identity check") : t("Try again")}
            </Button>
          ) : SANDBOX_KYC.test(url) ? (
            <Button busy={busy} onClick={() => void completeSandbox(url)}>
              {t("Complete identity check (sandbox)")}
            </Button>
          ) : outsideLink(url) === null ? (
            <Notice tone="error">{t("The identity check link could not be used. Please contact support.")}</Notice>
          ) : (
            <a className="button button-primary" href={url} target="_blank" rel="noopener noreferrer">
              {t("Continue identity check")}
            </a>
          )}
        </>
      )}
    </section>
  );
}

/** Cash out in USDT to the payout wallet (D-15.59): off until it opens; at
least the minimum; an identity check and two members of staff first. */
function CashOut({ r, onChange }: { r: Referrals; onChange: () => void }) {
  const t = useT();
  const api = useApi();
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const cents = dollarsToCents(amount);
  const open = r.cashouts.find((c) => c.status === "requested" || c.status === "approved" || c.status === "sent");
  const submit = async (event: SyntheticEvent) => {
    event.preventDefault();
    if (cents === null) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/me/commission/cashouts", { amount_cents: cents });
      setAmount("");
      onChange();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const cancel = async (cco: string) => {
    setError(null);
    try {
      await api.post(`/me/commission/cashouts/${cco}/cancel`);
      onChange();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Card title={t("Cash out")}>
      {!r.cashout ? (
        <Notice>{t("Cash out in USDT is not open yet. Your commission stays here until then.")}</Notice>
      ) : open !== undefined ? (
        <p>{t("Your cash out of {amount} is in progress.", { amount: formatCents(open.amount_cents) })}</p>
      ) : (
        <>
        <IdentityCheck />
        <form className="form" onSubmit={(e) => void submit(e)}>
          <label className="field">
            <span>{t("Amount in US dollars")}</span>
            <input
              type="text"
              inputMode="decimal"
              value={amount}
              autoComplete="off"
              onChange={(e) => {
                setAmount(e.target.value);
              }}
              aria-invalid={amount.trim() !== "" && cents === null}
            />
          </label>
          <p className="muted">{t("At least {min}, at most what is usable now. Sent in USDT to your payout wallet after a one-time identity check and a review by two members of staff. It needs your authenticator code.", { min: formatCents(r.cashout_min_cents) })}</p>
          <Button type="submit" busy={busy} disabled={cents === null || cents < r.cashout_min_cents || cents > r.usable_cents || r.stopped || r.held}>
            {t("Cash out")}
          </Button>
        </form>
        </>
      )}
      {error !== null && <Problem error={error} />}
      {r.cashouts.length > 0 ? (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Your cash outs")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Date")}</th>
                <th scope="col">{t("Cash out")}</th>
                <th scope="col">{t("Amount")}</th>
                <th scope="col">{t("Status")}</th>
                <th scope="col">
                  <span className="visually-hidden">{t("Actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {r.cashouts.map((c) => (
                <tr key={c.cco}>
                  <td>{formatDate(c.requested_at)}</td>
                  <td className="mono">{c.cco}</td>
                  <td>{formatCents(c.amount_cents)}</td>
                  <td>{t(CASHOUT_STATUS[c.status])}</td>
                  <td>
                    {c.status === "requested" ? (
                      <Button variant="quiet" onClick={() => void cancel(c.cco)}>
                        {t("Cancel")}
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Card>
  );
}
