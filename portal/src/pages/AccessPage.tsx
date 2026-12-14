import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import type { AccountRecord, TrialOffer } from "../api/types";
import { useAccountStream } from "../api/useAccountStream";
import { useAuth } from "../auth/AuthProvider";
import { Problem } from "../components/Problem";
import { Button, Card, Loading } from "../components/ui";
import { useT } from "../components/Language";
import { formatCents, formatDateTime, formatSize } from "../lib/money";
import { Link } from "../router";
import { AccountTabs } from "./AccountPage";

const DAY_MS = 86_400_000;

/** When a free trial ends: `days` after the account opened, as the expiry
check counts it (D-13.17). The check runs at most hourly, so the account
closes within the hour after this time. */
export function trialEnds(record: Pick<AccountRecord, "created_at">, days: number): number {
  return record.created_at + days * DAY_MS;
}

/** How to reach an account (plan section 9, part A, line 14; D-15.81): the
trading credentials page of other firms. Pipridge has no separate platform
login: the account trades in the portal's own terminal under the trader's
portal sign in, so the page says that, and gives the account's number,
platform and, for a free trial, when it ends. */
export function AccessPage({ acc }: { acc: string }) {
  const t = useT();
  const auth = useAuth();
  const me = useMe();
  const api = useApi();
  const live = useAccountStream(acc, auth.status === "signed_in");
  const [trial, setTrial] = useState<TrialOffer | null>(null);
  useEffect(() => {
    let on = true;
    api.get<TrialOffer>("/trial").then(
      (offer) => {
        if (on) setTrial(offer);
      },
      () => undefined,
    );
    return () => {
      on = false;
    };
  }, [api]);
  if (auth.status !== "signed_in") {
    return <Button onClick={() => void auth.signIn(`/accounts/${acc}/access`)}>{t("Sign in to see this account")}</Button>;
  }
  if (live.error !== null) return <Problem error={live.error} />;
  const a = live.account;
  if (a === null || me.status !== "ready") return <Loading />;
  const record = me.me.accounts.find((r) => r.acc === acc);
  const isTrial = record?.rsv_id.endsWith("-trial") ?? false;
  return (
    <div className="page narrow">
      <p className="crumbs">
        <Link href="/accounts">{t("Accounts")}</Link> / {acc}
      </p>
      <AccountTabs acc={acc} current="access" />
      <h1>{t("Access")}</h1>
      <Card title={t("Trading access")}>
        <dl className="facts">
          <dt>{t("Account number")}</dt>
          <dd>{acc}</dd>
          {record !== undefined && (
            <>
              <dt>{t("Account")}</dt>
              <dd>{t("{size} {product}", { size: formatSize(record.size_cents), product: record.product_id })}</dd>
            </>
          )}
          <dt>{t("Starting balance")}</dt>
          <dd>{formatCents(a.initial_balance_cents)}</dd>
          <dt>{t("Platform")}</dt>
          <dd>{t("Pipridge web terminal, in this portal")}</dd>
          <dt>{t("Sign in")}</dt>
          <dd>{t("Your Pipridge sign in. There is no separate trading login or password to keep.")}</dd>
          <dt>{t("Status")}</dt>
          <dd>{a.status}</dd>
        </dl>
        <Link className="button button-primary" href={`/accounts/${acc}`}>
          {t("Open the terminal")}
        </Link>
      </Card>
      {isTrial && record !== undefined && (
        <Card title={t("Free trial")}>
          <p>{t("Practice only: no payout and no next stage. The same stage 1 rules as the challenge.")}</p>
          <dl className="facts">
            <dt>{t("Opened")}</dt>
            <dd>{formatDateTime(record.created_at)}</dd>
            {trial !== null && (
              <>
                <dt>{t("Ends")}</dt>
                <dd>{t("{time}, within the hour after; open positions are closed at the prices then", { time: formatDateTime(trialEnds(record, trial.days)) })}</dd>
              </>
            )}
          </dl>
          <Link className="button button-secondary" href="/shop">
            {t("Choose a challenge")}
          </Link>
        </Card>
      )}
      <Card title={t("Reading by program")}>
        <p>{t("A program can read this account's records, never trade, with a personal token. Make one on your {link}.", { link: <Link href="/profile">{t("profile")}</Link> })}</p>
      </Card>
    </div>
  );
}
