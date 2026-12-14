import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Chooser, ChooserPick, Product } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { pickFor } from "./HelpMeChoose";
import { ShopPage } from "./ShopPage";

function product(id: string, name: string): Product {
  return {
    id,
    name,
    profit_split_percent: "80",
    code_discount_max_percent: "10",
    repeat_discount_percent: [],
    fee_refund_with_payout: null,
    sizes: [
      { size_cents: 1_000_000, price_cents: 5_500 },
      { size_cents: 5_000_000, price_cents: 21_500 },
    ],
    stages: [],
  };
}

const LITE = product("lite", "Lite");
const ONE_STEP = product("one-step", "1-Step");

function pick(stages: number, bigDays: boolean, budget: number, over: Partial<ChooserPick> = {}): ChooserPick {
  return {
    stages,
    big_days: bigDays,
    budget_cents: budget,
    product_id: stages === 2 || bigDays ? "lite" : "one-step",
    size_cents: budget === 10_000 ? 1_000_000 : 5_000_000,
    price_cents: budget === 10_000 ? 5_500 : 21_500,
    reasons: stages === 1 && bigDays ? ["best_day_rule"] : [],
    ...over,
  };
}

const CHOOSER: Chooser = {
  on: true,
  stages: [2, 1],
  budgets_cents: [10_000, 25_000],
  picks: [2, 1].flatMap((s) => [false, true].flatMap((b) => [10_000, 25_000, 0].map((m) => pick(s, b, m)))),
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

it("finds the pick for a set of answers", () => {
  expect(pickFor(CHOOSER, 1, true, 0)?.reasons).toEqual(["best_day_rule"]);
  expect(pickFor(CHOOSER, 0, false, 0)).toBeUndefined();
});

it("leads three answers to one product and size and buys it", async () => {
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [LITE, ONE_STEP]],
    ["GET", "/site/chooser", 200, CHOOSER],
    ["GET", "/me", 200, ME],
    ["GET", "/me/retakes", 200, []],
    ["POST", "/orders", 201, { ord: "ORD00000009", product_id: "lite", size_cents: 1_000_000, list_price_cents: 5_500, discount_kind: "none", discount_percent: "0", discount_code: null, price_cents: 5_500, rsv_id: "lite-s1-v3", status: "pending", acc: null, failure: null, created_at: 0, paid_at: null, pay_url: "/dev/payments/ORD00000009/complete" }],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByRole("heading", { name: "Help me choose" })).toBeInTheDocument();
  // only the stage counts on sale are offered
  expect(screen.getByRole("radio", { name: "Two stages" })).toBeInTheDocument();
  expect(screen.queryByRole("radio", { name: "None, funded now" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "One stage" }));
  await user.click(screen.getByRole("radio", { name: "Yes" }));
  expect(screen.queryByText(/Our pick/)).not.toBeInTheDocument(); // not before every answer
  await user.click(screen.getByRole("radio", { name: "Up to $100.00" }));
  expect(screen.getByRole("radio", { name: "No limit" })).toBeInTheDocument();
  expect(screen.getByText(/Our pick/)).toHaveTextContent("Our pick: $10K Lite");
  expect(screen.getByText("It has no best day rule, so a few big days count in full.")).toBeInTheDocument();
  // the product card has a button of the same name; the chooser's comes first
  const [buy] = screen.getAllByRole("button", { name: "Buy $10K for $55.00" });
  expect(buy).toBeDefined();
  if (buy !== undefined) await user.click(buy);
  // the order summary's two boxes, then confirm (D-15.79)
  await user.click(await screen.findByRole("checkbox", { name: /I have read and agree/ }));
  await user.click(screen.getByRole("checkbox", { name: /I understand that challenge and funded accounts/ }));
  await user.click(screen.getByRole("button", { name: /^Confirm and pay/ }));
  await waitFor(() => {
    expect(fetcher.mock.calls.some(([url]) => url === "/api/orders")).toBe(true);
  });
  const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
  expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 1_000_000, consent: true });
});

it("changes the pick when an answer changes", async () => {
  const auth = fakeAuth({ status: "anonymous", session: null });
  renderWith(
    <ShopPage />,
    auth,
    fakeFetch([
      ["GET", "/catalogue", 200, [LITE, ONE_STEP]],
      ["GET", "/site/chooser", 200, CHOOSER],
    ]),
  );
  const user = userEvent.setup();
  await user.click(await screen.findByRole("radio", { name: "One stage" }));
  await user.click(screen.getByRole("radio", { name: "No" }));
  await user.click(screen.getByRole("radio", { name: "No limit" }));
  expect(screen.getByText(/Our pick/)).toHaveTextContent("Our pick: $50K 1-Step");
  await user.click(screen.getByRole("radio", { name: "Two stages" }));
  expect(screen.getByText(/Our pick/)).toHaveTextContent("Our pick: $50K Lite");
});

type Route = [method: string, path: string, status: number, body: unknown];

const HIDDEN: [string, Route[]][] = [
  ["switched off", [["GET", "/site/chooser", 200, { on: false, stages: [], budgets_cents: [], picks: [] }]]],
  ["unreadable", [["GET", "/site/chooser", 503, { detail: "policy not loaded" }]]],
  ["not served", []],
];

it.each(HIDDEN)("shows no questions when %s", async (_, routes) => {
  const auth = fakeAuth({ status: "anonymous", session: null });
  const fetcher = fakeFetch([["GET", "/catalogue", 200, [LITE]], ...routes]);
  renderWith(<ShopPage />, auth, fetcher);
  expect(await screen.findByRole("heading", { name: "Lite" })).toBeInTheDocument();
  await waitFor(() => {
    expect(fetcher.mock.calls.some(([url]) => url === "/api/site/chooser")).toBe(true);
  });
  await new Promise((done) => setTimeout(done, 0)); // let the answer settle
  expect(screen.queryByRole("heading", { name: "Help me choose" })).not.toBeInTheDocument();
});
