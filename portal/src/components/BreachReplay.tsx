import { useEffect, useMemo, useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { BreachReplay as Replay, Market } from "../api/types";
import { formatCents, formatLots, formatPrice } from "../lib/money";
import { tk } from "../lib/i18n";
import { Link } from "../router";
import { Attribution } from "./Attribution";
import { useT } from "./Language";
import { ReplayChart, replayMarkers } from "./ReplayChart";
import { Card, Loading } from "./ui";

const REASONS: Record<string, string> = {
  daily_loss: tk("the daily loss limit"),
  max_loss: tk("the maximum loss limit"),
  news: tk("a fill inside a restricted news window"),
};

const CLOSES: Record<string, string> = {
  client: tk("You closed it"),
  stop_loss: tk("Stop loss"),
  take_profit: tk("Take profit"),
  trailing_stop: tk("Trailing stop"),
  breach: tk("Rule breach"),
  void: tk("Account closed"),
  market_break: tk("Closed before the market break"),
};

/** A time in UTC to the minute, such as 2026-12-12 06:31 UTC (display only). */
export function utcMinute(ms: number): string {
  return `${new Date(ms).toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/**
 * The breach replay (D-15.60) on a breached account's page: the one minute
 * prices around the breach with the fills marked, the fills, and the limit
 * figures the engine decided on. On screen only: the prices are licensed for
 * display to signed in users, so nothing here is offered as a download.
 * Shows nothing until the server answers or on an error; a short line when
 * no replay is kept (switched off, or the licensed prices were purged).
 */
export function BreachReplay({ acc, market }: { acc: string; market: Market | null }) {
  const t = useT();
  const api = useApi();
  const [replay, setReplay] = useState<Replay | null | undefined>(undefined);
  const [symbol, setSymbol] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<{ replay: Replay | null }>(`/accounts/${acc}/replay`).then(
      (found) => {
        if (live) setReplay(found.replay);
      },
      () => {
        if (live) setReplay(null);
      },
    );
    return () => {
      live = false;
    };
  }, [api, acc]);
  const shown = replay?.prices.find((p) => p.symbol === symbol) ?? replay?.prices[0];
  const markers = useMemo(
    () =>
      replay === null || replay === undefined || shown === undefined || shown.digits === null
        ? []
        : replayMarkers(replay.trades, shown.symbol, replay.breach.ts, replay.window, shown.digits),
    [replay, shown],
  );
  if (replay === undefined) return <Loading label={t("Loading the breach replay")} />;
  if (replay === null) {
    return (
      <Card title={t("Breach replay")}>
        <p className="muted">{t("No replay is kept for this account. Every trade is in its history.")}</p>
      </Card>
    );
  }
  const { breach, day } = replay;
  const reasons = breach.reasons.map((r) => t(REASONS[r] ?? r)).join(", ");
  const digitsOf = (s: string) => replay.prices.find((p) => p.symbol === s)?.digits ?? null;
  return (
    <Card title={t("Breach replay")}>
      <p>{t("The account reached {reason} at {time}. Its positions were closed then.", { reason: reasons, time: utcMinute(breach.ts) })}</p>
      <dl className="facts">
        <dt>{t("Equity at the breach")}</dt>
        <dd>{formatCents(breach.equity_cents)}</dd>
        <dt>{t("Daily loss floor")}</dt>
        <dd>{formatCents(breach.daily_floor_cents)}</dd>
        <dt>{t("Maximum loss floor")}</dt>
        <dd>{formatCents(breach.max_floor_cents)}</dd>
        {day !== null && (
          <>
            <dt>{t("Day started")}</dt>
            <dd>{t("{time} at {base}", { time: utcMinute(day.ts), base: formatCents(day.base_cents) })}</dd>
          </>
        )}
        <dt>{t("Rules")}</dt>
        <dd>{breach.rsv_id}</dd>
      </dl>
      {replay.prices.length > 1 && (
        <label className="field inline">
          <span>{t("Symbol")}</span>
          <select
            value={shown?.symbol ?? ""}
            onChange={(e) => {
              setSymbol(e.target.value);
            }}
          >
            {replay.prices.map((p) => (
              <option key={p.symbol}>{p.symbol}</option>
            ))}
          </select>
        </label>
      )}
      {shown !== undefined &&
        (shown.bars.length > 0 && shown.digits !== null ? (
          <>
            <ReplayChart
              bars={shown.bars}
              digits={shown.digits}
              markers={markers}
              label={t("{symbol} one minute candles from {start} to {end}, with your fills and the breach marked", { symbol: shown.symbol, start: utcMinute(replay.window.start), end: utcMinute(replay.window.end) })}
            />
            <Attribution source={market?.attribution ?? null}>{t(". Chart by {link} Lightweight Charts ({link2}).", { link: <a href="https://www.tradingview.com/" rel="noopener" target="_blank">
              {t("TradingView")}
            </a>, link2: <Link href="/notices">{t("notices")}</Link> })}</Attribution>
          </>
        ) : (
          <p className="muted">{t("The prices of {symbol} for this time are no longer kept.", { symbol: shown.symbol })}</p>
        ))}
      <div className="table-wrap">
        <table>
          <caption className="visually-hidden">{t("Fills around the breach")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("Time (UTC)")}</th>
              <th scope="col">{t("Fill")}</th>
              <th scope="col">{t("Symbol")}</th>
              <th scope="col">{t("Side")}</th>
              <th scope="col">{t("Lots")}</th>
              <th scope="col">{t("Price")}</th>
              <th scope="col">{t("Profit")}</th>
              <th scope="col">{t("Reason")}</th>
            </tr>
          </thead>
          <tbody>
            {replay.trades.map((f) => {
              const digits = digitsOf(f.symbol);
              return (
                <tr key={`${f.position_id}-${f.fill}-${f.ts}`}>
                  <td>{utcMinute(f.ts)}</td>
                  <td>{f.fill === "open" ? t("Opened") : t("Closed")}</td>
                  <th scope="row">{f.symbol}</th>
                  <td>{f.side === "buy" ? t("Buy") : t("Sell")}</td>
                  <td>{formatLots(f.volume)}</td>
                  <td>{digits === null ? "—" : formatPrice(f.price, digits)}</td>
                  <td>{f.pnl_cents === null ? "—" : formatCents(f.pnl_cents)}</td>
                  <td>{f.reason === null ? "—" : t(CLOSES[f.reason] ?? f.reason)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted">{t("Shown here only: the prices are licensed for display in your account, so the replay cannot be downloaded.")}</p>
    </Card>
  );
}
