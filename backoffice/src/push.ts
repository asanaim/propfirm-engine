/** Browser notifications for staff (rule AC12, D-15.43): the Office's own service
worker shows them; the firm's public key comes from /staff/push. Nothing here
loads a third-party script. They are on by default (D-15.43): the browser
still asks each person once, and a "Not now" or "Turn off" is kept in this
browser only. */

/** What the API stores for one browser, as the browser gives it. */
export interface PushAddress {
  endpoint: string;
  p256dh: string;
  auth: string;
}

/** The browser's side, apart so it can be replaced in tests. */
export interface PushBrowser {
  supported: () => boolean;
  /** This browser's subscription to the Office's worker, if any. */
  current: () => Promise<PushAddress | null>;
  /** Ask permission, register the worker and subscribe with the key. */
  subscribe: (key: string) => Promise<PushAddress>;
  /** Unsubscribe; returns the address that was on, if any. */
  unsubscribe: () => Promise<string | null>;
  /** Whether the person allowed, blocked or has not yet answered. */
  permission: () => NotificationPermission;
  /** Whether the person turned notifications off, or said "Not now", here. */
  offHere: () => boolean;
  setOffHere: (off: boolean) => void;
}

export class PushDenied extends Error {}

const B64U = /^[A-Za-z0-9_-]+$/;

/** A base64url key (no padding) as bytes, for the browser's subscribe. */
export function keyBytes(text: string): Uint8Array<ArrayBuffer> {
  if (!B64U.test(text)) throw new Error("not base64url");
  const b64 = text.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (text.length % 4)) % 4);
  const raw = atob(b64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

/** The parts the API needs, from a subscription's JSON; null if any is missing. */
export function address(json: PushSubscriptionJSON): PushAddress | null {
  const { endpoint } = json;
  const p256dh = json.keys?.["p256dh"];
  const auth = json.keys?.["auth"];
  if (!endpoint || !p256dh || !auth) return null;
  return { endpoint, p256dh, auth };
}

const WORKER = "/sw.js";
const OFF_KEY = "office-push-off";

async function registration(): Promise<ServiceWorkerRegistration | undefined> {
  return navigator.serviceWorker.getRegistration("/");
}

export const browserPush: PushBrowser = {
  supported: () =>
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window,
  current: async () => {
    const sub = await (await registration())?.pushManager.getSubscription();
    return sub ? address(sub.toJSON()) : null;
  },
  subscribe: async (key) => {
    if ((await Notification.requestPermission()) !== "granted") throw new PushDenied();
    await navigator.serviceWorker.register(WORKER, { scope: "/" });
    const reg = await navigator.serviceWorker.ready;
    const old = await reg.pushManager.getSubscription();
    if (old) await old.unsubscribe(); // made with another key, or stale
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
    const found = address(sub.toJSON());
    if (!found) {
      await sub.unsubscribe();
      throw new Error("the browser gave no push address");
    }
    return found;
  },
  unsubscribe: async () => {
    const sub = await (await registration())?.pushManager.getSubscription();
    if (!sub) return null;
    const endpoint = sub.endpoint;
    await sub.unsubscribe();
    return endpoint;
  },
  permission: () => Notification.permission,
  offHere: () => {
    try {
      return window.localStorage.getItem(OFF_KEY) === "1";
    } catch {
      return false;
    }
  },
  setOffHere: (off) => {
    try {
      if (off) window.localStorage.setItem(OFF_KEY, "1");
      else window.localStorage.removeItem(OFF_KEY);
    } catch {
      // storage refused: the invitation may show again, nothing else
    }
  },
};

/** Sign out stops this browser's notifications for the account that is
leaving (audit L20): the browser's subscription is dropped and the API told
to forget its address, so a shared computer shows nothing of the account
after sign out. The "Not now" choice is left alone, so signing in again
turns them back on as before. Never holds up sign out: a failure, or an
answer slower than `waitMs`, is left behind. */
export async function stopPushHere(browser: PushBrowser, forget: (endpoint: string) => Promise<unknown>, waitMs = 2_000): Promise<void> {
  if (!browser.supported()) return;
  const stop = (async () => {
    const endpoint = await browser.unsubscribe();
    if (endpoint !== null) await forget(endpoint);
  })().catch(() => undefined);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<void>((resolve) => {
    timer = setTimeout(resolve, waitMs);
  });
  await Promise.race([stop, late]);
  clearTimeout(timer);
}
