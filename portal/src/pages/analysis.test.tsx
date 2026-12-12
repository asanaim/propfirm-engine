import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { type Analysis, AnalysisPage, browserZone } from "./AnalysisPage";

const ME = { cif: "CIF00000001", full_name: "Ada Trader", email: "a@example.com", accounts: [] };
const DATA: Analysis = {
  accounts: ["ACC00000001"],
  choices: [
    { acc: "ACC00000001", product_id: "lite", stage: "s1", result: "passed" },
    { acc: "ACC00000002", product_id: "classic", stage: "funded", result: "ongoing" },
  ],
  summary: { trades: 4, wins: 2, losses: 2, win_rate_percent: "50.00", net_cents: 3_000_000, avg_profit_cents: 3_000_000, avg_loss_cents: -1_500_000, reward_to_risk: "2.00", profit_factor: "2.00", expectancy_cents: 750_000, sharpe_per_trade: "0.31" },
  cumulative: [{ ts: 1, cents: 4_000_000 }, { ts: 2, cents: 2_000_000 }, { ts: 3, cents: 4_000_000 }, { ts: 4, cents: 3_000_000 }],
  symbols: [{ symbol: "EUR/USD", trades: 3, share_percent: "75.00", net_cents: 5_000_000 }, { symbol: "XAU/USD", trades: 1, share_percent: "25.00", net_cents: -2_000_000 }],
  months: [
    { month: "2026-10", trades: 3, wins: 2, net_cents: 4_000_000, win_rate_percent: "66.67", reward_to_risk: "1.50", expectancy_cents: 1_333_333, avg_hold_minutes: 1_460 },
    { month: "2026-11", trades: 1, wins: 0, net_cents: -1_000_000, win_rate_percent: "0.00", reward_to_risk: "0.00", expectancy_cents: -1_000_000, avg_hold_minutes: 45 },
  ],
  reports: {
    zone: "Asia/Dhaka",
    weekday: [
      { weekday: 1, trades: 3, wins: 2, win_rate_percent: "66.67", net_cents: 4_000_000, expectancy_cents: 1_333_333 },
      { weekday: 5, trades: 1, wins: 0, win_rate_percent: "0.00", net_cents: -1_000_000, expectancy_cents: -1_000_000 },
    ],
    hour: [{ hour: 9, trades: 4, wins: 2, win_rate_percent: "50.00", net_cents: 3_000_000, expectancy_cents: 750_000 }],
    side: [
      { side: "buy", trades: 3, wins: 2, win_rate_percent: "66.67", net_cents: 4_000_000, expectancy_cents: 1_333_333 },
      { side: "sell", trades: 1, wins: 0, win_rate_percent: "0.00", net_cents: -1_000_000, expectancy_cents: -1_000_000 },
    ],
    hold: [
      { from_seconds: 0, to_seconds: 60, trades: 1, wins: 0, win_rate_percent: "0.00", net_cents: -1_000_000, expectancy_cents: -1_000_000 },
      { from_seconds: 900, to_seconds: 3_600, trades: 2, wins: 1, win_rate_percent: "50.00", net_cents: 1_000_000, expectancy_cents: 500_000 },
      { from_seconds: 604_800, to_seconds: null, trades: 1, wins: 1, win_rate_percent: "100.00", net_cents: 3_000_000, expectancy_cents: 3_000_000 },
    ],
    lots: [
      { from_lots: 1, to_lots: 10, trades: 1, wins: 1, win_rate_percent: "100.00", net_cents: 3_000_000, expectancy_cents: 3_000_000 },
      { from_lots: 1_000, to_lots: null, trades: 3, wins: 1, win_rate_percent: "33.33", net_cents: 0, expectancy_cents: 0 },
    ],
  },
};
/** The time zone query every request ends with (the browser's own zone). */
const TZ = new URLSearchParams({ tz: browserZone() }).toString();
const MONTH = (m: string) => new Intl.DateTimeFormat(undefined, { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}-01T00:00:00Z`));

it("shows the trader's figures and charts", async () => {
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", `/me/analysis?${TZ}`, 200, DATA]]));
  expect(await screen.findByText("50.00 %")).toBeInTheDocument();
  expect(screen.getByText("$7,500.00")).toBeInTheDocument(); // expectancy
  expect(screen.getByRole("img", { name: /Cumulative profit, \$30,000\.00 after 4 trades/ })).toBeInTheDocument();
  expect(screen.getByRole("list", { name: "Result by symbol" })).toHaveTextContent("XAU/USD");
  expect(screen.getByRole("list", { name: "Result by month" })).toHaveTextContent(`${MONTH("2026-10")}$40,000.00`);
});

it("draws each month's figure the trader picks, and each symbol's share of trades", async () => {
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", `/me/analysis?${TZ}`, 200, DATA]]));
  const figure = await screen.findByLabelText("Figure");
  const rows = () => within(screen.getByRole("list", { name: /by month$/ })).getAllByRole("listitem");
  expect(rows().map((r) => r.textContent)).toEqual([`${MONTH("2026-10")}$40,000.003 trades`, `${MONTH("2026-11")}-$10,000.001 trade`]);
  const shown = (f: string) => {
    fireEvent.change(figure, { target: { value: f } });
    return rows().map((r) => r.querySelector(".an-value")?.textContent);
  };
  expect(shown("trades")).toEqual(["3", "1"]);
  expect(shown("win")).toEqual(["66.67 %", "0.00 %"]);
  expect(shown("rr")).toEqual(["1.50", "None"]); // no win in November: no ratio, as the tile
  expect(rows().at(1)?.querySelector(".an-bar")).toBeNull();
  expect(shown("expectancy")).toEqual(["$13,333.33", "-$10,000.00"]);
  expect(shown("hold")).toEqual(["24.3 h", "45 min"]);
  expect(screen.getByRole("list", { name: "Average holding time by month" })).toBeInTheDocument();
  const share = screen.getByRole("list", { name: "Share of trades by symbol" });
  expect(within(share).getAllByRole("listitem").map((r) => r.textContent)).toEqual(["EUR/USD75.00 %3 trades", "XAU/USD25.00 %1 trade"]);
});

it("groups the trades by weekday, hour, side, holding time and lot size", async () => {
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", `/me/analysis?${TZ}`, 200, DATA]]));
  const report = await screen.findByLabelText("Report");
  const list = () => screen.getByRole("list", { name: / by (Weekday of the open|Hour of the open|Side|Holding time|Lot size)$/ });
  const keys = () => within(list()).getAllByRole("listitem").map((r) => r.querySelector(".an-key")?.textContent);
  const values = () => within(list()).getAllByRole("listitem").map((r) => r.querySelector(".an-value")?.textContent);
  const DAY = (d: number) => new Intl.DateTimeFormat(undefined, { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2024, 0, d)));
  expect(keys()).toEqual([DAY(1), DAY(5)]);
  expect(DAY(1)).toBe(new Intl.DateTimeFormat(undefined, { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 9, 5)))); // a Monday
  expect(values()).toEqual(["$40,000.00", "-$10,000.00"]);
  expect(screen.getByText(/in Asia\/Dhaka\./)).toBeInTheDocument();
  fireEvent.change(report, { target: { value: "hour" } });
  expect(keys()).toEqual(["09:00"]);
  fireEvent.change(report, { target: { value: "side" } });
  expect(keys()).toEqual(["Buy", "Sell"]);
  fireEvent.change(report, { target: { value: "hold" } });
  expect(keys()).toEqual(["Under 1 min", "15 min to 1 h", "7 days or more"]);
  fireEvent.change(report, { target: { value: "lots" } });
  expect(keys()).toEqual(["0.01 to 0.09", "10.00 or more"]);
  fireEvent.change(screen.getByLabelText("Report figure"), { target: { value: "win" } });
  expect(values()).toEqual(["100.00 %", "33.33 %"]);
  expect(screen.getByRole("list", { name: "Win rate by Lot size" })).toBeInTheDocument();
});

it("says so when there are no trades yet", async () => {
  const none = { ...DATA, summary: { ...DATA.summary, trades: 0 }, cumulative: [], symbols: [], months: [], reports: { zone: "UTC", weekday: [], hour: [], side: [], hold: [], lots: [] } };
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", `/me/analysis?${TZ}`, 200, none]]));
  expect(await screen.findByText(/No closed trades in this range yet/)).toBeInTheDocument();
});

it("narrows by product, stage and result and leaves accounts out", async () => {
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", `/me/analysis?${TZ}`, 200, DATA],
    ["GET", `/me/analysis?product=classic&${TZ}`, 200, DATA],
    ["GET", `/me/analysis?product=classic&stage=funded&${TZ}`, 200, DATA],
    ["GET", `/me/analysis?product=classic&stage=funded&result=failed&${TZ}`, 200, DATA],
    ["GET", `/me/analysis?product=classic&stage=funded&result=failed&exclude=ACC00000002&${TZ}`, 200, DATA],
  ]);
  renderWith(<AnalysisPage />, fakeAuth(), fetcher);
  expect(await screen.findByRole("option", { name: "Classic" })).toBeInTheDocument(); // once the choices arrive
  const product = screen.getByLabelText("Product");
  expect(screen.getByRole("option", { name: "Lite" })).toBeInTheDocument();
  fireEvent.change(product, { target: { value: "classic" } });
  fireEvent.change(screen.getByLabelText("Stage"), { target: { value: "funded" } });
  fireEvent.change(screen.getByLabelText("Result"), { target: { value: "failed" } });
  const leaveOut = screen.getByRole("checkbox", { name: /ACC00000002/ });
  expect(leaveOut.closest("label")).toHaveTextContent("Classic, Funded, Still trading");
  fireEvent.click(leaveOut);
  await waitFor(() => {
    expect(fetcher).toHaveBeenCalledWith(`/api/me/analysis?product=classic&stage=funded&result=failed&exclude=ACC00000002&${TZ}`, expect.anything());
  });
  expect(screen.getByText("Accounts left out: 1")).toBeInTheDocument();
});
