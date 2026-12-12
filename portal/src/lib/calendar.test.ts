import { monthKey, monthOf, shiftMonth, weeks } from "./calendar";

it("reads the month of a closing date and steps across years", () => {
  expect(monthOf("2026-12-11")).toEqual({ year: 2026, month: 12 });
  expect(shiftMonth({ year: 2026, month: 12 }, 1)).toEqual({ year: 2027, month: 1 });
  expect(shiftMonth({ year: 2027, month: 1 }, -1)).toEqual({ year: 2026, month: 12 });
  expect(shiftMonth({ year: 2026, month: 3 }, -15)).toEqual({ year: 2024, month: 12 });
  expect(monthKey({ year: 2026, month: 3 })).toBe("2026-03");
  expect(monthKey({ year: 2026, month: 3 }) < monthKey({ year: 2026, month: 11 })).toBe(true);
});

it("lays a month out in weeks that start on Monday", () => {
  // 1 Dec 2026 is a Tuesday; 31 Dec a Thursday
  const december = weeks({ year: 2026, month: 12 });
  expect(december).toHaveLength(5);
  expect(december[0]).toEqual([null, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"]);
  expect(december[4]).toEqual(["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", null, null, null]);
  expect(december.flat().filter((d) => d !== null)).toHaveLength(31);
});

it("counts February and the months that start on Monday or Sunday", () => {
  // February 2027 starts on a Monday and has four full weeks
  expect(weeks({ year: 2027, month: 2 })).toHaveLength(4);
  // February 2028 is a leap year month
  expect(weeks({ year: 2028, month: 2 }).flat().filter((d) => d !== null).at(-1)).toBe("2028-02-29");
  // November 2026 starts on a Sunday: six weeks, the first with one day
  const november = weeks({ year: 2026, month: 11 });
  expect(november).toHaveLength(6);
  expect(november[0]?.filter((d) => d !== null)).toEqual(["2026-11-01"]);
});
