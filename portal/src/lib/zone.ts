/** The time zone the portal shows times in (D-15.75): the trader's choice
in the profile, else the browser's own. Kept in memory and in this
browser, so the first paint after a reload already uses it; the server's
copy replaces it once read. */

const KEY = "pipridge.zone";
const NAME = /^[A-Za-z0-9_+-]+(\/[A-Za-z0-9_+-]+)*$/;

function valid(zone: string): boolean {
  if (zone.length > 64 || !NAME.test(zone)) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

function stored(): string | null {
  try {
    const value = localStorage.getItem(KEY);
    return value !== null && valid(value) ? value : null;
  } catch {
    return null;
  }
}

let chosen: string | null = stored();

/** The browser's own zone; UTC when it names none that can be used. */
export function browserZone(): string {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return valid(zone) ? zone : "UTC";
  } catch {
    return "UTC";
  }
}

/** The zone the trader chose, or null for the browser's own. */
export function chosenZone(): string | null {
  return chosen;
}

/** The zone times are shown in. */
export function displayZone(): string {
  return chosen ?? browserZone();
}

/** Set the trader's choice (null: the browser's own); false if not a zone. */
export function setDisplayZone(zone: string | null): boolean {
  if (zone !== null && !valid(zone)) return false;
  chosen = zone;
  try {
    if (zone === null) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, zone);
  } catch {
    // storage unavailable: the choice holds for this page only
  }
  return true;
}

/** Every zone the browser knows, for the profile's list. */
export function allZones(): string[] {
  try {
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return [browserZone()];
  }
}
