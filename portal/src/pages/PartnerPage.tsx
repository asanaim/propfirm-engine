import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { ReferralLine, Referrals } from "../api/types";
import { Button, Card, Loading, Notice } from "../components/ui";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { formatCents, formatDate } from "../lib/money";
import { Gate } from "./TraderPages";

const STATUS: Record<ReferralLine["status"], string> = {
  held: tk("Held"),
  available: tk("Available"),
  taken_back: tk("Taken back"),
};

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
or a chargeback (D-14.15, D-14.22). Paying it out is not open yet. */
export function PartnerPage() {
  const t = useT();
  const me = useMe();
  const api = useApi();
  const [r, setR] = useState<Referrals | null | "error">(null);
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
  }, [api]);
  return (
    <Gate title={t("Partner area")} back="/partner" me={me}>
      {() => (
        <div className="page">
          <h1>{t("Partner area")}</h1>
          {r === null ? <Loading /> : r === "error" ? <Notice tone="error">{t("The partner area cannot be read just now. Try again later.")}</Notice> : <Partner r={r} />}
        </div>
      )}
    </Gate>
  );
}

function Partner({ r }: { r: Referrals }) {
  const t = useT();
  if (!r.on || r.code === null) {
    return <Notice>{t("The partner program is not open to your account.")}</Notice>;
  }
  const link = `${window.location.origin}/?ref=${r.code}`;
  return (
    <>
      <Card title={t("Your link")}>
        <CopyField label={t("Link")} value={link} />
        <p>{t("When a new trader signs up through your link, you earn {commission_percent} % of what they pay for their first paid account, once. Free trials and later accounts earn nothing. The link counts when they sign up in the same browser visit.", { commission_percent: r.commission_percent })}</p>
        <p className="muted">{t("Commission is held for {holdback_days} days after the trader pays, then it is available. If that order is refunded in full or charged back, the commission is taken back.", { holdback_days: r.holdback_days })}</p>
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
        </dl>
        <p className="muted">{t("Commission cannot be withdrawn yet. Available commission stays on this statement until partner payouts open.")}</p>
      </Card>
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
    </>
  );
}
