/** Month grids for the account page's calendar of daily results (D-15.67).

Dates are "YYYY-MM-DD" texts: the New York date a trading day closes on, as
the API names it. The grid is plain calendar arithmetic in UTC, so no time
zone of the browser can move a day into the next cell. Weeks start on
Monday, as the trading week does. */

export interface Month {
  year: number;
  month: number; // 1 to 12
}

const DAY = 86_400_000;

export function monthOf(date: string): Month {
  return { year: Number(date.slice(0, 4)), month: Number(date.slice(5, 7)) };
}

export function shiftMonth(at: Month, by: number): Month {
  const index = at.year * 12 + (at.month - 1) + by;
  return { year: Math.floor(index / 12), month: (index % 12) + 1 };
}

/** "YYYY-MM", which sorts as the months do. */
export function monthKey(at: Month): string {
  return `${at.year.toString().padStart(4, "0")}-${at.month.toString().padStart(2, "0")}`;
}

function iso(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

/** The month's weeks, Monday first: each cell a date of the month, or null
before its first and after its last day. */
export function weeks(at: Month): (string | null)[][] {
  const first = Date.UTC(at.year, at.month - 1, 1);
  const days = Math.round((Date.UTC(at.year, at.month, 1) - first) / DAY);
  const lead = (new Date(first).getUTCDay() + 6) % 7; // Monday = 0
  const cells: (string | null)[] = new Array<string | null>(lead).fill(null);
  for (let d = 0; d < days; d += 1) cells.push(iso(first + d * DAY));
  while (cells.length % 7 !== 0) cells.push(null);
  const out: (string | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) out.push(cells.slice(i, i + 7));
  return out;
}
