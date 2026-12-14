import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import type { Me } from "../api/types";

const OPEN = { maintenance: false, registration_open: true, registering: true, selling: true, payouts_delayed: false, payouts_delayed_since: null, trading_notices: [] };
const ME: Me = {
  cif: "CIF00000001",
  email: "a@example.com",
  full_name: "Ada Trader",
  date_of_birth: "1990-01-01",
  residence_country: "DE",
  status: "registered",
  created_at: 0,
  accounts: [
    { acc: "ACC00000001", ord: "ORD00000001", product_id: "lite", rsv_id: "lite-s1-v3", size_cents: 1_000_000, stage: "s1", progression: null, onboarding: null, created_at: 1 },
    { acc: "ACC00000002", ord: "ORD00000002", product_id: "pro", rsv_id: "pro-s1-v3", size_cents: 10_000_000, stage: "s1", progression: null, onboarding: null, created_at: 2 },
  ],
  orders: [],
  progressions: [],
  onboardings: [],
};
const BELL = {
  notices: [
    { ntf: "NTF00000002", kind: "stage_passed", subject: "You passed stage 1", at: Date.UTC(2026, 11, 2), new: true },
    { ntf: "NTF00000001", kind: "purchase_paid", subject: "Payment received", at: Date.UTC(2026, 11, 1), new: false },
  ],
  unread: 1,
  seen_at: Date.UTC(2026, 11, 1, 12),
};

function site(extra: [string, string, number, unknown][] = []) {
  return fakeFetch([["GET", "/site/status", 200, OPEN], ["GET", "/site", 200, {}], ["GET", "/me/referrals/open", 200, { on: false }], ["GET", "/me", 200, ME], ...extra]);
}

beforeEach(() => {
  window.matchMedia = vi.fn(() => ({ matches: false }) as MediaQueryList);
});

describe("the menu on the left, a choice (D-15.90)", () => {
  afterEach(() => {
    window.localStorage.clear();
  });

  it("moves the menu to the left from the account menu, folds it to icons, and remembers both", async () => {
    const { Layout } = await import("./Layout");
    const first = renderWith(<Layout>x</Layout>, fakeAuth(), site([["GET", "/me/notices", 200, { notices: [], unread: 0, seen_at: 0 }]]));
    expect(document.querySelector(".side-menu")).toBeNull(); // top by default (D-15.25)
    fireEvent.click(await screen.findByRole("button", { name: "Account" }));
    fireEvent.click(screen.getByRole("button", { name: "Menu on the left" }));
    const side = document.querySelector(".side-menu") as HTMLElement;
    expect(within(side).getByRole("region", { name: "Payments" })).toBeInTheDocument();
    expect(within(side).getByRole("link", { name: "Billing" })).toHaveAttribute("href", "/billing");
    expect(document.getElementById("main-menu")).toHaveClass("beside");
    fireEvent.click(within(side).getByRole("button", { name: "Fold to icons" }));
    expect(side).toHaveClass("folded");
    expect(within(side).getByRole("link", { name: "Billing" })).toHaveAttribute("title", "Billing");
    first.unmount();
    renderWith(<Layout>x</Layout>, fakeAuth(), site([["GET", "/me/notices", 200, { notices: [], unread: 0, seen_at: 0 }]]));
    expect(await screen.findByRole("button", { name: "Show names" })).toBeInTheDocument(); // remembered
    expect(document.querySelector(".side-menu")).toHaveClass("folded");
    fireEvent.click(screen.getByRole("button", { name: "Account" }));
    fireEvent.click(screen.getByRole("button", { name: "Menu on top" }));
    expect(document.querySelector(".side-menu")).toBeNull();
  });
});

describe("the header (D-15.89)", () => {
  it("shows the new notices on the bell and marks them seen when opened", async () => {
    const fetcher = site([
      ["GET", "/me/notices", 200, BELL],
      ["POST", "/me/notices/seen", 200, { seen_at: Date.UTC(2026, 11, 3) }],
    ]);
    const { Layout } = await import("./Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), fetcher);
    const bell = await screen.findByRole("button", { name: "Notifications, 1 new" });
    fireEvent.click(bell);
    const list = document.getElementById(bell.getAttribute("aria-controls") ?? "") as HTMLElement;
    expect(within(list).getByText("You passed stage 1").closest("li")).toHaveClass("bell-new");
    expect(within(list).getByText("Payment received")).toBeInTheDocument();
    expect(within(list).getByRole("link", { name: "Choose what you are told" })).toHaveAttribute("href", "/profile");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
    });
    expect(fetcher.mock.calls.some(([url, init]) => url === "/api/me/notices/seen" && init?.method === "POST")).toBe(true);
  });

  it("switches between the trader's accounts", async () => {
    const { Layout } = await import("./Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), site([["GET", "/me/notices", 200, { notices: [], unread: 0, seen_at: 0 }]]));
    const button = await screen.findByRole("button", { name: "Switch account" });
    fireEvent.click(button);
    const links = within(document.getElementById(button.getAttribute("aria-controls") ?? "") as HTMLElement).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["/accounts/ACC00000002", "/accounts/ACC00000001", "/accounts"]); // newest first
  });

  it("puts the menu behind a button that opens and closes it", async () => {
    const { Layout } = await import("./Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), site([["GET", "/me/notices", 200, { notices: [], unread: 0, seen_at: 0 }]]));
    const toggle = await screen.findByRole("button", { name: "Menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(document.getElementById("main-menu")).not.toHaveClass("open");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById("main-menu")).toHaveClass("open");
  });
});
