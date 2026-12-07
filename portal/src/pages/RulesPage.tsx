import type { Stage } from "../api/types";
import { useAccountStream } from "../api/useAccountStream";
import { Problem } from "../components/Problem";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Loading } from "../components/ui";
import { lossFloorText, lossKindLabel } from "../lib/lossLimit";
import { formatCents, formatPercent } from "../lib/money";
import { Link } from "../router";
import { AccountTabs } from "./AccountPage";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

const STAGES: Record<Stage["stage"], string> = {
  s1: tk("Stage 1"),
  s2: tk("Stage 2"),
  funded: tk("Funded"),
};

/** The account's own rule set (its version never changes while it is
open), with each limit in dollars, and how the engine applies them. */
export function RulesPage({ acc }: { acc: string }) {
  const t = useT();
  const auth = useAuth();
  const live = useAccountStream(acc, auth.status === "signed_in");
  if (auth.status !== "signed_in") {
    return <Button onClick={() => void auth.signIn(`/accounts/${acc}/rules`)}>{t("Sign in to see this account")}</Button>;
  }
  if (live.error !== null) return <Problem error={live.error} />;
  const a = live.account;
  if (a === null) return <Loading />;
  const r = a.rules;
  return (
    <div className="page narrow">
      <p className="crumbs">
        <Link href="/accounts">{t("Accounts")}</Link> / {acc}
      </p>
      <AccountTabs acc={acc} current="rules" />
      <h1>{t("Rules")}</h1>
      <p className="muted">{t("{stage}, rule set {rsv_id}. These rules are fixed for this account while it is open.", { stage: t(STAGES[r.stage]), rsv_id: r.rsv_id })}</p>
      <Card title={t("Limits")}>
        <dl className="facts">
          {a.target_balance_cents !== null && (
            <>
              <dt>{t("Profit target")}</dt>
              <dd>{r.target_basis === "equity"
                ? t("{percent}: equity of {target}", { percent: formatPercent(r.profit_target_percent), target: formatCents(a.target_balance_cents) })
                : t("{percent}: closed balance of {target}", { percent: formatPercent(r.profit_target_percent), target: formatCents(a.target_balance_cents) })}</dd>
            </>
          )}
          <dt>{t("Daily loss limit")}</dt>
          <dd>
            {formatPercent(r.daily_loss_percent)}:{" "}
            {formatCents(a.daily_loss_limit_cents)}
          </dd>
          <dt>{t("Maximum loss")}</dt>
          <dd>
            {formatPercent(r.max_loss_percent)} (
            {lossKindLabel(r.max_loss_kind)}):{" "}
            {formatCents(a.max_loss_limit_cents)}
          </dd>
          <dt>{t("Minimum trading days")}</dt>
          <dd>{r.min_trading_days}</dd>
          <dt>{t("Consistency")}</dt>
          <dd>
            {r.consistency_percent === null
              ? "none"
              : `best day at most ${formatPercent(r.consistency_percent)} of profit`}
          </dd>
          <dt>{t("Time limit")}</dt>
          <dd>{t("none")}</dd>
        </dl>
      </Card>
      <Card title={t("How they are measured")}>
        <ul className="rules">
          <li>
            A trading day runs from 17:00 to 17:00 New York time. At 17:00 the
            day&apos;s starting level is set to the higher of the balance and
            the equity at that moment.
          </li>
          <li>
            Daily loss: the account is breached when equity (open profit and
            loss included) falls to or below the day&apos;s starting level minus
            the daily limit. A floating loss of the daily limit or more is
            breached at 17:00 itself.
          </li>
          <li>{t("Maximum loss ({loss_kind_label}): {loss_floor_text}", { loss_kind_label: lossKindLabel(r.max_loss_kind), loss_floor_text: lossFloorText(r) })}</li>
          {a.target_balance_cents !== null && (
            <li>{r.target_basis === "equity"
                ? t("Passing: equity at or above the target, with at least {min_trading_days} trading days (a day counts when a trade opens on it).", { min_trading_days: r.min_trading_days })
                : t("Passing: a closed balance at or above the target, with at least {min_trading_days} trading days (a day counts when a trade opens on it).", { min_trading_days: r.min_trading_days })}
              {r.flat_to_pass ? <> {t("No open position or pending order is allowed when passing.")}</> : null}
              {r.consistency_at_pass && r.consistency_percent !== null ? <> {t("The best day is at most {consistency} of the profit.", { consistency: formatPercent(r.consistency_percent) })}</> : null}</li>
          )}
          {r.news_restricted && r.news_breaches ? (
            <li>{t("No trade opens or closes on the affected symbols from 2 minutes before to 2 minutes after a listed news event: see the {link}. Pending orders on those symbols are cancelled when the window opens. A stop loss, take profit or trailing stop that fills inside a window ends the account.", { link: <Link href="/news">{t("news calendar")}</Link> })}</li>
          ) : r.news_restricted ? (
            <li>{t("No trade opens or closes on the affected symbols from 2 minutes before to 2 minutes after a listed news event: see the {link}. A stop loss, take profit or trailing stop that fills inside a window is a violation, and a violation can end the account.", { link: <Link href="/news">{t("news calendar")}</Link> })}</li>
          ) : (
            <li>{t("News events do not restrict this stage; they restrict funded accounts (see the {link}).", { link: <Link href="/news">{t("news calendar")}</Link> })}</li>
          )}
          {r.flat_before_breaks && (
            <li>
              {t("Before the market closes for 2 hours or more (the weekend, a holiday), open trades on that market are closed and pending orders cancelled a few minutes ahead, and no new trade opens until it reopens. It is not a rule breach.")}
            </li>
          )}
          <li>{r.tie_rule === "pass_wins" ? t("When a breach and a pass happen on the same price, the pass counts.") : t("When a breach and a pass happen on the same price, the breach counts.")}</li>
        </ul>
      </Card>
    </div>
  );
}
