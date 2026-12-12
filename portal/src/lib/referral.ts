/** Referral codes from links (D-14.15): `/?ref=CODE` is kept for this
browser session, across the sign-in redirect, and sent once at
registration. Storage can be missing or refused; then the code is lost,
which only loses the attribution. */

const KEY = "pipridge.ref";
const CODE = /^[A-Za-z0-9]{8}$/;

/** The referral code of this page's link, upper case, or null. */
export function refOf(search: string): string | null {
  const ref = new URLSearchParams(search).get("ref");
  return ref === null || !CODE.test(ref) ? null : ref.toUpperCase();
}

/** Keep a code for the session. Only once the visitor may be tracked
(D-15.58): `lib/tracking` decides when. */
export function keepRef(ref: string): void {
  try {
    sessionStorage.setItem(KEY, ref);
  } catch {
    // storage refused: no attribution
  }
}

export function storedRef(): string | null {
  try {
    const ref = sessionStorage.getItem(KEY);
    return ref !== null && CODE.test(ref) ? ref : null;
  } catch {
    return null;
  }
}

export function clearRef(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // nothing kept
  }
}
