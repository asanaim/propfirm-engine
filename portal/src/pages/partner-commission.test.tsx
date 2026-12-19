import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import type { PartnerIdentity, Product, Referrals } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { dollarsToCents, PartnerPage } from "./PartnerPage";
import { ShopPage } from "./ShopPage";

/** Commission used (D-15.59): spent on a challenge in the shop, cashed out
in USDT from the partner area. */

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

const DAY = 86_400_000;
const AT = Date.UTC(2026, 11, 1);

const REFERRALS: Referrals = {
  on: true,
  code: "ABCD2345",
  commission_percent: "10",
  holdback_days: 30,
  referred: 20,
  bought: 20,
  earned_cents: 11_000,
  taken_back_cents: 0,
  held_cents: 0,
  accrued_cents: 11_000,
  available_cents: 11_000,
  entries: [],
  traders: [],
  spend: true,
  cashout: true,
  cashout_min_cents: 5_000,
  spent_cents: 4_500,
  cashed_cents: 0,
  usable_cents: 6_500,
  cashouts: [{ cco: "CCO00000001", amount_cents: 5_000, requested_at: AT, status: "cancelled", waiting_for_second: false, history: [] }],
  spends: [{ ord: "ORD00000007", amount_cents: 5_500, ts: AT - DAY, returned_cents: 1_000 }],
  stopped: false,
  held: false,
};

it("reads typed dollars as exact cents", () => {
  expect(dollarsToCents("50")).toBe(5_000);
  expect(dollarsToCents(" $1,234.5 ")).toBe(123_450);
  expect(dollarsToCents("0.07")).toBe(7);
  expect(["", "abc", "1.234", "-5", "1e3"].map(dollarsToCents)).toEqual([null, null, null, null, null]);
  // L19: a decimal comma is refused, never read as thousands
  expect(dollarsToCents("1,234,567.89")).toBe(123_456_789);
  expect(["75,50", "7,5", "1,2345", ",100", "1,,000"].map(dollarsToCents)).toEqual([null, null, null, null, null]);
});

it("shows what was used and cashes out what is usable", async () => {
  const requested = { cco: "CCO00000002", amount_cents: 6_000, requested_at: AT, status: "requested", waiting_for_second: false, history: [] };
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", "/me/referrals", 200, REFERRALS],
    ["GET", "/me/identity", 200, VERIFIED],
    ["POST", "/me/commission/cashouts", 201, requested],
  ]);
  renderWith(<PartnerPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByText("Spent on challenges")).toBeInTheDocument();
  expect(screen.getByText("Spent on challenges").nextElementSibling).toHaveTextContent("$45.00");
  expect(screen.getByText("Usable now").nextElementSibling).toHaveTextContent("$65.00");
  expect(screen.getByText(/pay for a whole challenge/)).toBeInTheDocument();
  // the order paid with commission and what its refund returned
  const spent = screen.getByRole("table", { name: "Challenges paid with commission" });
  expect(spent).toHaveTextContent(/ORD00000007.*\$55\.00.*\$10\.00/);
  expect(screen.getByRole("table", { name: "Your cash outs" })).toHaveTextContent(/CCO00000001.*\$50\.00.*Cancelled/);

  const amount = screen.getByLabelText("Amount in US dollars");
  const send = screen.getByRole("button", { name: "Cash out" });
  await user.type(amount, "49.99");
  expect(send).toBeDisabled(); // below the minimum
  await user.clear(amount);
  await user.type(amount, "65.01");
  expect(send).toBeDisabled(); // more than is usable
  await user.clear(amount);
  await user.type(amount, "60");
  expect(send).toBeEnabled();
  await user.click(send);
  await waitFor(() => {
    expect(fetcher.mock.calls.some(([url, init]) => url === "/api/me/commission/cashouts" && init?.method === "POST")).toBe(true);
  });
  const call = fetcher.mock.calls.find(([url]) => url === "/api/me/commission/cashouts");
  expect(JSON.parse(call?.[1]?.body as string)).toEqual({ amount_cents: 6_000 });
});

const VERIFIED: PartnerIdentity = { status: "verified", verification_url: null, attempts_left: 3, reasons: [] };

it("asks for the identity check once, before the first cash out (D-15.145)", async () => {
  const url = "/dev/kyc/sandbox-partner-CIF00000001-0123456789ab/complete";  // pragma: allowlist secret
  const pending: PartnerIdentity = { status: "pending", verification_url: url, attempts_left: 3, reasons: [] };
  let checked = false;
  const fetcher = vi.fn<typeof fetch>((input, init) => {
    const path = (input as string).replace(/^\/api/, "");
    const method = init?.method ?? "GET";
    const answer = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    if (path === "/me") return answer(ME);
    if (path === "/me/referrals") return answer(REFERRALS);
    if (path === "/me/identity") return answer(checked ? VERIFIED : { status: "none", verification_url: null, attempts_left: 3, reasons: [] });
    if (path === "/me/identity/verification" && method === "POST") return answer(pending);
    if (path === url && method === "POST") {
      checked = true;
      return answer({ kyc: "KYC00000001", result: "approved", still_waiting: [] });
    }
    return Promise.reject(new Error(`no route ${method} ${path}`));
  });
  renderWith(<PartnerPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByText(/The name and date of birth must match your profile. Attempts left: 3./)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Start identity check" }));
  await user.click(await screen.findByRole("button", { name: "Complete identity check (sandbox)" }));
  expect(await screen.findByText("Your identity is verified for cash out.")).toBeInTheDocument();
});

it("says when the document checked was not of the partner", async () => {
  const other: PartnerIdentity = { status: "not_matching", verification_url: null, attempts_left: 1, reasons: ["full_name"] };
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", "/me/referrals", 200, REFERRALS],
    ["GET", "/me/identity", 200, other],
  ]);
  renderWith(<PartnerPage />, fakeAuth(), fetcher);
  expect(await screen.findByText(/was not of the person on your profile/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
});

it("lets a request waiting for review be cancelled", async () => {
  const waiting = { ...REFERRALS, cashouts: [{ cco: "CCO00000002", amount_cents: 6_000, requested_at: AT, status: "requested" as const, waiting_for_second: true, history: [] }] };
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", "/me/referrals", 200, waiting],
    ["POST", "/me/commission/cashouts/CCO00000002/cancel", 200, { ...waiting.cashouts[0], status: "cancelled" }],
  ]);
  renderWith(<PartnerPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByText("Your cash out of $60.00 is in progress.")).toBeInTheDocument();
  expect(screen.queryByLabelText("Amount in US dollars")).not.toBeInTheDocument(); // one at a time
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => {
    expect(fetcher.mock.calls.some(([url]) => url === "/api/me/commission/cashouts/CCO00000002/cancel")).toBe(true);
  });
});

const LITE: Product = {
  id: "lite",
  name: "Lite",
  profit_split_percent: "80",
  code_discount_max_percent: "10",
  repeat_discount_percent: [],
  fee_refund_with_payout: null,
  sizes: [{ size_cents: 1_000_000, price_cents: 5_500 }],
  stages: [],
};

it("pays a challenge with commission in the shop", async () => {
  const placed = { ord: "ORD00000009", product_id: "lite", size_cents: 1_000_000, list_price_cents: 5_500, discount_kind: null, discount_percent: null, discount_code: null, price_cents: 5_500, rsv_id: "lite-s1-v3", status: "provisioned", acc: "ACC00000004", failure: null, created_at: 0, paid_at: 0, pay_url: "", paid_with: "commission" };
  const fetcher = fakeFetch([
    ["GET", "/catalogue", 200, [LITE]],
    ["GET", "/me", 200, ME],
    ["GET", "/me/retakes", 200, []],
    ["GET", "/me/referrals", 200, REFERRALS],
    ["POST", "/orders", 201, placed],
  ]);
  renderWith(<ShopPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  const choice = await screen.findByRole("checkbox", { name: "Pay with my commission ($65.00 usable)" });
  await user.click(choice);
  await user.click(screen.getByRole("button", { name: "Buy $10K for $55.00" }));
  await user.click(await screen.findByRole("checkbox", { name: /I have read and agree/ }));
  await user.click(screen.getByRole("checkbox", { name: /I understand that challenge and funded accounts/ }));
  await user.click(screen.getByRole("button", { name: /^Confirm and pay/ }));
  expect(await screen.findByText(/Paid with your commission/)).toBeInTheDocument();
  const order = fetcher.mock.calls.find(([url]) => url === "/api/orders");
  expect(JSON.parse(order?.[1]?.body as string)).toEqual({ product_id: "lite", size_cents: 1_000_000, commission: true, consent: true });
});

it("offers no commission choice with nothing usable, spending off, commission stopped or held", async () => {
  for (const r of [{ ...REFERRALS, usable_cents: 0 }, { ...REFERRALS, spend: false }, { ...REFERRALS, stopped: true }, { ...REFERRALS, held: true }]) {
    const fetcher = fakeFetch([
      ["GET", "/catalogue", 200, [LITE]],
      ["GET", "/me", 200, ME],
      ["GET", "/me/retakes", 200, []],
      ["GET", "/me/referrals", 200, r],
    ]);
    const { unmount } = renderWith(<ShopPage />, fakeAuth(), fetcher);
    expect(await screen.findByRole("heading", { name: "Lite" })).toBeInTheDocument();
    await waitFor(() => {
      expect(fetcher.mock.calls.some(([url]) => url === "/api/me/referrals")).toBe(true);
    });
    await new Promise((done) => setTimeout(done, 0));
    expect(screen.queryByRole("checkbox", { name: /Pay with my commission/ })).not.toBeInTheDocument();
    unmount();
  }
});

it("says when staff stopped the commission and offers no cash out (D-15.62)", async () => {
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", "/me/referrals", 200, { ...REFERRALS, stopped: true }],
  ]);
  renderWith(<PartnerPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByText(/Your commission is stopped/)).toBeInTheDocument();
  expect(screen.queryByText(/pay for a whole challenge/)).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("Amount in US dollars"), "60");
  expect(screen.getByRole("button", { name: "Cash out" })).toBeDisabled();
});

it("says when a review holds the commission and offers no cash out (D-15.113)", async () => {
  const fetcher = fakeFetch([
    ["GET", "/me", 200, ME],
    ["GET", "/me/referrals", 200, { ...REFERRALS, held: true }],
  ]);
  renderWith(<PartnerPage />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByText(/Your commission is held while we review your account/)).toBeInTheDocument();
  expect(screen.queryByText(/pay for a whole challenge/)).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("Amount in US dollars"), "60");
  expect(screen.getByRole("button", { name: "Cash out" })).toBeDisabled();
});
