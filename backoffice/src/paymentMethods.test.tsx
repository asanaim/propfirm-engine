import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { type Method, PaymentMethodsPage } from "./PaymentMethods";

const card = (id: string, name: string, enabled: boolean): Method => ({
  method_id: id, kind: "payment", name, adapter: "manual", enabled, min_cents: 1_000, max_cents: 0,
  fixed_charge_cents: 0, percent_charge: "0", instructions: "", user_fields: [], secrets: [],
});

describe("payment methods (rules AC13, AC29)", () => {
  it("searches the methods and edits one in a popup", async () => {
    const api: Api = {
      get: <T,>() => Promise.resolve({ adapters: ["manual"], methods: [card("bank", "Bank transfer", true), card("usdt", "USDT", false)] } as T),
      post: () => Promise.reject(new Error("no")),
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <PaymentMethodsPage />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    const table = await screen.findByRole("table", { name: "payment methods" });
    await userEvent.type(screen.getByLabelText("Search payment methods"), "usdt");
    expect(within(table).getAllByRole("row")).toHaveLength(2); // the head and USDT
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(within(table).getByRole("button", { name: "Change" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Change USDT");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await userEvent.click(screen.getByRole("button", { name: "Attach a method" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Attach a method");
  });
});
