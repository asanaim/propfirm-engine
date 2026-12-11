/** Browser notifications (rule AC12, D-15.42): the portal's own service
worker shows them; the firm's public key comes from /me/push. Nothing here
loads a third-party script. */

/** What the API stores for one browser, as the browser gives it. */
export interface PushAddress {
  endpoint: string;
  p256dh: string;
  auth: string;
}

/** The browser's side, apart so it can be replaced in tests. */
export interface PushBrowser {
  supported: () => boolean;
  /** This browser's subscription to the portal's worker, if any. */
  current: () => Promise<PushAddress | null>;
  /** Ask permission, register the worker and subscribe with the key. */
  subscribe: (key: string) => Promise<PushAddress>;
  /** Unsubscribe; returns the address that was on, if any. */
  unsubscribe: () => Promise<string | null>;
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
};
