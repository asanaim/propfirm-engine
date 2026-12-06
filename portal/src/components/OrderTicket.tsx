import { useRef, useState, type SyntheticEvent } from "react";
import { useApi } from "../api/ApiProvider";
import { ApiError } from "../api/client";
import type { Market, Quote } from "../api/types";
import { formatLots, formatPrice } from "../lib/money";
import { parseLots, parsePoints, parsePrice, rejection } from "../lib/price";
import { Problem } from "./Problem";
import { Button, Card, Notice } from "./ui";
import { useT } from "./Language";
import { tk } from "../lib/i18n";

export interface Outcome {
  status: "done" | "rejected" | "pending";
  events?: { type: string; reason?: string; price?: number; level?: number }[];
}

/** What the engine did with an input, in words. */
export function describeOutcome(outcome: Outcome, digits: number): { tone: "ok" | "error" | "info"; text: string } {
  if (outcome.status === "pending") return { tone: "info", text: "Sent; the engine has not answered yet." };
  const events = outcome.events ?? [];
  const refused = events.find((e) => e.type === "OrderRejected" || e.type === "InputRejected");
  if (outcome.status === "rejected" || refused !== undefined) return { tone: "error", text: rejection(refused?.reason) };
  const opened = events.find((e) => e.type === "PositionOpened");
  if (opened?.price !== undefined) return { tone: "ok", text: `Filled at ${formatPrice(opened.price, digits)}.` };
  const placed = events.find((e) => e.type === "OrderPlaced");
  if (placed?.level !== undefined) return { tone: "ok", text: `Order placed at ${formatPrice(placed.level, digits)}.` };
  const trailing = events.find((e) => e.type === "TrailingPlaced");
  if (trailing?.level !== undefined) return { tone: "ok", text: `Trailing order working at ${formatPrice(trailing.level, digits)}.` };
  if (events.some((e) => e.type === "PositionClosed")) return { tone: "ok", text: tk("Closed.") };
  if (events.some((e) => e.type === "StopsModified")) return { tone: "ok", text: tk("Stops changed.") };
  if (events.some((e) => e.type === "OrderCancelled")) return { tone: "ok", text: tk("Order cancelled.") };
  return { tone: "ok", text: tk("Done.") };
}

function newOrderId(): string {
  return crypto.randomUUID(); // 36 characters of [0-9a-f-]: the API's id pattern
}

type Kind = "market" | "limit" | "stop" | "trailing";

const VERBS: Record<Kind, string> = { market: "at market", limit: "limit", stop: "stop", trailing: "trailing" };

/** Market, limit and stop orders (M09) with optional stop loss and take
profit, and trailing buy and sell orders; prices are typed as decimals and
sent as integer points, trailing distance and step as whole points. */
export function OrderTicket({
  acc,
  market,
  quotes,
  disabled,
}: {
  acc: string;
  market: Market;
  quotes: Record<string, Quote>;
  disabled: boolean;
}) {
  const t = useT();
  const api = useApi();
  const [symbol, setSymbol] = useState(market.symbols[0]?.symbol ?? "EUR/USD");
  const [type, setType] = useState<Kind>("market");
  const [lots, setLots] = useState("0.10");
  const [level, setLevel] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [distance, setDistance] = useState("");
  const [step, setStep] = useState("1");
  const [busy, setBusy] = useState(false);
  const flying = useRef(false); // a second click in the same tick
  // one id per order: the engine refuses an id it has seen, so an order
  // sent again after a lost answer is never placed twice
  const orderId = useRef(newOrderId());
  const [result, setResult] = useState<{ tone: "ok" | "error" | "info"; text: string } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const digits = market.symbols.find((s) => s.symbol === symbol)?.digits ?? 5;
  const quote = quotes[symbol];

  const trailing = type === "trailing";
  const volume = parseLots(lots);
  const levelPoints = type === "market" || trailing ? null : parsePrice(level, digits);
  const sl = trailing || stopLoss.trim() === "" ? null : parsePrice(stopLoss, digits);
  const tp = trailing || takeProfit.trim() === "" ? null : parsePrice(takeProfit, digits);
  const distancePoints = parsePoints(distance);
  const stepPoints = parsePoints(step);
  const problems = [
    volume === null && "Volume: lots in steps of 0.01, at least 0.01.",
    (type === "limit" || type === "stop") && levelPoints === null && `Price: a positive number with up to ${digits} decimals.`,
    !trailing && stopLoss.trim() !== "" && sl === null && `Stop loss: a positive number with up to ${digits} decimals.`,
    !trailing && takeProfit.trim() !== "" && tp === null && `Take profit: a positive number with up to ${digits} decimals.`,
    trailing && distancePoints === null && "Distance: whole points, at least 1.",
    trailing && stepPoints === null && "Step: whole points, at least 1.",
  ].filter((p): p is string => typeof p === "string");

  const pick = (next: string) => {
    // prices are in the symbol's own scale: never carry them to another one
    setSymbol(next);
    setLevel("");
    setStopLoss("");
    setTakeProfit("");
  };

  const send = async (side: "buy" | "sell", event: SyntheticEvent) => {
    event.preventDefault();
    if (problems.length || volume === null || flying.current) return;
    flying.current = true;
    setBusy(true);
    setResult(null);
    setError(null);
    try {
      const outcome = trailing
        ? await api.post<Outcome>(`/accounts/${acc}/trailing-orders`, {
            order_id: orderId.current,
            symbol,
            side,
            volume,
            distance: distancePoints,
            step: stepPoints,
          })
        : await api.post<Outcome>(`/accounts/${acc}/orders`, {
            order_id: orderId.current,
            symbol,
            side,
            type,
            volume,
            ...(levelPoints === null ? {} : { level: levelPoints }),
            ...(sl === null ? {} : { stop_loss: sl }),
            ...(tp === null ? {} : { take_profit: tp }),
          });
      orderId.current = newOrderId();
      setResult(describeOutcome(outcome, digits));
    } catch (reason) {
      // an answer (refused): the next order is a new one; no answer (the
      // network): keep the id, so sending again cannot place it twice
      if (reason instanceof ApiError) orderId.current = newOrderId();
      setError(reason);
    } finally {
      flying.current = false;
      setBusy(false);
    }
  };

  const verb = VERBS[type];
  const size = volume === null ? lots : formatLots(volume);
  return (
    <Card title={t("New order")}>
      <form
        className="form ticket"
        onSubmit={(e) => {
          e.preventDefault(); // Enter in a field never places an order: the trader picks a side
        }}
      >
        <div className="ticket-row">
          <label className="field">
            <span>{t("Symbol")}</span>
            <select value={symbol} onChange={(e) => { pick(e.target.value); }}>
              {market.symbols.map((s) => (
                <option key={s.symbol}>{s.symbol}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("Order type")}</span>
            <select value={type} onChange={(e) => { setType(e.target.value as Kind); }}>
              <option value="market">{t("Market")}</option>
              <option value="limit">{t("Limit")}</option>
              <option value="stop">{t("Stop")}</option>
              <option value="trailing">{t("Trailing")}</option>
            </select>
          </label>
          <label className="field">
            <span>{t("Volume (lots)")}</span>
            <input inputMode="decimal" value={lots} onChange={(e) => { setLots(e.target.value); }} />
          </label>
          {(type === "limit" || type === "stop") && (
            <label className="field">
              <span>{t("Price")}</span>
              <input inputMode="decimal" value={level} onChange={(e) => { setLevel(e.target.value); }} />
            </label>
          )}
          {trailing ? (
            <>
              <label className="field">
                <span>{t("Distance (points)")}</span>
                <input inputMode="numeric" value={distance} onChange={(e) => { setDistance(e.target.value); }} />
              </label>
              <label className="field">
                <span>{t("Step (points)")}</span>
                <input inputMode="numeric" value={step} onChange={(e) => { setStep(e.target.value); }} />
              </label>
            </>
          ) : (
            <>
              <label className="field">
                <span>{t("Stop loss (optional)")}</span>
                <input inputMode="decimal" value={stopLoss} onChange={(e) => { setStopLoss(e.target.value); }} />
              </label>
              <label className="field">
                <span>{t("Take profit (optional)")}</span>
                <input inputMode="decimal" value={takeProfit} onChange={(e) => { setTakeProfit(e.target.value); }} />
              </label>
            </>
          )}
        </div>
        {trailing && (
          <p className="muted">{t("A trailing buy follows the lowest ask and buys when the ask rises the distance above it; a trailing sell follows the highest bid and sells when the bid falls the distance below it. The level moves only by whole steps, and the engine keeps it working while you are offline.")}
            {distancePoints !== null ? <> {t("{points} points = {distance}.", { points: String(distancePoints), distance: formatPrice(distancePoints, digits) })}</> : null}
            {distancePoints !== null && quote?.ask != null ? <> {t("A trailing buy starts at {buy_level}.", { buy_level: formatPrice(quote.ask + distancePoints, digits) })}</> : null}
            {distancePoints !== null && quote?.bid != null && quote.bid - distancePoints > 0 ? <> {t("A trailing sell starts at {sell_level}.", { sell_level: formatPrice(quote.bid - distancePoints, digits) })}</> : null}</p>
        )}
        <p className="muted">
          {quote?.bid != null && quote.ask != null
            ? t("Bid {bid} · Ask {ask}", { bid: formatPrice(quote.bid, digits), ask: formatPrice(quote.ask, digits) })
            : t("No current price for this symbol.")}
        </p>
        {problems.length > 0 && (
          <ul className="problems">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        <div className="card-actions">
          <Button type="button" className="button button-sell" busy={busy} disabled={disabled || problems.length > 0} onClick={(e) => void send("sell", e)}>{t("Sell {size} {symbol} {verb}", { size, symbol, verb })}</Button>
          <Button type="button" className="button button-buy" busy={busy} disabled={disabled || problems.length > 0} onClick={(e) => void send("buy", e)}>{t("Buy {size} {symbol} {verb}", { size, symbol, verb })}</Button>
        </div>
        {result !== null && <Notice tone={result.tone}>{t(result.text)}</Notice>}
        {error !== null && <Problem error={error} />}
      </form>
    </Card>
  );
}
