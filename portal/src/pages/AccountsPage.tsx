import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { AccountRecord } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatCents, formatDate, formatSize } from "../lib/money";
import { Link } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

const STAGES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };
const ORDER_STATUS: Record<string, string> = {
  pending: tk("Awaiting payment"),
  paid: tk("Paid"),
  provisioned: tk("Account open"),
  failed: tk("Failed"),
};
const STATUS: Record<string, string> = {
  active: tk("Active"),
  passed: tk("Passed"),
  breached: tk("Breached"),
  voided: tk("Voided"),
  expired: tk("Expired"),
};

/** One account's live state, as `GET /me/accounts/states` gives it (D-15.73). */
export interface AccountState {
  acc: string;
  status: string | null;
  balance_cents: number | null;
  equity_cents: number | null;
  initial_balance_cents: number | null;
}

export type Tab = "active" | "passed" | "funded" | "breached" | "trial";
export const TABS: { key: Tab; label: string }[] = [
  { key: "active", label: tk("Active") },
  { key: "passed", label: tk("Passed") },
  { key: "funded", label: tk("Funded") },
  { key: "breached", label: tk("Breached") },
  { key: "trial", label: tk("Trial") },
];

/** The one tab an account belongs to: free trials apart; ended accounts
(breached, voided, expired) under Breached; a passed stage under Passed;
a live funded account under Funded; everything else, an account the engine
has not taken up yet included, under Active. */
export function tabOf(record: AccountRecord, status: string | null | undefined): Tab {
  if (record.rsv_id.endsWith("-trial")) return "trial";
  if (status === "breached" || status === "voided" || status === "expired") return "breached";
  if (status === "passed") return "passed";
  if (record.stage === "funded") return "funded";
  return "active";
}

/** Closed: nothing more happens on it, so the trader may hide it. */
export function isClosed(status: string | null | undefined): boolean {
  return status === "passed" || status === "breached" || status === "voided" || status === "expired";
}

const HIDDEN_KEY = "pipridge.accounts.hidden";

/** Accounts the trader hid, kept in this browser only (a view choice, no
record: D-15.73). */
export function readHidden(): Set<string> {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(HIDDEN_KEY) ?? "[]");
    return new Set(Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

function writeHidden(hidden: Set<string>): void {
  try {
    localStorage.setItem(HIDDEN_KEY, JSON.stringify([...hidden].sort()));
  } catch {
    // storage unavailable: the choice lasts for this page only
  }
}

export function AccountsPage() {
  const t = useT();
  const auth = useAuth();
  const me = useMe();
  const api = useApi();
  const [states, setStates] = useState<Record<string, AccountState>>({});
  const [chosen, setChosen] = useState<Tab | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(readHidden);
  const [showHidden, setShowHidden] = useState(false);
  const signedIn = me.status === "ready";
  useEffect(() => {
    if (!signedIn) return;
    let on = true;
    api.get<AccountState[]>("/me/accounts/states").then(
      (rows) => {
        if (on) setStates(Object.fromEntries(rows.map((r) => [r.acc, r])));
      },
      () => undefined,
    );
    return () => {
      on = false;
    };
  }, [api, signedIn]);
  if (me.status === "loading") return <Loading />;
  if (me.status === "anonymous") {
    return (
      <div className="page">
        <h1>{t("Accounts")}</h1>
        <Button onClick={() => void auth.signIn("/accounts")}>{t("Sign in to see your accounts")}</Button>
      </div>
    );
  }
  if (me.status === "unregistered") {
    return (
      <div className="page">
        <h1>{t("Accounts")}</h1>
        <Notice>{t("Create your trader profile first on the {link}.", { link: <Link href="/">{t("overview")}</Link> })}</Notice>
      </div>
    );
  }
  if (me.status === "error") return <Notice tone="error">{t(me.error)}</Notice>;
  const { accounts, orders } = me.me;
  const sorted = [...accounts].sort((a, b) => b.created_at - a.created_at);
  const counts = new Map<Tab, number>();
  for (const a of sorted) {
    const tab = tabOf(a, states[a.acc]?.status);
    counts.set(tab, (counts.get(tab) ?? 0) + 1);
  }
  const tab = chosen ?? TABS.find((x) => (counts.get(x.key) ?? 0) > 0)?.key ?? "active";
  const inTab = sorted.filter((a) => tabOf(a, states[a.acc]?.status) === tab);
  const hiddenHere = inTab.filter((a) => hidden.has(a.acc)).length;
  const shown = inTab.filter((a) => showHidden || !hidden.has(a.acc));
  const toggle = (acc: string) => {
    const next = new Set(hidden);
    if (next.has(acc)) next.delete(acc);
    else next.add(acc);
    writeHidden(next);
    setHidden(next);
  };
  return (
    <div className="page">
      <h1>{t("Accounts")}</h1>
      {accounts.length === 0 ? (
        <Card>
          <p>{t("You have no trading accounts yet.")}</p>
          <Link className="button button-primary" href="/shop">
            {t("Choose a challenge")}
          </Link>
        </Card>
      ) : (
        <>
          <div className="tool-tabs tool-tabs-small" role="tablist" aria-label={t("Accounts by state")}>
            {TABS.map((x) => (
              <button
                key={x.key}
                type="button"
                role="tab"
                aria-selected={tab === x.key}
                className={tab === x.key ? "active" : undefined}
                onClick={() => {
                  setChosen(x.key);
                }}
              >
                {t(x.label)} ({counts.get(x.key) ?? 0})
              </button>
            ))}
          </div>
          {hiddenHere > 0 && (
            <label className="field check">
              <input
                type="checkbox"
                checked={showHidden}
                onChange={(e) => {
                  setShowHidden(e.target.checked);
                }}
              />
              <span>{t("Show hidden accounts ({n})", { n: hiddenHere })}</span>
            </label>
          )}
          {shown.length === 0 ? (
            <Card>
              <p>{t("No accounts here.")}</p>
            </Card>
          ) : (
            <div className="table-wrap">
              <table>
                <caption className="visually-hidden">{t("Your trading accounts")}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t("Account")}</th>
                    <th scope="col">{t("Product")}</th>
                    <th scope="col">{t("Size")}</th>
                    <th scope="col">{t("Stage")}</th>
                    <th scope="col">{t("Status")}</th>
                    <th scope="col">{t("Balance")}</th>
                    <th scope="col">{t("Opened")}</th>
                    <th scope="col">
                      <span className="visually-hidden">{t("Hide")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((a) => {
                    const state = states[a.acc];
                    const status = state?.status ?? null;
                    return (
                      <tr key={a.acc} className={hidden.has(a.acc) ? "muted" : undefined}>
                        <th scope="row">
                          <Link href={`/accounts/${a.acc}`}>{a.acc}</Link>
                        </th>
                        <td>{a.product_id}</td>
                        <td>{formatSize(a.size_cents)}</td>
                        <td>{t(STAGES[a.stage] ?? a.stage)}</td>
                        <td>{status === null ? t("Opening") : t(STATUS[status] ?? status)}</td>
                        <td>{state?.balance_cents == null ? "" : formatCents(state.balance_cents)}</td>
                        <td>{formatDate(a.created_at)}</td>
                        <td>
                          {isClosed(status) && (
                            <button
                              type="button"
                              className="link-button"
                              onClick={() => {
                                toggle(a.acc);
                              }}
                            >
                              {hidden.has(a.acc) ? t("Show {acc}", { acc: a.acc }) : t("Hide {acc}", { acc: a.acc })}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {orders.length > 0 && (
        <>
          <h2>{t("Orders")}</h2>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Your orders")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Order")}</th>
                  <th scope="col">{t("Product")}</th>
                  <th scope="col">{t("Price")}</th>
                  <th scope="col">{t("Status")}</th>
                  <th scope="col">{t("Date")}</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.ord}>
                    <th scope="row">{o.ord}</th>
                    <td>
                      {formatSize(o.size_cents)} {o.product_id}
                    </td>
                    <td>{formatCents(o.price_cents)}</td>
                    <td>{ORDER_STATUS[o.status] ?? o.status}</td>
                    <td>{formatDate(o.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
