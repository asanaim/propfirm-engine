import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import { useAuth } from "../auth/AuthProvider";
import { Problem } from "../components/Problem";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatCents } from "../lib/money";
import { useT } from "../components/Language";
import { Tile } from "../components/StatTile";
import { productName } from "./TraderPages";
import { tk } from "../lib/i18n";

type Result = "ongoing" | "passed" | "failed";
const STAGES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };
const RESULTS: Record<Result, string> = { ongoing: tk("Still trading"), passed: tk("Passed"), failed: tk("Failed") };

/** GET /me/analysis: figures from the trader's own closed trades. */
export interface Analysis {
  /** The accounts counted. */
  accounts: string[];
  /** Every account the trader owns, for the filters (D-15.68). */
  choices: { acc: string; product_id: string; stage: string; result: Result }[];
  summary: {
    trades: number;
    wins: number;
    losses: number;
    win_rate_percent: string | null;
    net_cents: number;
    avg_profit_cents: number;
    avg_loss_cents: number;
    reward_to_risk: string | null;
    profit_factor: string | null;
    expectancy_cents: number;
    sharpe_per_trade: string | null;
  };
  cumulative: { ts: number; cents: number }[];
  /** Each symbol's trades, their share of all trades (a percent, two places) and result. */
  symbols: { symbol: string; trades: number; share_percent: string | null; net_cents: number }[];
  /** One row per UTC month with a closed trade. */
  months: { month: string; trades: number; wins: number; net_cents: number; win_rate_percent: string | null; reward_to_risk: string | null; expectancy_cents: number; avg_hold_minutes: number }[];
}

/** The figures the month chart can draw (plan 9 A line 3, D-15.69). */
type Figure = "net" | "trades" | "win" | "rr" | "expectancy" | "hold";
const FIGURES: Record<Figure, string> = {
  net: tk("Result"),
  trades: tk("Number of trades"),
  win: tk("Win rate"),
  rr: tk("Reward to risk"),
  expectancy: tk("Expectancy"),
  hold: tk("Average holding time"),
};

const W = 720;
const H = 220;

const money = (c: number) => formatCents(c);
const sign = (c: number): "up" | "down" | undefined => (c > 0 ? "up" : c < 0 ? "down" : undefined);

function CumulativeChart({ points }: { points: Analysis["cumulative"] }) {
  const values = [0, ...points.map((p) => p.cents)];
  const hi = Math.max(...values);
  const lo = Math.min(...values);
  const span = hi - lo || 1;
  const y = (v: number) => H - ((v - lo) / span) * (H - 16) - 8;
  const x = (i: number) => (i / Math.max(points.length, 1)) * W;
  const d = ["M0," + y(0).toFixed(1), ...points.map((p, i) => `L${x(i + 1).toFixed(1)},${y(p.cents).toFixed(1)}`)].join("");
  return (
    <svg className="an-chart" viewBox={`0 0 ${W.toString()} ${H.toString()}`} preserveAspectRatio="none" role="img" aria-label={`Cumulative profit, ${money(points.at(-1)?.cents ?? 0)} after ${points.length.toString()} trades`}>
      <line x1="0" x2={W} y1={y(0)} y2={y(0)} className="an-zero" />
      <path d={`${d}L${W.toString()},${y(0).toFixed(1)}L0,${y(0).toFixed(1)}Z`} className="an-area" />
      <path d={d} className="an-line" />
    </svg>
  );
}

const trades = (n: number) => `${n.toString()} trade${n === 1 ? "" : "s"}`;
const hold = (m: number) => (m >= 60 ? `${(m / 60).toFixed(1)} h` : `${m.toString()} min`);

type Tone = "up" | "down" | "level";

/** Horizontal bars: one per row, as long as its value against the largest
(a value of null draws no bar). Lengths are for the eye only; the text shown
is the row's own. */
function Bars({ rows, label }: { rows: { key: string; value: number | null; text: string; tone: Tone; note?: string }[]; label: string }) {
  const most = Math.max(0, ...rows.map((r) => Math.abs(r.value ?? 0))) || 1;
  return (
    <ul className="an-bars" aria-label={label}>
      {rows.map((r) => (
        <li key={r.key}>
          <span className="an-key">{r.key}</span>
          <span className="an-track">
            {r.value === null ? null : <span className={`an-bar ${r.tone}`} style={{ width: `${((Math.abs(r.value) / most) * 100).toFixed(1)}%` }} />}
          </span>
          <span className={`an-value${r.tone === "level" ? "" : ` tone-${r.tone}`}`}>{r.text}</span>
          {r.note === undefined ? null : <span className="muted small">{r.note}</span>}
        </li>
      ))}
    </ul>
  );
}

const toneOf = (c: number): Tone => (c < 0 ? "down" : "up");

/** The month named in the browser's language, e.g. "Oct 2026" ("2026-10" is UTC). */
const monthName = (m: string) => new Intl.DateTimeFormat(undefined, { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}-01T00:00:00Z`));

/** One month's value of `f`: the number the bar is drawn from and the text shown. */
function monthFigure(m: Analysis["months"][number], f: Figure, none: string): { value: number | null; text: string; tone: Tone } {
  switch (f) {
    case "net":
      return { value: m.net_cents, text: money(m.net_cents), tone: toneOf(m.net_cents) };
    case "trades":
      return { value: m.trades, text: m.trades.toLocaleString("en-US"), tone: "level" };
    case "win":
      return m.win_rate_percent === null ? { value: null, text: none, tone: "level" } : { value: Number(m.win_rate_percent), text: `${m.win_rate_percent} %`, tone: "level" };
    case "rr":
      // as the tile: no win, no ratio to show
      return m.wins === 0 || m.reward_to_risk === null ? { value: null, text: none, tone: "level" } : { value: Number(m.reward_to_risk), text: m.reward_to_risk, tone: "level" };
    case "expectancy":
      return { value: m.expectancy_cents, text: money(m.expectancy_cents), tone: toneOf(m.expectancy_cents) };
    case "hold":
      return { value: m.avg_hold_minutes, text: hold(m.avg_hold_minutes), tone: "level" };
  }
}

const day = (s: string): number | null => (s === "" ? null : Date.parse(`${s}T00:00:00Z`));

/** Trader's analysis (as FTMO shows): the trader's own results over all
accounts or one, in a date range. */
export function AnalysisPage() {
  const t = useT();
  const auth = useAuth();
  const me = useMe();
  const api = useApi();
  const [account, setAccount] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [product, setProduct] = useState("");
  const [stage, setStage] = useState("");
  const [result, setResult] = useState("");
  const [left, setLeft] = useState<string[]>([]);
  const [figure, setFigure] = useState<Figure>("net");
  const [data, setData] = useState<Analysis | null>(null);
  const [failed, setFailed] = useState<unknown>(null);
  const ready = me.status === "ready";
  useEffect(() => {
    if (!ready) return;
    const q = new URLSearchParams();
    if (account !== "") q.set("account", account);
    const since = day(from);
    const until = day(to);
    if (since !== null) q.set("since", since.toString());
    if (until !== null) q.set("until", (until + 86_400_000).toString()); // the whole last day
    if (product !== "") q.set("product", product);
    if (stage !== "") q.set("stage", stage);
    if (result !== "") q.set("result", result);
    for (const acc of left) q.append("exclude", acc);
    let live = true;
    api.get<Analysis>(`/me/analysis?${q.toString()}`).then(
      (a) => {
        if (!live) return;
        setFailed(null);
        setData(a);
      },
      (e: unknown) => {
        if (live) setFailed(e);
      },
    );
    return () => {
      live = false;
    };
  }, [api, ready, account, from, to, product, stage, result, left]);
  if (me.status === "loading") return <Loading />;
  if (me.status === "anonymous") {
    return (
      <div className="page">
        <h1>Trader&apos;s analysis</h1>
        <Button onClick={() => void auth.signIn("/analysis")}>{t("Sign in to see your analysis")}</Button>
      </div>
    );
  }
  if (me.status === "unregistered") return <Notice tone="info">{t("Create your trader profile first.")}</Notice>;
  if (me.status === "error") return <Notice tone="error">{me.error}</Notice>;
  const s = data?.summary;
  const choices = data?.choices ?? [];
  const products = [...new Set(choices.map((c) => c.product_id))].sort();
  return (
    <div className="page analysis">
      <h1>Trader&apos;s analysis</h1>
      <p className="lead">{t("Your results across your accounts, from your closed trades. Each part of a position closed counts as a trade; commissions are taken off.")}</p>
      <Card>
        <div className="tool-grid">
          <label className="field">
            <span>{t("Account")}</span>
            <select value={account} onChange={(e) => { setAccount(e.target.value); }}>
              <option value="">{t("All accounts")}</option>
              {choices.map((c) => (
                <option key={c.acc}>{c.acc}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("From")}</span>
            <input type="date" value={from} onChange={(e) => { setFrom(e.target.value); }} />
          </label>
          <label className="field">
            <span>{t("To")}</span>
            <input type="date" value={to} onChange={(e) => { setTo(e.target.value); }} />
          </label>
          <label className="field">
            <span>{t("Product")}</span>
            <select value={product} onChange={(e) => { setProduct(e.target.value); }}>
              <option value="">{t("All products")}</option>
              {products.map((p) => (
                <option key={p} value={p}>{t(productName(p))}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("Stage")}</span>
            <select value={stage} onChange={(e) => { setStage(e.target.value); }}>
              <option value="">{t("All stages")}</option>
              {Object.entries(STAGES).map(([k, v]) => (
                <option key={k} value={k}>{t(v)}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("Result")}</span>
            <select value={result} onChange={(e) => { setResult(e.target.value); }}>
              <option value="">{t("All results")}</option>
              {Object.entries(RESULTS).map(([k, v]) => (
                <option key={k} value={k}>{t(v)}</option>
              ))}
            </select>
          </label>
        </div>
        {choices.length > 1 ? (
          <details className="an-leave-out">
            <summary>{left.length === 0 ? t("Leave accounts out") : t("Accounts left out: {count}", { count: left.length.toString() })}</summary>
            <ul className="an-leave-list">
              {choices.map((c) => (
                <li key={c.acc}>
                  <label>
                    <input
                      type="checkbox"
                      checked={left.includes(c.acc)}
                      onChange={(e) => {
                        const on = e.target.checked;
                        setLeft((was) => (on ? [...was, c.acc].sort() : was.filter((x) => x !== c.acc)));
                      }}
                    />{" "}
                    {c.acc} <span className="muted small">{t(productName(c.product_id))}, {t(STAGES[c.stage] ?? c.stage)}, {t(RESULTS[c.result])}</span>
                  </label>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </Card>
      {failed !== null ? <Problem error={failed} /> : null}
      {data === null && failed === null ? <Loading /> : null}
      {s !== undefined && s.trades === 0 ? <Notice tone="info">{t("No closed trades in this range yet. Your figures appear here after your first closed trade.")}</Notice> : null}
      {s !== undefined && s.trades > 0 && data !== null ? (
        <>
          <div className="stat-grid">
            <Tile label={t("Trades")} value={s.trades.toLocaleString("en-US")} />
            <Tile label={t("Win rate")} value={s.win_rate_percent === null ? t("None") : `${s.win_rate_percent} %`} />
            <Tile label={t("Average profit")} value={s.wins === 0 ? t("None") : money(s.avg_profit_cents)} tone={s.wins === 0 ? undefined : "up"} />
            <Tile label={t("Average loss")} value={s.losses === 0 ? t("None") : money(s.avg_loss_cents)} tone={s.losses === 0 ? undefined : "down"} />
            <Tile label={t("Reward to risk")} value={s.wins === 0 ? t("None") : (s.reward_to_risk ?? t("None"))} hint={t("Average profit divided by average loss")} />
            <Tile label={t("Profit factor")} value={s.profit_factor ?? t("None")} hint={t("Total won divided by total lost")} />
            <Tile label={t("Expectancy")} value={money(s.expectancy_cents)} tone={sign(s.expectancy_cents)} hint={t("Average result per trade")} />
            <Tile label={t("Sharpe (per trade)")} value={s.sharpe_per_trade ?? t("None")} hint={t("Average result divided by its spread")} />
          </div>
          <Card title={t("Cumulative profit")}>
            <CumulativeChart points={data.cumulative} />
            <p className="muted small">{t("Net {money} over {count} trades.", { money: money(s.net_cents), count: s.trades.toString() })}</p>
          </Card>
          <Card title={t("By month")}>
            <label className="field an-figure">
              <span>{t("Figure")}</span>
              <select value={figure} onChange={(e) => { setFigure(e.target.value as Figure); }}>
                {Object.entries(FIGURES).map(([k, v]) => (
                  <option key={k} value={k}>{t(v)}</option>
                ))}
              </select>
            </label>
            <Bars
              label={t("{figure} by month", { figure: t(FIGURES[figure]) })}
              rows={data.months.map((m) => ({ key: monthName(m.month), ...monthFigure(m, figure, t("None")), note: trades(m.trades) }))}
            />
            <p className="muted small">{t("Months are calendar months in UTC. Holding time is from the open of a position to the close of each part.")}</p>
          </Card>
          <div className="grid">
            <Card title={t("Share of trades by symbol")}>
              <Bars label={t("Share of trades by symbol")} rows={data.symbols.map((x) => ({ key: x.symbol, value: x.share_percent === null ? null : Number(x.share_percent), text: x.share_percent === null ? t("None") : `${x.share_percent} %`, tone: "level", note: trades(x.trades) }))} />
            </Card>
            <Card title={t("Result by symbol")}>
              <Bars label={t("Result by symbol")} rows={data.symbols.map((x) => ({ key: x.symbol, value: x.net_cents, text: money(x.net_cents), tone: toneOf(x.net_cents), note: trades(x.trades) }))} />
            </Card>
          </div>
        </>
      ) : null}
    </div>
  );
}
