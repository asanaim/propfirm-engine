import type { Stage } from "../api/types";
import { useAccountStream } from "../api/useAccountStream";
import { Problem } from "../components/Problem";
import { Card, Loading } from "../components/ui";
import { lossFloorText, lossKindLabel } from "../lib/lossLimit";
import { formatCents, formatPercent } from "../lib/money";
import { Link } from "../router";
import { AccountTabs } from "./AccountPage";
import { useT } from "../components/Language";

const STAGES: Record<Stage["stage"], string> = {
  s1: "Stage 1",
  s2: "Stage 2",
  funded: "Funded",
};

/** The account's own rule set (its version never changes while it is
open), with each limit in dollars, and how the engine applies them. */
export function RulesPage({ acc }: { acc: string }) {
  const t = useT();
  const live = useAccountStream(acc);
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
      <p className="muted">{t("{value}, rule set {rsv_id}. These rules are fixed for this account while it is open.", { value: STAGES[r.stage], rsv_id: r.rsv_id })}</p>
      <Card title={t("Limits")}>
        <dl className="facts">
          {a.target_balance_cents !== null && (
            <>
              <dt>{t("Profit target")}</dt>
              <dd>{t("{profit_target_percent}: {value} of {target_balance_cents}", { profit_target_percent: formatPercent(r.profit_target_percent), value: r.target_basis === "equity" ? "equity" : "closed balance", target_balance_cents: formatCents(a.target_balance_cents) })}</dd>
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
            <li>{t("Passing: {value} at or above the target, with at least {min_trading_days} trading days (a day counts when a trade opens on it){value2}{value3}.", { value: r.target_basis === "equity" ? "equity" : "a closed balance", min_trading_days: r.min_trading_days, value2: r.flat_to_pass ? ", and no open position or pending order" : "", value3: r.consistency_at_pass && r.consistency_percent !== null
                ? `, and the best day at most ${formatPercent(r.consistency_percent)} of the profit`
                : "" })}</li>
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
          <li>{t("When a breach and a pass happen on the same price, the {value} counts.", { value: r.tie_rule === "pass_wins" ? "pass" : "breach" })}</li>
        </ul>
      </Card>
    </div>
  );
}
