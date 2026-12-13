import { AlertTriangle, CheckCircle2, Circle, Radio, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { Attribution as AttributionSource, Bar, BestDayMeter as Meter, LiveAccount, Market, Quote } from "../api/types";
import { useAccountStream } from "../api/useAccountStream";
import { useAuth } from "../auth/AuthProvider";
import { Attribution } from "../components/Attribution";
import { BreachReplay } from "../components/BreachReplay";
import { DailyResults } from "../components/DailyResults";
import { BalanceCurve, balancePoints, type CurvePoint, type Level, Ring } from "../components/Gauges";
import { OrderTicket } from "../components/OrderTicket";
import { PendingRow, PositionRow, TrailingRow } from "../components/PositionRow";
import { PriceChart } from "../components/PriceChart";
import { Problem } from "../components/Problem";
import { Button, Card, Loading, Notice, ScrollRegion } from "../components/ui";
import { formatCents, formatDuration, formatPrice } from "../lib/money";
import { quoteState, spreadPoints } from "../lib/price";
import { Link } from "../router";
import { loadHistory } from "./HistoryPage";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";
import { tradingDayLabel } from "../lib/tradingDay";

const STAGES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };
const STATUS: Record<LiveAccount["status"], string> = {
  active: tk("Active"),
  passed: tk("Passed"),
  breached: tk("Breached"),
  voided: tk("Closed"),
  expired: tk("Trial ended"),
};

function clamp(x: number): number {
  return Math.min(1, Math.max(0, x));
}

/** Loss room left before a floor: tone by how much of the limit is used. */
function LossCard({ title, equity, floor, limit }: { title: string; equity: number; floor: number; limit: number }) {
  const t = useT();
  const left = equity - floor;
  const share = limit > 0 ? clamp(left / limit) : 0;
  const tone = share > 0.5 ? "ok" : share > 0.2 ? "warn" : "danger";
  return (
    <Card title={title}>
      <div className="gauge-row">
        <Ring value={share} label={`${title}: share of the limit left`} tone={tone}>
          {Math.round(share * 100)}%
        </Ring>
        <div>
          <p className="figure">{formatCents(Math.max(0, left))}</p>
          <p className="muted">{t("left of {limit}", { limit: formatCents(limit) })}</p>
        </div>
      </div>
      <dl className="facts">
        <dt>{t("Floor (equity)")}</dt>
        <dd>{formatCents(floor)}</dd>
      </dl>
    </Card>
  );
}

/**
 * Early warnings before a breach (D-15.48): one notice for each loss limit
 * whose used share has reached a warning level. The highest level is an alert;
 * lower levels are plain notices. Nothing shows when the server sends none.
 */
export function LossWarnings({ account }: { account: LiveAccount }) {
  const t = useT();
  const warnings = account.loss_warnings;
  if (warnings === undefined || warnings === null) return null;
  const top = Math.max(...warnings.levels);
  const rows = [
    { key: "daily", warning: warnings.daily, text: tk("Daily loss limit: {percent} % used. The account is breached at 100 %.") },
    { key: "max", warning: warnings.max, text: tk("Maximum loss limit: {percent} % used. The account is breached at 100 %.") },
  ].filter((row) => row.warning.level !== null);
  if (rows.length === 0) return null;
  return (
    <div className="loss-warnings">
      {rows.map((row) => (
        <Notice key={row.key} tone={row.warning.level === top ? "error" : "info"}>
          <AlertTriangle aria-hidden="true" className="inline-icon" /> {t(row.text, { percent: row.warning.used_percent })}
        </Notice>
      ))}
    </div>
  );
}

/**
 * The best day rule meter (D-15.49): on a rule set with the consistency rule,
 * the best day's share of the profit the rule reads against the limit, and
 * the days and symbols that carry the most profit. Fetched again whenever the
 * balance moves, since only closes, commissions and swaps change it. Shows
 * nothing without the rule, when the server sends no meter, or on an error.
 */
export function BestDay({ acc, account }: { acc: string; account: LiveAccount }) {
  const t = useT();
  const api = useApi();
  const [meter, setMeter] = useState<Meter | null>(null);
  const percent = account.rules.consistency_percent;
  const balance = account.balance_cents;
  useEffect(() => {
    if (percent === null) return;
    let live = true;
    api.get<{ meter: Meter | null }>(`/accounts/${acc}/best-day`).then(
      (found) => {
        if (live) setMeter(found.meter);
      },
      () => {
        if (live) setMeter(null);
      },
    );
    return () => {
      live = false;
    };
  }, [api, acc, percent, balance]);
  if (percent === null || meter === null) return null;
  const share = meter.best_share_percent;
  const period =
    meter.applies === "payout"
      ? meter.since_day === null
        ? tk("Read at your next payout request.")
        : tk("Read at your next payout request, over the days since {day}.")
      : meter.applies === "pass"
        ? tk("Needed to pass this stage.")
        : tk("Not needed to pass this stage.");
  return (
    <Card title={t("Best day rule")}>
      {meter.total_cents > 0 && share !== null ? (
        <div className="gauge-row">
          <Ring value={meter.best_cents / meter.total_cents} label={t("Best day: share of the profit")} tone={meter.met ? "ok" : "warn"}>
            {share}%
          </Ring>
          <div>
            <p className="figure">{t("{share} % of {limit} %", { share, limit: meter.limit_percent })}</p>
            <p className="muted">{t("of {total} profit came from the best day", { total: formatCents(meter.total_cents) })}</p>
          </div>
        </div>
      ) : (
        <p className="muted">{t("No profit in the period yet. The rule needs a profit with the best day at most {limit} % of it.", { limit: meter.limit_percent })}</p>
      )}
      <p>{meter.met ? t("Met") : t("Not met yet")} · {t(period, { day: meter.since_day === null ? "" : tradingDayLabel(meter.since_day) })}</p>
      {meter.days.length > 0 && (
        <div className="table-wrap">
          <table>
            <caption>{t("Days with the most profit")}</caption>
            <tbody>
              {meter.days.map((row) => (
                <tr key={row.day}>
                  <th scope="row">{tradingDayLabel(row.day)}</th>
                  <td>{formatCents(row.cents)}</td>
                  <td>{row.share_percent === null ? "" : `${row.share_percent} %`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {meter.symbols.length > 0 && (
        <div className="table-wrap">
          <table>
            <caption>{t("Symbols with the most profit")}</caption>
            <tbody>
              {meter.symbols.map((row) => (
                <tr key={row.symbol}>
                  <th scope="row">{row.symbol}</th>
                  <td>{formatCents(row.cents)}</td>
                  <td>{row.share_percent === null ? "" : `${row.share_percent} %`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export function AccountTabs({ acc, current }: { acc: string; current: "dashboard" | "history" | "rules" | "access" }) {
  const t = useT();
  const tabs = [
    { key: "dashboard", href: `/accounts/${acc}`, label: tk("Dashboard") },
    { key: "history", href: `/accounts/${acc}/history`, label: tk("History") },
    { key: "rules", href: `/accounts/${acc}/rules`, label: tk("Rules") },
    { key: "access", href: `/accounts/${acc}/access`, label: tk("Access") },
  ];
  return (
    <nav className="tabs" aria-label={t("Account")}>
      {tabs.map((tab) => (
        <Link key={tab.key} href={tab.href} aria-current={tab.key === current ? "page" : undefined}>
          {t(tab.label)}
        </Link>
      ))}
    </nav>
  );
}

export function ResetCard({ account, now }: { account: LiveAccount; now: number }) {
  const t = useT();
  const atRisk = account.equity_cents <= account.next_daily_floor_cents;
  return (
    <Card title={t("Daily reset")}>
      <p className="figure">{formatDuration(account.next_reset_ts - now)}</p>
      <p className="muted">{t("until 17:00 New York")}</p>
      <dl className="facts">
        <dt>{t("Daily floor from then")}</dt>
        <dd>{formatCents(account.next_daily_floor_cents)}</dd>
      </dl>
      {atRisk && account.status === "active" && (
        <Notice tone="error">{t("{icon} If equity is still at or below {floor} at the reset, the daily loss limit is breached then: the new day starts from the higher of balance and equity.", { icon: <AlertTriangle aria-hidden="true" className="inline-icon" />, floor: formatCents(account.next_daily_floor_cents) })}</Notice>
      )}
    </Card>
  );
}

function TargetCard({ account }: { account: LiveAccount }) {
  const t = useT();
  const target = account.target_balance_cents;
  if (target === null) {
    return (
      <Card title={t("Profit target")}>
        <p>{t("No target on a funded account.")}</p>
      </Card>
    );
  }
  const initial = account.initial_balance_cents;
  const share = target > initial ? clamp((account.balance_cents - initial) / (target - initial)) : 0;
  return (
    <Card title={t("Profit target")}>
      <div className="gauge-row">
        <Ring value={share} label={t("Profit target reached")} tone="ok">
          {Math.round(share * 100)}%
        </Ring>
        <div>
          <p className="figure">{formatCents(Math.max(0, target - account.balance_cents))}</p>
          <p className="muted">{t("to go, on the closed balance (target {target})", { target: formatCents(target) })}</p>
        </div>
      </div>
    </Card>
  );
}

function Quotes({ quotes, attribution }: { quotes: Record<string, Quote>; attribution: AttributionSource | null }) {
  const t = useT();
  const list = Object.values(quotes).sort((a, b) => a.symbol.localeCompare(b.symbol));
  return (
    <>
      <ScrollRegion label={t("Prices")}>
        <table>
          <caption className="visually-hidden">{t("Prices")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("Symbol")}</th>
              <th scope="col">{t("Bid")}</th>
              <th scope="col">{t("Ask")}</th>
              <th scope="col">{t("Spread (points)")}</th>
              <th scope="col">{t("State")}</th>
            </tr>
          </thead>
          <tbody>
            {list.map((q) => (
              <tr key={q.symbol}>
                <th scope="row">{q.symbol}</th>
                <td>{q.bid === null ? "—" : formatPrice(q.bid, q.digits)}</td>
                <td>{q.ask === null ? "—" : formatPrice(q.ask, q.digits)}</td>
                <td>{spreadPoints(q) ?? "—"}</td>
                <td>{t(quoteState(q))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollRegion>
      <Attribution source={attribution} />
    </>
  );
}

function Chart({ market, quotes }: { market: Market; quotes: Record<string, Quote> }) {
  const t = useT();
  const api = useApi();
  const [symbol, setSymbol] = useState(market.symbols[0]?.symbol ?? "EUR/USD");
  const [interval, setInterval] = useState("1m");
  const [bars, setBars] = useState<{ key: string; bars: Bar[] } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const key = `${symbol}|${interval}`;
  useEffect(() => {
    let alive = true;
    api.get<Bar[]>(`/bars?symbol=${encodeURIComponent(symbol)}&interval=${interval}&limit=300`).then(
      (found) => {
        if (alive) setBars({ key: `${symbol}|${interval}`, bars: found });
      },
      (reason: unknown) => {
        if (alive) setError(reason);
      },
    );
    return () => {
      alive = false;
    };
  }, [api, symbol, interval]);
  const digits = market.symbols.find((s) => s.symbol === symbol)?.digits ?? 5;
  return (
    <Card title={t("Chart")}>
      <div className="row chart-controls">
        <label className="field inline">
          <span>{t("Symbol")}</span>
          <select
            value={symbol}
            onChange={(e) => {
              setSymbol(e.target.value);
            }}
          >
            {market.symbols.map((s) => (
              <option key={s.symbol}>{s.symbol}</option>
            ))}
          </select>
        </label>
        <label className="field inline">
          <span>{t("Bars")}</span>
          <select
            value={interval}
            onChange={(e) => {
              setInterval(e.target.value);
            }}
          >
            {market.intervals.map((i) => (
              <option key={i}>{i}</option>
            ))}
          </select>
        </label>
      </div>
      {error !== null && <Problem error={error} />}
      {bars?.key === key ? (
        <PriceChart
          bars={bars.bars}
          digits={digits}
          interval={interval}
          quote={quotes[symbol]}
          label={`${symbol} ${interval} candles`}
        />
      ) : (
        <Loading label={t("Loading chart")} />
      )}
      <Attribution source={market.attribution}>{t(". Chart by {link} Lightweight Charts ({link2}).", { link: <a href="https://www.tradingview.com/" rel="noopener" target="_blank">
          {t("TradingView")}
        </a>, link2: <Link href="/notices">{t("notices")}</Link> })}</Attribution>
    </Card>
  );
}

type Check = "done" | "open" | "failed";

/** What is left to pass this stage, item by item. */
export function objectives(account: LiveAccount): { label: string; detail: string; state: Check }[] {
  // only a breach breaks a loss limit: an expired trial ran out of time, a
  // voided account was ended by staff
  const failed = account.status === "breached";
  const ended = account.status === "expired" ? "not broken · the trial ended" : account.status === "voided" ? "not broken · the account was voided" : null;
  const out: { label: string; detail: string; state: Check }[] = [];
  const target = account.target_balance_cents;
  if (target !== null) {
    const left = target - account.balance_cents;
    out.push({
      label: tk("Profit target"),
      detail: left <= 0 ? `reached (${formatCents(target)})` : `${formatCents(left)} to go`,
      state: left <= 0 ? "done" : "open",
    });
  }
  const days = account.rules.min_trading_days;
  if (days > 0) {
    out.push({
      label: tk("Minimum trading days"),
      detail: `${account.trading_days} of ${days}`,
      state: account.trading_days >= days ? "done" : "open",
    });
  }
  out.push({
    label: tk("Daily loss limit"),
    detail: failed ? "breached" : (ended ?? `kept · ${formatCents(Math.max(0, account.equity_cents - account.daily_floor_cents))} room today`),
    state: failed ? "failed" : "done",
  });
  out.push({
    label: tk("Maximum loss"),
    detail: failed ? "breached" : (ended ?? `kept · ${formatCents(Math.max(0, account.equity_cents - account.max_floor_cents))} room`),
    state: failed ? "failed" : "done",
  });
  if (account.rules.consistency_percent !== null) {
    out.push({
      label: `Consistency (best day at most ${account.rules.consistency_percent} %)`,
      detail: account.consistency_ok ? "met" : "not met yet",
      state: account.consistency_ok ? "done" : "open",
    });
  }
  return out;
}

function Objectives({ account }: { account: LiveAccount }) {
  const t = useT();
  const items = objectives(account);
  const done = items.filter((i) => i.state === "done").length;
  const icon = { done: CheckCircle2, open: Circle, failed: XCircle };
  return (
    <Card title={account.target_balance_cents === null ? t("Account rules") : t("To pass this stage")}>
      <p className="muted">{account.status === "passed" ? t("{done} of {total} met · passed", { done, total: items.length }) : t("{done} of {total} met", { done, total: items.length })}</p>
      <ul className="objectives">
        {items.map((i) => {
          const Icon = icon[i.state];
          return (
            <li key={i.label} className={`objective objective-${i.state}`}>
              <Icon aria-hidden="true" />
              <span>
                <strong>{t(i.label)}</strong>
                <span className="muted">{t(i.detail)}</span>
              </span>
              <span className="visually-hidden">{i.state === "done" ? "met" : i.state === "failed" ? "failed" : "open"}</span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function Curve({ acc, account, now }: { acc: string; account: LiveAccount; now: number }) {
  const t = useT();
  const api = useApi();
  const [points, setPoints] = useState<CurvePoint[] | null>(null);
  const balance = account.balance_cents;
  useEffect(() => {
    let live = true;
    loadHistory(api.get, acc).then(
      (events) => {
        if (live) setPoints(balancePoints(events, account.initial_balance_cents));
      },
      () => {
        if (live) setPoints([]);
      },
    );
    return () => {
      live = false;
    };
    // the history only changes when the balance does
  }, [api, acc, balance, account.initial_balance_cents]);
  const levels: Level[] = [{ cents: account.max_floor_cents, label: tk("Maximum loss floor"), kind: "floor" }];
  if (account.target_balance_cents !== null) {
    levels.unshift({ cents: account.target_balance_cents, label: tk("Target"), kind: "target" });
  }
  const start = points?.[0] ?? { ts: now - 60_000, cents: account.initial_balance_cents };
  return (
    <Card title={t("Balance")}>
      <p className="figure">{formatCents(account.balance_cents)}</p>
      <p className="muted">{t("started at {start} · equity {equity}", { start: formatCents(account.initial_balance_cents), equity: formatCents(account.equity_cents) })}</p>
      {points === null ? (
        <Loading label={t("Loading the curve")} />
      ) : (
        <BalanceCurve
          points={points.length > 0 ? points : [start]}
          levels={levels}
          now={{ ts: Math.max(now, (points.at(-1) ?? start).ts + 1), cents: account.equity_cents }}
        />
      )}
    </Card>
  );
}

function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => {
      setNow(Date.now());
    }, 15_000);
    return () => {
      window.clearInterval(timer);
    };
  }, []);
  return now;
}

export function AccountPage({ acc }: { acc: string }) {
  const t = useT();
  const auth = useAuth();
  const api = useApi();
  const live = useAccountStream(acc, auth.status === "signed_in");
  const [market, setMarket] = useState<Market | null>(null);
  const now = useNow();
  useEffect(() => {
    api.get<Market>("/market").then(setMarket, () => {
      setMarket(null);
    });
  }, [api]);

  if (auth.status !== "signed_in") {
    return <Button onClick={() => void auth.signIn(`/accounts/${acc}`)}>{t("Sign in to see this account")}</Button>;
  }
  if (live.error !== null) return <Problem error={live.error} />;
  const account = live.account;
  if (account === null) return <Loading label={t("Connecting")} />;
  const floating = account.equity_cents - account.balance_cents;
  const canTrade = account.status === "active" && !account.locked;
  const digitsOf = (symbol: string) =>
    market?.symbols.find((m) => m.symbol === symbol)?.digits ?? live.quotes[symbol]?.digits ?? 5;
  return (
    <div className="page">
      <p className="crumbs">
        <Link href="/accounts">{t("Accounts")}</Link> / {acc}
      </p>
      <AccountTabs acc={acc} current="dashboard" />
      <div className="title-row">
        <h1>{acc}</h1>
        <span className={`badge badge-${account.status}`}>{t(STATUS[account.status])}</span>
        <span className="muted">{t("{stage} · rules {rsv_id}", { stage: t(STAGES[account.rules.stage] ?? account.rules.stage), rsv_id: account.rsv_id })}</span>
        <span className={live.connected ? "live on" : "live"} role="status">
          <Radio aria-hidden="true" className="inline-icon" /> {live.connected ? t("Live") : t("Reconnecting")}
        </span>
      </div>
      <LossWarnings account={account} />
      {account.status === "breached" && <BreachReplay acc={acc} market={market} />}
      <div className="dash-hero">
        <Curve acc={acc} account={account} now={now} />
        <Objectives account={account} />
      </div>
      <div className="grid">
        <Card title={t("Equity")}>
          <p className="figure">{formatCents(account.equity_cents)}</p>
          <p className={floating < 0 ? "loss" : "muted"}>
            {floating === 0 ? "no open profit or loss" : `${formatCents(floating)} open`}
          </p>
        </Card>
        <LossCard
          title={t("Daily loss")}
          equity={account.equity_cents}
          floor={account.daily_floor_cents}
          limit={account.daily_loss_limit_cents}
        />
        <LossCard
          title={t("Maximum loss")}
          equity={account.equity_cents}
          floor={account.max_floor_cents}
          limit={account.max_loss_limit_cents}
        />
        <TargetCard account={account} />
        <Card title={t("Trading days")}>
          <p className="figure">{account.trading_days}</p>
          <p className="muted">{t("of {min_trading_days} needed · no time limit", { min_trading_days: account.rules.min_trading_days })}</p>
          {account.rules.consistency_percent !== null && (
            <p>{account.consistency_ok
              ? t("Consistency (best day at most {percent} %): met", { percent: account.rules.consistency_percent })
              : t("Consistency (best day at most {percent} %): not met yet", { percent: account.rules.consistency_percent })}</p>
          )}
        </Card>
        <ResetCard account={account} now={now} />
        <BestDay acc={acc} account={account} />
      </div>
      <DailyResults acc={acc} account={account} />
      {market !== null && <Chart market={market} quotes={live.quotes} />}
      {market !== null && (
        <OrderTicket acc={acc} market={market} quotes={live.quotes} disabled={!canTrade} />
      )}
      <h2>{t("Open positions")}</h2>
      {account.positions.length === 0 ? (
        <p className="muted">{t("No open positions.")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Open positions")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Symbol")}</th>
                <th scope="col">{t("Side")}</th>
                <th scope="col">{t("Lots")}</th>
                <th scope="col">{t("Open price")}</th>
                <th scope="col">{t("Current")}</th>
                <th scope="col">{t("Profit")}</th>
                <th scope="col">{t("Stop loss / take profit")}</th>
                <th scope="col">
                  <span className="visually-hidden">{t("Actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {account.positions.map((p) => (
                <PositionRow
                  key={p.position_id}
                  acc={acc}
                  position={p}
                  digits={digitsOf(p.symbol)}
                  canTrade={canTrade}
                  trailing={account.trailing_orders.find((t) => t.kind === "stop" && t.position_id === p.position_id)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {account.pending_orders.length > 0 && (
        <>
          <h2>{t("Pending orders")}</h2>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Pending orders")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Symbol")}</th>
                  <th scope="col">{t("Type")}</th>
                  <th scope="col">{t("Side")}</th>
                  <th scope="col">{t("Lots")}</th>
                  <th scope="col">{t("Level")}</th>
                  <th scope="col">
                    <span className="visually-hidden">{t("Actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {account.pending_orders.map((o) => (
                  <PendingRow key={o.request.order_id} acc={acc} order={o} digits={digitsOf(o.request.symbol)} canTrade={canTrade} />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {account.trailing_orders.length > 0 && (
        <>
          <h2>{t("Trailing orders")}</h2>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Trailing orders")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Symbol")}</th>
                  <th scope="col">{t("Type")}</th>
                  <th scope="col">{t("Lots")}</th>
                  <th scope="col">{t("Distance / step (points)")}</th>
                  <th scope="col">{t("Level")}</th>
                  <th scope="col">{t("Level as of")}</th>
                  <th scope="col">
                    <span className="visually-hidden">{t("Actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {account.trailing_orders.map((o) => (
                  <TrailingRow key={o.order_id} acc={acc} order={o} digits={digitsOf(o.symbol)} canTrade={canTrade} />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <h2>{t("Prices")}</h2>
      <Quotes quotes={live.quotes} attribution={market?.attribution ?? null} />
    </div>
  );
}
