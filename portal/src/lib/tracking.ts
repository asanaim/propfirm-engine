/** Consent before keeping where a visit came from (owner decision 12 Dec
2026, "Banner, tags and codes"; D-15.58). On each page load the portal
reads the link's tags, the referring site and any referral code, and holds
them in memory only. They are kept in the browser (as D-14.15 and D-15.52
describe) at once when the visitor allowed it before, or once the engine
says this visitor is not asked; for a visitor who is asked, only after they
pick Allow. A visitor who declines, or who leaves before choosing, keeps
nothing, and their order counts as a direct sale. A page with nothing to
keep asks nothing.

The choice itself is kept in local storage with when it expires (the
policy's `remember_days`), so it is asked again after that; it holds no
data about the visit. Storage can be missing or refused; then the visitor
is asked again on the next visit. */

import { clearLanding, keepLanding, landingOf, type Landing } from "./landing";
import { clearRef, keepRef, refOf } from "./referral";

export type Choice = "allow" | "decline";

const KEY = "pipridge.tracking";
/** Raised when the banner's wording changes in substance: every visitor is
asked again. */
export const CHOICE_VERSION = 1;
const DAY_MS = 86_400_000;

interface Kept {
  choice: Choice;
  version: number;
  days: number;
  until: number;
}

function readKept(now: number): Kept | null {
  let kept: unknown;
  try {
    const text = localStorage.getItem(KEY);
    if (text === null) return null;
    kept = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof kept !== "object" || kept === null) return null;
  const r = kept as Record<string, unknown>;
  if (r.choice !== "allow" && r.choice !== "decline") return null;
  if (r.version !== CHOICE_VERSION) return null;
  if (typeof r.days !== "number" || !Number.isInteger(r.days) || r.days < 1) return null;
  if (typeof r.until !== "number" || r.until <= now) return null;
  return { choice: r.choice, version: r.version, days: r.days, until: r.until };
}

/** The visitor's choice while it holds, or null when they have none. */
export function storedChoice(now: number): Choice | null {
  return readKept(now)?.choice ?? null;
}

/** How long the visitor's last choice was kept for, to keep a changed
choice as long; null when they have none. */
export function storedDays(now: number): number | null {
  return readKept(now)?.days ?? null;
}

/** Keep the visitor's choice for `days`. */
export function saveChoice(choice: Choice, now: number, days: number): void {
  const kept: Kept = { choice, version: CHOICE_VERSION, days, until: now + days * DAY_MS };
  try {
    localStorage.setItem(KEY, JSON.stringify(kept));
  } catch {
    // not remembered: asked again next visit
  }
}

export function forgetChoice(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // nothing kept
  }
}

interface Pending {
  ref: string | null;
  landing: Landing;
}

let pending: Pending | null = null;

/** Keep what this page found. A page with no tags and no outside referrer
keeps nothing: the session's first landing wins, so an empty one would hold
the place of a later tagged page (audit L18). */
function keep(p: Pending): void {
  if (p.ref !== null) keepRef(p.ref);
  if (Object.keys(p.landing).length > 0) keepLanding(p.landing);
}

/** Read this page's tags, referring site and referral code. Kept at once
when the visitor allowed it; dropped when they declined; otherwise held in
memory until the engine says whether this visitor is asked. */
export function startTracking(search: string, referrer: string, ownHosts: string[], now: number): void {
  const found: Pending = { ref: refOf(search), landing: landingOf(search, referrer, ownHosts) };
  pending = null;
  const choice = storedChoice(now);
  if (choice === "allow") keep(found);
  else if (choice === null && (found.ref !== null || Object.keys(found.landing).length > 0)) pending = found;
}

/** Whether this page has something to keep and no choice decides it yet. */
export function hasPending(): boolean {
  return pending !== null;
}

/** The engine says this visitor is not asked: keep it, as before D-15.58. */
export function keepPending(): void {
  if (pending !== null) keep(pending);
  pending = null;
}

/** The visitor chose. Allow keeps what this page held; Decline drops it and
what an earlier Allow kept in this session. */
export function choose(choice: Choice, now: number, days: number): void {
  saveChoice(choice, now, days);
  if (choice === "allow") {
    keepPending();
    return;
  }
  pending = null;
  clearLanding();
  clearRef();
}
