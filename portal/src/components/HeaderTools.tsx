import { Bell, Wallet } from "lucide-react";
import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import { formatDateTime, formatSize } from "../lib/money";
import { Link, usePath } from "../router";
import { useT } from "./Language";
import { Dropdown, isCurrent, stagger } from "./NavMenu";

/** A notice in the bell (D-15.89). */
export interface BellNotice {
  ntf: string;
  kind: string;
  subject: string;
  at: number;
  new: boolean;
}

export interface BellState {
  notices: BellNotice[];
  unread: number;
  seen_at: number;
}

const POLL_MS = 60_000;

/** The notification bell (build plan section 9, part C; D-15.89): the
notices the firm wrote for the trader, the count of new ones on the bell;
opening it marks them seen. Read again every minute. */
export function NoticeBell() {
  const t = useT();
  const api = useApi();
  const [state, setState] = useState<BellState | null>(null);
  useEffect(() => {
    let on = true;
    const read = () => {
      api.get<BellState>("/me/notices").then(
        (got) => {
          if (on) setState(got);
        },
        () => undefined,
      );
    };
    read();
    const timer = window.setInterval(read, POLL_MS);
    return () => {
      on = false;
      window.clearInterval(timer);
    };
  }, [api]);
  if (state === null) return null;
  const unread = state.unread;
  const opened = () => {
    if (unread === 0) return;
    api.post<{ seen_at: number }>("/me/notices/seen").then(
      ({ seen_at }) => {
        setState((s) => (s === null ? s : { ...s, unread: 0, seen_at }));
      },
      () => undefined,
    );
  };
  return (
    <Dropdown
      className="bell-menu"
      current={false}
      ariaLabel={unread === 0 ? t("Notifications") : unread === 1 ? t("Notifications, 1 new") : t("Notifications, {count} new", { count: String(unread) })}
      onOpen={opened}
      label={
        <>
          <Bell aria-hidden="true" />
          {unread > 0 ? (
            <span className="bell-count" aria-hidden="true">
              {unread > 9 ? "9+" : unread}
            </span>
          ) : null}
        </>
      }
    >
      {state.notices.length === 0 ? (
        <li className="muted">{t("No notifications yet.")}</li>
      ) : (
        state.notices.map((n, i) => (
          <li key={n.ntf} style={stagger(i)} className={n.new ? "bell-new" : undefined}>
            <span>{n.subject}</span>
            <span className="muted">{formatDateTime(n.at)}</span>
          </li>
        ))
      )}
      <li style={stagger(state.notices.length)}>
        <Link href="/profile">{t("Choose what you are told")}</Link>
      </li>
    </Dropdown>
  );
}

const SWITCHER_SIZE = 8;

/** The account switcher (D-15.89): the trader's latest accounts, each to
its dashboard, the one shown marked, then all accounts. */
export function AccountSwitcher() {
  const t = useT();
  const me = useMe();
  const path = usePath();
  if (me.status !== "ready" || me.me.accounts.length === 0) return null;
  const latest = [...me.me.accounts].sort((a, b) => b.created_at - a.created_at).slice(0, SWITCHER_SIZE);
  const shown = latest.find((a) => isCurrent(`/accounts/${a.acc}`, path));
  return (
    <Dropdown
      className="account-switcher"
      current={shown !== undefined}
      ariaLabel={shown === undefined ? t("Switch account") : t("Switch account, now {acc}", { acc: shown.acc })}
      label={
        <>
          <Wallet aria-hidden="true" /> <span className="switcher-name">{shown?.acc ?? t("Accounts")}</span>
        </>
      }
    >
      {latest.map((a, i) => (
        <li key={a.acc} style={stagger(i)}>
          <Link href={`/accounts/${a.acc}`} aria-current={a === shown ? "page" : undefined}>
            {a.acc} · {formatSize(a.size_cents)} {a.product_id}
          </Link>
        </li>
      ))}
      <li style={stagger(latest.length)}>
        <Link href="/accounts">{t("All accounts")}</Link>
      </li>
    </Dropdown>
  );
}
