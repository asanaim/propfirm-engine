import { describe, expect, it } from "vitest";
import { marketState, type SymbolHours, timeLeft } from "./calculators";

const H: SymbolHours = { always: false, open: "Sun 17:00", close: "Fri 17:00", break: null, zone: "America/New_York", open_now: true, next_change: 1_000_000_000, closures: [] };

describe("trading hours on the symbols page (D-15.84)", () => {
  it("rounds the time left down", () => {
    expect(timeLeft(59_999)).toBe("under 1 min");
    expect(timeLeft(12 * 60_000)).toBe("12 min");
    expect(timeLeft(3 * 3_600_000)).toBe("3 h");
    expect(timeLeft(3 * 3_600_000 + 12 * 60_000 + 59_000)).toBe("3 h 12 min");
    expect(timeLeft(2 * 86_400_000)).toBe("2 d");
    expect(timeLeft(2 * 86_400_000 + 4 * 3_600_000 + 59 * 60_000)).toBe("2 d 4 h");
  });

  it("flips at the change and marks the list stale", () => {
    expect(marketState(H, 1_000_000_000 - 60_000)).toEqual({ open: true, left: "1 min", stale: false });
    expect(marketState(H, 1_000_000_000)).toEqual({ open: false, left: null, stale: true });
    expect(marketState({ ...H, next_change: null }, 0)).toEqual({ open: true, left: null, stale: false });
  });
});
