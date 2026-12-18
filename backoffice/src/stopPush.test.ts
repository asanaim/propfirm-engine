import { describe, expect, it, vi } from "vitest";
import { stopPushHere, type PushBrowser } from "./push";

describe("sign out stops this browser's notifications (L20)", () => {
  const fake = (endpoint: string | null, supported = true): PushBrowser => ({
    supported: () => supported,
    current: vi.fn(() => Promise.resolve(null)),
    subscribe: vi.fn(() => Promise.reject(new Error("not used"))),
    unsubscribe: vi.fn(() => Promise.resolve(endpoint)),
    permission: () => "granted",
    offHere: () => false,
    setOffHere: vi.fn(),
  });

  it("drops the subscription and tells the API which address to forget", async () => {
    const browser = fake("https://fcm.googleapis.com/x");
    const forget = vi.fn(() => Promise.resolve({}));
    await stopPushHere(browser, forget);
    expect(browser.unsubscribe).toHaveBeenCalledTimes(1);
    expect(forget).toHaveBeenCalledWith("https://fcm.googleapis.com/x");
    expect(browser.setOffHere).not.toHaveBeenCalled(); // signing in again turns them back on
  });

  it("tells the API nothing when this browser had no subscription, or cannot have one", async () => {
    const forget = vi.fn(() => Promise.resolve({}));
    await stopPushHere(fake(null), forget);
    const none = fake("https://fcm.googleapis.com/x", false);
    await stopPushHere(none, forget);
    expect(none.unsubscribe).not.toHaveBeenCalled();
    expect(forget).not.toHaveBeenCalled();
  });

  it("never holds up sign out", async () => {
    await expect(stopPushHere(fake("https://fcm.googleapis.com/x"), () => Promise.reject(new Error("offline")))).resolves.toBeUndefined();
    await expect(stopPushHere(fake("https://fcm.googleapis.com/x"), () => new Promise(() => undefined), 10)).resolves.toBeUndefined();
  });
});
