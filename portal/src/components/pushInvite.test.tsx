import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PushDenied, type PushAddress, type PushBrowser } from "../lib/push";
import { fakeAuth, renderWith } from "../test-utils";
import { PushInvite } from "./PushInvite";

const KEY = "B" + "A".repeat(86);
const PHONE: PushAddress = { endpoint: "https://fcm.googleapis.com/fcm/send/abc", p256dh: "BA", auth: "AA" };

function fakeBrowser(answer: NotificationPermission, on: PushAddress | null = null, blocks = false) {
  let current = on;
  let off = false;
  let permission = answer;
  const browser: PushBrowser = {
    supported: () => true,
    current: () => Promise.resolve(current),
    subscribe: vi.fn((key: string) => {
      expect(key).toBe(KEY);
      if (blocks) {
        permission = "denied";
        return Promise.reject(new PushDenied());
      }
      permission = "granted";
      current = PHONE;
      return Promise.resolve(PHONE);
    }),
    unsubscribe: vi.fn(() => Promise.resolve(null)),
    permission: () => permission,
    offHere: () => off,
    setOffHere: (value: boolean) => {
      off = value;
    },
  };
  return browser;
}

function api(key: string | null) {
  const posts: unknown[] = [];
  const fetcher = vi.fn<typeof fetch>((input, init) => {
    const path = (input as string).replace(/^\/api/, "");
    const method = init?.method ?? "GET";
    if (method === "GET" && path === "/me/push") return Promise.resolve(new Response(JSON.stringify({ key, browsers: 0 })));
    if (method === "POST" && path === "/me/push") {
      posts.push(JSON.parse(init?.body as string));
      return Promise.resolve(new Response(JSON.stringify({ on: true, browsers: 1 }), { status: 201 }));
    }
    return Promise.reject(new Error(`no route ${method} ${path}`));
  });
  return { fetcher, posts };
}

const settle = () => act(() => new Promise((r) => setTimeout(r, 0)));

describe("browser notifications on by default (D-15.43)", () => {
  it("asks once where the browser has not asked yet, and turns them on with Allow", async () => {
    const { fetcher, posts } = api(KEY);
    const browser = fakeBrowser("default");
    renderWith(<PushInvite browser={browser} />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
    await waitFor(() => {
      expect(posts).toEqual([PHONE]);
    });
    expect(screen.queryByRole("region", { name: "Browser notifications" })).toBeNull();
  });

  it("keeps Not now, and a block, in this browser", async () => {
    const { fetcher, posts } = api(KEY);
    const browser = fakeBrowser("default");
    renderWith(<PushInvite browser={browser} />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
    expect(browser.offHere()).toBe(true);
    expect(browser.subscribe).not.toHaveBeenCalled();
    expect(posts).toEqual([]);
    const blocked = fakeBrowser("default", null, true);
    renderWith(<PushInvite browser={blocked} />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
    await settle();
    expect(blocked.offHere()).toBe(true);
    expect(posts).toEqual([]);
  });

  it("turns them on without a question where the person already allowed them", async () => {
    const { fetcher, posts } = api(KEY);
    renderWith(<PushInvite browser={fakeBrowser("granted")} />, fakeAuth(), fetcher);
    await waitFor(() => {
      expect(posts).toEqual([PHONE]);
    });
    expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
  });

  it("asks nothing while the firm has push off, after Not now, or when signed out", async () => {
    const { fetcher } = api(null);
    renderWith(<PushInvite browser={fakeBrowser("default")} />, fakeAuth(), fetcher);
    await settle();
    expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
    const declined = fakeBrowser("default");
    declined.setOffHere(true);
    const quiet = api(KEY);
    renderWith(<PushInvite browser={declined} />, fakeAuth(), quiet.fetcher);
    renderWith(<PushInvite browser={fakeBrowser("default")} />, fakeAuth({ status: "anonymous" }), quiet.fetcher);
    await settle();
    expect(quiet.fetcher).not.toHaveBeenCalled();
  });
});
