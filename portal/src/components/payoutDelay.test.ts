import { describe, expect, it } from "vitest";
import { payoutDelayText } from "./SiteStatus";
import { formatDate } from "../lib/money";
import { translator } from "../lib/i18n";

const t = translator({}); // English: the key is the text

describe("the payout delay notice (D-14.23)", () => {
  it("says since when, as other dates are written, and that nothing needs doing again", () => {
    const since = Date.UTC(2026, 10, 20, 9);
    expect(payoutDelayText(since, t)).toBe(
      `Payouts are taking longer than usual since ${formatDate(since)}. Every approved payout will be paid, in the order it was requested; you do not need to request again.`,
    );
    expect(payoutDelayText(since, t)).not.toContain("2026-11-20");
    expect(payoutDelayText(null, t)).toMatch(/^Payouts are taking longer than usual\. /);
  });
});
