import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { AREAS } from "./places";
import { QuickSwitches, SWITCHED, signInOn } from "./QuickSwitches";

const METHODS = [
  { id: "email", on: true },
  { id: "google", on: true },
  { id: "apple", on: false },
];

describe("the sign-in switches (AC26, D-15.44)", () => {
  it("lists the ways left on after one is switched", () => {
    expect(signInOn(METHODS, "apple", true)).toEqual(["email", "google", "apple"]);
    expect(signInOn(METHODS, "google", false)).toEqual(["email"]);
    expect(signInOn([{ id: "email", on: true }], "email", false)).toEqual([]); // the server refuses this
  });

  it("has a settings card with switches", () => {
    expect(SWITCHED.has("sign_in")).toBe(true);
    const card = AREAS.find((a) => a.key === "sign_in");
    expect(card?.state).toBe("open");
    expect(card?.explains).toMatch(/At least one stays on/);
  });

  it("shows each way and proposes the change with a reason", async () => {
    const put = vi.fn();
    const api: Api = {
      get: <T,>(path: string) => (path === "/admin/sign-in" ? Promise.resolve({ methods: METHODS } as T) : Promise.reject(new Error("no"))),
      post: () => Promise.reject(new Error("no")),
      put: <T,>(path: string, body?: unknown) => {
        put(path, body);
        return Promise.resolve({} as T);
      },
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <QuickSwitches area="sign_in" />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    const apple = await screen.findByRole("switch", { name: "Apple" });
    expect(apple).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Email and password" })).toBeChecked();
    fireEvent.click(apple);
    fireEvent.change(screen.getByLabelText("Reason (kept with the record)"), { target: { value: "Apple key is set" } });
    fireEvent.click(screen.getByRole("button", { name: "Propose" }));
    await waitFor(() => {
      expect(put).toHaveBeenCalledWith("/admin/sign-in", { on: ["email", "google", "apple"], reason: "Apple key is set" });
    });
  });
});
