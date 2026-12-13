import { screen, waitFor, within } from "@testing-library/react";
import type { BreachReplay as Replay, Market } from "../api/types";
import { fakeAuth, renderWith } from "../test-utils";
import { BreachReplay, utcMinute } from "./BreachReplay";
import { replayMarkers } from "./ReplayChart";

const chart = vi.hoisted(() => ({
  setData: vi.fn(),
  markers: vi.fn(),
}));
vi.mock("lightweight-charts", () => ({
  CandlestickSeries: {},
  createChart: () => ({
    applyOptions: vi.fn(),
    addSeries: () => ({ setData: chart.setData }),
    timeScale: () => ({ fitContent: vi.fn() }),
    remove: vi.fn(),
  }),
  createSeriesMarkers: chart.markers,
}));

const T = Date.UTC(2026, 11, 11, 14, 5); // the breach
const M = 60_000;

const REPLAY: Replay = {
  breach: {
    ts: T,
    reasons: ["daily_loss"],
    equity_cents: 9_699_000,
    daily_floor_cents: 9_700_000,
    max_floor_cents: 9_400_000,
    rsv_id: "lite-s1-v2",
  },
  day: { ts: Date.UTC(2026, 11, 10, 22), base_cents: 10_000_000, daily_floor_cents: 9_700_000, max_floor_cents: 9_400_000 },
  window: { start: T - 60 * M, end: T + 10 * M },
  interval: "1m",
  trades: [
    { ts: T - 300 * M, fill: "open", position_id: "p0", symbol: "EUR/USD", side: "sell", volume: 50, price: 110_100, pnl_cents: null, reason: null },
    { ts: T - 30 * M + 15_000, fill: "open", position_id: "p1", symbol: "EUR/USD", side: "buy", volume: 100, price: 110_000, pnl_cents: null, reason: null },
    { ts: T, fill: "close", position_id: "p1", symbol: "EUR/USD", side: "buy", volume: 100, price: 109_000, pnl_cents: -100_000, reason: "breach" },
    { ts: T, fill: "close", position_id: "p0", symbol: "EUR/USD", side: "sell", volume: 50, price: 109_000, pnl_cents: 5_500, reason: "breach" },
  ],
  prices: [
    {
      symbol: "EUR/USD",
      digits: 5,
      bars: [
        { time: T - M, open: 109_500, high: 109_600, low: 109_400, close: 109_450, updates: 7 },
        { time: T, open: 109_450, high: 109_450, low: 109_000, close: 109_000, updates: 3 },
      ],
    },
    { symbol: "XAU/USD", digits: 2, bars: [] },
  ],
};

const MARKET: Market = {
  source: "twelve_data",
  attribution: { text: "Data provided by Twelve Data", link: "Twelve Data", url: "https://twelvedata.com" },
  symbols: [{ symbol: "EUR/USD", digits: 5 }],
  intervals: ["1m"],
};

function serve(body: unknown) {
  return vi.fn<typeof globalThis.fetch>((input) =>
    input === "/api/accounts/ACC00000001/replay"
      ? Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))
      : Promise.reject(new Error(`no route ${input as string}`)),
  );
}

beforeEach(() => {
  chart.setData.mockClear();
  chart.markers.mockClear();
});

it("marks each fill of the symbol in the window at its price, and the breach", () => {
  const marks = replayMarkers(REPLAY.trades, "EUR/USD", T, REPLAY.window, 5);
  // the opening before the window is left to the table
  expect(marks.map((m) => [m.time, m.shape, m.text])).toEqual([
    [(T - 30 * M) / 1000, "arrowUp", "Buy"],
    [T / 1000, "arrowDown", "Close"], // closing a buy sells
    [T / 1000, "arrowUp", "Close"], // closing a sell buys
    [T / 1000, "square", "Breach"],
  ]);
  expect(marks[0]).toMatchObject({ position: "atPriceMiddle", price: 1.1 });
  expect(replayMarkers(REPLAY.trades, "XAU/USD", T, REPLAY.window, 2).map((m) => m.text)).toEqual(["Breach"]);
});

it("shows the limits, the chart and every fill, with no download", async () => {
  const fetch = serve({ replay: REPLAY });
  renderWith(<BreachReplay acc="ACC00000001" market={MARKET} />, fakeAuth(), fetch);
  const card = (await screen.findByRole("heading", { name: "Breach replay" })).closest("section") as HTMLElement;
  expect(card).toHaveTextContent("The account reached the daily loss limit at 2026-12-11 14:05 UTC.");
  expect(card).toHaveTextContent("Equity at the breach$96,990.00");
  expect(card).toHaveTextContent("Daily loss floor$97,000.00");
  expect(card).toHaveTextContent("Maximum loss floor$94,000.00");
  expect(card).toHaveTextContent("Day started2026-12-10 22:00 UTC at $100,000.00");
  expect(card).toHaveTextContent("Ruleslite-s1-v2");
  expect(within(card).getByRole("figure")).toHaveAccessibleName(
    "EUR/USD one minute candles from 2026-12-11 13:05 UTC to 2026-12-11 14:15 UTC, with your fills and the breach marked",
  );
  // The chart is drawn in a passive effect, which can run after the DOM is
  // already visible on a slow runner: wait for it rather than assume it.
  await waitFor(() => {
    expect(chart.setData).toHaveBeenCalledWith([
      { time: (T - M) / 1000, open: 1.095, high: 1.096, low: 1.094, close: 1.0945 },
      { time: T / 1000, open: 1.0945, high: 1.0945, low: 1.09, close: 1.09 },
    ]);
  });
  expect(chart.markers).toHaveBeenCalledTimes(1);
  expect(card).toHaveTextContent("Data provided by Twelve Data");
  const rows = within(within(card).getByRole("table", { name: "Fills around the breach" })).getAllByRole("row");
  expect(rows).toHaveLength(5);
  expect(rows[2]).toHaveTextContent("2026-12-11 13:35 UTCOpenedEUR/USDBuy1.001.10000——");
  expect(rows[3]).toHaveTextContent("2026-12-11 14:05 UTCClosedEUR/USDBuy1.001.09000-$1,000.00Rule breach");
  expect(within(card).queryByRole("button", { name: /download|export/i })).toBeNull();
  expect(within(card).queryByRole("link", { name: /download|csv/i })).toBeNull();
});

it("says when a symbol's prices are no longer kept", async () => {
  const fetch = serve({ replay: { ...REPLAY, prices: [REPLAY.prices[1]] } });
  renderWith(<BreachReplay acc="ACC00000001" market={MARKET} />, fakeAuth(), fetch);
  expect(await screen.findByText("The prices of XAU/USD for this time are no longer kept.")).toBeInTheDocument();
  expect(chart.setData).not.toHaveBeenCalled();
});

it("says when no replay is kept, also on an error", async () => {
  renderWith(<BreachReplay acc="ACC00000001" market={MARKET} />, fakeAuth(), serve({ replay: null }));
  expect(await screen.findByText("No replay is kept for this account. Every trade is in its history.")).toBeInTheDocument();
  const failing = vi.fn<typeof globalThis.fetch>(() => Promise.reject(new Error("down")));
  const view = renderWith(<BreachReplay acc="ACC00000001" market={MARKET} />, fakeAuth(), failing);
  await waitFor(() => {
    expect(view.container).toHaveTextContent("No replay is kept for this account.");
  });
});

it("formats times in UTC to the minute", () => {
  expect(utcMinute(Date.UTC(2026, 0, 2, 3, 4, 59))).toBe("2026-01-02 03:04 UTC");
});
