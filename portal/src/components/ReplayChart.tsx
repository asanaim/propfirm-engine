/*!
 * TradingView Lightweight Charts™
 * Copyright (с) 2025 TradingView, Inc. https://www.tradingview.com/
 */
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import type { Bar, ReplayTrade } from "../api/types";

const BUY = "#1f8a5b";
const SELL = "#c4372d";
const BREACH = "#7a1f1a";

function minute(ts: number): UTCTimestamp {
  return (Math.floor(ts / 60_000) * 60) as UTCTimestamp;
}

/** The marks on the replay chart, oldest first: each fill of `symbol` in the
window at its exact price (display only: points become decimals here), and
the breach on its minute. Fills outside the window are left to the table. */
export function replayMarkers(
  trades: ReplayTrade[],
  symbol: string,
  breachTs: number,
  window: { start: number; end: number },
  digits: number,
): SeriesMarker<Time>[] {
  const scale = 10 ** digits;
  const fills: SeriesMarker<Time>[] = trades
    .filter((t) => t.symbol === symbol && t.ts >= window.start && t.ts <= window.end)
    .map((t): SeriesMarker<Time> => {
      // an opening buys or sells; a close does the opposite side
      const buying = (t.side === "buy") === (t.fill === "open");
      return {
        time: minute(t.ts),
        position: "atPriceMiddle",
        price: t.price / scale,
        shape: buying ? "arrowUp" : "arrowDown",
        color: buying ? BUY : SELL,
        text: t.fill === "open" ? (t.side === "buy" ? "Buy" : "Sell") : "Close",
      };
    });
  const breach: SeriesMarker<Time> = {
    time: minute(breachTs),
    position: "aboveBar",
    shape: "square",
    color: BREACH,
    text: "Breach",
  };
  return [...fills, breach].sort((a, b) => Number(a.time) - Number(b.time));
}

/** Candles of the minutes around a breach, with the fills and the breach
marked (TradingView Lightweight Charts; its attribution logo links to
tradingview.com, as its licence asks). No live prices and no export. */
export function ReplayChart({ bars, digits, markers, label }: { bars: Bar[]; digits: number; markers: SeriesMarker<Time>[]; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = box.current;
    if (element === null) return;
    const scale = 10 ** digits;
    const created = createChart(element, {
      autoSize: true,
      layout: { attributionLogo: true },
      timeScale: { timeVisible: true, secondsVisible: false },
    });
    const css = getComputedStyle(document.documentElement);
    const grid = css.getPropertyValue("--border").trim();
    created.applyOptions({
      layout: { background: { color: css.getPropertyValue("--surface").trim() }, textColor: css.getPropertyValue("--text").trim() },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
    });
    const series = created.addSeries(CandlestickSeries, {
      upColor: BUY,
      downColor: SELL,
      borderVisible: false,
      wickUpColor: BUY,
      wickDownColor: SELL,
      priceFormat: { type: "price", precision: digits, minMove: 1 / scale },
    });
    series.setData(
      bars.map((b) => ({
        time: (b.time / 1000) as UTCTimestamp,
        open: b.open / scale,
        high: b.high / scale,
        low: b.low / scale,
        close: b.close / scale,
      })),
    );
    createSeriesMarkers(series, markers);
    created.timeScale().fitContent();
    return () => {
      created.remove();
    };
  }, [bars, digits, markers]);
  return (
    <figure className="chart-figure" aria-label={label}>
      <div className="chart" ref={box} />
    </figure>
  );
}
