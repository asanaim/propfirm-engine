import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { OfficePushInvite, OfficePushSwitch } from "./OfficePush";
import { PushDenied, type PushAddress, type PushBrowser } from "./push";

const HERE: PushAddress = { endpoint: "https://fcm.googleapis.com/fcm/send/abc", p256dh: "k", auth: "a" };

function fakeBrowser(permission: NotificationPermission = "default", current: PushAddress | null = null, deny = false) {
  let off = false;
  let sub = current;
  const browser: PushBrowser = {
    supported: () => true,
    current: () => Promise.resolve(sub),
    subscribe: () => {
      if (deny) return Promise.reject(new PushDenied());
      sub = HERE;
      return Promise.resolve(HERE);
    },
    unsubscribe: () => {
      const was = sub;
      sub = null;
      return Promise.resolve(was === null ? null : was.endpoint);
    },
    permission: () => permission,
    offHere: () => off,
    setOffHere: (value) => {
      off = value;
    },
  };
  return browser;
}

function rig(ui: ReactNode, key: string | null = "BKEY") {
  const post = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
  const get = vi.fn<(path: string) => Promise<unknown>>(() => Promise.resolve({ key, browsers: 0 }));
  const api: Api = {
    get: <T,>(path: string) => get(path) as Promise<T>,
    post: <T,>(path: string, body?: unknown) => post(path, body) as Promise<T>,
    put: () => Promise.reject(new Error("no")),
  };
  render(<BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>{ui}</BackOfficeContext.Provider>);
  return { get, post };
}

describe("Office browser notifications, on by default (D-15.43)", () => {
  it("asks in a browser that has not answered, and Allow turns them on", async () => {
    const browser = fakeBrowser();
    const { get, post } = rig(<OfficePushInvite browser={browser} />);
    await screen.findByRole("region", { name: "Browser notifications" });
    expect(get).toHaveBeenCalledWith("/staff/push");
    await userEvent.click(screen.getByRole("button", { name: "Allow" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/push", HERE);
    });
    expect(screen.queryByRole("region", { name: "Browser notifications" })).toBeNull();
  });

  it("keeps Not now and a block in this browser", async () => {
    const browser = fakeBrowser();
    rig(<OfficePushInvite browser={browser} />);
    await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
    expect(browser.offHere()).toBe(true);
    expect(screen.queryByRole("region", { name: "Browser notifications" })).toBeNull();

    const blocked = fakeBrowser("default", null, true);
    rig(<OfficePushInvite browser={blocked} />);
    await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
    await waitFor(() => {
      expect(blocked.offHere()).toBe(true);
    });
  });

  it("turns on without a question where the browser already allows them", async () => {
    const { post } = rig(<OfficePushInvite browser={fakeBrowser("granted")} />);
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/push", HERE);
    });
    expect(screen.queryByRole("region", { name: "Browser notifications" })).toBeNull();
  });

  it("asks nothing while push is off, after Not now, or where the browser blocks", async () => {
    const off = rig(<OfficePushInvite browser={fakeBrowser()} />, null);
    await waitFor(() => {
      expect(off.get).toHaveBeenCalled();
    });
    expect(screen.queryByRole("region", { name: "Browser notifications" })).toBeNull();

    const said = fakeBrowser();
    said.setOffHere(true);
    expect(rig(<OfficePushInvite browser={said} />).get).not.toHaveBeenCalled();
    expect(rig(<OfficePushInvite browser={fakeBrowser("denied")} />).get).not.toHaveBeenCalled();
  });

  it("the profile switch turns them off and keeps that here", async () => {
    const browser = fakeBrowser("granted", HERE);
    const { post } = rig(<OfficePushSwitch browser={browser} />);
    await userEvent.click(await screen.findByRole("button", { name: "Turn off" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/push/off", { endpoint: HERE.endpoint });
    });
    expect(browser.offHere()).toBe(true);
    await userEvent.click(await screen.findByRole("button", { name: "Turn on" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/push", HERE);
    });
    expect(browser.offHere()).toBe(false);
  });

  it("shows no switch while push is off for the firm", async () => {
    const { get } = rig(<OfficePushSwitch browser={fakeBrowser()} />, null);
    await waitFor(() => {
      expect(get).toHaveBeenCalled();
    });
    expect(screen.queryByRole("button", { name: /Turn/ })).toBeNull();
  });
});
