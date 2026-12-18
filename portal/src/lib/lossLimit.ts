import type { Stage } from "../api/types";
import { tk } from "./i18n";

/** The maximum loss kind in words: "static", "trailing", "trailing at end
of day". A text to show through `t()` (audit L31: each is one literal the
translators see). */
export function lossKindLabel(kind: Stage["max_loss_kind"]): string {
  if (kind === "trailing_eod") return tk("trailing at end of day");
  if (kind === "trailing") return tk("trailing");
  return tk("static");
}

/** How the maximum loss floor moves, in one sentence for the rules page: a
text to show through `t()`. One whole literal for each kind and setting, so
a translator sees each sentence as the trader reads it (audit L31). A
setting not given is read as the engine's default (locks at the start,
restarts after a payout). */
export function lossFloorText(r: Pick<Stage, "max_loss_kind" | "floor_locks_at_start" | "floor_restarts_after_payout">): string {
  if (r.max_loss_kind === "static") {
    return tk("the account is breached when equity falls to or below the starting balance minus the maximum loss.");
  }
  const locks = r.floor_locks_at_start !== false;
  const restarts = r.floor_restarts_after_payout !== false;
  if (r.max_loss_kind === "trailing") {
    if (locks) {
      if (restarts) return tk("the floor follows the highest equity reached, minus the maximum loss, and never rises above the starting balance. Equity at or below the floor breaches the account at any time. After a payout the floor is set again from the new balance.");
      return tk("the floor follows the highest equity reached, minus the maximum loss, and never rises above the starting balance. Equity at or below the floor breaches the account at any time. A payout does not move the floor down again, so a payout must leave the account above it.");
    }
    if (restarts) return tk("the floor follows the highest equity reached, minus the maximum loss, and keeps rising above the starting balance. Equity at or below the floor breaches the account at any time. After a payout the floor is set again from the new balance.");
    return tk("the floor follows the highest equity reached, minus the maximum loss, and keeps rising above the starting balance. Equity at or below the floor breaches the account at any time. A payout does not move the floor down again, so a payout must leave the account above it.");
  }
  if (locks) {
    if (restarts) return tk("the floor follows the highest balance at a 17:00 New York close, minus the maximum loss; it moves once a day and never down, and never rises above the starting balance. Equity at or below the floor breaches the account at any time. After a payout the floor is set again from the new balance.");
    return tk("the floor follows the highest balance at a 17:00 New York close, minus the maximum loss; it moves once a day and never down, and never rises above the starting balance. Equity at or below the floor breaches the account at any time. A payout does not move the floor down again, so a payout must leave the account above it.");
  }
  if (restarts) return tk("the floor follows the highest balance at a 17:00 New York close, minus the maximum loss; it moves once a day and never down, and keeps rising above the starting balance. Equity at or below the floor breaches the account at any time. After a payout the floor is set again from the new balance.");
  return tk("the floor follows the highest balance at a 17:00 New York close, minus the maximum loss; it moves once a day and never down, and keeps rising above the starting balance. Equity at or below the floor breaches the account at any time. A payout does not move the floor down again, so a payout must leave the account above it.");
}
