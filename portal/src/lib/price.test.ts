import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { Quote } from "../api/types";
import { parseLots, parsePrice, quoteState, REJECTIONS, rejection, spreadInPips, spreadPoints } from "./price";

it("reads prices as integer points with the symbol's digits", () => {
  expect(parsePrice("1.10005", 5)).toBe(110_005);
  expect(parsePrice("1.1", 5)).toBe(110_000);
  expect(parsePrice(" 149.9 ", 3)).toBe(149_900);
  expect(parsePrice("2650", 2)).toBe(265_000);
  expect(parsePrice("80905.45", 2)).toBe(8_090_545);
  expect(parsePrice("42", 0)).toBe(42);
  for (const bad of ["", "1.100051", "-1.1", "1,1", "1e3", "abc", "0", "0.00000", "1.", ".5"]) {
    expect(parsePrice(bad, 5)).toBeNull();
  }
});

it("reads lots in hundredths", () => {
  expect(parseLots("0.01")).toBe(1);
  expect(parseLots("1")).toBe(100);
  expect(parseLots("2.5")).toBe(250);
  expect(parseLots("0.001")).toBeNull();
  expect(parseLots("0")).toBeNull();
});

it("explains an engine refusal", () => {
  expect(rejection("insufficient_margin")).toBe("Not enough free margin for this order.");
  expect(rejection("stale_quote")).toMatch(/Try again on the next price/);
  expect(rejection("risk_limit")).toMatch(/smaller volume/);
  expect(rejection("symbol_close_only")).toMatch(/being removed/);
  expect(rejection("close_only")).toMatch(/close positions but not open/);
  expect(rejection("something_new")).toBe("Refused: something_new.");
  expect(rejection(undefined)).toBe("Refused.");
});

it("words every reason the engine refuses an order for", () => {
  const source = readFileSync(resolve(__dirname, "../../../src/propfirm/trading/events.py"), "utf8");
  const block = source.slice(source.indexOf("class RejectReason"), source.indexOf("class CloseReason"));
  const reasons = [...block.matchAll(/= "([a-z_]+)"/g)].map((m) => m[1]);
  expect(reasons.length).toBeGreaterThan(10);
  for (const r of reasons) expect(REJECTIONS[r ?? ""], r).toBeDefined();
});

const QUOTE: Quote = { symbol: "EUR/USD", bid: 109_655, ask: 109_667, mid: 109_661, source_ts: 1, digits: 5, frozen: false, open: true, blocked: false };

it("gives the spread in points, and none with a side missing", () => {
  expect(spreadPoints(QUOTE)).toBe(12);
  expect(spreadPoints({ ...QUOTE, bid: null })).toBeNull();
  expect(spreadPoints({ ...QUOTE, ask: null })).toBeNull();
});

it("gives the spread in pips exactly, moving only the decimal point", () => {
  expect(spreadInPips(12, "0.0001", 5)).toBe("1.2"); // forex, 10 points a pip
  expect(spreadInPips(3, "0.0001", 5)).toBe("0.3");
  expect(spreadInPips(150, "0.01", 3)).toBe("15.0"); // USD/JPY, 10 points a pip
  expect(spreadInPips(35, "0.01", 2)).toBe("35"); // gold or crypto, one point
  expect(spreadInPips(12, "0.00025", 5)).toBeNull(); // not a power of ten: shown in points
  expect(spreadInPips(12, "abc", 5)).toBeNull();
});

it("names a quote's state, closed first", () => {
  expect(quoteState(QUOTE)).toBe("Open");
  expect(quoteState({ ...QUOTE, blocked: true })).toBe("News window");
  expect(quoteState({ ...QUOTE, frozen: true, blocked: true })).toBe("No price");
  expect(quoteState({ ...QUOTE, open: false, frozen: true })).toBe("Market closed");
  const older: Quote = { symbol: "EUR/USD", bid: 1, ask: 2, mid: null, source_ts: null, digits: 5, frozen: false, blocked: false };
  expect(quoteState(older)).toBe("Open"); // older servers send no `open`
});
