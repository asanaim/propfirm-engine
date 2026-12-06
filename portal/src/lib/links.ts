/** Links the API passes on from a provider (a payment page, an identity
check). The sandbox ones are the API's own POST routes, matched exactly so
no other path can pass as one (no "..", no other route); every other link
must be https, opened as a plain link. */

export const SANDBOX_PAYMENT = /^\/dev\/payments\/[A-Za-z0-9_-]{1,64}\/complete$/;
export const SANDBOX_KYC = /^\/dev\/kyc\/[A-Za-z0-9_-]{1,64}\/complete$/;

/** `url` if it is an https link, else null (never javascript:, data:, http:
or a path on this site). */
export function outsideLink(url: string): string | null {
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}
