import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { Stage } from "../api/types";
import { lossFloorText, lossKindLabel } from "./lossLimit";

/** The texts the translators are given (scripts/i18n_keys.py). */
const KEYS = new Set(
  (JSON.parse(readFileSync(resolve(__dirname, "../../../src/propfirm/settings/language_keys.json"), "utf8")) as { keys: string[] }).keys,
);

const KINDS: Stage["max_loss_kind"][] = ["static", "trailing", "trailing_eod"];
const SETTINGS = [undefined, true, false];

describe("loss limit words", () => {
  it("names each kind", () => {
    expect(lossKindLabel("static")).toBe("static");
    expect(lossKindLabel("trailing")).toBe("trailing");
    expect(lossKindLabel("trailing_eod")).toBe("trailing at end of day");
  });

  it("describes the end-of-day floor, the lock and the payout switch", () => {
    const eod = lossFloorText({ max_loss_kind: "trailing_eod", floor_locks_at_start: true, floor_restarts_after_payout: false });
    expect(eod).toContain("17:00 New York close");
    expect(eod).toContain("never rises above the starting balance");
    expect(eod).toContain("must leave the account above it");
    const open = lossFloorText({ max_loss_kind: "trailing", floor_locks_at_start: false, floor_restarts_after_payout: true });
    expect(open).toContain("highest equity");
    expect(open).toContain("keeps rising above the starting balance");
    expect(lossFloorText({ max_loss_kind: "static" })).toContain("starting balance minus the maximum loss");
  });

  it("gives every kind and sentence as one text the translators have (L31)", () => {
    for (const kind of KINDS) {
      expect(KEYS.has(lossKindLabel(kind))).toBe(true);
      for (const locks of SETTINGS) {
        for (const restarts of SETTINGS) {
          const text = lossFloorText({
            max_loss_kind: kind,
            ...(locks === undefined ? {} : { floor_locks_at_start: locks }),
            ...(restarts === undefined ? {} : { floor_restarts_after_payout: restarts }),
          });
          expect(KEYS.has(text), text).toBe(true);
        }
      }
    }
  });
});
