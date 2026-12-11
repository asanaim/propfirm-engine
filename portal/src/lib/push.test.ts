import { address, keyBytes } from "./push";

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
