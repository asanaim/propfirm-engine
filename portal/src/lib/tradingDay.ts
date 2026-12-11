/** The trading day starts at 17:00 America/New_York (the daily reset): the
start of the trading day holding instant `at`, as the API buckets its daily
bars (the projector's _TRADING_DAY). */

const ZONE = "America/New_York";
const HOUR = 3_600_000;
const parts = new Intl.DateTimeFormat("en-US", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });

/** New York's wall clock at `ms`, read as if it were UTC. */
function wall(ms: number): number {
  const p = Object.fromEntries(parts.formatToParts(ms).map((x) => [x.type, x.value]));
  return Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day), Number(p.hour), Number(p.minute), Number(p.second));
}

/** The instant New York's wall clock reads `local` (a wall time as UTC ms). */
function instant(local: number): number {
  let at = local - (wall(local) - local);
  at = local - (wall(at) - at); // again, across a clock change
  return at;
}

export function tradingDayStart(at: number): number {
  const shifted = wall(at) + 7 * HOUR; // the day a 17:00 start belongs to
  const day = shifted - (shifted % (24 * HOUR));
  return instant(day - 7 * HOUR);
}

const dateParts = new Intl.DateTimeFormat("en-CA", { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" });

/** A trading day's id (its 17:00 New York start, ms UTC) as the New York
date it closes on, "YYYY-MM-DD" (7 hours after the start is midnight
there; the clocks never change between 17:00 and midnight). */
export function tradingDayLabel(id: number): string {
  return dateParts.format(id + 7 * HOUR);
}
