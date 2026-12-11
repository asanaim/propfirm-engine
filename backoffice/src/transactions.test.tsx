import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider, type AuthProvider } from "react-admin";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { screensFor } from "./screens";
import { ReportsPage, dayMs, refPath, txParams, typeLabel, type EmailRow, type TxLog } from "./Transactions";

const LOG: TxLog = {
  rows: [
    { ref: "PO00000003", type: "payout", cif: "CIF00000001", acc: "ACC00000001", amount_cents: 25_050, direction: "out", status: "paid", remark: "", at: Date.UTC(2026, 10, 10), settled_at: Date.UTC(2026, 10, 11) },
    { ref: "ORD00000001", type: "purchase", cif: "CIF00000001", acc: "ACC00000001", amount_cents: 9_900, direction: "in", status: "provisioned", remark: "LITE_10K", at: Date.UTC(2026, 10, 1), settled_at: Date.UTC(2026, 10, 1) },
  ],
  totals: { count: 2, in_cents: 9_900, out_cents: 25_050 },
};
const EMAILS: EmailRow[] = [{ ntf: "NTF00000001", cif: "CIF00000001", kind: "wallet_changed", subject: "Your payout wallet was added", created_at: Date.UTC(2026, 10, 9), delivery: "sent" }];

function mount(asked: string[], permissions: string[], exported: string[] = [], at = "/transactions", log: TxLog = LOG) {
  const api: Api = {
    get: <T,>(path: string) => {
      asked.push(path);
      return Promise.resolve((path.startsWith("/staff/reports/emails") ? EMAILS : log) as T);
    },
    post: () => Promise.reject(new Error("read only")),
    put: () => Promise.reject(new Error("read only")),
    text: (path: string) => {
      exported.push(path);
      return Promise.resolve("ref\r\n");
    },
  };
  const auth: AuthProvider = {
    login: () => Promise.resolve(),
    logout: () => Promise.resolve(),
    checkAuth: () => Promise.resolve(),
    checkError: () => Promise.resolve(),
    getPermissions: () => Promise.resolve(permissions),
  };
  render(
    <MemoryRouter initialEntries={[at]}>
      <AdminContext dataProvider={testDataProvider()} authProvider={auth}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <ReportsPage />
        </BackOfficeContext.Provider>
      </AdminContext>
    </MemoryRouter>,
  );
}

describe("the transaction log (rule AC20)", () => {
  it("shows the rows, signed amounts and settled totals", async () => {
    const asked: string[] = [];
    mount(asked, ["staff.view"]);
    expect(await screen.findByText("PO00000003")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "transactions" });
    expect(within(table).getByText("-250.50 USD")).toBeInTheDocument();
    expect(within(table).getByText("+99.00 USD")).toBeInTheDocument();
    expect(screen.getByText("Out (settled): 250.50 USD")).toBeInTheDocument();
    expect(asked[0]).toBe("/staff/reports/transactions?limit=200");
  });

  it("shows a chargeback's rows under one reference, linked to the disputes screen (D-15.37)", async () => {
    const at = Date.UTC(2026, 11, 1);
    const both = { cif: "CIF00000002", acc: "ACC00000002", status: "won", at, settled_at: at };
    const log: TxLog = {
      rows: [
        { ...both, ref: "CBK00000001", type: "chargeback_won", amount_cents: 9_900, direction: "in", remark: "ORD00000002 case d-42 won", at: at + 1 },
        { ...both, ref: "CBK00000001", type: "chargeback_fee", amount_cents: 1_500, direction: "out", remark: "ORD00000002 case d-42 processor fee" },
        { ...both, ref: "CBK00000001", type: "chargeback", amount_cents: 9_900, direction: "out", remark: "ORD00000002 case d-42 fraud" },
        { ref: "RFD00000001", type: "refund", cif: "CIF00000001", acc: "ACC00000001", amount_cents: 500, direction: "out", status: "rejected", remark: "ORD00000001 twice", at, settled_at: null },
      ],
      totals: { count: 4, in_cents: 9_900, out_cents: 11_400 },
    };
    mount([], ["staff.view"], [], "/transactions", log);
    const table = await screen.findByRole("table", { name: "transactions" });
    expect(within(table).getByText("chargeback fee")).toBeInTheDocument();
    const links = within(table).getAllByRole("link", { name: "CBK00000001" });
    expect(links).toHaveLength(3);
    expect(links[0]).toHaveAttribute("href", "/disputes");
    expect(within(table).getByRole("link", { name: "RFD00000001" })).toHaveAttribute("href", "/disputes");
    expect(within(table).getByText("-15.00 USD")).toBeInTheDocument();
    expect(screen.getByText("Out (settled): 114.00 USD")).toBeInTheDocument();
  });

  it("exports the filtered log for staff with full view", async () => {
    const asked: string[] = [];
    const exported: string[] = [];
    URL.createObjectURL = () => "blob:x";
    URL.revokeObjectURL = () => undefined;
    mount(asked, ["staff.view"], exported);
    await screen.findByText("PO00000003");
    await userEvent.type(screen.getByLabelText("Remark"), "lite");
    await waitFor(() => {
      expect(asked).toContain("/staff/reports/transactions?remark=lite&limit=200");
    });
    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    expect(exported).toEqual(["/staff/reports/transactions/export?remark=lite"]);
  });

  it("offers no export to an apprentice", async () => {
    mount([], ["staff.view_masked"]);
    await screen.findByText("PO00000003");
    expect(screen.queryByRole("button", { name: "Export CSV" })).toBeNull();
  });

  it("lists emails with their delivery", async () => {
    const asked: string[] = [];
    mount(asked, ["staff.view"]);
    await screen.findByText("PO00000003");
    await userEvent.click(screen.getByRole("tab", { name: "Email log" }));
    expect(await screen.findByText("Your payout wallet was added")).toBeInTheDocument();
    expect(asked).toContain("/staff/reports/emails?limit=200");
  });
});

describe("transaction filters", () => {
  it("turns dates into UTC bounds with the last day included", () => {
    expect(dayMs("2026-11-12")).toBe(Date.UTC(2026, 10, 12));
    expect(dayMs("12/11/2026")).toBeNull();
    const p = new URLSearchParams(txParams({ type: "payout", status: "paid", cif: " cif00000001 ", remark: "x", from: "2026-11-01", to: "2026-11-01", ref: "", amount: "" }));
    expect(Object.fromEntries(p)).toEqual({ type: "payout", status: "paid", cif: "CIF00000001", since: String(Date.UTC(2026, 10, 1)), until: String(Date.UTC(2026, 10, 2)) });
  });

  it("narrows to one reference and to an exact amount in cents (rule AC06)", () => {
    const blank = { type: "", status: "", cif: "", remark: "", from: "", to: "" };
    expect(Object.fromEntries(new URLSearchParams(txParams({ ...blank, ref: " ord00000007 ", amount: "$1,250.5" })))).toEqual({ ref: "ORD00000007", amount_cents: "125050" });
    expect(txParams({ ...blank, ref: "ACC00000001", amount: "12.345" })).toBe("");
  });

  it("narrows to a refund or a chargeback by its reference, and names each kind (D-15.37)", () => {
    const blank = { type: "", status: "", cif: "", remark: "", from: "", to: "", amount: "" };
    expect(txParams({ ...blank, ref: "rfd00000003" })).toBe("ref=RFD00000003");
    expect(txParams({ ...blank, ref: "CBK00000001" })).toBe("ref=CBK00000001");
    expect(txParams({ ...blank, ref: "CBK1" })).toBe("");
    expect(txParams({ ...blank, ref: "", type: "chargeback_won", status: "won" })).toBe("type=chargeback_won&status=won");
    expect(typeLabel("chargeback_fee")).toBe("chargeback fee");
    expect(refPath({ ref: "PO00000001", type: "payout" })).toBe("/payouts/PO00000001/show");
    expect(refPath({ ref: "ORD00000001", type: "purchase" })).toBeNull();
    expect(refPath({ ref: "CBK00000001", type: "chargeback_won" })).toBe("/disputes");
  });

  it("opens at the reference a link names", async () => {
    const asked: string[] = [];
    mount(asked, ["staff.view"], [], "/transactions?ref=ORD00000001");
    expect(await screen.findByLabelText("Reference")).toHaveValue("ORD00000001");
    await waitFor(() => {
      expect(asked.some((u) => u.startsWith("/staff/reports/transactions?ref=ORD00000001&limit=200"))).toBe(true);
    });
  });

  it("is offered to staff who read traders", () => {
    expect(screensFor(["staff.view"]).has("transactions")).toBe(true);
    expect(screensFor(["staff.view_masked"]).has("transactions")).toBe(true);
    expect(screensFor(["news.desk"]).has("transactions")).toBe(false);
  });
});
