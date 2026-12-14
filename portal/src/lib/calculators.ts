/**
 * The public trading calculators (position size, pip value, margin, profit,
 * overnight swap).
 * Account currency is US dollars. These are estimates for planning trades:
 * the platform's own figures (fills, margin, P/L) come from the engine.
 * Rounding is explicit: lot sizes round down to 0.01 lot (never above the
 * risk asked for); money shows to the cent.
 */

export interface ToolInstrument {
  symbol: string;
  asset_class: string;
  digits: number;
  contract_size: number;
  leverage: string; // "100/1"
  quote_currency: string;
  pip: string; // "0.0001"
  pip_name: "pip" | "point";
  commission_percent: string; // "0", or e.g. "0.0525"
  close_only?: boolean; // being removed (rule AC03)
  swap?: SwapTerms | null; // null: the symbol has no swap (D-15.71)
  hours?: SymbolHours; // trading hours and state (D-15.84)
}

/** A symbol's trading hours (D-15.84): the weekly window in New York time,
whether it was open when read, when that next changes (ms UTC; null: not in
the next 16 days) and holiday closures ahead as [from, to) ms UTC. */
export interface SymbolHours {
  always: boolean;
  open: string | null; // "Sun 17:00"
  close: string | null; // "Fri 17:00"
  break: string | null; // "17:00-18:00"
  zone: string;
  open_now: boolean;
  next_change: number | null;
  closures: [number, number][];
}

/** "3 h 12 min", "2 d 4 h", "12 min", "under 1 min": a time left, rounded down. */
export function timeLeft(ms: number): string {
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return "under 1 min";
  const d = Math.floor(minutes / 1440);
  const h = Math.floor((minutes % 1440) / 60);
  const m = minutes % 60;
  if (d > 0) return h > 0 ? `${String(d)} d ${String(h)} h` : `${String(d)} d`;
  if (h > 0) return m > 0 ? `${String(h)} h ${String(m)} min` : `${String(h)} h`;
  return `${String(m)} min`;
}

/** Open or closed at `now`, and the time to the next change (D-15.84);
`stale` once `now` has passed the change the list was read with. */
export function marketState(h: SymbolHours, now: number): { open: boolean; left: string | null; stale: boolean } {
  if (h.next_change === null) return { open: h.open_now, left: null, stale: false };
  if (now >= h.next_change) return { open: !h.open_now, left: null, stale: true };
  return { open: h.open_now, left: timeLeft(h.next_change - now), stale: false };
}

/** A symbol's overnight swap as the engine charges it (D-13.19): annual
rates per side as percent text, and the nights each 17:00 New York close
charges by its New York weekday, Monday first. */
export interface SwapTerms {
  long_percent: string; // "2.5", or an exact fraction such as "1/3"
  short_percent: string;
  nights: number[]; // 7 whole numbers, Monday first
}

export function leverageOf(spec: ToolInstrument): number {
  const [n, d] = spec.leverage.split("/").map(Number);
  return (n ?? 1) / (d ?? 1);
}

/** How many US dollars one unit of the quote currency is worth. For a
USD/XXX pair it follows from the price itself; for other quotes (EUR/GBP:
GBP) the trader gives the rate. Null when it cannot be known. */
export function usdPerQuote(spec: ToolInstrument, price: number | null, rate: number | null): number | null {
  if (spec.quote_currency === "USD") return 1;
  if (spec.symbol.startsWith("USD/") && price !== null && price > 0) return 1 / price;
  return rate !== null && rate > 0 ? rate : null;
}

/** US dollars that one pip (or point) is worth on `lots` lots. */
export function pipValue(spec: ToolInstrument, lots: number, usd: number): number {
  return Number(spec.pip) * spec.contract_size * lots * usd;
}

/** The largest lot size, in steps of 0.01, that risks at most `riskPercent`
of `balance` when the stop is `stop` pips (or points) away. */
export function positionSize(balance: number, riskPercent: number, stop: number, spec: ToolInstrument, usd: number): number {
  const perLot = stop * pipValue(spec, 1, usd);
  if (!(perLot > 0) || !(balance > 0) || !(riskPercent > 0)) return 0;
  const lots = (balance * riskPercent) / 100 / perLot;
  return Math.floor(lots * 100 + 1e-9) / 100; // round down to 0.01 lot
}

/** Margin in US dollars to open `lots` lots at `price`. */
export function margin(spec: ToolInstrument, lots: number, price: number, usd: number): number {
  return (lots * spec.contract_size * price * usd) / leverageOf(spec);
}

/** Profit (negative: loss) in US dollars from `open` to `close`. */
export function profit(spec: ToolInstrument, side: "buy" | "sell", lots: number, open: number, close: number, usd: number): number {
  const move = side === "buy" ? close - open : open - close;
  return move * spec.contract_size * lots * usd;
}

/** A percent sent as exact text ("2.5", or "1/3" for a share that is not a
finite decimal) as a share: "2.5" -> 0.025. */
export function shareOf(percent: string): number {
  const [n, d] = percent.split("/").map(Number);
  return (n ?? 0) / (d ?? 1) / 100;
}

/** Dollars to whole cents, half to even, as the engine rounds each swap
charge (`cents_half_even`). A tolerance absorbs the float error of the
estimate, so 0.125 dollars is a tie and gives 12 cents. */
export function centsHalfEven(dollars: number): number {
  const x = dollars * 100;
  const floor = Math.floor(x);
  const rest = x - floor;
  if (Math.abs(rest - 0.5) < 1e-7) return floor % 2 === 0 ? floor : floor + 1;
  return rest < 0.5 ? floor : floor + 1;
}

/** The nights charged at each of `closes` daily 17:00 New York closes,
the first falling on New York weekday `first` (0 Monday to 6 Sunday). */
export function swapNights(terms: SwapTerms, first: number, closes: number): number[] {
  return Array.from({ length: closes }, (_, k) => terms.nights[(first + k) % 7] ?? 0);
}

/** The swap, in whole cents, on `lots` lots held through `closes` daily
closes from weekday `first`, at `price` throughout: each close charges the
position value x annual rate x nights / 360, rounded half to even to the
cent, as the engine does (D-13.19); never credited. */
export function swapCharge(
  spec: ToolInstrument,
  terms: SwapTerms,
  side: "buy" | "sell",
  lots: number,
  price: number,
  usd: number,
  first: number,
  closes: number,
): { nights: number; cents: number } {
  const value = lots * spec.contract_size * price * usd;
  const rate = shareOf(side === "buy" ? terms.long_percent : terms.short_percent);
  let nights = 0;
  let cents = 0;
  for (const n of swapNights(terms, first, closes)) {
    nights += n;
    cents += centsHalfEven((value * rate * n) / 360);
  }
  return { nights, cents };
}

/** A number typed by the trader, or null when blank or not a number. */
export function parse(text: string): number | null {
  const v = Number(text.replace(/,/g, "").trim());
  return text.trim() === "" || !Number.isFinite(v) ? null : v;
}

export const usd = (v: number): string =>
  `${v < 0 ? "-" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
