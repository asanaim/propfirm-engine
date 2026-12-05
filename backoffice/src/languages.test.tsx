import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { languageReady, LanguagesPage, type LanguagesView, placeholders, problem } from "./Languages";

const VIEW: LanguagesView = {
  default: "en",
  keys: ["Sign in", "Sign out", "Trading conditions change from {when} UTC:"],
  site_keys: [{ where: "hero.button", text: "Choose a challenge" }],
  languages: [{ code: "bn", name: "Bangla", native: "বাংলা", direction: "ltr", enabled: true, translated: 1, keys: 3 }],
};
const BANGLA = { code: "bn", name: "Bangla", native: "বাংলা", direction: "ltr", enabled: true, texts: { "Sign in": "সাইন ইন" } };

const permissions = (list: string[]) => ({
  login: () => Promise.resolve(),
  logout: () => Promise.resolve(),
  checkAuth: () => Promise.resolve(),
  checkError: () => Promise.resolve(),
  getPermissions: () => Promise.resolve(list),
});

function renderPage(list: string[]) {
  const put = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
  const api: Api = {
    get: <T,>(path: string) => Promise.resolve((path === "/admin/languages" ? VIEW : BANGLA) as T),
    post: () => Promise.reject(new Error("no")),
    put: <T,>(path: string, body?: unknown) => put(path, body) as Promise<T>,
  };
  render(
    <AdminContext dataProvider={testDataProvider()} authProvider={permissions(list)}>
      <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
        <LanguagesPage />
      </BackOfficeContext.Provider>
    </AdminContext>,
  );
  return put;
}

describe("languages (rule AC18)", () => {
  it("checks a translation as the engine does, before sending it", () => {
    expect(placeholders("From {when} to {until}")).toEqual(["{until}", "{when}"]);
    expect(problem("From {when} UTC:", "{when} UTC থেকে")).toBeNull();
    expect(problem("From {when} UTC:", "UTC থেকে")).toBe("Keep {when}.");
    expect(problem("Sign in", "<b>x</b>")).toBe("No < or >.");
    expect(problem("Sign in", "  ")).toBeNull(); // untranslated
    expect(languageReady("bn", "Bangla", "বাংলা", "launch")).toBe(true);
    expect(languageReady("en-GB", "British", "English", "x")).toBe(false);
    expect(languageReady("Bangla", "Bangla", "বাংলা", "x")).toBe(false);
  });

  it("lists English as the default and each language with its share translated", async () => {
    renderPage(["settings.view"]);
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("EnglishenEnglishThe source textDefault");
    expect(rows[2]).toHaveTextContent("Banglabnবাংলা1 of 3On");
    expect(screen.queryByRole("button", { name: "Add New" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("proposes translations, the untranslated left empty, and refuses a lost placeholder", async () => {
    const put = renderPage(["settings.view", "settings.change"]);
    await userEvent.click(await screen.findByRole("button", { name: "Translate" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("1 of 4 texts translated");
    expect(within(dialog).getByText("Website: hero.button")).toBeInTheDocument();
    const notice = within(dialog).getByLabelText("Trading conditions change from {when} UTC:");
    await userEvent.type(notice, "শর্ত বদলায়");
    expect(within(dialog).getByText("Keep {when}.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Reason (kept with the record)"), "first pass");
    const button = within(dialog).getByRole("button", { name: "Propose translations" });
    expect(button).toBeDisabled();
    await userEvent.clear(notice);
    await userEvent.click(button);
    await waitFor(() => {
      expect(put).toHaveBeenCalledWith("/admin/languages/bn", {
        name: "Bangla", native: "বাংলা", direction: "ltr", enabled: true,
        texts: { "Choose a challenge": "", "Sign in": "সাইন ইন", "Sign out": "", "Trading conditions change from {when} UTC:": "" },
        reason: "first pass",
      });
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });

  it("adds a language in a popup, switched off until it is ready", async () => {
    const put = renderPage(["settings.view", "settings.change"]);
    await userEvent.click(await screen.findByRole("button", { name: "Add New" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Code"), "ur");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Urdu");
    await userEvent.type(within(dialog).getByLabelText("Name on the picker"), "اردو");
    await userEvent.click(within(dialog).getByLabelText("Writing direction"));
    await userEvent.click(await screen.findByRole("option", { name: /Right to left/ }));
    await userEvent.type(within(dialog).getByLabelText("Reason (kept with the record)"), "Pakistan");
    await userEvent.click(within(dialog).getByRole("button", { name: "Propose" }));
    await waitFor(() => {
      expect(put).toHaveBeenCalledWith("/admin/languages/ur", { name: "Urdu", native: "اردو", direction: "rtl", enabled: false, texts: {}, reason: "Pakistan" });
    });
  });
});
