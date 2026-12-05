import { fireEvent, screen, within } from "@testing-library/react";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { isCurrent, isGroup, NAV } from "./NavMenu";

const OPEN = { maintenance: false, registration_open: true, registering: true, selling: true, payouts_delayed: false, payouts_delayed_since: null, trading_notices: [] };

describe("the grouped menu", () => {
  it("has five places after sign in and every page in one of them", () => {
    expect(NAV.map((e) => e.label)).toEqual(["Overview", "Trading", "Payments", "Insights", "Support"]);
    const hrefs = NAV.flatMap((e) => (isGroup(e) ? e.items.map((i) => i.href) : [e.href]));
    for (const page of ["/", "/accounts", "/shop", "/funded", "/payouts", "/certificates", "/leaderboard", "/news", "/analysis", "/tools", "/billing", "/support"]) {
      expect(hrefs).toContain(page);
    }
    expect(new Set(hrefs).size).toBe(hrefs.length);
  });

  it("marks an account's pages as Accounts, and only the overview as Overview", () => {
    expect(isCurrent("/accounts", "/accounts/ACC1/history")).toBe(true);
    expect(isCurrent("/", "/accounts")).toBe(false);
    expect(isCurrent("/news", "/newsletter")).toBe(false);
  });

  it("opens a group, shows where the trader is, and closes on Escape", async () => {
    window.matchMedia = vi.fn(() => ({ matches: false }) as MediaQueryList);
    window.history.pushState({}, "", "/payouts");
    const { Layout } = await import("./Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), fakeFetch([["GET", "/site/status", 200, OPEN], ["GET", "/site", 200, {}]]));
    const nav = screen.getByRole("navigation", { name: "Main" });
    const payments = within(nav).getByRole("button", { name: "Payments" });
    expect(payments).toHaveAttribute("data-current", "true");
    expect(payments).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).queryByRole("link", { name: "Billing" })).toBeNull(); // closed lists are hidden
    fireEvent.click(payments);
    expect(payments).toHaveAttribute("aria-expanded", "true");
    expect(within(nav).getByRole("link", { name: "Payouts" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Billing" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(payments).toHaveAttribute("aria-expanded", "false");
    expect(payments).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Account" }));
    expect(screen.getByRole("link", { name: "Security" })).toHaveAttribute("href", "/security");
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    window.history.pushState({}, "", "/");
  });
});
