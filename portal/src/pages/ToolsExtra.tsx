import { displayZone } from "../lib/zone";
import { useEffect, useMemo, useRef, useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { Market, Quote } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Attribution } from "../components/Attribution";
import { Button, Loading, Notice } from "../components/ui";
import { marketState, parse, type SymbolHours, type ToolInstrument, usd } from "../lib/calculators";
import { formatDateTime, formatPrice } from "../lib/money";
import { quoteState, spreadInPips, spreadPoints } from "../lib/price";
import { countdown, nextReset, SIM_LIMITS, simulate } from "../lib/simulator";
import { Link, usePath } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

const TOOL_PAGES = [
  { href: "/tools", label: tk("Calculators") },
  { href: "/tools/symbols", label: tk("Symbols") },
  { href: "/tools/reset", label: tk("Daily reset") },
  { href: "/tools/simulator", label: tk("Equity simulator") },
];

/** The tools' own menu, on each tool page. */
export function ToolsNav() {
  const t = useT();
  const path = usePath();
  return (
    <nav className="tool-tabs" aria-label={t("Tools")}>
      {TOOL_PAGES.map((page) => (
        <Link key={page.href} href={page.href} className={path === page.href ? "active" : undefined} aria-current={path === page.href ? "page" : undefined}>
          {t(page.label)}
        </Link>
      ))}
    </nav>
  );
}

const CLASSES: Record<string, string> = { forex: tk("Forex"), metal: tk("Metals"), oil: tk("Energy"), crypto: tk("Crypto") };

/** How often the live ticker asks for the latest prices (D-15.72). */
export const TICKER_MS = 2_000;

const UNITS: Record<string, string> = { pip: tk("pips"), point: tk("points") };

/** The spread in the symbol's own unit (pips for forex), or points. */
function SpreadCell({ quote, spec }: { quote: Quote | undefined; spec: ToolInstrument }) {
  const t = useT();
  const points = quote === undefined ? null : spreadPoints(quote);
  if (points === null) return <td>—</td>;
  const pips = spreadInPips(points, spec.pip, spec.digits);
  return <td>{pips === null ? `${String(points)} ${t("points")}` : `${pips} ${t(UNITS[spec.pip_name] ?? "points")}`}</td>;
}

/** The live ticker (build plan section 9, part A, line 6; D-15.72): bid,
ask and spread of each symbol shown, as the engine quotes them, asked for
every TICKER_MS while the page is in view. Signed-in users only: the price
licence covers display to signed-in users, so a visitor is asked to sign
in and no price is fetched. */
export function LiveTicker({ shown }: { shown: ToolInstrument[] }) {
  const t = useT();
  const api = useApi();
  const auth = useAuth();
  const signedIn = auth.status === "signed_in";
  const [quotes, setQuotes] = useState<Record<string, Quote> | null>(null);
  const [market, setMarket] = useState<Market | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!signedIn) return;
    let alive = true;
    api.get<Market>("/market").then(
      (m) => {
        if (alive) setMarket(m);
      },
      () => undefined, // the prices still show; only the source line is missing
    );
    const ask = () => {
      if (document.visibilityState === "hidden") return;
      api.get<Record<string, Quote>>("/quotes").then(
        (q) => {
          if (!alive) return;
          setQuotes(q);
          setFailed(false);
        },
        () => {
          if (alive) setFailed(true);
        },
      );
    };
    ask();
    const id = window.setInterval(ask, TICKER_MS);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [api, signedIn]);
  if (auth.status === "loading") return null;
  if (!signedIn) {
    return (
      <div className="live-ticker">
        <h2>{t("Live prices")}</h2>
        <p className="muted">{t("Bid, ask and spread of every symbol show here once you sign in.")}</p>
        <Button onClick={() => void auth.signIn("/tools/symbols")}>{t("Sign in to see live prices")}</Button>
      </div>
    );
  }
  return (
    <div className="live-ticker">
      <h2>{t("Live prices")}</h2>
      {failed ? <Notice tone="error">{t("Live prices could not load. Trying again.")}</Notice> : null}
      {quotes === null && !failed ? <Loading /> : null}
      {quotes !== null ? (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Live prices")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Symbol")}</th>
                <th scope="col">{t("Bid")}</th>
                <th scope="col">{t("Ask")}</th>
                <th scope="col">{t("Spread")}</th>
                <th scope="col">{t("State")}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((i) => {
                const q = quotes[i.symbol];
                return (
                  <tr key={i.symbol}>
                    <th scope="row">{i.symbol}</th>
                    <td>{q === undefined || q.bid === null ? "—" : formatPrice(q.bid, q.digits)}</td>
                    <td>{q === undefined || q.ask === null ? "—" : formatPrice(q.ask, q.digits)}</td>
                    <SpreadCell quote={q} spec={i} />
                    <td>{q === undefined ? t("No price") : t(quoteState(q))}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="muted">{t("The prices you trade at, bid and ask as the platform quotes them, updated every 2 seconds.")}</p>
          <Attribution source={market?.attribution ?? null} />
        </div>
      ) : null}
    </div>
  );
}

/** Symbol specifications (public, as FTMO and FundedNext show): what one
lot is, the pip, leverage and commission; with the live ticker above them
for signed-in users (the price licence is for signed-in users). */
/** A swap rate: none when the symbol has none or the side pays nothing
(swaps are charged on the costly side only, never credited; D-13.19). */
function swapCell(percent: string | undefined): string {
  return percent === undefined || percent === "0" ? "—" : `${percent} %`;
}

function MarketCell({ hours, now }: { hours: SymbolHours; now: number }) {
  const t = useT();
  const state = marketState(hours, now);
  const next = hours.closures.find(([, end]) => end > now);
  const text =
    state.left === null
      ? state.open
        ? t("Open")
        : t("Closed")
      : state.open
        ? t("Open, closes in {left}", { left: state.left })
        : t("Closed, opens in {left}", { left: state.left });
  return (
    <>
      <span className={state.open ? "badge badge-active" : "badge badge-breached"}>{text}</span>
      {next === undefined ? null : (
        <span className="muted">
          {" "}
          {t("Holiday closure {from} to {to}", { from: formatDateTime(next[0]), to: formatDateTime(next[1]) })}
        </span>
      )}
    </>
  );
}

function HoursCell({ hours }: { hours: SymbolHours }) {
  const t = useT();
  if (hours.always || hours.open === null || hours.close === null) return <>{t("Every day, at all hours")}</>;
  if (hours.break === null) return <>{t("{open} to {close}", { open: hours.open, close: hours.close })}</>;
  return <>{t("{open} to {close}, daily break {pause}", { open: hours.open, close: hours.close, pause: hours.break })}</>;
}

export function SymbolsPage() {
  const t = useT();
  const api = useApi();
  const [list, setList] = useState<ToolInstrument[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [tab, setTab] = useState("forex");
  const [query, setQuery] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const read = useRef<ToolInstrument[] | null>(null);
  useEffect(() => {
    api.get<ToolInstrument[]>("/tools/instruments").then(
      (got) => {
        read.current = got;
        setList(got);
      },
      () => {
        setFailed(true);
      },
    );
  }, [api]);
  useEffect(() => {
    const timer = window.setInterval(() => {
      const at = Date.now();
      setNow(at);
      // a market opened or closed since the list was read: read it again (D-15.84)
      if ((read.current ?? []).some((i) => i.hours !== undefined && marketState(i.hours, at).stale)) {
        read.current = null;
        api.get<ToolInstrument[]>("/tools/instruments").then(
          (got) => {
            read.current = got;
            setList(got);
          },
          () => undefined,
        );
      }
    }, 30_000);
    return () => {
      window.clearInterval(timer);
    };
  }, [api]);
  const classes = useMemo(() => [...new Set((list ?? []).map((i) => i.asset_class))], [list]);
  const q = query.trim().toUpperCase().replace("/", "");
  const shown = (list ?? []).filter((i) => (q === "" ? i.asset_class === tab : i.symbol.replace("/", "").includes(q)));
  return (
    <div className="page tools">
      <h1>{t("Symbols")}</h1>
      <p className="lead">{t("Every symbol you can trade, with what one lot is, the size of a pip, the leverage, the overnight swap and the trading hours. Live prices and spreads show here once you sign in.")}</p>
      <ToolsNav />
      {failed ? <Notice tone="error">{t("The symbols could not load. Try again later.")}</Notice> : null}
      {list === null && !failed ? <Loading /> : null}
      {list !== null ? (
        <section className="card">
          <div className="symbol-bar">
            <div className="tool-tabs" role="tablist" aria-label={t("Asset classes")}>
              {classes.map((c) => (
                <button key={c} type="button" role="tab" aria-selected={q === "" && tab === c} className={q === "" && tab === c ? "active" : undefined} onClick={() => { setTab(c); setQuery(""); }}>
                  {CLASSES[c] ?? c}
                </button>
              ))}
            </div>
            <input className="symbol-search" type="search" placeholder={t("Search a symbol (EUR/USD)")} aria-label={t("Search a symbol")} value={query} onChange={(e) => { setQuery(e.target.value); }} />
          </div>
          <LiveTicker shown={shown} />
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Symbol specifications")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Symbol")}</th>
                  <th scope="col">{t("One lot")}</th>
                  <th scope="col">{t("Pip or point")}</th>
                  <th scope="col">{t("Leverage")}</th>
                  <th scope="col">{t("Commission")}</th>
                  <th scope="col">{t("Swap long, a year")}</th>
                  <th scope="col">{t("Swap short, a year")}</th>
                  <th scope="col">{t("Hours, New York")}</th>
                  <th scope="col">{t("Market")}</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i.symbol}>
                    <th scope="row">{i.symbol}{i.close_only === true ? <span className="muted">{" "}{t("(close only)")}</span> : null}</th>
                    <td>{i.contract_size.toLocaleString("en-US")} {i.asset_class === "forex" ? "units" : i.asset_class === "crypto" ? "coin" : "units"}</td>
                    <td>{i.pip}</td>
                    <td>1:{(Number(i.leverage.split("/")[0]) / Number(i.leverage.split("/")[1] ?? 1)).toLocaleString("en-US", { maximumFractionDigits: 2 })}</td>
                    <td>{i.commission_percent === "0" ? t("None") : `${i.commission_percent} % of the trade`}</td>
                    <td>{swapCell(i.swap?.long_percent)}</td>
                    <td>{swapCell(i.swap?.short_percent)}</td>
                    <td>{i.hours === undefined ? "—" : <HoursCell hours={i.hours} />}</td>
                    <td>{i.hours === undefined ? "—" : <MarketCell hours={i.hours} now={now} />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {shown.length === 0 ? <p className="muted">{t("No symbol matches.")}</p> : null}
          </div>
        </section>
      ) : null}
    </div>
  );
}

function zoneName(): string {
  try {
    return displayZone();
  } catch {
    return "your time zone";
  }
}

/** When the trading day resets (17:00 New York) in the trader's own time,
with a live countdown: daily loss limits are counted from it. */
export function ResetPage({ now: fixed }: { now?: number }) {
  const t = useT();
  const [now, setNow] = useState(() => fixed ?? Date.now());
  useEffect(() => {
    if (fixed !== undefined) return;
    const id = window.setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => {
      window.clearInterval(id);
    };
  }, [fixed]);
  const reset = nextReset(now);
  const local = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", weekday: "short", hourCycle: "h23" });
  const ny = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "America/New_York", hourCycle: "h23" });
  return (
    <div className="page tools">
      <h1>{t("Daily reset")}</h1>
      <p className="lead">{t("The trading day runs from 17:00 to 17:00 New York time. Your daily loss limit starts again at each reset.")}</p>
      <ToolsNav />
      <section className="card">
        <div className="tool-grid">
          <div>
            <span className="muted">{t("Time now in New York")}</span>
            <p className="tool-big">{ny.format(now)}</p>
          </div>
          <div>
            <span className="muted">{t("Next reset in {zone_name}", { zone_name: zoneName() })}</span>
            <p className="tool-big">{local.format(reset)}</p>
          </div>
          <div>
            <span className="muted">{t("Time left today")}</span>
            <p className="tool-big" aria-live="off">{countdown(reset - now)}</p>
          </div>
        </div>
        <p className="muted small">{t("New York moves its clocks for daylight saving; the reset follows New York, so in your time it may shift by an hour twice a year.")}</p>
      </section>
    </div>
  );
}

const W = 720;
const H = 260;

/** Possible equity curves for a strategy (public, like FTMO's simulator):
the same inputs always draw the same curves. */
export function SimulatorPage() {
  const t = useT();
  const [v, setV] = useState({ capital: "100000", win: "50", rrr: "1.5", trades: "100", lines: "10", risk: "1" });
  const [kind, setKind] = useState<"percent" | "amount">("percent");
  const [seed, setSeed] = useState(20261110);
  const set = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement>) => {
    setV({ ...v, [k]: e.target.value });
  };
  const n = { capital: parse(v.capital), win: parse(v.win), rrr: parse(v.rrr), trades: parse(v.trades), lines: parse(v.lines), risk: parse(v.risk) };
  const ok = Object.values(n).every((x) => x !== null && x >= 0) && (n.capital ?? 0) > 0;
  const result = ok
    ? simulate({ capital: n.capital ?? 0, winRate: n.win ?? 0, rrr: n.rrr ?? 0, trades: n.trades ?? 1, lines: n.lines ?? 1, risk: { kind, value: n.risk ?? 0 }, seed })
    : null;
  const all = result === null ? [0, 1] : result.curves.flat();
  const top = Math.max(...all);
  const bottom = Math.min(...all);
  const pad = (top - bottom) * 0.08 || 1;
  const hi = top + pad;
  const lo = Math.max(0, bottom - pad);
  const y = (v: number) => H - ((v - lo) / (hi - lo)) * H;
  const steps = result?.curves[0]?.length ?? 1;
  const path = (c: number[]) => c.map((v, i) => `${i === 0 ? "M" : "L"}${((i / Math.max(steps - 1, 1)) * W).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const field = (k: keyof typeof v, label: string) => (
    <label className="field">
      <span>{label}</span>
      <input inputMode="decimal" value={v[k]} onChange={set(k)} />
    </label>
  );
  return (
    <div className="page tools">
      <h1>{t("Equity simulator")}</h1>
      <p className="lead">{t("See the range of outcomes a strategy can have: set your capital, win rate and reward to risk, and the simulator draws possible equity curves.")}</p>
      <ToolsNav />
      <section className="card">
        <div className="tool-grid">
          {field("capital", t("Capital (USD)"))}
          {field("win", t("Win rate (%)"))}
          {field("rrr", t("Reward to risk"))}
          {field("trades", t("Trades per curve (up to {limit})", { limit: SIM_LIMITS.trades.toString() }))}
          {field("lines", t("Curves (up to {limit})", { limit: SIM_LIMITS.lines.toString() }))}
          <label className="field">
            <span>{t("Risk per trade")}</span>
            <select value={kind} onChange={(e) => { setKind(e.target.value === "amount" ? "amount" : "percent"); }}>
              <option value="percent">{t("Percent of equity")}</option>
              <option value="amount">{t("Fixed amount (USD)")}</option>
            </select>
          </label>
          {field("risk", kind === "percent" ? "Risk (%)" : "Risk (USD)")}
        </div>
        <div className="row" style={{ marginTop: "var(--space-4)" }}>
          <button type="button" className="button button-secondary" onClick={() => { setSeed((s) => s + 1); }}>
            {t("Run again")}
          </button>
        </div>
        {result === null ? (
          <p className="muted">{t("Fill in every field with a number.")}</p>
        ) : (
          <>
            <svg className="sim-chart" viewBox={`0 0 ${W.toString()} ${H.toString()}`} role="img" aria-label={`${result.curves.length.toString()} simulated equity curves`} preserveAspectRatio="none">
              <line x1="0" x2={W} y1={y(n.capital ?? 0)} y2={y(n.capital ?? 0)} className="sim-start" />
              {result.curves.map((c, i) => (
                <path key={i} d={path(c)} className={(c[c.length - 1] ?? 0) >= (n.capital ?? 0) ? "sim-up" : "sim-down"} />
              ))}
            </svg>
            <div className="tool-grid sim-stats">
              <div className="tool-answer">
                <span className="muted">{t("Middle outcome")}</span>
                <strong>{usd(result.medianFinal)}</strong>
              </div>
              <div className="tool-answer">
                <span className="muted">{t("Curves ending in profit")}</span>
                <strong>{Math.round(result.profitableShare * 100).toString()} %</strong>
              </div>
              <div className="tool-answer">
                <span className="muted">{t("Deepest drawdown")}</span>
                <strong>{result.worstDrawdownPercent.toFixed(1)} %</strong>
              </div>
            </div>
          </>
        )}
        <p className="muted small">{t("A simulation, not a forecast: real trades are not independent coin flips, and past results do not promise future ones.")}</p>
      </section>
    </div>
  );
}
