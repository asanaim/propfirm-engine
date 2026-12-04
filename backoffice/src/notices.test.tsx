import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { fill, noticeBody, type NoticesView, NoticesPage, problems, TradingNoticeForm } from "./Notices";

const VIEW: NoticesView = {
  channels: ["email"],
  events: {
    wallet_changed: {
      label: "Payout wallet added or changed (security email)",
      variables: { full_name: "name", action: "added or changed", time: "when", new_wallet: "wallet", previous_wallet_line: "line" },
      required: ["action", "new_wallet", "time"],
      default: { subject: "Your payout wallet was {action}", body: "Hello {full_name}, {new_wallet} {action} {time}{previous_wallet_line}" },
      sample: { full_name: "Ada Trader", action: "changed", time: "2026-11-09 14:05 UTC", new_wallet: "T9y", previous_wallet_line: "" },
    },
  },
  templates: { wallet_changed: { subject: "Your payout wallet was {action}", body: "Hello {full_name}, {new_wallet} {action} {time}{previous_wallet_line}", approved: false } },
  wrapper: { email: "{body}" },
  default_wrapper: "{body}",
  limits: { subject: 120, body: 4000, wrapper: 2000 },
};

describe("notification templates (rule AC12)", () => {
  it("fills variables and flags what the engine would refuse", () => {
    expect(fill("Hi {full_name} {x}", { full_name: "Ada" })).toBe("Hi Ada {x}");
    expect(problems("{new_wallet} {time}", ["new_wallet", "time", "action"], ["new_wallet", "action"])).toEqual(["must include {action}"]);
    expect(problems("{pw} {", ["a"], [])).toEqual(["unknown variable {pw}", "braces are only for variables"]);
  });

  it("builds a trading condition notice only from complete fields (rule AC03)", () => {
    expect(noticeBody("trading-v9", "2026-12-14 22:00", "Metal 1:25.", "risk")).toEqual({
      config_version: "trading-v9",
      effective_at: Date.UTC(2026, 11, 14, 22, 0),
      summary: "Metal 1:25.",
      reason: "risk",
    });
    expect(noticeBody("trading-v9", "14/12/2026", "Metal 1:25.", "risk")).toBeNull();
    expect(noticeBody("trading-v9", "2026-12-14 22:00", " ", "risk")).toEqual({
      config_version: "trading-v9",
      effective_at: Date.UTC(2026, 11, 14, 22, 0),
      summary: "",
      reason: "risk",
    });
    expect(noticeBody("trading-v9", "2026-12-14 22:00", "", " ")).toBeNull();
  });

  it("fills in the file's version and shows what changes (rule AC03)", async () => {
    const due = { config_version: "trading-v9", in_force: "trading-v8", changes: ["Leverage 1:100 becomes 1:30: EUR/USD"] };
    const api: Api = {
      get: <T,>() => Promise.resolve(due as T),
      post: () => Promise.reject(new Error("no")),
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <TradingNoticeForm />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText(/Leverage 1:100 becomes 1:30: EUR\/USD/)).toBeInTheDocument();
    expect(screen.getByLabelText("Trading config version")).toHaveValue("trading-v9");
  });

  it("says when the changes cannot be computed and names notices that never applied", async () => {
    const due = { config_version: "trading-v9", in_force: null, changes: null, unbound: ["trading-v7"] };
    const api: Api = {
      get: <T,>() => Promise.resolve(due as T),
      post: () => Promise.reject(new Error("no")),
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <TradingNoticeForm />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText(/published no trading conditions/)).toBeInTheDocument();
    expect(screen.getByText(/never applied: trading-v7/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Propose notice" })).toBeDisabled();
  });

  it("previews with sample values and proposes new wording with a reason", async () => {
    const put = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
    const api: Api = {
      get: <T,>() => Promise.resolve(VIEW as T),
      post: () => Promise.reject(new Error("no")),
      put: <T,>(path: string, body?: unknown) => put(path, body) as Promise<T>,
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <NoticesPage />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByText("Built-in wording")).toBeInTheDocument();
    expect(screen.getByText("Your payout wallet was changed")).toBeInTheDocument();
    const subject = screen.getByLabelText("Subject");
    await userEvent.clear(subject);
    await userEvent.type(subject, "Security: wallet {{action}");
    await userEvent.type(screen.getAllByLabelText("Reason (kept with the record)")[1] as HTMLElement, "clearer subject");
    const propose = screen.getAllByRole("button", { name: "Propose" })[1];
    if (propose === undefined) throw new Error("no propose button");
    await userEvent.click(propose);
    expect(put).toHaveBeenCalledWith("/admin/notices/wallet_changed", {
      subject: "Security: wallet {action}",
      body: VIEW.templates.wallet_changed?.body,
      reason: "clearer subject",
    });
  });

  it("will not propose a body without a required variable", async () => {
    const api: Api = { get: <T,>() => Promise.resolve(VIEW as T), post: () => Promise.reject(new Error("no")), put: () => Promise.reject(new Error("no")) };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <NoticesPage />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    const body = await screen.findByLabelText("Body");
    await userEvent.clear(body);
    await userEvent.type(body, "Hello");
    expect(screen.getByText(/must include \{new_wallet\}/)).toBeInTheDocument();
  });
});
