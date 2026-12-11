/** Display only (the edge): integer cents and epoch milliseconds come from
the API; nothing here is fed back into a decision. */

/** 123456 → "1,234.56 USD". Integer arithmetic; no rounding happens. */
export function money(cents: number | null | undefined, currency = "USD"): string {
  if (cents === null || cents === undefined) return "-";
  if (!Number.isSafeInteger(cents)) throw new Error(`not integer cents: ${String(cents)}`);
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const units = Math.trunc(abs / 100).toLocaleString("en-US");
  const rest = String(abs % 100).padStart(2, "0");
  return `${sign}${units}.${rest} ${currency}`;
}

/** A typed amount → integer cents: "250", "250.5", "$1,234.56" or
"1234.56 USD"; null for anything else, and for more than two decimals
(nothing is rounded). The digits are joined as text, never through a float. */
export function parseCents(text: string): number | null {
  const m = /^\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?(?:\s*usd)?$/i.exec(text.trim());
  if (m === null) return null;
  const cents = Number((m[1] ?? "").replaceAll(",", "") + (m[2] ?? "").padEnd(2, "0"));
  return Number.isSafeInteger(cents) ? cents : null;
}

/** Epoch ms → "2026-11-06 09:30 UTC" (UTC: the staff sit in several zones). */
export function when(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "-";
  const iso = new Date(ms).toISOString();
  return `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC`;
}
