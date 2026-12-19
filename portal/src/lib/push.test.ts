import { address, keyBytes, stopPushHere, type PushBrowser } from "./push";

describe("browser notifications", () => {
  it("reads a base64url key without padding", () => {
    expect(Array.from(keyBytes("AAEC_w"))).toEqual([0, 1, 2, 255]);
    expect(keyBytes("B".repeat(87)).length).toBe(65);
    expect(() => keyBytes("not a key!")).toThrow();
  });

  it("takes the address and keys from a subscription, or nothing", () => {
    const json = { endpoint: "https://fcm.googleapis.com/x", keys: { p256dh: "BA", auth: "AA" } };
    expect(address(json)).toEqual({ endpoint: "https://fcm.googleapis.com/x", p256dh: "BA", auth: "AA" });
    expect(address({ endpoint: "https://fcm.googleapis.com/x" })).toBeNull();
    expect(address({ keys: { p256dh: "BA", auth: "AA" } })).toBeNull();
  });
});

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
