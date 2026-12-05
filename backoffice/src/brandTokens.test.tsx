import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { type BrandView, BrandPage, brandReady } from "./Brand";
import { BackOfficeContext } from "./context";

const VIEW: BrandView = {
  name: "pipridge", ink: "#0f2b33", pip: "#f2a93b", paper: "#f8f7f3", font: "inter", font_family: "Inter Variable",
  logo: "/brand/logo.svg", logo_on_dark: "/brand/logo-on-dark.svg", tokens: null,
  fonts: ["inter", "manrope"],
};

const auth = (list: string[]) => ({
  login: () => Promise.resolve(), logout: () => Promise.resolve(), checkAuth: () => Promise.resolve(),
  checkError: () => Promise.resolve(), getPermissions: () => Promise.resolve(list),
});

describe("brand (rule AC30)", () => {
  it("needs every field and a reason", () => {
    const f = { name: "Acme", ink: "#1b2a4a", pip: "#e0a020", paper: "#fbfaf7", font: "inter", logo: "/a.svg", logo_on_dark: "/b.svg" };
    expect(brandReady(f, "rebrand")).toBe(true);
    expect(brandReady(f, " ")).toBe(false);
    expect(brandReady({ ...f, ink: "navy" }, "rebrand")).toBe(false);
  });

  it("proposes the tokens and shows them paired in a preview", async () => {
    const put = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
    const api: Api = {
      get: <T,>() => Promise.resolve(VIEW as T),
      post: () => Promise.reject(new Error("no")),
      put: <T,>(path: string, body?: unknown) => put(path, body) as Promise<T>,
    };
    render(
      <AdminContext dataProvider={testDataProvider()} authProvider={auth(["staff.view", "settings.change"])}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <BrandPage />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    const name = await screen.findByLabelText("Name");
    await waitFor(() => {
      expect(name).toBeEnabled(); // once the permissions are read
    });
    await userEvent.clear(name);
    await userEvent.type(name, "Acme Funded");
    expect(screen.getByLabelText("Brand preview")).toHaveTextContent("Acme Funded");
    await userEvent.type(await screen.findByLabelText("Reason (kept with the record)"), "rebrand");
    await userEvent.click(screen.getByRole("button", { name: "Propose brand" }));
    expect(put).toHaveBeenCalledWith("/admin/brand", { name: "Acme Funded", ink: "#0f2b33", pip: "#f2a93b", paper: "#f8f7f3", font: "inter", logo: "/brand/logo.svg", logo_on_dark: "/brand/logo-on-dark.svg", reason: "rebrand" });
  });
});
