import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { ResetPage, SimulatorPage, SymbolsPage, TICKER_MS } from "./ToolsExtra";

const LIST = [
  { symbol: "EUR/USD", asset_class: "forex", digits: 5, contract_size: 100_000, leverage: "100/1", quote_currency: "USD", pip: "0.0001", pip_name: "pip", commission_percent: "0" },
  { symbol: "BTC/USD", asset_class: "crypto", digits: 2, contract_size: 1, leverage: "333/100", quote_currency: "USD", pip: "0.01", pip_name: "point", commission_percent: "0.0525" },
];
const anon = () => fakeAuth({ status: "anonymous", session: null });

it("lists the symbols by class, and finds one by search", async () => {
  renderWith(<SymbolsPage />, anon(), fakeFetch([["GET", "/tools/instruments", 200, LIST]]));
  expect(await screen.findByRole("rowheader", { name: "EUR/USD" })).toBeInTheDocument();
  expect(screen.queryByRole("rowheader", { name: "BTC/USD" })).toBeNull();
  await userEvent.type(screen.getByLabelText("Search a symbol"), "btc");
  expect(screen.getByRole("rowheader", { name: "BTC/USD" }).closest("tr")).toHaveTextContent("1:3.330.0525 % of the trade");
});

const MARKET = {
  source: "twelve_data",
  attribution: { text: "Data provided by Twelve Data", link: "Twelve Data", url: "https://twelvedata.com/" },
  symbols: [{ symbol: "EUR/USD", digits: 5 }, { symbol: "BTC/USD", digits: 2 }],
  intervals: ["1m"],
};
const QUOTES = {
  "EUR/USD": { symbol: "EUR/USD", bid: 109_655, ask: 109_667, mid: 109_661, source_ts: 1, digits: 5, frozen: false, open: true, blocked: false },
  "BTC/USD": { symbol: "BTC/USD", bid: 8_090_500, ask: 8_090_600, mid: 8_090_550, source_ts: 1, digits: 2, frozen: false, open: true, blocked: true },
};
const asked = (fetcher: ReturnType<typeof fakeFetch>, path: string) =>
  fetcher.mock.calls.filter(([input]) => (input as string).endsWith(path)).length;

it("asks a visitor to sign in for live prices, and fetches none", async () => {
  const fetcher = fakeFetch([["GET", "/tools/instruments", 200, LIST]]);
  renderWith(<SymbolsPage />, anon(), fetcher);
  expect(await screen.findByRole("button", { name: "Sign in to see live prices" })).toBeInTheDocument();
  expect(screen.queryByRole("table", { name: "Live prices" })).toBeNull();
  expect(asked(fetcher, "/quotes")).toBe(0);
  expect(asked(fetcher, "/market")).toBe(0);
});

it("shows bid, ask and spread of the symbols in view to a signed-in trader", async () => {
  const fetcher = fakeFetch([
    ["GET", "/tools/instruments", 200, LIST],
    ["GET", "/market", 200, MARKET],
    ["GET", "/quotes", 200, QUOTES],
  ]);
  renderWith(<SymbolsPage />, fakeAuth(), fetcher);
  const ticker = await screen.findByRole("table", { name: "Live prices" });
  expect(within(ticker).getByRole("rowheader", { name: "EUR/USD" }).closest("tr")).toHaveTextContent("1.096551.096671.2 pipsOpen");
  expect(within(ticker).queryByRole("rowheader", { name: "BTC/USD" })).toBeNull(); // the forex tab
  expect(await screen.findByRole("link", { name: "Twelve Data" })).toHaveAttribute("href", "https://twelvedata.com/");
  await userEvent.type(screen.getByLabelText("Search a symbol"), "btc");
  expect(within(ticker).getByRole("rowheader", { name: "BTC/USD" }).closest("tr")).toHaveTextContent("80905.0080906.00100 pointsNews window");
});

it("asks again for the latest prices on its interval, and stops when the page goes", async () => {
  const every = vi.spyOn(window, "setInterval");
  const stop = vi.spyOn(window, "clearInterval");
  try {
    const fetcher = fakeFetch([
      ["GET", "/tools/instruments", 200, LIST],
      ["GET", "/market", 200, MARKET],
      ["GET", "/quotes", 200, QUOTES],
    ]);
    const { unmount } = renderWith(<SymbolsPage />, fakeAuth(), fetcher);
    await screen.findByRole("table", { name: "Live prices" });
    const at = every.mock.calls.findIndex(([, ms]) => ms === TICKER_MS);
    expect(at).toBeGreaterThanOrEqual(0);
    const first = asked(fetcher, "/quotes");
    (every.mock.calls[at]?.[0] as () => void)();
    await waitFor(() => {
      expect(asked(fetcher, "/quotes")).toBe(first + 1);
    });
    expect(asked(fetcher, "/market")).toBe(1); // the source line is read once
    const id: unknown = every.mock.results[at]?.value;
    unmount();
    expect(stop).toHaveBeenCalledWith(id);
  } finally {
    every.mockRestore();
    stop.mockRestore();
  }
});

it("says when the live prices could not load", async () => {
  renderWith(
    <SymbolsPage />,
    fakeAuth(),
    fakeFetch([["GET", "/tools/instruments", 200, LIST], ["GET", "/market", 200, MARKET], ["GET", "/quotes", 503, {}]]),
  );
  expect(await screen.findByText("Live prices could not load. Trying again.")).toBeInTheDocument();
});

it("shows the next reset and the time left", () => {
  renderWith(<ResetPage now={Date.UTC(2026, 10, 10, 17, 16, 53)} />, anon(), fakeFetch([]));
  expect(screen.getByText("4:43:07")).toBeInTheDocument(); // to 22:00 UTC (17:00 New York, winter)
});

it("simulates curves from the inputs", async () => {
  renderWith(<SimulatorPage />, anon(), fakeFetch([]));
  expect(screen.getByRole("img", { name: "10 simulated equity curves" })).toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText("Win rate (%)"));
  expect(screen.getByText("Fill in every field with a number.")).toBeInTheDocument();
});

it("shows each symbol's swap, hours in New York and whether its market is open (D-15.84)", async () => {
  const now = Date.now();
  const hours = { always: false, open: "Sun 18:00", close: "Fri 17:00", break: "17:00-18:00", zone: "America/New_York", open_now: true, next_change: now + (3 * 60 + 12) * 60_000 + 30_000, closures: [[now + 10 * 86_400_000, now + 11 * 86_400_000]] };
  const gold = { symbol: "XAU/USD", asset_class: "forex", digits: 2, contract_size: 100, leverage: "30/1", quote_currency: "USD", pip: "0.01", pip_name: "point", commission_percent: "0", swap: { long_percent: "5", short_percent: "0", nights: [1, 1, 3, 1, 1, 0, 0] }, hours };
  const closedFx = { ...LIST[0], swap: { long_percent: "2.5", short_percent: "0", nights: [1, 1, 3, 1, 1, 0, 0] }, hours: { ...hours, open: "Sun 17:00", break: null, open_now: false, next_change: now + 2 * 86_400_000 + 4 * 3_600_000 + 30_000, closures: [] } };
  renderWith(<SymbolsPage />, anon(), fakeFetch([["GET", "/tools/instruments", 200, [closedFx, gold]]]));
  const row = (await screen.findByRole("rowheader", { name: "XAU/USD" })).closest("tr") as HTMLElement;
  expect(row).toHaveTextContent("5 %");
  expect(row).toHaveTextContent("Sun 18:00 to Fri 17:00, daily break 17:00-18:00");
  expect(row).toHaveTextContent("Open, closes in 3 h 12 min");
  expect(row).toHaveTextContent("Holiday closure");
  const fx = screen.getByRole("rowheader", { name: "EUR/USD" }).closest("tr") as HTMLElement;
  expect(fx).toHaveTextContent("Closed, opens in 2 d 4 h");
  expect(fx).toHaveTextContent("Sun 17:00 to Fri 17:00");
  expect(screen.getByRole("columnheader", { name: "Hours, New York" })).toBeInTheDocument();
});
