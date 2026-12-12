import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { type Analysis, AnalysisPage } from "./AnalysisPage";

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
};
const MONTH = (m: string) => new Intl.DateTimeFormat(undefined, { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}-01T00:00:00Z`));

it("shows the trader's figures and charts", async () => {
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/analysis?", 200, DATA]]));
  expect(await screen.findByText("50.00 %")).toBeInTheDocument();
  expect(screen.getByText("$7,500.00")).toBeInTheDocument(); // expectancy
  expect(screen.getByRole("img", { name: /Cumulative profit, \$30,000\.00 after 4 trades/ })).toBeInTheDocument();
  expect(screen.getByRole("list", { name: "Result by symbol" })).toHaveTextContent("XAU/USD");
  expect(screen.getByRole("list", { name: "Result by month" })).toHaveTextContent(`${MONTH("2026-10")}$40,000.00`);
});

it("draws each month's figure the trader picks, and each symbol's share of trades", async () => {
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/analysis?", 200, DATA]]));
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

it("says so when there are no trades yet", async () => {
  const none = { ...DATA, summary: { ...DATA.summary, trades: 0 }, cumulative: [], symbols: [], months: [] };
  renderWith(<AnalysisPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/analysis?", 200, none]]));
  expect(await screen.findByText(/No closed trades in this range yet/)).toBeInTheDocument();
});

it("narrows by product, stage and result and leaves accounts out", async () => {
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", "/me/analysis?", 200, DATA],
    ["GET", "/me/analysis?product=classic", 200, DATA],
    ["GET", "/me/analysis?product=classic&stage=funded", 200, DATA],
    ["GET", "/me/analysis?product=classic&stage=funded&result=failed", 200, DATA],
    ["GET", "/me/analysis?product=classic&stage=funded&result=failed&exclude=ACC00000002", 200, DATA],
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
    expect(fetcher).toHaveBeenCalledWith("/api/me/analysis?product=classic&stage=funded&result=failed&exclude=ACC00000002", expect.anything());
  });
  expect(screen.getByText("Accounts left out: 1")).toBeInTheDocument();
});
