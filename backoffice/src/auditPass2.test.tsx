/** Regressions from the second external audit pass (Dec 2026), Office:
D01 the payout record, D02 coupon max uses, D03 step-up from any screen,
D06 formulas in the subscriber CSV, D07 negative dollars, D11 a one-day
reconciliation, D12 one request at a time, D14 the secret form. */
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import type { ReactNode } from "react";
import { AdminContext, ResourceContextProvider, TestMemoryRouter, testDataProvider } from "react-admin";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { StepUpRequired, createApi, type Api } from "./api";
import { BackOfficeContext } from "./context";
import { maxUsesValid, newCode } from "./Coupons";
import { NewsletterPage } from "./Newsletter";
import { SecretForm, type Method } from "./PaymentMethods";
import { ReconciliationPage } from "./Reconciliation";
import { approvalCount, approvers, PayoutShow } from "./resources/payouts";
import { ScalingPage, usd } from "./Scaling";
import { StepUpPrompt } from "./StepUpPrompt";
import { toCsv } from "./Subscribers";

function wrap(ui: ReactNode, api: Api) {
  return render(
    <AdminContext dataProvider={testDataProvider()}>
      <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>{ui}</BackOfficeContext.Provider>
    </AdminContext>,
  );
}

const api = (over: Partial<Api> = {}): Api =>
  ({ get: <T,>() => Promise.resolve([] as T), post: () => Promise.resolve({}), put: () => Promise.resolve({}), ...over }) as Api;

describe("D01: the payout record", () => {
  const record = {
    id: "PO00000001", po: "PO00000001", acc: "ACC00000001", cif: "CIF00000001", status: "debited",
    trader_amount_cents: 10_000, debit_cents: 12_500, approvals: 2, requested_at: 1, wallet: { network: "TRC20", address: "T1" },
    history: [
      { kind: "requested", ts: 1, detail: {} },
      { kind: "approved", ts: 2, detail: { by: "staff-1", as: "pass" } },
      { kind: "approved", ts: 3, detail: { by: "admin-1", as: "authorise" } },
    ],
  };

  it("reads approvals as the API's count and the approvers from the history", () => {
    expect(approvalCount(record)).toBe(2);
    expect(approvalCount({ id: 1 })).toBe(0);
    expect(approvers(record)).toEqual(["staff-1", "admin-1"]);
    expect(approvers({ id: 1, approvals: 1 })).toEqual([]);
  });

  it("renders the record (a number of approvals never crashes it)", async () => {
    render(
      <TestMemoryRouter initialEntries={["/payouts/PO00000001/show"]}>
        <AdminContext dataProvider={testDataProvider({ getOne: () => Promise.resolve({ data: record }) } as never)}>
          <BackOfficeContext.Provider value={{ api: api(), manager: {} as UserManager }}>
            <ResourceContextProvider value="payouts">
              <Routes>
                <Route path="/payouts/:id/show" element={<PayoutShow />} />
              </Routes>
            </ResourceContextProvider>
          </BackOfficeContext.Provider>
        </AdminContext>
      </TestMemoryRouter>,
    );
    expect(await screen.findByText("staff-1, admin-1")).toBeInTheDocument();
    expect(screen.getByText("ACC00000001")).toBeInTheDocument();
  });
});

describe("D02: coupon max uses", () => {
  it("refuses anything but plain whole numbers, never sending no cap by mistake", () => {
    for (const ok of ["", "1", " 250 ", "1000000"]) expect(maxUsesValid(ok)).toBe(true);
    for (const bad of ["1,000", "10.5", "0", "-3", "1e3", "abc", "1000001"]) expect(maxUsesValid(bad)).toBe(false);
    expect(newCode("PROMO10", "10", "", "1000", "r")).toMatchObject({ max_uses: 1000 });
    expect(newCode("PROMO10", "10", "", "", "r")).not.toHaveProperty("max_uses");
  });
});

describe("D03: a step-up asked on any screen", () => {
  it("offers the second factor when a screen's own request is refused for it", async () => {
    const fetcher = vi.fn(() =>
      Promise.resolve(new Response(JSON.stringify({ detail: { code: "reauth_required", message: "confirm with your second factor (within 5 minutes)" } }), {
        status: 401,
        headers: { "WWW-Authenticate": 'Bearer error="insufficient_user_authentication", max_age=300' },
      })),
    );
    const real = createApi("/api", () => Promise.resolve("t"), fetcher);
    const steps = [{ scl: "SCL00000001", acc: "ACC00000001", step: 1, add_cents: 250_000, status: "proposed", proposed_at: 1, decided_by: null, measures: { checks: [] } }];
    const signinRedirect = vi.fn(() => Promise.resolve());
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api: { ...real, get: <T,>() => Promise.resolve(steps as T) }, manager: { signinRedirect } as unknown as UserManager }}>
          <ScalingPage />
          <StepUpPrompt />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Approve and add" }));
    await userEvent.click(await screen.findByRole("button", { name: "Confirm it is you" }));
    expect(signinRedirect).toHaveBeenCalledWith(expect.objectContaining({ max_age: 0 }));
  });

  it("stays quiet for a refusal that is not a step-up", async () => {
    render(
      <BackOfficeContext.Provider value={{ api: api(), manager: {} as UserManager }}>
        <StepUpPrompt />
      </BackOfficeContext.Provider>,
    );
    new StepUpRequired("x", "y"); // made but never thrown by the API: not announced
    await new Promise((r) => setTimeout(r, 10));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("D06: the subscriber CSV", () => {
  it("neutralises formulas and quotes a carriage return", () => {
    const row = { status: "confirmed", subscribed_at: 1, source: "footer", wording: "w", wording_version: "0", confirmed_at: 2, unsubscribed_at: null };
    const csv = toCsv([
      { ...row, email: "=1+1@example.com", country: "+BD" },
      { ...row, email: "a@example.com", country: "x\ry" },
    ] as never).split("\n");
    expect(csv[1]).toBe("'=1+1@example.com,1,2,footer,0,'+BD");
    expect(csv[2]).toBe('a@example.com,1,2,footer,0,"x\ry"');
  });
});

describe("D07: dollars", () => {
  it("puts the minus first and is exact", () => {
    expect(usd(-12345)).toBe("-$123.45");
    expect(usd(123_456_789)).toBe("$1,234,567.89");
    expect(usd(-5)).toBe("-$0.05");
    expect(usd(0)).toBe("$0.00");
    expect(usd(9_007_199_254_740_991)).toBe("$90,071,992,547,409.91");
  });
});

describe("D11: a one-day reconciliation", () => {
  it.each([["2026-11-20", true], ["2026-11-21", true], ["2026-11-19", false]])("to %s: enabled %s", async (to, enabled) => {
    wrap(<ReconciliationPage />, api());
    await userEvent.type(screen.getByLabelText("Provider"), "nowpayments");
    fireEvent.change(screen.getByLabelText("From (UTC)"), { target: { value: "2026-11-20" } });
    fireEvent.change(screen.getByLabelText("To, included (UTC)"), { target: { value: to } });
    await userEvent.upload(screen.getByLabelText("Statement file"), new File(["a"], "s.csv", { type: "text/csv" }));
    const button = await screen.findByRole("button", { name: "Reconcile" });
    if (enabled) expect(button).toBeEnabled();
    else expect(button).toBeDisabled();
  });
});

describe("D12: one request at a time", () => {
  it("a double click on Propose sends one campaign", async () => {
    let release = () => {};
    const post = vi.fn(() => new Promise((ok) => { release = () => { ok({}); }; }));
    wrap(<NewsletterPage />, api({ post: post as Api["post"] }));
    await userEvent.click(await screen.findByRole("button", { name: "New campaign" }));
    await userEvent.type(screen.getByLabelText("Subject"), "Market week");
    await userEvent.type(screen.getByLabelText("Text"), "A long enough body for the campaign.");
    const propose = screen.getByRole("button", { name: "Propose" });
    fireEvent.click(propose);
    fireEvent.click(propose);
    release();
    await new Promise((r) => setTimeout(r, 10));
    expect(post).toHaveBeenCalledTimes(1);
  });
});

describe("D14: the secret form", () => {
  const card = (id: string): Method => ({
    method_id: id, kind: "payment", name: id, adapter: "manual", enabled: true, min_cents: 1_000, max_cents: 0,
    fixed_charge_cents: 0, percent_charge: "0", instructions: "", user_fields: [], secrets: [],
  });

  it("seals for the method attached after the form was shown, never an empty one", async () => {
    const put = vi.fn(() => Promise.resolve({}));
    const ui = (methods: Method[]) => (
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api: api({ put: put as Api["put"] }), manager: {} as UserManager }}>
          <SecretForm methods={methods} />
        </BackOfficeContext.Provider>
      </AdminContext>
    );
    const { rerender } = render(ui([]));
    expect(screen.queryByRole("button", { name: "Seal and propose" })).toBeNull(); // no method yet
    rerender(ui([card("usdt-hand")])); // the first method attached
    await userEvent.type(screen.getByLabelText("Value"), "k3y");
    await userEvent.type(screen.getByLabelText("Reason (kept with the record)"), "first key");
    await userEvent.click(screen.getByRole("button", { name: "Seal and propose" }));
    expect(put).toHaveBeenCalledWith("/admin/payment-methods/usdt-hand/secrets/api_key", { value: "k3y", reason: "first key" });
  });
});
