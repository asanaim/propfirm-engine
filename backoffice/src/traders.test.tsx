import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { screensFor } from "./screens";
import { SEGMENTS, TradersPage, cell, listPath, signInSummary, type SignInWindow, type TraderFile, type TraderList, type TraderRow } from "./Traders";

const ADA: TraderRow = {
  cif: "CIF00000001",
  full_name: "Ada Trader",
  email: "ada@example.com",
  residence_country: "GB",
  status: "active",
  created_at: Date.UTC(2026, 10, 1, 9, 30),
  accounts: 2,
  funded: 1,
  onboarding: "approved",
  open_case: "CAS00000001",
  paid_cents: 123456,
};
const COUNTS = { all: 2, trading: 1, funded: 1, no_account: 1, kyc_pending: 0, kyc_declined: 0, open_case: 1, blocked: 0 };
const WINDOW: SignInWindow = {
  recorded: true,
  days: 7,
  since: Date.UTC(2026, 11, 3),
  sign_ins: 5,
  devices: 4,
  max_devices: 3,
  countries: 2,
  max_countries: 3,
};
const FILE: TraderFile = {
  trader: ADA,
  accounts: [{ acc: "ACC00000001", stage: "funded", size_cents: 1000000, created_at: Date.UTC(2026, 10, 2) }],
  orders: [],
  onboardings: [],
  cases: [{ cas: "CAS00000001", status: "open" }],
  payouts: [],
  notifications: [],
  events: [{ kind: "registered", ts: Date.UTC(2026, 10, 1) }],
  documents: [{ kind: "payout", ref: "PO00000001", acc: "ACC00000001", at: Date.UTC(2026, 10, 20), amount_cents: 120000, code: "PO00000001-ABCDEFGHIJKL" }],
  sign_ins: [
    { at: Date.UTC(2026, 11, 10, 8, 0), device: "a1b2c3d4", sign_in_country: "IN", place: "28.6, 77.2" },
    { at: Date.UTC(2026, 11, 10, 7, 44), device: "e5f6a7b8", sign_in_country: "BD", place: "23.8, 90.4" },
  ],
  sign_in_window: WINDOW,
};

function mount(entry: string, asked: string[]) {
  const api: Api = {
    get: <T,>(path: string) => {
      asked.push(path);
      const body: TraderList | TraderFile = path.startsWith("/staff/traders/") ? FILE : { counts: COUNTS, traders: [ADA] };
      return Promise.resolve(body as T);
    },
    post: () => Promise.reject(new Error("read only")),
    put: () => Promise.reject(new Error("read only")),
  };
  render(
    <MemoryRouter initialEntries={[entry]}>
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <TradersPage />
        </BackOfficeContext.Provider>
      </AdminContext>
    </MemoryRouter>,
  );
}

describe("the trader lists (rule AC19)", () => {
  it("shows every segment with its count, and the traders in it", async () => {
    const asked: string[] = [];
    mount("/traders", asked);
    expect(await screen.findByText("Ada Trader")).toBeInTheDocument();
    const tabs = screen.getByRole("tablist", { name: "Trader segments" });
    expect(within(tabs).getAllByRole("tab")).toHaveLength(SEGMENTS.length);
    expect(within(tabs).getByRole("tab", { name: "Open case (1)" })).toBeInTheDocument();
    expect(screen.getByText("1,234.56 USD")).toBeInTheDocument();
    expect(screen.getByText("2 (1 funded)")).toBeInTheDocument();
    expect(asked[0]).toBe("/staff/traders?segment=all&limit=200");
  });

  it("asks for the chosen segment and the typed search", async () => {
    const asked: string[] = [];
    mount("/traders", asked);
    await screen.findByText("Ada Trader");
    await userEvent.click(screen.getByRole("tab", { name: "Funded (1)" }));
    await waitFor(() => {
      expect(asked).toContain("/staff/traders?segment=funded&limit=200");
    });
    await userEvent.type(screen.getByLabelText("Search"), "ada");
    await waitFor(() => {
      expect(asked).toContain("/staff/traders?segment=funded&limit=200&q=ada");
    });
  });

  it("opens one trader's file with each section", async () => {
    const asked: string[] = [];
    mount("/traders?cif=CIF00000001", asked);
    expect(await screen.findByText("Ada Trader · CIF00000001")).toBeInTheDocument();
    expect(asked).toEqual(["/staff/traders/CIF00000001"]);
    for (const title of ["Accounts (1)", "Purchases (0)", "Cases (1)", "Emails sent (0)", "Registration events (1)", "Documents (1)"]) {
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    }
    expect(screen.getByText("10,000.00 USD")).toBeInTheDocument();
    expect(screen.getByText("Nothing bought.")).toBeInTheDocument();
    expect(screen.getByText("PO00000001-ABCDEFGHIJKL")).toBeInTheDocument(); // staff can read a check code out
    // the login history (D-15.39): newest first, the time in UTC
    const signIns = screen.getByRole("table", { name: "Sign-ins" });
    expect(screen.getByRole("heading", { name: "Sign-ins (2)" })).toBeInTheDocument();
    expect(within(signIns).getByText("2026-12-10 08:00 UTC")).toBeInTheDocument();
    expect(within(signIns).getByText("28.6, 77.2")).toBeInTheDocument();
    expect(within(signIns).getByText("a1b2c3d4")).toBeInTheDocument();
    expect(screen.getByText("Sign-ins, last 7 days: 4 devices (limit 3), 2 countries (limit 3)")).toBeInTheDocument();
  });

  it("shows a file from before login history without the section's rows", async () => {
    const asked: string[] = [];
    const older: TraderFile = { ...FILE };
    delete older.sign_ins;
    delete older.sign_in_window;
    const api: Api = {
      get: <T,>(path: string) => {
        asked.push(path);
        return Promise.resolve(older as T);
      },
      post: () => Promise.reject(new Error("read only")),
      put: () => Promise.reject(new Error("read only")),
    };
    render(
      <MemoryRouter initialEntries={["/traders?cif=CIF00000001"]}>
        <AdminContext dataProvider={testDataProvider()}>
          <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
            <TradersPage />
          </BackOfficeContext.Provider>
        </AdminContext>
      </MemoryRouter>,
    );
    expect(await screen.findByText("No sign-ins recorded.")).toBeInTheDocument();
    expect(screen.queryByText(/Sign-ins, last/)).not.toBeInTheDocument();
  });

  it("does not ask the engine for a malformed CIF", async () => {
    const asked: string[] = [];
    mount("/traders?cif=../admin", asked);
    await screen.findByText("Ada Trader");
    expect(asked.every((p) => p.startsWith("/staff/traders?"))).toBe(true);
  });
});

describe("trader list helpers", () => {
  it("sends a search only from 2 characters and at most 80", () => {
    expect(listPath("all", " a ")).toBe("/staff/traders?segment=all&limit=200");
    expect(listPath("blocked", "x".repeat(90))).toBe(`/staff/traders?segment=blocked&limit=200&q=${"x".repeat(80)}`);
  });

  it("shows cents as money and epoch fields as UTC time", () => {
    expect(cell("size_cents", 500)).toBe("5.00 USD");
    expect(cell("ts", Date.UTC(2026, 10, 12, 8, 5))).toBe("2026-11-12 08:05 UTC");
    expect(cell("kyc_attempts", 2)).toBe("2");
    expect(cell("closed_at", null)).toBe("-");
  });

  it("sums up the sharing check's window and marks it when over a limit", () => {
    expect(signInSummary(WINDOW)).toEqual({
      label: "Sign-ins, last 7 days: 4 devices (limit 3), 2 countries (limit 3)",
      over: true,
    });
    const calm = signInSummary({ ...WINDOW, devices: 1, countries: 1, days: 1 });
    expect(calm).toEqual({ label: "Sign-ins, last 1 day: 1 device (limit 3), 1 country (limit 3)", over: false });
    expect(signInSummary({ ...WINDOW, devices: 3, countries: 4 }).over).toBe(true);
    expect(signInSummary({ ...WINDOW, recorded: false })).toEqual({
      label: "Sign-ins: not recorded (sharing check off)",
      over: false,
    });
  });

  it("is offered to staff who read traders, masked or not", () => {
    expect(screensFor(["staff.view"]).has("traders")).toBe(true);
    expect(screensFor(["staff.view_masked"]).has("traders")).toBe(true);
    expect(screensFor(["news.desk"]).has("traders")).toBe(false);
  });
});
