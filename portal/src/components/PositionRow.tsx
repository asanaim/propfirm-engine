import { useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { LivePendingOrder, LivePosition, LiveTrailingOrder } from "../api/types";
import { formatCents, formatLots, formatPrice } from "../lib/money";
import { parsePoints, parsePrice } from "../lib/price";
import { describeOutcome, type Outcome } from "./OrderTicket";
import { useT } from "./Language";
import { tk } from "../lib/i18n";

function useAction(digits: number) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: string; text: string } | null>(null);
  const run = async (act: () => Promise<Outcome>) => {
    setBusy(true);
    setMessage(null);
    try {
      setMessage(describeOutcome(await act(), digits));
    } catch (error) {
      setMessage({ tone: "error", text: error instanceof Error ? error.message : tk("Failed.") });
    } finally {
      setBusy(false);
    }
  };
  return { busy, message, run };
}

function Message({ message }: { message: { tone: string; text: string } | null }) {
  const t = useT();
  if (message === null) return null;
  return (
    <span className={message.tone === "error" ? "loss" : "muted"} role={message.tone === "error" ? "alert" : "status"}>
      {t(message.text)}
    </span>
  );
}

/** An open position: its floating P&L, close, stop loss / take profit, and
trailing stop. */
export function PositionRow({
  acc,
  position: p,
  digits,
  canTrade,
  trailing,
}: {
  acc: string;
  position: LivePosition;
  digits: number;
  canTrade: boolean;
  trailing?: LiveTrailingOrder | undefined;
}) {
  const t = useT();
  const api = useApi();
  const { busy, message, run } = useAction(digits);
  const [editing, setEditing] = useState(false);
  const [trailingForm, setTrailingForm] = useState(false);
  const [distance, setDistance] = useState(trailing === undefined ? "" : String(trailing.distance));
  const [step, setStep] = useState(trailing === undefined ? "1" : String(trailing.step));
  const distancePoints = parsePoints(distance);
  const stepPoints = parsePoints(step);
  const [sl, setSl] = useState(p.stop_loss === null ? "" : formatPrice(p.stop_loss, digits));
  const [tp, setTp] = useState(p.take_profit === null ? "" : formatPrice(p.take_profit, digits));
  const slPoints = sl.trim() === "" ? null : parsePrice(sl, digits);
  const tpPoints = tp.trim() === "" ? null : parsePrice(tp, digits);
  const valid = (sl.trim() === "" || slPoints !== null) && (tp.trim() === "" || tpPoints !== null);
  const base = `/accounts/${acc}/positions/${encodeURIComponent(p.position_id)}`;
  const label = `${p.side === "buy" ? t("Buy") : t("Sell")} ${formatLots(p.volume)} ${p.symbol}`;
  return (
    <tr>
      <th scope="row">{p.symbol}</th>
      <td>{p.side === "buy" ? t("Buy") : t("Sell")}</td>
      <td>{formatLots(p.volume)}</td>
      <td>{formatPrice(p.open_price, digits)}</td>
      <td>{formatPrice(p.current_price, digits)}</td>
      <td className={p.pnl_cents < 0 ? "loss" : undefined}>{formatCents(p.pnl_cents)}</td>
      <td>
        {editing ? (
          <span className="inline-form">
            <label>
              <span className="visually-hidden">{t("Stop loss for {label}", { label })}</span>
              <input inputMode="decimal" placeholder={t("Stop loss")} value={sl} onChange={(e) => { setSl(e.target.value); }} />
            </label>
            <label>
              <span className="visually-hidden">{t("Take profit for {label}", { label })}</span>
              <input inputMode="decimal" placeholder={t("Take profit")} value={tp} onChange={(e) => { setTp(e.target.value); }} />
            </label>
          </span>
        ) : (
          <>
            {p.stop_loss === null ? "—" : formatPrice(p.stop_loss, digits)} /{" "}
            {p.take_profit === null ? "—" : formatPrice(p.take_profit, digits)}
          </>
        )}
        {trailingForm ? (
          <span className="inline-form">
            <label>
              <span className="visually-hidden">{t("Trailing distance in points for {label}", { label })}</span>
              <input inputMode="numeric" placeholder={t("Distance (points)")} value={distance} onChange={(e) => { setDistance(e.target.value); }} />
            </label>
            <label>
              <span className="visually-hidden">{t("Trailing step in points for {label}", { label })}</span>
              <input inputMode="numeric" placeholder={t("Step (points)")} value={step} onChange={(e) => { setStep(e.target.value); }} />
            </label>
          </span>
        ) : (
          trailing !== undefined && (
            <span className="muted block">{t("Trailing stop {level}", { level: formatPrice(trailing.level, digits) })}</span>
          )
        )}
      </td>
      <td className="actions">
        {canTrade && editing && (
          <>
            <button
              type="button"
              className="button button-secondary small"
              disabled={busy || !valid}
              onClick={() =>
                void run(async () => {
                  const outcome = await api.put<Outcome>(`${base}/stops`, { stop_loss: slPoints, take_profit: tpPoints });
                  setEditing(false);
                  return outcome;
                })
              }
            >
              {t("Save")}
            </button>
            <button type="button" className="button button-quiet small" onClick={() => { setEditing(false); }}>
              {t("Cancel")}
            </button>
          </>
        )}
        {canTrade && trailingForm && (
          <>
            <button
              type="button"
              className="button button-secondary small"
              disabled={busy || distancePoints === null || stepPoints === null}
              onClick={() =>
                void run(async () => {
                  const outcome = await api.put<Outcome>(`${base}/trailing-stop`, { distance: distancePoints, step: stepPoints });
                  setTrailingForm(false);
                  return outcome;
                })
              }
            >
              {t("Set trailing stop")}
            </button>
            <button type="button" className="button button-quiet small" onClick={() => { setTrailingForm(false); }}>
              {t("Cancel")}
            </button>
          </>
        )}
        {canTrade && !editing && !trailingForm && (
          <>
            <button type="button" className="button button-secondary small" aria-label={`Change stops of ${label}`} onClick={() => {
                // the live stops, not an earlier draft: a trailing stop moves the stop loss on the server
                setSl(p.stop_loss === null ? "" : formatPrice(p.stop_loss, digits));
                setTp(p.take_profit === null ? "" : formatPrice(p.take_profit, digits));
                setEditing(true);
              }}>
              {t("Stops")}
            </button>
            <button type="button" className="button button-secondary small" aria-label={`Trailing stop of ${label}`} onClick={() => {
                setDistance(trailing === undefined ? "" : String(trailing.distance));
                setStep(trailing === undefined ? "1" : String(trailing.step));
                setTrailingForm(true);
              }}>
              {t("Trail")}
            </button>
            <button
              type="button"
              className="button button-secondary small"
              aria-label={`Close ${label}`}
              disabled={busy}
              onClick={() => void run(() => api.post<Outcome>(`${base}/close`, {}))}
            >
              {t("Close")}
            </button>
          </>
        )}
        <Message message={message} />
      </td>
    </tr>
  );
}

/** A pending order and its cancel button. */
export function PendingRow({ acc, order, digits, canTrade }: { acc: string; order: LivePendingOrder; digits: number; canTrade: boolean }) {
  const t = useT();
  const api = useApi();
  const { busy, message, run } = useAction(digits);
  const o = order.request;
  const label = `${o.order_type} ${o.side} ${formatLots(o.volume)} ${o.symbol}`;
  return (
    <tr>
      <th scope="row">{o.symbol}</th>
      <td>{o.order_type === "limit" ? t("Limit") : o.order_type === "stop" ? t("Stop") : t("Market")}</td>
      <td>{o.side === "buy" ? t("Buy") : t("Sell")}</td>
      <td>{formatLots(o.volume)}</td>
      <td>{o.level === null ? "—" : formatPrice(o.level, digits)}</td>
      <td className="actions">
        {canTrade && (
          <button
            type="button"
            className="button button-secondary small"
            aria-label={`Cancel ${label}`}
            disabled={busy}
            onClick={() => void run(() => api.delete<Outcome>(`/accounts/${acc}/orders/${encodeURIComponent(o.order_id)}`))}
          >
            {t("Cancel")}
          </button>
        )}
        <Message message={message} />
      </td>
    </tr>
  );
}

const TRAILING_KIND = { buy: tk("Trailing buy"), sell: tk("Trailing sell") } as const;

/** A working trailing order: its current level and its last move, with the
as-of time (M09), and its cancel button. */
export function TrailingRow({ acc, order: o, digits, canTrade }: { acc: string; order: LiveTrailingOrder; digits: number; canTrade: boolean }) {
  const t = useT();
  const api = useApi();
  const { busy, message, run } = useAction(digits);
  const what =
    o.kind === "entry"
      ? `${t(TRAILING_KIND[o.side])} ${formatLots(o.volume ?? 0)} ${o.symbol}`
      : t("trailing stop of {side} {symbol} position {position}", { side: t(o.side === "buy" ? "buy" : "sell"), symbol: o.symbol, position: o.position_id ?? "" });
  const moved = o.moved_at === o.placed_at ? t("set when placed") : t("last moved");
  const asOf = new Date(o.moved_at).toLocaleTimeString(undefined, { timeStyle: "medium" });
  return (
    <tr>
      <th scope="row">{o.symbol}</th>
      <td>{o.kind === "entry" ? t(TRAILING_KIND[o.side]) : t("Trailing stop · {side} position", { side: t(o.side === "buy" ? "buy" : "sell") })}</td>
      <td>{o.volume === null ? t("whole position") : formatLots(o.volume)}</td>
      <td>
        {o.distance} / {o.step}
      </td>
      <td>{formatPrice(o.level, digits)}</td>
      <td>
        <time dateTime={new Date(o.moved_at).toISOString()}>
          {moved} {asOf}
        </time>{" "}
        <span className="muted">{t("(price update {moved_seq})", { moved_seq: o.moved_seq })}</span>
      </td>
      <td className="actions">
        {canTrade && (
          <button
            type="button"
            className="button button-secondary small"
            aria-label={`Cancel ${what}`}
            disabled={busy}
            onClick={() => void run(() => api.delete<Outcome>(`/accounts/${acc}/orders/${encodeURIComponent(o.order_id)}`))}
          >
            {t("Cancel")}
          </button>
        )}
        <Message message={message} />
      </td>
    </tr>
  );
}
