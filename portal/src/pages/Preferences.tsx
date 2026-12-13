import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { Card, Notice } from "../components/ui";
import { LanguagePicker, useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { formatDateTime } from "../lib/money";
import { allZones, browserZone, setDisplayZone } from "../lib/zone";

/** One notice kind on one channel, as `GET /me/preferences` gives it. */
export interface NoticeChoice {
  kind: string;
  channel: "email" | "push";
  on: boolean;
  /** Always sent: security and money notices by email (D-15.75). */
  fixed: boolean;
}

export interface Preferences {
  time_zone: string | null;
  notices: NoticeChoice[];
}

export const KIND_LABELS: Record<string, string> = {
  stage_passed: tk("Stage passed"),
  ticket_answered: tk("Support ticket answered"),
  purchase_paid: tk("Purchase paid"),
  account_breached: tk("Account breached"),
  account_voided: tk("Account voided"),
  refund_approved: tk("Refund approved"),
  chargeback_recorded: tk("Chargeback recorded"),
  payout_update: tk("Payout update"),
  loss_warning: tk("Loss limit warning"),
  wallet_changed: tk("Payout wallet changed"),
  customer_blocked: tk("Profile blocked"),
};

/** The kinds in the order shown, each with its email and push choice. */
export function noticeRows(notices: NoticeChoice[]): { kind: string; email?: NoticeChoice; push?: NoticeChoice }[] {
  const rows: { kind: string; email?: NoticeChoice; push?: NoticeChoice }[] = [];
  for (const n of notices) {
    let row = rows.find((r) => r.kind === n.kind);
    if (row === undefined) {
      row = { kind: n.kind };
      rows.push(row);
    }
    row[n.channel] = n;
  }
  return rows;
}

/** Time zone, language and which notices reach the trader by email and by
browser push (build plan section 9, part A, line 9; D-15.75). */
export function PreferencesCard({ onZone }: { onZone?: (zone: string | null) => void }) {
  const t = useT();
  const api = useApi();
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [opened] = useState(() => Date.now()); // the example time, from when the card opened
  useEffect(() => {
    let live = true;
    api.get<Preferences>("/me/preferences").then(
      (p) => {
        if (live) setPrefs(p);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (prefs === null) return null;
  const saveZone = async (zone: string | null) => {
    setBusy(true);
    setError(null);
    try {
      await api.put("/me/preferences/time-zone", { zone });
      setDisplayZone(zone);
      setPrefs({ ...prefs, time_zone: zone });
      onZone?.(zone);
    } catch {
      setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  const saveNotice = async (n: NoticeChoice) => {
    setBusy(true);
    setError(null);
    try {
      setPrefs(await api.put<Preferences>("/me/preferences/notices", { kind: n.kind, channel: n.channel, on: !n.on }));
    } catch {
      setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  const box = (n: NoticeChoice | undefined, channel: string, label: string) =>
    n === undefined ? (
      <span className="muted">{t("not sent")}</span>
    ) : (
      <input
        type="checkbox"
        aria-label={t("{kind} by {channel}", { kind: label, channel })}
        title={n.fixed ? t("Always sent") : undefined}
        checked={n.on}
        disabled={busy || n.fixed}
        onChange={() => void saveNotice(n)}
      />
    );
  const browser = browserZone();
  return (
    <Card title={t("Preferences")}>
      <label className="field">
        <span>{t("Time zone")}</span>
        <select value={prefs.time_zone ?? ""} disabled={busy} onChange={(e) => void saveZone(e.target.value === "" ? null : e.target.value)}>
          <option value="">{t("This browser's ({zone})", { zone: browser })}</option>
          {allZones().map((z) => (
            <option key={z} value={z}>
              {z}
            </option>
          ))}
        </select>
      </label>
      <p className="muted">{t("Dates and times in the portal are shown in this zone, for example {now}. The trading day still resets at 17:00 New York time.", { now: formatDateTime(opened) })}</p>
      <div className="field">
        <span>{t("Language")}</span>
        <LanguagePicker />
      </div>
      <h3>{t("Notices")}</h3>
      <div className="table-wrap">
        <table>
          <caption className="visually-hidden">{t("Notices by email and in the browser")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("Notice")}</th>
              <th scope="col">{t("Email")}</th>
              <th scope="col">{t("Browser")}</th>
            </tr>
          </thead>
          <tbody>
            {noticeRows(prefs.notices).map((r) => {
              const label = t(KIND_LABELS[r.kind] ?? r.kind);
              return (
                <tr key={r.kind}>
                  <th scope="row">{label}</th>
                  <td>{box(r.email, t("email"), label)}</td>
                  <td>{box(r.push, t("browser"), label)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted">{t("Notices about security and money are always emailed. Browser notices reach only the browsers you turned them on in. The weekly statement and marketing have their own switches below.")}</p>
      {error === null ? null : <Notice tone="error">{error}</Notice>}
    </Card>
  );
}
