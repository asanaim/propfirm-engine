import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { ToolsPage } from "./ToolsPage";

const LIST = [
  { symbol: "EUR/USD", asset_class: "forex", digits: 5, contract_size: 100_000, leverage: "100/1", quote_currency: "USD", pip: "0.0001", pip_name: "pip", swap: { long_percent: "2.5", short_percent: "0", nights: [1, 1, 3, 1, 1, 0, 0] } },
  { symbol: "EUR/GBP", asset_class: "forex", digits: 5, contract_size: 100_000, leverage: "100/1", quote_currency: "GBP", pip: "0.0001", pip_name: "pip" },
];

it("sizes a trade for anyone, signed in or not, and asks for the rate a cross needs", async () => {
  renderWith(<ToolsPage />, fakeAuth({ status: "anonymous", session: null }), fakeFetch([["GET", "/tools/instruments", 200, LIST]]));
  expect(await screen.findByText("5.00 lots (risk $1,000.00)")).toBeInTheDocument(); // 100,000 x 1 % / (20 x $10)
  const user = userEvent.setup();
  await user.selectOptions(screen.getByLabelText(/^Symbol/), "EUR/GBP");
  expect(screen.getByText("Fill in the fields")).toBeInTheDocument();
  await user.type(screen.getByLabelText(/^1 GBP in USD/), "1.25");
  expect(screen.getByText("4.00 lots (risk $1,000.00)")).toBeInTheDocument();
  await user.click(screen.getByRole("tab", { name: "Margin" }));
  await user.type(screen.getByLabelText("Current price of EUR/GBP"), "0.86");
  expect(screen.getByText("$1,075.00")).toBeInTheDocument(); // 100,000 x 0.86 x 1.25 / 100
});

it("estimates the overnight swap a position pays, by side and daily closes held (D-15.71)", async () => {
  renderWith(<ToolsPage />, fakeAuth({ status: "anonymous", session: null }), fakeFetch([["GET", "/tools/instruments", 200, LIST]]));
  const user = userEvent.setup();
  await user.click(await screen.findByRole("tab", { name: "Overnight swap" }));
  expect(screen.getByText("Fill in the fields")).toBeInTheDocument(); // no price yet
  await user.type(screen.getByLabelText("Current price of EUR/USD"), "1.1");
  expect(screen.getByText("$7.64 (nights charged: 1)")).toBeInTheDocument(); // 110,000 x 2.5 % / 360
  const closes = screen.getByLabelText(/^Daily closes held/);
  await user.clear(closes);
  await user.type(closes, "5");
  expect(screen.getByText("$53.48 (nights charged: 7)")).toBeInTheDocument(); // Monday to Friday, Wednesday 3
  await user.selectOptions(screen.getByLabelText("First 17:00 New York close held through"), "5"); // Saturday
  expect(screen.getByText("$38.20 (nights charged: 5)")).toBeInTheDocument(); // Sat 0, Sun 0, Mon 1, Tue 1, Wed 3
  await user.selectOptions(screen.getByLabelText("Direction"), "sell");
  expect(screen.getByText("Swap charged on the sell")).toBeInTheDocument();
  expect(screen.getByText("$0.00 (nights charged: 5)")).toBeInTheDocument(); // the sell pays nothing, earns nothing
  expect(screen.getByText(/^Swap per year of the position's value: buy 2.5 %, sell 0 %/)).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText(/^Symbol/), "EUR/GBP");
  expect(screen.getByText("No overnight swap on this symbol")).toBeInTheDocument();
});
