import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { ago, attention, type FeedsView, named, PriceFeedsPage } from "./PriceFeeds";

const AT = Date.UTC(2026, 11, 4, 12, 0, 0);
const VIEW: FeedsView = {
  providers: ["twelve_data", "oanda"],
  main: "twelve_data",
  backup: "oanda",
  limits: { failover_ms: 10000, recover_ms: 30000, divergence_bp: 50, divergence_updates: 3 },
  router: {
    main: "twelve_data",
    backup: "oanda",
    at: AT,
    symbols: {
      "EUR/USD": { active: "twelve_data", halted: false, seen: { twelve_data: AT - 1000, oanda: AT - 2000 } },
      "XAU/USD": { active: "oanda", halted: false, seen: { twelve_data: AT - 600000, oanda: AT - 1000 } },
      "GBP/USD": { active: "twelve_data", halted: true, seen: { twelve_data: AT, oanda: AT } },
    },
  },
  events: [{ symbol: "XAU/USD", kind: "failover", active: "oanda", detail: "twelve_data silent for more than 10000 ms", ts: AT - 5000 }],
};

const permissions = (list: string[]) => ({
  login: () => Promise.resolve(),
  logout: () => Promise.resolve(),
  checkAuth: () => Promise.resolve(),
  checkError: () => Promise.resolve(),
  getPermissions: () => Promise.resolve(list),
});

function renderPage(view: FeedsView, list: string[], put = vi.fn<(path: string, body: unknown) => Promise<unknown>>(() => Promise.resolve({}))) {
  const api: Api = {
    get: <T,>() => Promise.resolve(view as T),
    post: () => Promise.reject(new Error("no")),
    put: <T,>(path: string, body?: unknown) => put(path, body) as Promise<T>,
  };
  render(
    <AdminContext dataProvider={testDataProvider()} authProvider={permissions(list)}>
      <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
        <PriceFeedsPage />
      </BackOfficeContext.Provider>
    </AdminContext>,
  );
  return put;
}

describe("price feeds (rule AC24)", () => {
  it("puts halted symbols first, then those on the backup", () => {
    const router = VIEW.router;
    if (router === null) throw new Error("no router");
    expect(attention(router.symbols, "twelve_data").map(([n]) => n)).toEqual(["GBP/USD", "XAU/USD", "EUR/USD"]);
    expect(ago(AT - 1500, AT)).toBe("2 s ago");
    expect(ago(AT - 600000, AT)).toBe("10 min ago");
    expect(ago(undefined, AT)).toBe("never");
    expect(named("twelve_data silent; oanda fresh")).toBe("Twelve Data silent; OANDA fresh");
  });

  it("shows each symbol's state and the events, and proposes other providers", async () => {
    const put = renderPage(VIEW, ["staff.view", "news.desk", "settings.change"]);
    const table = await screen.findByRole("table", { name: "Symbols" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("GBP/USDHalted");
    expect(rows[2]).toHaveTextContent("XAU/USDOn backup OANDA");
    expect(screen.getByRole("table", { name: "Latest events" })).toHaveTextContent("Failover");
    const button = await screen.findByRole("button", { name: "Propose providers" });
    expect(button).toBeDisabled();
    await userEvent.click(screen.getByLabelText("Backup"));
    await userEvent.click(await screen.findByRole("option", { name: "None" }));
    await userEvent.type(screen.getByLabelText("Reason (kept with the record)"), "OANDA account closed");
    await userEvent.click(button);
    expect(put).toHaveBeenCalledWith("/admin/price-feeds", { main: "twelve_data", backup: "none", reason: "OANDA account closed" });
  });

  it("shows the risk desk the state without the form, and says when the router is off", async () => {
    renderPage({ ...VIEW, router: null, events: [] }, ["staff.view", "news.desk"]);
    expect(await screen.findByText(/price router is not running/)).toBeInTheDocument();
    expect(screen.getByText("No failover or halt yet.")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Propose providers" })).toBeNull();
    });
  });
});
