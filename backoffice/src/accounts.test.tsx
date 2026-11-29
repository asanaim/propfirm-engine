import { render, screen } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { accountQuery, type AccountRow, AccountsPage } from "./Accounts";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";

const ROW: AccountRow = {
  acc: "ACC00000001",
  cif: "CIF00000001",
  ord: "ORD00000001",
  product_id: "lite",
  size_cents: 1_000_000,
  stage: "s1",
  status: "active",
  balance_cents: 1_041_250,
  equity_cents: 1_040_000,
  trading_days: 3,
  created_at: 1_793_491_200_000,
};

describe("trading accounts", () => {
  it("builds the query from the filters, ignoring a reference that is not one", () => {
    expect(accountQuery("", "", "")).toBe("/staff/accounts");
    expect(accountQuery("funded", "breached", " cif0000 ")).toBe("/staff/accounts?stage=funded&status=breached&q=CIF0000");
    expect(accountQuery("", "", "x%")).toBe("/staff/accounts");
  });

  it("lists each account with its owner and live state", async () => {
    const api: Api = { get: <T,>() => Promise.resolve({ total: 1, capped: false, accounts: [ROW] } as T), post: () => Promise.reject(new Error("no")), put: () => Promise.reject(new Error("no")) };
    render(
      <MemoryRouter>
        <AdminContext dataProvider={testDataProvider()}>
          <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
            <AccountsPage />
          </BackOfficeContext.Provider>
        </AdminContext>
      </MemoryRouter>,
    );
    expect(await screen.findByText("ACC00000001")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "CIF00000001" })).toHaveAttribute("href", "/traders?cif=CIF00000001");
    expect(screen.getByText("Lite $10,000, Stage 1")).toBeInTheDocument();
    expect(screen.getByText("10,412.50 USD")).toBeInTheDocument();
  });
});
