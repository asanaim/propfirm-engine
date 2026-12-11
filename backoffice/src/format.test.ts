import { money, parseCents, when } from "./format";

describe("money", () => {
  it("shows integer cents as dollars without rounding", () => {
    expect(money(123456)).toBe("1,234.56 USD");
    expect(money(5)).toBe("0.05 USD");
    expect(money(-100)).toBe("-1.00 USD");
    expect(money(0)).toBe("0.00 USD");
    expect(money(null)).toBe("-");
  });
  it("refuses a fraction of a cent", () => {
    expect(() => money(1.5)).toThrow("not integer cents");
  });
});

describe("when", () => {
  it("shows epoch milliseconds in UTC", () => {
    expect(when(Date.UTC(2026, 10, 6, 9, 30))).toBe("2026-11-06 09:30 UTC");
    expect(when(undefined)).toBe("-");
  });
});

describe("parseCents", () => {
  it("reads a typed amount as integer cents without rounding", () => {
    expect(parseCents("250")).toBe(25000);
    expect(parseCents(" 250.5 ")).toBe(25050);
    expect(parseCents("$1,234.56")).toBe(123456);
    expect(parseCents("99.00 usd")).toBe(9900);
    expect(parseCents("0.07")).toBe(7);
  });

  it("refuses anything that is not one exact amount", () => {
    for (const bad of ["", "abc", "12.345", "1,23", "-5", "1.2.3", "CIF00000001", "$", "9".repeat(20)]) {
      expect(parseCents(bad)).toBeNull();
    }
  });
});
