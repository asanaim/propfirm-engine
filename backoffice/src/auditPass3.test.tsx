import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import type { ReactNode } from "react";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { clawable, ReferralsPage } from "./Referrals";
import { TransfersPage } from "./Transfers";

/* Audit pass 3, D03: a payout transfer and a referral clawback each need a
second person. */

function office(gets: Record<string, unknown>, children: ReactNode) {
  const post = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}));
  const api: Api = {
    get: <T,>(path: string) => Promise.resolve((gets[path] ?? []) as T),
    post: <T,>(path: string, body?: unknown) => post(path, body) as Promise<T>,
    put: () => Promise.reject(new Error("no")),
  };
  render(
    <AdminContext dataProvider={testDataProvider()}>
      <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>{children}</BackOfficeContext.Provider>
    </AdminContext>,
  );
  return post;
}

const RECORDED = { po: "PO00000002", acc: "ACC00000002", cif: "CIF00000002", method_id: "usdt-hand", trader_amount_cents: 80_000, charge_cents: 900, net_cents: 79_100, currency: "USDT", network: "TRC20", address: "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t", tx_ref: "f00d", recorded_by: "admin-1", recorded_at: 1 };

describe("a recorded transfer waits for a second person (D03)", () => {
  it("shows who recorded it and offers only Confirm", async () => {
    const post = office({ "/staff/transfers": [RECORDED] }, <TransfersPage />);
    const confirm = await screen.findByRole("button", { name: "Confirm" });
    expect(screen.getByText("f00d")).toBeInTheDocument();
    expect(screen.getByText(/recorded by admin-1/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record" })).toBeNull();
    await userEvent.click(confirm);
    expect(post).toHaveBeenCalledWith("/staff/payouts/PO00000002/transfer/confirm", {});
  });
});

const PROPOSAL = { id: 1, ord: "ORD00000002", proposed_by: "staff-1", reason: "fraud", proposed_at: 1, amount_cents: 550, referrer_cif: "CIF00000001" };
const accrued = (ord: string) => ({ id: 1, referrer_cif: "CIF00000001", referred_cif: "CIF00000002", ord, kind: "accrued" as const, amount_cents: 550, available_at: 0, by_login: null, reason: null, ts: 0 });

describe("a clawback is proposed, then decided by someone else (D03)", () => {
  it("leaves a proposed order out of what can be proposed", () => {
    expect([...clawable([accrued("ORD1"), accrued("ORD00000002")], [PROPOSAL])]).toEqual(["ORD1"]);
  });

  it("approves only with a reason", async () => {
    const post = office({ "/staff/referrals": [accrued("ORD00000002")], "/staff/referrals/clawbacks": [PROPOSAL] }, <ReferralsPage />);
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect(approve).toBeDisabled();
    expect(screen.getByText("staff-1: fraud")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Propose clawback" })).toBeNull(); // already proposed
    await userEvent.type(screen.getByLabelText("Reason for the decision"), "checked");
    await userEvent.click(approve);
    expect(post).toHaveBeenCalledWith("/staff/referrals/ORD00000002/clawback/decision", { approve: true, reason: "checked" });
  });
});
