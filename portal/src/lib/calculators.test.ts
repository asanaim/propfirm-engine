import { describe, expect, it } from "vitest";
import { centsHalfEven, margin, parse, pipValue, positionSize, profit, shareOf, type SwapTerms, swapCharge, swapNights, type ToolInstrument, usdPerQuote } from "./calculators";

const EURUSD: ToolInstrument = { symbol: "EUR/USD", asset_class: "forex", digits: 5, contract_size: 100_000, leverage: "100/1", quote_currency: "USD", pip: "0.0001", pip_name: "pip", commission_percent: "0" };
const USDJPY: ToolInstrument = { ...EURUSD, symbol: "USD/JPY", digits: 3, quote_currency: "JPY", pip: "0.01" };
const EURGBP: ToolInstrument = { ...EURUSD, symbol: "EUR/GBP", quote_currency: "GBP" };
const XAUUSD: ToolInstrument = { symbol: "XAU/USD", asset_class: "metal", digits: 2, contract_size: 100, leverage: "50/1", quote_currency: "USD", pip: "0.01", pip_name: "point", commission_percent: "0" };

describe("trading calculators", () => {
  it("prices a pip as the market does", () => {
    expect(pipValue(EURUSD, 1, 1)).toBeCloseTo(10, 10); // $10 a pip on a standard lot
    expect(pipValue(USDJPY, 1, usdPerQuote(USDJPY, 150, null) ?? 0)).toBeCloseTo(6.6667, 4);
    expect(pipValue(XAUUSD, 1, 1)).toBeCloseTo(1, 10); // $1 a point on 100 oz
    expect(usdPerQuote(EURGBP, 0.86, null)).toBeNull(); // GBP->USD must be given
    expect(pipValue(EURGBP, 1, usdPerQuote(EURGBP, 0.86, 1.27) ?? 0)).toBeCloseTo(12.7, 10);
  });

  it("sizes a position to the risk, rounding down to 0.01 lot", () => {
    expect(positionSize(100_000, 1, 20, EURUSD, 1)).toBe(5); // $1,000 / (20 x $10)
    expect(positionSize(10_000, 1, 30, EURUSD, 1)).toBe(0.33); // 0.3333 rounds down
    expect(positionSize(10_000, 0, 30, EURUSD, 1)).toBe(0);
    expect(positionSize(10_000, 1, 0, EURUSD, 1)).toBe(0);
  });

  it("works out margin and profit", () => {
    expect(margin(EURUSD, 1, 1.1, 1)).toBeCloseTo(1_100, 6); // $110,000 at 1:100
    expect(margin(USDJPY, 1, 150, 1 / 150)).toBeCloseTo(1_000, 6);
    expect(margin(XAUUSD, 1, 2_400, 1)).toBeCloseTo(4_800, 6);
    expect(profit(EURUSD, "buy", 1, 1.1, 1.1025, 1)).toBeCloseTo(250, 6);
    expect(profit(EURUSD, "sell", 1, 1.1, 1.1025, 1)).toBeCloseTo(-250, 6);
  });

  it("charges swaps per daily close as the engine does (D-13.19, D-15.71)", () => {
    const fx: SwapTerms = { long_percent: "2.5", short_percent: "0", nights: [1, 1, 3, 1, 1, 0, 0] };
    expect(swapNights(fx, 0, 7)).toEqual([1, 1, 3, 1, 1, 0, 0]);
    expect(swapNights(fx, 4, 4)).toEqual([1, 0, 0, 1]); // Friday to Monday
    // 1 lot at 1.10 = $110,000; one night 110,000 x 2.5 % / 360 = $7.6389 -> 764 cents;
    // Wednesday's 3 nights = $22.9167 -> 2,292 cents, rounded once for the close
    expect(swapCharge(EURUSD, fx, "buy", 1, 1.1, 1, 0, 5)).toEqual({ nights: 7, cents: 764 * 4 + 2_292 });
    expect(swapCharge(EURUSD, fx, "sell", 1, 1.1, 1, 0, 5)).toEqual({ nights: 7, cents: 0 }); // never credited
    expect(swapCharge(EURUSD, fx, "buy", 1, 1.1, 1, 5, 2)).toEqual({ nights: 0, cents: 0 }); // weekend closes
    const crypto: SwapTerms = { long_percent: "15", short_percent: "15", nights: [1, 1, 1, 1, 1, 1, 1] };
    const BTC: ToolInstrument = { ...XAUUSD, symbol: "BTC/USD", asset_class: "crypto", contract_size: 1 };
    // 0.10 BTC at $80,000 = $8,000; $8,000 x 15 % / 360 = $3.3333 a night, 7 nights
    expect(swapCharge(BTC, crypto, "sell", 0.1, 80_000, 1, 5, 7)).toEqual({ nights: 7, cents: 333 * 7 });
  });

  it("rounds a swap to the cent half to even and reads exact percents", () => {
    expect(centsHalfEven(0.125)).toBe(12);
    expect(centsHalfEven(0.135)).toBe(14);
    expect(centsHalfEven(0.1249)).toBe(12);
    expect(centsHalfEven(0.1251)).toBe(13);
    expect(centsHalfEven(0)).toBe(0);
    expect(shareOf("2.5")).toBeCloseTo(0.025, 12);
    expect(shareOf("1/3")).toBeCloseTo(1 / 300, 12);
  });

  it("reads typed numbers", () => {
    expect(parse("100,000")).toBe(100_000);
    expect(parse(" ")).toBeNull();
    expect(parse("abc")).toBeNull();
  });
});
