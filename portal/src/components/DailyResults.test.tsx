import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { DailyResults as Results, LiveAccount } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { DailyResults, SUMMARY_ROWS } from "./DailyResults";

const ACCOUNT = { account_id: "ACC00000001", balance_cents: 10_200_000 } as LiveAccount;
const START = Date.UTC(2026, 10, 30, 22); // Monday 30 Nov 2026, 17:00 New York
const DAY = 86_400_000;

function day(i: number, result: number, trades = 2): Results["days"][number] {
  const at = START + i * DAY;
  return {
    day: at,
    date: new Date(at + 7 * 3_600_000).toISOString().slice(0, 10), // the date it closes on
    trades,
    wins: result > 0 ? trades : 0,
    losses: result < 0 ? trades : 0,
    lots: 150,
    result_cents: result,
  };
}

const STATS: Results["stats"] = {
  trades: 24,
  wins: 15,
  losses: 9,
  win_rate_percent: "62.50",
  net_cents: 210_000,
  avg_profit_cents: 30_000,
  avg_loss_cents: -26_667,
  reward_to_risk: "1.12",
  profit_factor: "1.88",
  expectancy_cents: 8_750,
  sharpe_per_trade: "0.21",
  lots: 1_800,
};

it("shows the statistics, the newest days first and a calendar of the month", async () => {
  // twelve days: 30 Nov to 11 Dec (closing dates 1 to 12 Dec)
  const days = Array.from({ length: 12 }, (_, i) => day(i, i % 3 === 0 ? -20_000 : 35_000));
  const fetch = fakeFetch([["GET", "/accounts/ACC00000001/days", 200, { stats: STATS, days }]]);
  renderWith(<DailyResults acc="ACC00000001" account={ACCOUNT} />, fakeAuth(), fetch);

  const tiles = await screen.findByRole("group", { name: "Account statistics" });
  expect(tiles).toHaveTextContent("Trades24");
  expect(tiles).toHaveTextContent("Lots18.00");
  expect(tiles).toHaveTextContent("Win rate62.50 %");
  expect(tiles).toHaveTextContent("Average loss-$266.67");
  expect(tiles).toHaveTextContent("Expectancy$87.50");

  const summary = screen.getByRole("table", { name: "Daily summary" });
  const rows = within(summary).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(SUMMARY_ROWS);
  expect(rows[0]).toHaveTextContent("2026-12-1221.50$350.00");
  fireEvent.click(screen.getByRole("button", { name: "Show all 12 days" }));
  expect(within(summary).getAllByRole("row").slice(1)).toHaveLength(12);
  expect(within(summary).getAllByRole("row").at(-1)).toHaveTextContent("2026-12-0121.50-$200.00");

  const month = screen.getByRole("table", { name: /^Daily results in/ });
  const cells = within(month).getAllByRole("cell");
  // 1 Dec 2026 is a Tuesday: Monday's cell is blank
  expect(cells[0]).toHaveTextContent("");
  expect(cells[1]).toHaveTextContent("1-$200.002 trades");
  expect(cells[1]).toHaveClass("calendar-down");
  expect(cells[2]).toHaveClass("calendar-up");
  expect(cells[13]).toHaveTextContent(/^13$/); // no trading on 13 Dec
  // one month of trading: no earlier or later month to show
  expect(screen.getByRole("button", { name: "Previous month" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Next month" })).toBeDisabled();
});

it("moves between the months that have trading days", async () => {
  const days = [day(-5, 10_000, 1), day(2, -5_000)]; // closing 26 Nov and 3 Dec
  const fetch = fakeFetch([["GET", "/accounts/ACC00000001/days", 200, { stats: STATS, days }]]);
  renderWith(<DailyResults acc="ACC00000001" account={ACCOUNT} />, fakeAuth(), fetch);
  const december = await screen.findByRole("table", { name: /^Daily results in/ });
  expect(december).toHaveTextContent("-$50.00");
  fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
  const november = screen.getByRole("table", { name: /^Daily results in/ });
  expect(november).toHaveTextContent("$100.001 trade");
  expect(screen.getByRole("button", { name: "Previous month" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Next month" })).toBeEnabled();
});

it("says so before the first trading day, and shows nothing on an error", async () => {
  const empty = fakeFetch([
    ["GET", "/accounts/ACC00000001/days", 200, { stats: { ...STATS, trades: 0, wins: 0, losses: 0, lots: 0 }, days: [] }],
  ]);
  renderWith(<DailyResults acc="ACC00000001" account={ACCOUNT} />, fakeAuth(), empty);
  expect(await screen.findByText(/No trading days yet/)).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Account statistics" })).toBeNull();

  const broken = fakeFetch([]);
  const view = renderWith(<DailyResults acc="ACC00000002" account={ACCOUNT} />, fakeAuth(), broken);
  await waitFor(() => {
    expect(broken).toHaveBeenCalled();
  });
  expect(view.container.textContent).toBe("");
});
