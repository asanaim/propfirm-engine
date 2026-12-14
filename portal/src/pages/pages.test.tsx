import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StepUpRequired } from "../api/client";
import type { Product } from "../api/types";
import { Problem } from "../components/Problem";
import { captureLanding, clearLanding } from "../lib/landing";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { AccountsPage, isClosed, readHidden, tabOf } from "./AccountsPage";
import { OverviewPage } from "./OverviewPage";
import { cleanCode, percentOf, ShopPage } from "./ShopPage";

/** Tick both boxes in the order summary and confirm (D-15.79). */
async function confirmOrder(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("checkbox", { name: /I have read and agree/ }));
  await user.click(screen.getByRole("checkbox", { name: /I understand that challenge and funded accounts/ }));
  await user.click(screen.getByRole("button", { name: /^Confirm and pay/ }));
}

const LITE: Product = {
  id: "lite",
  name: "Lite",
  profit_split_percent: "80",
  code_discount_max_percent: "20",
  repeat_discount_percent: [],
  fee_refund_with_payout: null,
  sizes: [
    { size_cents: 500_000, price_cents: 2_400 },
    { size_cents: 1_000_000, price_cents: 4_400 },
  ],
  stages: [
    {
      stage: "s1",
      rsv_id: "lite-s1-v2",
      profit_target_percent: "8",
      max_loss_percent: "6",
      max_loss_kind: "static",
      daily_loss_percent: "3",
      min_trading_days: 3,
      consistency_percent: null,
      consistency_at_pass: false,
      target_basis: "closed_balance",
      flat_to_pass: true,
      tie_rule: "breach_wins",
      news_restricted: true,
    },
  ],
};

const ME = {
  cif: "CIF00000001",
  email: "u1@example.com",
  full_name: "Ada Trader",
  date_of_birth: "1990-05-17",
  residence_country: "DE",
  status: "registered",
  created_at: 0,
  accounts: [],
  orders: [],
  progressions: [],
  onboardings: [],
};

it("registers a new customer with the profile form", async () => {
  const fetcher = fakeFetch([
    ["GET", "/me", 404, { detail: "not registered: POST /me first" }],
    ["POST", "/me", 201, ME],
  ]);
  renderWith(<OverviewPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Full name"), "  Ada Trader ");
  await user.type(screen.getByLabelText("Date of birth"), "1990-05-17");
  await user.selectOptions(screen.getByLabelText("Country of residence"), "DE");
  await user.click(screen.getByRole("button", { name: "Create profile" }));
  await waitFor(() => {
    expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true);
  });
  const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
  expect(JSON.parse(post?.[1]?.body as string)).toEqual({
    full_name: "Ada Trader",
    date_of_birth: "1990-05-17",
    residence_country: "DE",
  });
});

it("explains an age refusal", async () => {
  const fetcher = fakeFetch([
    ["GET", "/me", 404, { detail: "not registered" }],
    ["POST", "/me", 403, { detail: { code: "refused", message: "registration refused: age:17<18" } }],
  ]);
  renderWith(<OverviewPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Full name"), "Young Trader");
  await user.type(screen.getByLabelText("Date of birth"), "2010-01-01");
  await user.selectOptions(screen.getByLabelText("Country of residence"), "DE");
  await user.click(screen.getByRole("button", { name: "Create profile" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("at least 18 years old");
});

it("shows the catalogue to anyone and asks a visitor to sign in to buy", async () => {
  const auth = fakeAuth({ status: "anonymous", session: null });
  renderWith(<ShopPage />, auth, fakeFetch([["GET", "/catalogue", 200, [LITE]]]));
  expect(await screen.findByRole("heading", { name: "Lite" })).toBeInTheDocument();
  expect(screen.getByText("80 % profit split")).toBeInTheDocument();
  expect(screen.getByText("Profit target").nextSibling).toHaveTextContent("8 %");
  const user = userEvent.setup();
  await user.click(screen.getByRole("radio", { name: "$10K" }));
  await user.click(screen.getByRole("button", { name: "Buy $10K for $44.00" }));
  expect(auth.signIn).toHaveBeenCalledWith("/shop");
});

it("prices add-ons on the list price and sends them with the order", async () => {
  const addons = [
    { id: "split90", price_percent: "20" },
    { id: "swing", price_percent: "15" },
  ];
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [{ ...LITE, addons }]],
    ["GET", "/me", 200, ME],
    ["GET", "/me/retakes", 200, []],
    ["POST", "/orders", 201, { ord: "ORD00000003", product_id: "lite", size_cents: 500_000, list_price_cents: 2_400, discount_kind: "none", discount_percent: "0", discount_code: null, price_cents: 2_760, rsv_id: "lite-s1-v3-swing", status: "pending", acc: null, failure: null, created_at: 0, paid_at: null, pay_url: "/dev/payments/ORD00000003/complete" }],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("checkbox", { name: /Swing: hold over news and weekends/ }));
  // $24 + 15 %
  await user.click(await screen.findByRole("button", { name: "Buy $5K for $27.60" }));
  await confirmOrder(user);
  const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
  expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 500_000, addons: ["swing"], consent: true });
  expect(percentOf(5_500, "12.5")).toBe(687);
});

it("sends where the visit came from with the order and the trial (D-15.52)", async () => {
  clearLanding();
  captureLanding("?utm_source=newsletter&utm_medium=email&utm_campaign=dec", "", [window.location.hostname]);
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [LITE]],
    ["GET", "/trial", 200, { on: true, product_id: "lite", size_cents: 1_000_000, days: 14 }],
    ["GET", "/me", 200, ME],
    ["GET", "/me/retakes", 200, []],
    ["POST", "/orders", 201, { ord: "ORD00000005", product_id: "lite", size_cents: 500_000, list_price_cents: 2_400, discount_kind: "none", discount_percent: "0", discount_code: null, price_cents: 2_400, rsv_id: "lite-s1-v2", status: "pending", acc: null, failure: null, created_at: 0, paid_at: null, pay_url: "/dev/payments/ORD00000005/complete" }],
    ["POST", "/me/trial", 201, { ord: "ORD00000006", acc: "ACC00000006", trial: true, price_cents: 0 }],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  const landing = { source: "newsletter", medium: "email", campaign: "dec" };
  await user.click(await screen.findByRole("button", { name: "Start free trial" }));
  await screen.findByRole("button", { name: "Open your trial" });
  const trial = fetcher.mock.calls.find(([url]) => url === "/api/me/trial");
  expect(JSON.parse(trial?.[1]?.body as string)).toEqual({ landing });
  await user.click(await screen.findByRole("button", { name: "Buy $5K for $24.00" }));
  await confirmOrder(user);
  const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
  expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 500_000, landing, consent: true });
  clearLanding();
});

it("starts the free trial", async () => {
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [LITE]],
    ["GET", "/trial", 200, { on: true, product_id: "lite", size_cents: 1_000_000, days: 14 }],
    ["GET", "/me", 200, ME],
    ["GET", "/me/retakes", 200, []],
    ["POST", "/me/trial", 201, { ord: "ORD00000004", acc: "ACC00000004", trial: true, price_cents: 0 }],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  expect(await screen.findByText(/stage 1 rules, 14 days\. Free, one per trader/)).toBeInTheDocument();
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Start free trial" }));
  expect(await screen.findByRole("button", { name: "Open your trial" })).toBeInTheDocument();
  expect(fetcher.mock.calls.some(([url, init]) => url === "/api/me/trial" && init?.method === "POST")).toBe(true);
});

it("offers the retake price after a breach", async () => {
  const offer = { of_ord: "ORD00000001", product_id: "lite", size_cents: 1_000_000, list_price_cents: 4_400, discount_percent: "10", price_cents: 3_960 };
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [{ ...LITE, retake_discount_percent: "10" }]],
    ["GET", "/me", 200, ME],
    ["GET", "/me/retakes", 200, [offer]],
    [
      "POST",
      "/orders",
      201,
      { ...offer, ord: "ORD00000002", discount_kind: "retake", discount_code: null, rsv_id: "lite-s1-v3", status: "pending", acc: null, failure: null, created_at: 0, paid_at: null, pay_url: "/dev/payments/ORD00000002/complete" },
    ],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  expect(await screen.findByText(/one retake of the same size at 10 % off/)).toBeInTheDocument();
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Retake for $39.60" }));
  await confirmOrder(user);
  const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
  expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 1_000_000, consent: true });
  expect(await screen.findByText("Order ORD00000002")).toBeInTheDocument();
});

it("places an order and completes a sandbox payment", async () => {
  const placed = {
    ord: "ORD00000001",
    product_id: "lite",
    size_cents: 500_000,
    list_price_cents: 2_400,
    discount_kind: null,
    discount_percent: null,
    discount_code: null,
    price_cents: 2_400,
    rsv_id: "lite-s1-v2",
    status: "pending",
    acc: null,
    failure: null,
    created_at: 0,
    paid_at: null,
    pay_url: "/dev/payments/ORD00000001/complete",
  };
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [LITE]],
    ["GET", "/me", 200, ME],
    ["POST", "/orders", 201, placed],
    ["POST", "/dev/payments/ORD00000001/complete", 200, { ...placed, status: "paid" }],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Buy $5K for $24.00" }));
  await confirmOrder(user);
  const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
  expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 500_000, consent: true });
  await user.click(await screen.findByRole("button", { name: "Complete payment (sandbox)" }));
  expect(await screen.findByText(/Payment received/)).toBeInTheDocument();
});

it("lists accounts and orders", async () => {
  const me = {
    ...ME,
    accounts: [
      {
        acc: "ACC00000001",
        ord: "ORD00000001",
        product_id: "lite",
        rsv_id: "lite-s1-v2",
        size_cents: 1_000_000,
        stage: "s1",
        progression: null,
        onboarding: null,
        created_at: 1_793_000_000_000,
      },
    ],
  };
  renderWith(<AccountsPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, me]]));
  const row = (await screen.findByRole("rowheader", { name: "ACC00000001" })).closest("tr");
  expect(row).toHaveTextContent("$10K");
  expect(row).toHaveTextContent("Stage 1");
});

it("offers the way through a step-up refusal", async () => {
  const auth = fakeAuth();
  const user = userEvent.setup();
  const { unmount } = renderWith(<Problem error={new StepUpRequired("reauth_required", "x", 300)} />, auth, fakeFetch([]));
  await user.click(screen.getByRole("button", { name: "Confirm it is you" }));
  expect(auth.stepUp).toHaveBeenCalled();
  unmount();
  renderWith(<Problem error={new StepUpRequired("mfa_required", "x", null)} />, auth, fakeFetch([]));
  await user.click(screen.getByRole("button", { name: "Set up authenticator" }));
  expect(auth.setUpAuthenticator).toHaveBeenCalled();
});

it("shows a visitor what a challenge is, what it costs and how it works", async () => {
  const auth = fakeAuth({ status: "anonymous", session: null });
  renderWith(<OverviewPage />, auth, fakeFetch([["GET", "/catalogue", 200, [LITE]]]));
  expect(await screen.findByRole("heading", { level: 1, name: /Keep 80 % of the profit/ })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { level: 3, name: "Lite" })).toBeInTheDocument();
  expect(screen.getByText("From $24.00")).toBeInTheDocument();
  expect(screen.getByText(/Profit target \+8 %/)).toBeInTheDocument();
  const steps = screen.getByRole("heading", { name: "How it works" }).nextElementSibling;
  expect(steps?.querySelectorAll("li")).toHaveLength(4);
  expect(screen.getByRole("link", { name: "Choose a challenge" })).toHaveAttribute("href", "/shop");
});

it("lets a trader choose how to pay when the firm has attached methods (rule AC13)", async () => {
  const methods = [
    { method_id: "card", name: "Card", min_cents: 0, max_cents: 0, fixed_charge_cents: 0, percent_charge: "0", instructions: "" },
    { method_id: "usdt", name: "USDT (TRC-20)", min_cents: 0, max_cents: 0, fixed_charge_cents: 0, percent_charge: "0", instructions: "" },
  ];
  const placed = { ord: "ORD00000001", product_id: "lite", size_cents: 500_000, price_cents: 2_400, status: "awaiting_payment", pay_url: "/dev/payments/ORD00000001/complete" };
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [LITE]],
    ["GET", "/payment-methods", 200, methods],
    ["GET", "/me", 200, { cif: "CIF00000001", email: "a@example.com", full_name: "Ada", date_of_birth: "1990-01-01", residence_country: "DE", status: "registered", created_at: 0, accounts: [], orders: [], progressions: [], onboardings: [] }],
    ["POST", "/orders", 200, placed],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("radio", { name: "USDT (TRC-20)" }));
  await user.click((await screen.findAllByRole("button", { name: /buy/i }))[0] as HTMLElement);
  await confirmOrder(user);
  await waitFor(() => {
    expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true);
  });
  const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
  expect(JSON.parse(post?.[1]?.body as string)).toMatchObject({ method: "usdt" });
});

describe("accounts list tabs (D-15.73)", () => {
  const record = (acc: string, stage: string, rsv: string, at: number) => ({
    acc,
    ord: `ORD${acc.slice(3)}`,
    product_id: "lite",
    rsv_id: rsv,
    size_cents: 1_000_000,
    stage,
    progression: null,
    onboarding: null,
    created_at: at,
  });
  const state = (acc: string, status: string | null) => ({
    acc,
    status,
    balance_cents: status === null ? null : 1_020_000,
    equity_cents: status === null ? null : 1_020_000,
    initial_balance_cents: status === null ? null : 1_000_000,
  });
  const me = {
    ...ME,
    accounts: [
      record("ACC00000001", "s1", "lite-s1-v3", 1),
      record("ACC00000002", "s1", "lite-s1-v3", 2),
      record("ACC00000003", "funded", "lite-funded-v3", 3),
      record("ACC00000004", "s1", "lite-trial", 4),
      record("ACC00000005", "s2", "lite-s2-v3", 5),
    ],
  };
  const states = [
    state("ACC00000001", "breached"),
    state("ACC00000002", "passed"),
    state("ACC00000003", "active"),
    state("ACC00000004", "expired"),
    state("ACC00000005", null),
  ];

  beforeEach(() => {
    localStorage.clear();
  });

  it("sorts each account into one tab and counts them", () => {
    expect(me.accounts.map((a, i) => tabOf(a, states[i]?.status))).toEqual(["breached", "passed", "funded", "trial", "active"]);
    expect([null, "active", "passed", "breached", "voided", "expired"].map(isClosed)).toEqual([false, false, true, true, true, true]);
  });

  it("shows the tabs, and hides and shows a closed account", async () => {
    const user = userEvent.setup();
    renderWith(<AccountsPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, me], ["GET", "/me/accounts/states", 200, states]]));
    expect(await screen.findByRole("tab", { name: "Active (1)" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("rowheader", { name: "ACC00000005" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /ACC00000005/ })).toHaveTextContent("Opening");
    expect(screen.queryByRole("button", { name: "Hide ACC00000005" })).not.toBeInTheDocument();
    for (const name of ["Passed (1)", "Funded (1)", "Breached (1)", "Trial (1)"]) {
      expect(screen.getByRole("tab", { name })).toBeInTheDocument();
    }
    await user.click(screen.getByRole("tab", { name: "Breached (1)" }));
    const row = screen.getByRole("row", { name: /ACC00000001/ });
    expect(row).toHaveTextContent("Breached");
    expect(row).toHaveTextContent("$10,200.00");
    await user.click(screen.getByRole("button", { name: "Hide ACC00000001" }));
    expect(screen.queryByRole("rowheader", { name: "ACC00000001" })).not.toBeInTheDocument();
    expect(readHidden()).toEqual(new Set(["ACC00000001"]));
    await user.click(screen.getByRole("checkbox", { name: "Show hidden accounts (1)" }));
    await user.click(screen.getByRole("button", { name: "Show ACC00000001" }));
    expect(readHidden()).toEqual(new Set());
  });

  it("reads a damaged hidden list as empty", () => {
    localStorage.setItem("pipridge.accounts.hidden", "{not json");
    expect(readHidden()).toEqual(new Set());
    localStorage.setItem("pipridge.accounts.hidden", JSON.stringify(["ACC00000001", 7]));
    expect(readHidden()).toEqual(new Set(["ACC00000001"]));
  });
});

describe("discount code at checkout (D-15.77)", () => {
  it("says when the trader has used the code already (D-15.78)", async () => {
    const base = fakeFetch([
      ["GET", "/catalogue", 200, [LITE]],
      ["GET", "/me", 200, ME],
      ["GET", "/me/retakes", 200, []],
      ["POST", "/me/quote", 409, { detail: { code: "code_used", message: "you have used this code already" } }],
    ]);
    renderWith(<ShopPage />, fakeAuth(), base);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: "Discount code" }), "WELCOME10");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("You have used this code already.")).toBeInTheDocument();
  });

  it("cleans what is typed", () => {
    expect(cleanCode(" welcome-10 ! ")).toBe("WELCOME-10");
  });

  it("asks the server for each card's price, and orders with the code only where it applies", async () => {
    const base = fakeFetch([
      ["GET", "/catalogue", 200, [LITE]],
      ["GET", "/me", 200, ME],
      ["GET", "/me/retakes", 200, []],
      ["POST", "/orders", 201, { ord: "ORD00000007", product_id: "lite", size_cents: 500_000, list_price_cents: 2_400, discount_kind: "code", discount_percent: "10", discount_code: "WELCOME10", price_cents: 2_160, rsv_id: "lite-s1-v2", status: "pending", acc: null, failure: null, created_at: 0, paid_at: null, pay_url: "/dev/payments/ORD00000007/complete" }],
    ]);
    const fetcher = vi.fn<typeof fetch>((input, init) => {
      if (input === "/api/me/quote") {
        const asked = JSON.parse(typeof init?.body === "string" ? init.body : "{}") as { size_cents: number };
        return Promise.resolve(
          asked.size_cents === 500_000
            ? new Response(JSON.stringify({ list_price_cents: 2_400, discount_kind: "code", discount_percent: "10", discount_cents: 240, addon_cents: 0, price_cents: 2_160 }), { status: 200 })
            : new Response(JSON.stringify({ detail: { code: "pricing", message: "no codes on this size" } }), { status: 422 }),
        );
      }
      return base(input, init);
    });
    renderWith(<ShopPage />, fakeAuth(), fetcher);
    const user = userEvent.setup();
    await user.type(await screen.findByRole("textbox", { name: "Discount code" }), "welcome10");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("Code WELCOME10: 10 % off, $2.40 saved.")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "$10K" }));
    expect(await screen.findByText("This code does not apply to this account.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Buy $10K for $44.00" })).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "$5K" }));
    await user.click(await screen.findByRole("button", { name: "Buy $5K for $21.60" }));
    await confirmOrder(user);
    const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
    expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 500_000, code: "WELCOME10", consent: true });
  });
});

describe("order summary (D-15.79)", () => {
  it("asks for both boxes before paying, links the policies, and can go back", async () => {
    const fetcher = fakeFetch([
      ["GET", "/catalogue", 200, [LITE]],
      ["GET", "/me", 200, ME],
      ["GET", "/me/retakes", 200, []],
      ["GET", "/policies", 200, [{ slug: "terms", title: "Terms and conditions" }, { slug: "refunds", title: "Refund policy" }]],
    ]);
    renderWith(<ShopPage />, fakeAuth(), fetcher);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Buy $5K for $24.00" }));
    const summary = await screen.findByRole("region", { name: "Order summary" });
    expect(summary).toHaveTextContent("$5K Lite");
    expect(await within(summary).findByRole("link", { name: "Refund policy" })).toHaveAttribute("href", "/legal/refunds");
    const pay = within(summary).getByRole("button", { name: "Confirm and pay $24.00" });
    expect(pay).toBeDisabled();
    await user.click(within(summary).getByRole("checkbox", { name: /I have read and agree/ }));
    expect(pay).toBeDisabled(); // one box is not enough
    await user.click(within(summary).getByRole("checkbox", { name: /simulated money/ }));
    expect(pay).toBeEnabled();
    await user.click(within(summary).getByRole("button", { name: "Change" }));
    expect(screen.queryByRole("region", { name: "Order summary" })).not.toBeInTheDocument();
    expect(fetcher.mock.calls.some(([url]) => url === "/api/orders")).toBe(false);
  });
});

it("shows every challenge side by side, and one when the trader picks it (D-15.80)", async () => {
  const PRO: Product = { ...LITE, id: "pro", name: "Pro" };
  renderWith(<ShopPage />, fakeAuth(), fakeFetch([["GET", "/catalogue", 200, [LITE, PRO]], ["GET", "/me", 200, ME], ["GET", "/me/retakes", 200, []]]));
  const user = userEvent.setup();
  expect(await screen.findByRole("radio", { name: "All challenges" })).toBeChecked();
  expect(await screen.findByRole("heading", { name: "Lite" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Pro" })).toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "Pro" }));
  expect(screen.queryByRole("heading", { name: "Lite" })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Pro" })).toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "All challenges" }));
  expect(screen.getByRole("heading", { name: "Lite" })).toBeInTheDocument();
});

it("shows no filter with a single challenge", async () => {
  renderWith(<ShopPage />, fakeAuth(), fakeFetch([["GET", "/catalogue", 200, [LITE]], ["GET", "/me", 200, ME], ["GET", "/me/retakes", 200, []]]));
  expect(await screen.findByRole("heading", { name: "Lite" })).toBeInTheDocument();
  expect(screen.queryByRole("radio", { name: "All challenges" })).not.toBeInTheDocument();
});
