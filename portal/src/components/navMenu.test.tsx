import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, screen, within } from "@testing-library/react";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { isCurrent, isGroup, NAV, navFor } from "./NavMenu";

const OPEN = { maintenance: false, registration_open: true, registering: true, selling: true, payouts_delayed: false, payouts_delayed_since: null, trading_notices: [] };

describe("the grouped menu", () => {
  it("has five places after sign in and every page in one of them", () => {
    expect(NAV.map((e) => e.label)).toEqual(["Overview", "Trading", "Payments", "Insights", "Support"]);
    const hrefs = NAV.flatMap((e) => (isGroup(e) ? e.items.map((i) => i.href) : [e.href]));
    for (const page of ["/", "/accounts", "/shop", "/funded", "/payouts", "/documents", "/leaderboard", "/news", "/analysis", "/tools", "/billing", "/partner", "/support"]) {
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

  it("shows the partner area only while the program is open to the trader (D-15.82)", async () => {
    const hrefs = (entries: typeof NAV) => entries.flatMap((e) => (isGroup(e) ? e.items.map((i) => i.href) : [e.href]));
    expect(hrefs(navFor(true))).toContain("/partner");
    expect(hrefs(navFor(false))).not.toContain("/partner");
    expect(hrefs(navFor(false))).toContain("/billing");
    window.matchMedia = vi.fn(() => ({ matches: false }) as MediaQueryList);
    const { Layout } = await import("./Layout");
    const site: [string, string, number, unknown][] = [["GET", "/site/status", 200, OPEN], ["GET", "/site", 200, {}]];
    const open = renderWith(<Layout>x</Layout>, fakeAuth(), fakeFetch([...site, ["GET", "/me/referrals/open", 200, { on: true }]]));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("button", { name: "Payments" }));
    expect(await screen.findByRole("link", { name: "Partner area" })).toHaveAttribute("href", "/partner");
    open.unmount();
    renderWith(<Layout>x</Layout>, fakeAuth(), fakeFetch([...site, ["GET", "/me/referrals/open", 200, { on: false }]]));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("button", { name: "Payments" }));
    expect(await screen.findByRole("link", { name: "Billing" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Partner area" })).toBeNull();
  });

  it("numbers the menu and an opened list for the staggered entrance", async () => {
    window.matchMedia = vi.fn(() => ({ matches: false }) as MediaQueryList);
    window.history.pushState({}, "", "/");
    const { Layout } = await import("./Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), fakeFetch([["GET", "/site/status", 200, OPEN], ["GET", "/site", 200, {}]]));
    const nav = screen.getByRole("navigation", { name: "Main" });
    const top = Array.from(nav.querySelectorAll(":scope > ul > li"));
    expect(top.map((li) => (li as HTMLElement).style.getPropertyValue("--i"))).toEqual(["0", "1", "2", "3", "4"]);
    fireEvent.click(within(nav).getByRole("button", { name: "Insights" }));
    const rows = Array.from(nav.querySelectorAll(".dropdown-list > li"));
    expect(rows.map((li) => (li as HTMLElement).style.getPropertyValue("--i"))).toEqual(["0", "1", "2", "3"]);
    fireEvent.click(screen.getByRole("button", { name: "Account" }));
    const account = Array.from(document.querySelectorAll(".account-menu .dropdown-list > li"));
    expect(account.map((li) => (li as HTMLElement).style.getPropertyValue("--i"))).toEqual(["0", "1", "2", "3"]); // profile, security, menu place (D-15.90), sign out
  });
});

describe("the menu's motion in the style sheet", () => {
  const css = readFileSync(resolve(__dirname, "../styles/portal.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

  it("staggers the menu items and an opened list's rows by their number", () => {
    expect(css).toMatch(/\.topbar nav > ul > li \{[^}]*animation: nav-rise[^}]*animation-delay: calc\(var\(--i, 0\)/);
    expect(css).toMatch(/\.dropdown-list \{[^}]*animation: list-open/);
    expect(css).toMatch(/\.dropdown-list > li \{[^}]*animation: row-in[^}]*var\(--i, 0\)/);
    for (const name of ["nav-rise", "list-open", "row-in"]) expect(css).toContain(`@keyframes ${name}`);
  });

  it("stops every animation when the reader asks for reduced motion", () => {
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{\s*\* \{[^}]*animation: none !important/);
  });
});
