import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { Loading, Notice } from "../components/ui";
import { payoutDelayText } from "../components/SiteStatus";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { formatCents } from "../lib/money";

/** The public proof page's address (build plan step 6, D-15.45). */
export const PROOF_PATH = "/proof";

export interface Proof {
  on: boolean;
  as_of?: number;
  window_days?: number;
  min_payouts?: number;
  /** null: fewer than min_payouts were paid in the window */
  payout_times?: { count: number; median_hours: number; slowest_hours: number } | null;
  payouts_delayed?: boolean;
  payouts_delayed_since?: number | null;
  /** null: not published; k null: nothing is owed */
  reserve?: { k: string | null; state: string } | null;
  rule_versions?: { product: string; name: string; stages: { stage: string; rsv_id: string }[] }[];
  /** The last payouts paid (D-15.46); null: no list is published */
  payouts?: PaidRow[] | null;
  /** The monthly transparency report (D-15.47), newest month first; null:
  no report is published */
  monthly_reports?: MonthReport[] | null;
}

/** One completed UTC month: payouts paid and the amount sent (from the
ledger), their times (null below min_payouts) and the denials by ground. */
export interface MonthReport {
  month: string;
  payouts_paid: number;
  amount_paid_cents: number;
  payout_times: { count: number; median_hours: number; slowest_hours: number } | null;
  payouts_denied: number;
  denied_by_ground: { ground: string; count: number }[];
}

/** One paid payout as published: first name and last initial only; tx null
when the recorded reference is not a chain transaction hash. */
export interface PaidRow {
  paid_at: number;
  name: string;
  amount_cents: number;
  currency: string;
  network: string;
  tx: string | null;
}

const STAGE_NAMES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };
const STATES: Record<string, string> = {
  normal: tk("Normal"),
  amber: tk("Below normal"),
  red: tk("Low"),
  breach: tk("Below the minimum"),
};

const GROUNDS: Record<string, string> = {
  trading_rules: tk("A trading rule or payout condition was not met"),
  prohibited_strategy: tk("A forbidden trading practice"),
  identity: tk("Identity or account ownership not confirmed"),
  payout_destination: tk("The wallet or payout method could not be used"),
  other: tk("Other"),
  not_given: tk("No ground recorded"),
};

/** A time in UTC, to the minute: "2026-12-11 10:28 UTC". */
export function utcMinute(ms: number): string {
  return `${new Date(ms).toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** A day in UTC: "2026-12-11". */
export function utcDay(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** The last payouts paid, newest first, each with its transaction hash so
anyone can find it on the chain (plan section 10, D-15.46). */
function PayoutList({ rows, days }: { rows: PaidRow[]; days: number }) {
  const t = useT();
  return (
    <section>
      <h2>{t("Recent payouts")}</h2>
      <p>{t("The last payouts we paid, newest first. Look up a transaction hash on any explorer of its network to see the transfer.")}</p>
      {rows.length === 0 ? (
        <p>{t("No payout was paid in the last {days} days.", { days })}</p>
      ) : (
        <div className="table-wrap">
          <table className="proof-payouts">
            <caption className="visually-hidden">{t("Recent payouts")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Paid on (UTC)")}</th>
                <th scope="col">{t("Trader")}</th>
                <th scope="col">{t("Amount sent")}</th>
                <th scope="col">{t("Network")}</th>
                <th scope="col">{t("Transaction hash")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.paid_at}-${i}`}>
                  <td>{utcDay(r.paid_at)}</td>
                  <td>{r.name}</td>
                  <td>
                    {formatCents(r.amount_cents)} {r.currency}
                  </td>
                  <td>{r.network}</td>
                  <td>{r.tx === null ? t("Not published") : <code className="tx-hash">{r.tx}</code>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted">{t("Traders are shown by first name and the initial of the last name. A trader can leave this list, and the leaderboard, from their profile.")}</p>
    </section>
  );
}

/** The monthly transparency report (plan section 10, D-15.47): each
completed month's payouts, their times and the payouts denied, by ground. */
function MonthlyReports({ reports, min }: { reports: MonthReport[]; min: number }) {
  const t = useT();
  return (
    <section>
      <h2>{t("Monthly reports")}</h2>
      <p>{t("Each completed month in UTC: the payouts we paid and the amount sent, from our books; how long they took from request to paid; and the payouts we denied, with the ground for each.")}</p>
      {reports.length === 0 ? (
        <p>{t("No month is complete since our first payout request.")}</p>
      ) : (
        <div className="table-wrap">
          <table className="proof-months">
            <caption className="visually-hidden">{t("Monthly reports")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Month (UTC)")}</th>
                <th scope="col">{t("Payouts paid")}</th>
                <th scope="col">{t("Amount sent")}</th>
                <th scope="col">{t("Median time")}</th>
                <th scope="col">{t("Slowest time")}</th>
                <th scope="col">{t("Payouts denied")}</th>
              </tr>
            </thead>
            <tbody>
              {reports.map((r) => (
                <tr key={r.month}>
                  <td>{r.month}</td>
                  <td>{r.payouts_paid}</td>
                  <td>{formatCents(r.amount_paid_cents)}</td>
                  <td>{r.payout_times === null ? "-" : t("{hours} hours", { hours: r.payout_times.median_hours })}</td>
                  <td>{r.payout_times === null ? "-" : t("{hours} hours", { hours: r.payout_times.slowest_hours })}</td>
                  <td>
                    {r.payouts_denied}
                    {r.denied_by_ground.length === 0 ? null : (
                      <ul className="proof-grounds">
                        {r.denied_by_ground.map((g) => (
                          <li key={g.ground}>
                            {t(GROUNDS[g.ground] ?? g.ground)}: {g.count}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted">{t("Times are shown for a month with at least {min} payouts paid. The written reason for a denial goes to the trader only.", { min })}</p>
    </section>
  );
}

/** The proof page: figures read from the firm's records by /site/proof,
shown as they come (the server rounds every figure against the firm). */
export function ProofPage() {
  const t = useT();
  const api = useApi();
  const [proof, setProof] = useState<Proof | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<Proof>("/site/proof").then(
      (p) => {
        if (live) setProof(p);
      },
      () => {
        if (live) setError(tk("This page could not be loaded."));
      },
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (error !== null) return <Notice tone="error">{t(error)}</Notice>;
  if (proof === null) return <Loading />;
  if (!proof.on) return <Notice>{t("This page is not published.")}</Notice>;
  const days = proof.window_days ?? 0;
  const times = proof.payout_times ?? null;
  return (
    <article className="page narrow info-page">
      <h1>{t("Proof from our records")}</h1>
      <p className="lead">{t("Read from our own records when you open this page, not typed by anyone.")}</p>
      <section>
        <h2>{t("Payout times")}</h2>
        {proof.payouts_delayed ? <Notice>{payoutDelayText(proof.payouts_delayed_since, t)}</Notice> : null}
        {times === null ? (
          <p>
            {t("Fewer than {min} payouts were paid in the last {days} days, so no time is shown yet.", {
              min: proof.min_payouts ?? 0,
              days,
            })}
          </p>
        ) : (
          <p>
            {t("In the last {days} days we paid {count} payouts. Half were paid within {median} hours of the request, and the slowest took {slowest} hours.", {
              days,
              count: times.count,
              median: times.median_hours,
              slowest: times.slowest_hours,
            })}
          </p>
        )}
      </section>
      {proof.reserve ? (
        <section>
          <h2>{t("Reserve coverage")}</h2>
          <p>
            {proof.reserve.k === null
              ? t("Nothing is owed to traders right now.")
              : t("Our reserve covers {k} times what we owe and may owe traders.", { k: proof.reserve.k })}
          </p>
          <p>{t("Coverage: {state}", { state: t(STATES[proof.reserve.state] ?? proof.reserve.state) })}</p>
        </section>
      ) : null}
      {proof.payouts ? <PayoutList rows={proof.payouts} days={days} /> : null}
      {proof.monthly_reports ? <MonthlyReports reports={proof.monthly_reports} min={proof.min_payouts ?? 0} /> : null}
      <section>
        <h2>{t("Rule versions in force")}</h2>
        <p>{t("Every pass and breach records the rule version it was decided under.")}</p>
        <ul>
          {(proof.rule_versions ?? []).map((p) => (
            <li key={p.product}>
              <strong>{p.name}</strong>:{" "}
              {p.stages.map((s) => `${t(STAGE_NAMES[s.stage] ?? s.stage)} ${s.rsv_id}`).join(", ")}
            </li>
          ))}
        </ul>
      </section>
      {proof.as_of !== undefined ? <p className="muted">{t("Figures as of {time}.", { time: utcMinute(proof.as_of) })}</p> : null}
    </article>
  );
}
