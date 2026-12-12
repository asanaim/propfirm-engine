import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { Loading, Notice } from "../components/ui";
import { ToolsNav } from "./ToolsExtra";
import { margin, parse, pipValue, positionSize, profit, swapCharge, type ToolInstrument, usd, usdPerQuote } from "../lib/calculators";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

type Tool = "size" | "pip" | "margin" | "profit" | "swap";

const TOOLS: { key: Tool; label: string }[] = [
  { key: "size", label: tk("Position size") },
  { key: "pip", label: tk("Pip value") },
  { key: "margin", label: tk("Margin") },
  { key: "profit", label: tk("Profit and loss") },
  { key: "swap", label: tk("Overnight swap") },
];

/** The weekday's name in the browser's language; 0 is Monday (1 Jan 2024
was a Monday). */
const weekdayName = (d: number, style: "long" | "short" = "long") => new Intl.DateTimeFormat(undefined, { weekday: style, timeZone: "UTC" }).format(new Date(Date.UTC(2024, 0, d + 1)));

/** Daily closes typed by the trader: a whole number from 1 to 3,650. */
function closesOf(text: string): number | null {
  const n = parse(text);
  return n !== null && Number.isInteger(n) && n >= 1 && n <= 3_650 ? n : null;
}

function Field({ label, value, onChange, hint }: { label: string; value: string; onChange: (v: string) => void; hint?: string }) {
  return (
    <label className="field">
      <span>{label}</span>
      <input inputMode="decimal" value={value} onChange={(e) => { onChange(e.target.value); }} />
      {hint === undefined ? null : <small className="muted">{hint}</small>}
    </label>
  );
}

function Answer({ label, value }: { label: string; value: string | null }) {
  const t = useT();
  return (
    <div className="tool-answer" aria-live="polite">
      <span className="muted">{label}</span>
      <strong>{value ?? t("Fill in the fields")}</strong>
    </div>
  );
}

/** Calculators for planning trades (lot size, pip value, margin, profit,
overnight swap), public like FTMO's and FundedNext's. Prices are typed by the trader: the
firm's licensed prices are for signed-in users only. */
export function ToolsPage() {
  const t = useT();
  const api = useApi();
  const [list, setList] = useState<ToolInstrument[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [tool, setTool] = useState<Tool>("size");
  const [symbol, setSymbol] = useState("EUR/USD");
  const [v, setV] = useState({ balance: "100000", risk: "1", stop: "20", lots: "1", price: "", open: "", close: "", rate: "", closes: "1" });
  const [first, setFirst] = useState(0); // New York weekday of the first close, Monday 0
  const [side, setSide] = useState<"buy" | "sell">("buy");
  useEffect(() => {
    api.get<ToolInstrument[]>("/tools/instruments").then(setList, () => {
      setFailed(true);
    });
  }, [api]);
  if (failed) return <Notice tone="error">{t("The calculators could not load the symbols. Try again later.")}</Notice>;
  if (list === null) return <Loading />;
  const spec = list.find((i) => i.symbol === symbol) ?? list[0];
  if (spec === undefined) return <Notice tone="error">{t("No symbols are set up.")}</Notice>;
  const set = (k: keyof typeof v) => (x: string) => {
    setV({ ...v, [k]: x });
  };
  const priceFor = tool === "profit" ? parse(v.close) : parse(v.price);
  const needsRate = spec.quote_currency !== "USD" && !spec.symbol.startsWith("USD/");
  const needsPrice = tool === "margin" || tool === "swap" || (spec.symbol.startsWith("USD/") && spec.quote_currency !== "USD");
  const usdRate = usdPerQuote(spec, priceFor, parse(v.rate));
  const lots = parse(v.lots);
  let answer: { label: string; value: string | null };
  if (tool === "size") {
    const balance = parse(v.balance);
    const risk = parse(v.risk);
    const stop = parse(v.stop);
    const size = balance !== null && risk !== null && stop !== null && usdRate !== null ? positionSize(balance, risk, stop, spec, usdRate) : null;
    answer = { label: t("Lot size"), value: size === null ? null : t("{lots} lots (risk {risk})", { lots: size.toFixed(2), risk: usd(((balance ?? 0) * (risk ?? 0)) / 100) }) };
  } else if (tool === "pip") {
    answer = { label: t("Value of one {pip_name}", { pip_name: spec.pip_name }), value: lots !== null && usdRate !== null ? usd(pipValue(spec, lots, usdRate)) : null };
  } else if (tool === "margin") {
    const price = parse(v.price);
    answer = { label: t("Margin needed"), value: lots !== null && price !== null && usdRate !== null ? usd(margin(spec, lots, price, usdRate)) : null };
  } else if (tool === "swap") {
    const price = parse(v.price);
    const closes = closesOf(v.closes);
    const terms = spec.swap ?? null;
    if (terms === null) answer = { label: t("Swap charged"), value: t("No overnight swap on this symbol") };
    else {
      const got = lots !== null && price !== null && closes !== null && usdRate !== null ? swapCharge(spec, terms, side, lots, price, usdRate, first, closes) : null;
      answer = { label: side === "buy" ? t("Swap charged on the buy") : t("Swap charged on the sell"), value: got === null ? null : t("{amount} (nights charged: {nights})", { amount: usd(got.cents / 100), nights: got.nights }) };
    }
  } else {
    const open = parse(v.open);
    const close = parse(v.close);
    answer = { label: side === "buy" ? t("Profit on the buy") : t("Profit on the sell"), value: lots !== null && open !== null && close !== null && usdRate !== null ? usd(profit(spec, side, lots, open, close, usdRate)) : null };
  }
  return (
    <div className="page tools">
      <h1>{t("Trading calculators")}</h1>
      <p className="lead">{t("Plan a trade before you place it. Account currency: US dollars. These are estimates; your account page shows the platform's own figures.")}</p>
      <ToolsNav />
      <div className="tool-tabs tool-tabs-small" role="tablist" aria-label={t("Calculators")}>
        {TOOLS.map((item) => (
          <button key={item.key} type="button" role="tab" aria-selected={tool === item.key} className={tool === item.key ? "active" : undefined} onClick={() => { setTool(item.key); }}>
            {t(item.label)}
          </button>
        ))}
      </div>
      <section className="card tool" aria-label={t(TOOLS.find((item) => item.key === tool)?.label ?? "")}>
        <div className="tool-grid">
          <label className="field">
            <span>{t("Symbol")}</span>
            <select value={spec.symbol} onChange={(e) => { setSymbol(e.target.value); }}>
              {list.map((i) => (
                <option key={i.symbol}>{i.symbol}</option>
              ))}
            </select>
            <small className="muted">{t("1 lot = {units} units; 1 {pip_name} = {pip}; leverage 1:{leverage}", { units: spec.contract_size.toLocaleString("en-US"), pip_name: spec.pip_name, pip: spec.pip, leverage: spec.leverage.split("/")[0] })}</small>
          </label>
          {tool === "size" ? (
            <>
              <Field label={t("Account balance (USD)")} value={v.balance} onChange={set("balance")} />
              <Field label={t("Risk per trade (%)")} value={v.risk} onChange={set("risk")} />
              <Field label={`Stop loss (${spec.pip_name}s)`} value={v.stop} onChange={set("stop")} />
            </>
          ) : (
            <Field label={t("Lots")} value={v.lots} onChange={set("lots")} />
          )}
          {tool === "profit" || tool === "swap" ? (
            <label className="field">
              <span>{t("Direction")}</span>
              <select value={side} onChange={(e) => { setSide(e.target.value === "sell" ? "sell" : "buy"); }}>
                <option value="buy">{t("Buy")}</option>
                <option value="sell">{t("Sell")}</option>
              </select>
            </label>
          ) : null}
          {tool === "swap" ? (
            <>
              <label className="field">
                <span>{t("First 17:00 New York close held through")}</span>
                <select value={first} onChange={(e) => { setFirst(Number(e.target.value)); }}>
                  {[0, 1, 2, 3, 4, 5, 6].map((d) => (
                    <option key={d} value={d}>{weekdayName(d)}</option>
                  ))}
                </select>
              </label>
              <Field label={t("Daily closes held")} value={v.closes} onChange={set("closes")} hint={t("Each day at 17:00 New York time an open position pays the swap")} />
            </>
          ) : null}
          {tool === "profit" ? (
            <>
              <Field label={t("Open price")} value={v.open} onChange={set("open")} />
              <Field label={t("Close price")} value={v.close} onChange={set("close")} />
            </>
          ) : needsPrice ? (
            <Field label={`Current price of ${spec.symbol}`} value={v.price} onChange={set("price")} />
          ) : null}
          {needsRate ? <Field label={`1 ${spec.quote_currency} in USD`} value={v.rate} onChange={set("rate")} hint={`The ${spec.quote_currency}/USD rate, to turn ${spec.quote_currency} into dollars`} /> : null}
        </div>
        <Answer {...answer} />
        {tool === "swap" && spec.swap ? (
          <p className="muted">
            {t("Swap per year of the position's value: buy {long} %, sell {short} %. Nights charged at each close: {nights}. A swap is charged, never paid out, and estimated here at the price you typed; the engine uses the price at each close.", {
              long: spec.swap.long_percent,
              short: spec.swap.short_percent,
              nights: spec.swap.nights.map((n, d) => `${weekdayName(d, "short")} ${String(n)}`).join(", "),
            })}
          </p>
        ) : null}
      </section>
    </div>
  );
}
