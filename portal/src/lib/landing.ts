/** Where a visit came from (D-15.52): the link tags of the first page this
browser session opened (utm_source, utm_medium, utm_campaign) and the
referring site's host when it is another site. Kept for the session, across
the sign-in redirect, and sent with each order and trial. The first page
wins, so coming back from sign in never replaces it. Kept only once the
visitor may be tracked (D-15.58, `lib/tracking`). The engine cleans each
value and drops what is not a short tag or host name. Storage can be
missing or refused; then the order counts as direct. No cookie is set. */

const KEY = "pipridge.landing";
const MAX = 256; // the longest value the API takes

export interface Landing {
  source?: string;
  medium?: string;
  campaign?: string;
  referrer_host?: string;
}

const FIELDS = ["source", "medium", "campaign", "referrer_host"] as const;

function hostOf(url: string): string | null {
  try {
    return new URL(url).hostname.toLowerCase() || null;
  } catch {
    return null;
  }
}

/** The landing of this page: `ownHosts` are this site and its sign-in
server, which are never a referring site. */
export function landingOf(search: string, referrer: string, ownHosts: string[]): Landing {
  const params = new URLSearchParams(search);
  const found: Landing = {};
  const tags = { source: "utm_source", medium: "utm_medium", campaign: "utm_campaign" } as const;
  for (const [field, name] of Object.entries(tags) as [keyof typeof tags, string][]) {
    const value = params.get(name)?.trim();
    if (value) found[field] = value.slice(0, MAX);
  }
  const host = referrer === "" ? null : hostOf(referrer);
  const own = ownHosts.map((h) => h.toLowerCase());
  if (host !== null && !own.includes(host)) found.referrer_host = host.slice(0, MAX);
  return found;
}

/** Keep a landing unless the session already has one. Only once the
visitor may be tracked (D-15.58): `lib/tracking` decides when. */
export function keepLanding(landing: Landing): void {
  try {
    if (sessionStorage.getItem(KEY) !== null) return;
    sessionStorage.setItem(KEY, JSON.stringify(landing));
  } catch {
    // storage refused: the order counts as direct
  }
}

/** Keep this page's landing unless the session already has one. */
export function captureLanding(search: string, referrer: string, ownHosts: string[]): void {
  keepLanding(landingOf(search, referrer, ownHosts));
}

/** The session's landing, or null when there is nothing to send. */
export function storedLanding(): Landing | null {
  let kept: unknown;
  try {
    const text = sessionStorage.getItem(KEY);
    if (text === null) return null;
    kept = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof kept !== "object" || kept === null) return null;
  const record = kept as Record<string, unknown>;
  const landing: Landing = {};
  for (const field of FIELDS) {
    const value = record[field];
    if (typeof value === "string" && value !== "") landing[field] = value.slice(0, MAX);
  }
  return Object.keys(landing).length > 0 ? landing : null;
}

export function clearLanding(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // nothing kept
  }
}
