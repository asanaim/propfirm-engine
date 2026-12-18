import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Me } from "../api/types";
import { clearRef, keepRef, refOf, storedRef } from "../lib/referral";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { BillingPage, gainText, identityState, InvoicePage, LeaderboardPage, MarketingSwitch, ProfilePage, PushSwitch, ReviewSwitch, StatementSwitch, TestimonialCard } from "./TraderPages";
import { MarketingNotices, ReviewNotice, UnpaidNotice } from "./OverviewPage";
import { PushDenied, type PushAddress, type PushBrowser } from "../lib/push";
import { PartnerPage } from "./PartnerPage";

const ME: Me = {
  cif: "CIF00000001",
  email: "ada@example.com",
  full_name: "Ada Trader",
  date_of_birth: "1990-05-17",
  residence_country: "DE",
  status: "active",
  created_at: Date.UTC(2026, 9, 1),
  accounts: [{ acc: "ACC00000002", ord: "ORD00000001", product_id: "lite", rsv_id: "lite-funded-v4", size_cents: 10_000_000, stage: "funded", progression: "PRG00000001", onboarding: "ONB00000001", created_at: 0 }],
  orders: [
    { ord: "ORD00000001", product_id: "lite", size_cents: 10_000_000, list_price_cents: 38_900, discount_kind: "code", discount_percent: "10", discount_code: "SAVE10", price_cents: 35_010, rsv_id: "lite-s1-v3", status: "provisioned", acc: "ACC00000001", failure: null, created_at: Date.UTC(2026, 9, 2), paid_at: Date.UTC(2026, 9, 2) },
    { ord: "ORD00000002", product_id: "lite", size_cents: 1_000_000, list_price_cents: 5_500, discount_kind: null, discount_percent: null, discount_code: null, price_cents: 5_500, rsv_id: "lite-s1-v3", status: "pending", acc: null, failure: null, created_at: Date.UTC(2026, 9, 3), paid_at: null },
  ],
  progressions: [{ prg: "PRG00000001", ord: "ORD00000001", product_id: "lite", size_cents: 10_000_000, from_acc: "ACC00000001", from_stage: "s1", to_stage: "s2", status: "provisioned", to_acc: "ACC00000003", passed_at: Date.UTC(2026, 9, 10) }],
  onboardings: [],
};

/** commission not used yet, cash out not open (D-15.59) */
const UNUSED = { spend: true, cashout: false, cashout_min_cents: 5_000, spent_cents: 0, cashed_cents: 0, usable_cents: 0, cashouts: [], spends: [], stopped: false, held: false };


describe("the client area pages", () => {
  it("formats a gain in basis points", () => {
    expect([gainText(812), gainText(-5), gainText(0)]).toEqual(["+8.12%", "-0.05%", "0.00%"]);
  });

  it("says the identity check comes with the first funded account", () => {
    expect(identityState(ME)).toMatch(/Not needed yet/);
  });

  it("shows the profile and lets the trader hide from the leaderboard", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me", 200, ME],
      ["GET", "/me/leaderboard", 200, { visible: true }],
      ["PUT", "/me/leaderboard", 200, { visible: false }],
    ]);
    renderWith(<ProfilePage />, fakeAuth(), fetcher);
    expect(await screen.findByText("Ada Trader")).toBeInTheDocument();
    expect(screen.getByText("Germany")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Hide me" }));
    expect(await screen.findByText(/You are hidden from the public leaderboard and the proof page/)).toBeInTheDocument();
  });

  it("lists orders with an invoice only for paid ones", async () => {
    renderWith(<BillingPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME]]));
    expect(await screen.findByText("ORD00000001")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Invoice" })).toHaveLength(1);
    expect(screen.getByText(/1 paid order, \$350.10 in all/)).toBeInTheDocument();
  });

  it("filters orders by status and pays an unpaid one (D-15.87)", async () => {
    const pending = { ord: "ORD00000002", product_id: "lite", size_cents: 1_000_000, price_cents: 5_500, created_at: 0, provider: "sandbox", pay_url: "/dev/payments/PAY1/complete" };
    const paidMe = { ...ME, orders: ME.orders.map((o) => (o.ord === "ORD00000002" ? { ...o, status: "provisioned", paid_at: 1 } : o)) };
    let mine: Me = ME;
    const fetcher = vi.fn<typeof fetch>((input, init) => {
      const path = (input as string).replace(/^\/api/, "");
      const method = init?.method ?? "GET";
      const reply = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
      if (method === "GET" && path === "/me") return reply(mine);
      if (method === "GET" && path === "/me/orders/ORD00000002/payment") return reply(pending);
      if (method === "POST" && path === "/dev/payments/PAY1/complete") {
        mine = paidMe;
        return reply({ ok: true });
      }
      return Promise.reject(new Error(`no route ${method} ${path}`));
    });
    renderWith(<BillingPage />, fakeAuth(), fetcher);
    const user = userEvent.setup();
    expect(await screen.findByRole("radio", { name: "All (2)" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "Paid (1)" }));
    expect(screen.queryByRole("rowheader", { name: "ORD00000002" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Awaiting payment (1)" }));
    expect(screen.queryByRole("rowheader", { name: "ORD00000001" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Failed (0)" }));
    expect(screen.getByText("No order with this status.")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "All (2)" }));
    await user.click(screen.getByRole("button", { name: "Pay" }));
    expect(await screen.findByRole("radio", { name: "Paid (2)" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Invoice" })).toHaveLength(2);
  });

  it("prints an invoice with the seller's details and the discount", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me", 200, ME],
      ["GET", "/site", 200, { contact: { section: "contact", fields: { company_name: "Pipridge Ltd", support_email: "help@pipridge.example", address: "1 Market St" }, items: [] } }],
    ]);
    renderWith(<InvoicePage ord="ORD00000001" />, fakeAuth(), fetcher);
    expect(await screen.findByRole("heading", { name: "Invoice ORD00000001" })).toBeInTheDocument();
    expect(await screen.findByText("Pipridge Ltd")).toBeInTheDocument();
    expect(screen.getByText("Discount (code SAVE10)")).toBeInTheDocument();
    expect(screen.getByText("-$38.90")).toBeInTheDocument();
  });

  it("refuses an invoice for an unpaid order", async () => {
    renderWith(<InvoicePage ord="ORD00000002" />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/site", 200, {}]]));
    expect(await screen.findByText("No invoice for this order.")).toBeInTheDocument();
  });

  it("shows the public leaderboard", async () => {
    const rows = [{ rank: 1, name: "Bo C.", country: "SG", product_id: "lite", size_cents: 10_000_000, gain_cents: 812_000, gain_basis_points: 812 }];
    renderWith(<LeaderboardPage />, fakeAuth({ status: "anonymous", session: null }), fakeFetch([["GET", "/leaderboard", 200, { rows }]]));
    expect(await screen.findByRole("rowheader", { name: "Bo C." })).toBeInTheDocument();
    expect(screen.getAllByText("+8.12%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Singapore").length).toBeGreaterThan(0);
  });

  it("gives each account size its own tab and sets the first three apart (D-15.85)", async () => {
    const row = (rank: number, name: string, size: number, bp: number) => ({ rank, name, country: "DE", product_id: "lite", size_cents: size, gain_cents: bp * 100, gain_basis_points: bp, equity_cents: size + bp * 100 });
    const all = [row(1, "Ana B.", 2_500_000, 900), row(2, "Bo C.", 10_000_000, 800), row(3, "Cy D.", 2_500_000, 500), row(4, "Di E.", 10_000_000, 100)];
    const sizes = [
      { size_cents: 2_500_000, rows: [row(1, "Ana B.", 2_500_000, 900), row(2, "Cy D.", 2_500_000, 500)] },
      { size_cents: 10_000_000, rows: [row(1, "Bo C.", 10_000_000, 800), row(2, "Di E.", 10_000_000, 100)] },
    ];
    renderWith(<LeaderboardPage />, fakeAuth({ status: "anonymous", session: null }), fakeFetch([["GET", "/leaderboard", 200, { rows: all, sizes }]]));
    const user = userEvent.setup();
    const podium = await screen.findByRole("list", { name: "Top three" });
    expect(within(podium).getAllByRole("listitem").map((li) => li.querySelector("strong")?.textContent)).toEqual(["Ana B.", "Bo C.", "Cy D."]);
    expect(screen.getByRole("radio", { name: "All sizes" })).toBeChecked();
    expect(screen.getByRole("columnheader", { name: "Equity" })).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Di E." }).closest("tr")).toHaveTextContent("$100,100.00");
    await user.click(screen.getByRole("radio", { name: "$100K" }));
    const table = screen.getByRole("table", { name: "Leaderboard" });
    expect(within(table).getAllByRole("rowheader").map((h) => h.textContent)).toEqual(["Bo C.", "Di E."]);
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent(/^1Bo C\./);
  });
});

describe("the split ladder in the shop", () => {
  it("says the next rungs, and nothing for a product without a ladder", async () => {
    const { ladderText } = await import("./ShopPage");
    expect(ladderText({ split_after_payouts: 3, split_percent_after_payouts: "85" })).toBe("85 % after 3 paid payouts, more with scaling");
    expect(ladderText({ split_after_payouts: null, split_percent_after_payouts: null })).toBeNull();
  });
});

describe("referrals (D-14.15)", () => {
  it("shows the link and what it earned", async () => {
    const referrals = {
      on: true,
      code: "ABCD2345",
      commission_percent: "10",
      holdback_days: 30,
      referred: 2,
      bought: 2,
      earned_cents: 1_100,
      taken_back_cents: 0,
      held_cents: 550,
      accrued_cents: 1_100,
      available_cents: 550,
      ...UNUSED,
      usable_cents: 550,
      entries: [],
      traders: [],
    };
    const fetcher = fakeFetch([
      ["GET", "/me", 200, ME],
      ["GET", "/me/referrals", 200, referrals],
    ]);
    renderWith(<ProfilePage />, fakeAuth(), fetcher);
    expect(await screen.findByText(`${window.location.origin}/?ref=ABCD2345`)).toBeInTheDocument();
    expect(screen.getByText(/earn 10 % of what they pay for their first account, available 30 days/)).toBeInTheDocument();
    expect(screen.getByText("$11.00")).toBeInTheDocument();
    expect(screen.getByText("$5.50")).toBeInTheDocument();
  });

  it("links the profile card to the partner area", async () => {
    const referrals = { on: true, code: "ABCD2345", commission_percent: "10", holdback_days: 30, referred: 0, bought: 0, earned_cents: 0, taken_back_cents: 0, held_cents: 0, accrued_cents: 0, available_cents: 0, entries: [], traders: [], ...UNUSED };
    renderWith(<ProfilePage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/referrals", 200, referrals]]));
    expect(await screen.findByRole("link", { name: "Open the partner area" })).toHaveAttribute("href", "/partner");
  });

  it("shows the partner area: link, figures and the statement (D-15.53)", async () => {
    const day = 86_400_000;
    const paid = Date.UTC(2026, 10, 1);
    const referrals = {
      on: true,
      code: "ABCD2345",
      commission_percent: "10",
      holdback_days: 30,
      referred: 3,
      bought: 2,
      earned_cents: 1_100,
      taken_back_cents: 550,
      held_cents: 0,
      accrued_cents: 550,
      available_cents: 550,
      ...UNUSED,
      usable_cents: 550,
      entries: [
        { ord: "ORD00000009", kind: "clawback", amount_cents: -550, available_at: paid + 30 * day, ts: paid + 5 * day, status: "taken_back" },
        { ord: "ORD00000009", kind: "accrued", amount_cents: 550, available_at: paid + 30 * day, ts: paid, status: "taken_back" },
        { ord: "ORD00000008", kind: "accrued", amount_cents: 550, available_at: paid - 1 * day, ts: paid - 31 * day, status: "available" },
      ],
      traders: [
        { n: 3, signed_up_at: paid + day, earned_at: null, commission_cents: null, taken_back_at: null },
        { n: 2, signed_up_at: paid - day, earned_at: paid, commission_cents: 550, taken_back_at: paid + 5 * day },
        { n: 1, signed_up_at: paid - 32 * day, earned_at: paid - 31 * day, commission_cents: 550, taken_back_at: null },
      ],
    };
    renderWith(<PartnerPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/referrals", 200, referrals]]));
    expect(await screen.findByText(`${window.location.origin}/?ref=ABCD2345`)).toBeInTheDocument();
    expect(screen.getByText(/you earn 10 % of what they pay for their first paid account, once\. Free trials and later accounts earn nothing\./)).toBeInTheDocument();
    expect(screen.getByText(/held for 30 days/)).toBeInTheDocument();
    expect(screen.getByText(/does not expire/)).toBeInTheDocument();
    expect(screen.getByText("Usable now").nextElementSibling).toHaveTextContent("$5.50");
    expect(screen.getByText(/Cash out in USDT is not open yet/)).toBeInTheDocument();
    expect(screen.getByText("Traders signed up").nextElementSibling).toHaveTextContent("3");
    expect(screen.getByText("Traders who bought").nextElementSibling).toHaveTextContent("2");
    expect(screen.getByText("Commission earned").nextElementSibling).toHaveTextContent("$11.00");
    expect(screen.getByRole("heading", { name: "How it works" })).toBeInTheDocument();
    // the traders referred: numbered, never named (D-15.82)
    const people = within(screen.getByRole("table", { name: "Traders you referred" })).getAllByRole("row").slice(1);
    expect(people.map((r) => r.textContent)).toEqual([
      expect.stringMatching(/^Trader 3.*Signed up; no paid account yet—$/),
      expect.stringMatching(/^Trader 2.*Commission taken back\$5\.50$/),
      expect.stringMatching(/^Trader 1.*Bought; commission earned\$5\.50$/),
    ]);
    expect(screen.queryByText(/Ada|@/)).toBeNull();
    const rows = within(screen.getByRole("table", { name: "Commission statement" })).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent(/Taken back: refund or chargeback.*-\$5\.50.*Taken back/);
    expect(rows[1]).toHaveTextContent(/Commission on a first account.*\$5\.50.*Taken back/);
    expect(rows[2]).toHaveTextContent(/Commission on a first account.*\$5\.50.*Available/);
  });

  it("says when the partner area is closed or empty", async () => {
    const closed = { on: false, code: null, commission_percent: "10", holdback_days: 30, referred: 0, bought: 0, earned_cents: 0, taken_back_cents: 0, held_cents: 0, accrued_cents: 0, available_cents: 0, entries: [], traders: [], ...UNUSED };
    renderWith(<PartnerPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/referrals", 200, closed]]));
    expect(await screen.findByText("The partner program is not open to your account.")).toBeInTheDocument();
    cleanup();
    renderWith(<PartnerPage />, fakeAuth(), fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/referrals", 200, { ...closed, on: true, code: "ABCD2345" }]]));
    expect(await screen.findByText(/No commission yet/)).toBeInTheDocument();
    expect(screen.getByText("No one has signed up through your link yet.")).toBeInTheDocument();
  });

  it("keeps a code from a link and drops a malformed one", () => {
    clearRef();
    expect(refOf("?ref=bad")).toBeNull();
    expect(refOf("?x=1&ref=abcd2345")).toBe("ABCD2345");
    keepRef("ABCD2345");
    expect(storedRef()).toBe("ABCD2345");
    clearRef();
    expect(storedRef()).toBeNull();
  });
});

describe("staff logins (D-14.19)", () => {
  it("tells a staff login to use the back office", async () => {
    const { meError } = await import("../api/ApiProvider");
    const { ApiError } = await import("../api/client");
    expect(meError(new ApiError(403, "staff_trading_banned", "staff do not hold challenges or trade"))).toMatch(/staff login.*Office/);
    expect(meError(new ApiError(403, "wrong_app", "x"))).toMatch(/Office/);
    expect(meError(new ApiError(403, "sign_in_method_off", "x"))).toMatch(/switched off.*another way/);
    expect(meError(new ApiError(500, null, "boom"))).toBe("Your account could not be loaded. Try again in a moment."); // L31: never the raw text
  });

  it("writes a testimonial with consent, then withdraws it (rule AC09)", async () => {
    const consent = { wording: "I agree that pipridge may show these words.", version: "0123456789ab" };
    const own = { id: 7, quote: "Clear rules and fast support, every time.", name: "Ada T.", country: "DE", created_at: 1, withdrawn_at: null };
    let written = false;
    const fetcher = vi.fn<typeof fetch>((input, init) => {
      const path = (input as string).replace(/^\/api/, "");
      const method = init?.method ?? "GET";
      const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
      if (path === "/testimonials/consent") return json(consent);
      if (path === "/me/testimonials" && method === "GET") return json(written ? [own] : []);
      if (path === "/me/testimonials" && method === "POST") {
        written = true;
        expect(JSON.parse(init?.body as string)).toEqual({ quote: own.quote, consent: "0123456789ab" });
        return json({ id: 7 }, 201);
      }
      if (path === "/me/testimonials/7/withdraw") {
        written = false;
        return json({ id: 7, withdrawn: true });
      }
      return Promise.reject(new Error(`no route ${method} ${path}`));
    });
    renderWith(<TestimonialCard />, fakeAuth(), fetcher);
    const send = await screen.findByRole("button", { name: "Send" });
    await userEvent.type(screen.getByRole("textbox"), own.quote);
    expect(send).toBeDisabled(); // consent not yet ticked
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(send);
    expect(await screen.findByText(own.quote)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Withdraw" }));
    expect(await screen.findByRole("button", { name: "Send" })).toBeInTheDocument();
  });

  it("turns the weekly statement off and on", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me/statements", 200, { wanted: true }],
      ["PUT", "/me/statements", 200, { wanted: false }],
    ]);
    renderWith(<StatementSwitch />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Turn off" }));
    expect(await screen.findByText("You do not receive the weekly statement.")).toBeInTheDocument();
  });

  const MARKETING = {
    on: true,
    email_offered: false,
    choices: { notice: true, push: true, email: false },
    wording: { notice: "Offers on your home page.", push: "Offers as browser notifications.", email: "Offers by email." },
    version: "abcdef012345",
  };

  it("lets the trader turn marketing push off, and shows no email row while email is off", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me/marketing", 200, MARKETING],
      ["PUT", "/me/marketing", 200, { choices: { notice: true, push: false, email: false } }],
    ]);
    renderWith(<MarketingSwitch />, fakeAuth(), fetcher);
    expect(await screen.findByText("Offers as browser notifications.")).toBeInTheDocument();
    expect(screen.queryByText("Offers by email.")).not.toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Turn off" });
    expect(buttons).toHaveLength(2);
    const push = buttons.at(1);
    if (push === undefined) throw new Error("no push row");
    await userEvent.click(push);
    expect(await screen.findByRole("button", { name: "Turn on" })).toBeInTheDocument();
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(put?.[1]?.body as string)).toEqual({ channel: "push", on: false, version: "abcdef012345" });
  });

  it("hides the marketing card while marketing is switched off", async () => {
    const fetcher = fakeFetch([["GET", "/me/marketing", 200, { ...MARKETING, on: false }]]);
    const { container } = renderWith(<MarketingSwitch />, fakeAuth(), fetcher);
    await waitFor(() => {
      expect(fetcher).toHaveBeenCalled();
    });
    await act(async () => {
      await new Promise((done) => setTimeout(done, 10));
    });
    expect(container).toBeEmptyDOMElement();
  });

  it("shows approved marketing messages on the home page and remembers a dismissal", async () => {
    localStorage.removeItem("pipridge.messages.dismissed");
    const message = { id: 7, title: "New Lite size", body: "A $25,000 Lite account is in the shop.", link: "/shop", at: 0 };
    renderWith(<MarketingNotices />, fakeAuth(), fakeFetch([["GET", "/me/messages", 200, [message]]]));
    expect(await screen.findByText("New Lite size")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/shop");
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("New Lite size")).not.toBeInTheDocument();
    expect(localStorage.getItem("pipridge.messages.dismissed")).toBe("[7]");
    cleanup();
    renderWith(<MarketingNotices />, fakeAuth(), fakeFetch([["GET", "/me/messages", 200, [message]]]));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 10));
    });
    expect(screen.queryByText("New Lite size")).not.toBeInTheDocument();
  });

  it("asks for an honest review after a paid payout and records the answer", async () => {
    const request = { kind: "payout", ref: "PO00000004", at: 0, amount_cents: 125_000, url: "https://www.trustpilot.com/evaluate/pipridge.com" };
    const fetcher = fakeFetch([
      ["GET", "/me/review-request", 200, { request }],
      ["POST", "/me/review-request/PO00000004", 200, { ref: "PO00000004", answer: "dismissed", recorded: true }],
    ]);
    renderWith(<ReviewNotice />, fakeAuth(), fetcher);
    expect(await screen.findByText("Your payout of $1,250.00 was paid.")).toBeInTheDocument();
    expect(screen.getByText(/Nothing is offered for it/)).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Write a review" });
    expect(link).toHaveAttribute("href", request.url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    await userEvent.click(screen.getByRole("button", { name: "Not now" }));
    await waitFor(() => {
      expect(screen.queryByText("Your payout of $1,250.00 was paid.")).not.toBeInTheDocument();
    });
    const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
    expect(post?.[0]).toBe("/api/me/review-request/PO00000004");
    expect(JSON.parse(post?.[1]?.body as string)).toEqual({ answer: "dismissed" });
  });

  it("asks after an account ended too, and can stop asking", async () => {
    const request = { kind: "account", ref: "ACC00000009", at: 0, amount_cents: null, url: "https://www.trustpilot.com/evaluate/pipridge.com" };
    const fetcher = fakeFetch([
      ["GET", "/me/review-request", 200, { request }],
      ["PUT", "/me/review-choice", 200, { wanted: false }],
    ]);
    renderWith(<ReviewNotice />, fakeAuth(), fetcher);
    expect(await screen.findByText("Your account ACC00000009 has ended.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Don't ask again" }));
    await waitFor(() => {
      expect(screen.queryByText("Your account ACC00000009 has ended.")).not.toBeInTheDocument();
    });
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(put?.[0]).toBe("/api/me/review-choice");
    expect(JSON.parse(put?.[1]?.body as string)).toEqual({ wanted: false });
  });

  it("lets the trader turn review requests off on the profile page", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me/review-choice", 200, { offered: true, wanted: true }],
      ["PUT", "/me/review-choice", 200, { wanted: false }],
    ]);
    renderWith(<ReviewSwitch />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Turn off" }));
    expect(await screen.findByRole("button", { name: "Turn on" })).toBeInTheDocument();
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(put?.[1]?.body as string)).toEqual({ wanted: false });
  });

  it("hides the review switch while the firm asks for no reviews", async () => {
    const fetcher = fakeFetch([["GET", "/me/review-choice", 200, { offered: false, wanted: true }]]);
    const { container } = renderWith(<ReviewSwitch />, fakeAuth(), fetcher);
    await waitFor(() => {
      expect(fetcher).toHaveBeenCalled();
    });
    await act(async () => {
      await new Promise((done) => setTimeout(done, 10));
    });
    expect(container).toBeEmptyDOMElement();
  });

  it("reminds the trader of an unpaid order and sends them to its payment page", async () => {
    const order = { ord: "ORD00000007", product_id: "lite", size_cents: 1_000_000, price_cents: 5_500, created_at: 0, provider: "nowpayments", pay_url: "https://nowpayments.io/payment/?iid=123" };
    const fetcher = fakeFetch([
      ["GET", "/me/unpaid-order", 200, { order }],
      ["POST", "/me/unpaid-order/ORD00000007/not-now", 200, { ord: "ORD00000007", recorded: true }],
    ]);
    renderWith(<UnpaidNotice />, fakeAuth(), fetcher);
    expect(await screen.findByText("Your $10K lite order ORD00000007 is waiting for payment.")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Go to payment" });
    expect(link).toHaveAttribute("href", order.pay_url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    await userEvent.click(screen.getByRole("button", { name: "Not now" }));
    await waitFor(() => {
      expect(screen.queryByText(/is waiting for payment/)).not.toBeInTheDocument();
    });
    const post = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
    expect(post?.[0]).toBe("/api/me/unpaid-order/ORD00000007/not-now");
  });

  it("shows how to pay an unpaid order paid by hand", async () => {
    const order = { ord: "ORD00000008", product_id: "lite", size_cents: 1_000_000, price_cents: 5_500, created_at: 0, provider: "bank", pay_url: "", pay_instructions: "Bank transfer to the firm's account", pay_reference: "ORD00000008" };
    renderWith(<UnpaidNotice />, fakeAuth(), fakeFetch([["GET", "/me/unpaid-order", 200, { order }]]));
    expect(await screen.findByText("Bank transfer to the firm's account")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Go to payment" })).not.toBeInTheDocument();
  });

  it("completes a sandbox payment from the reminder", async () => {
    const order = { ord: "ORD00000009", product_id: "lite", size_cents: 1_000_000, price_cents: 5_500, created_at: 0, provider: "sandbox", pay_url: "/dev/payments/ORD00000009/complete" };
    const fetcher = fakeFetch([
      ["GET", "/me/unpaid-order", 200, { order }],
      ["POST", "/dev/payments/ORD00000009/complete", 200, { status: "provisioned" }],
    ]);
    renderWith(<UnpaidNotice />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Complete payment (sandbox)" }));
    expect(await screen.findByText("Payment received. Your account opens in a moment under Accounts.")).toBeInTheDocument();
  });

  it("shows no reminder for a link it cannot use, or when there is none", async () => {
    const order = { ord: "ORD00000010", product_id: "lite", size_cents: 1_000_000, price_cents: 5_500, created_at: 0, provider: "x", pay_url: "http://pay.example.com/invoice" };
    for (const body of [{ order }, { order: null }]) {
      cleanup();
      const fetcher = fakeFetch([["GET", "/me/unpaid-order", 200, body]]);
      const { container } = renderWith(<UnpaidNotice />, fakeAuth(), fetcher);
      await waitFor(() => {
        expect(fetcher).toHaveBeenCalled();
      });
      await act(async () => {
        await new Promise((done) => setTimeout(done, 10));
      });
      expect(container).toBeEmptyDOMElement();
    }
  });

  it("shows no review request when there is none", async () => {
    const fetcher = fakeFetch([["GET", "/me/review-request", 200, { request: null }]]);
    const { container } = renderWith(<ReviewNotice />, fakeAuth(), fetcher);
    await waitFor(() => {
      expect(fetcher).toHaveBeenCalled();
    });
    await act(async () => {
      await new Promise((done) => setTimeout(done, 10));
    });
    expect(container).toBeEmptyDOMElement();
  });

  const KEY = "B" + "A".repeat(86);
  const PHONE: PushAddress = { endpoint: "https://fcm.googleapis.com/fcm/send/abc", p256dh: "BA", auth: "AA" };

  function fakeBrowser(on: PushAddress | null, supported = true, denied = false) {
    let current = on;
    let off = false;
    const browser: PushBrowser = {
      supported: () => supported,
      current: () => Promise.resolve(current),
      subscribe: vi.fn((key: string) => {
        if (denied) return Promise.reject(new PushDenied());
        expect(key).toBe(KEY);
        current = PHONE;
        return Promise.resolve(PHONE);
      }),
      unsubscribe: vi.fn(() => {
        const was = current?.endpoint ?? null;
        current = null;
        return Promise.resolve(was);
      }),
      permission: () => (denied ? "denied" : "default"),
      offHere: () => off,
      setOffHere: (value: boolean) => {
        off = value;
      },
    };
    return browser;
  }

  it("hides browser notifications while the firm has them off", async () => {
    const fetcher = fakeFetch([["GET", "/me/push", 200, { key: null, browsers: 0 }]]);
    const { container } = renderWith(<PushSwitch browser={fakeBrowser(null)} />, fakeAuth(), fetcher);
    await act(() => new Promise((r) => setTimeout(r, 0)));
    expect(container).toBeEmptyDOMElement();
  });

  it("turns browser notifications on and off in this browser", async () => {
    let sent: unknown = null;
    const fetcher = vi.fn<typeof fetch>((input, init) => {
      const path = (input as string).replace(/^\/api/, "");
      const method = init?.method ?? "GET";
      if (method === "GET" && path === "/me/push") return Promise.resolve(new Response(JSON.stringify({ key: KEY, browsers: 0 })));
      if (method === "POST") {
        sent = { path, body: JSON.parse(init?.body as string) as unknown };
        return Promise.resolve(new Response(JSON.stringify({ on: path === "/me/push", browsers: 1 }), { status: path === "/me/push" ? 201 : 200 }));
      }
      return Promise.reject(new Error(`no route ${method} ${path}`));
    });
    const browser = fakeBrowser(null);
    renderWith(<PushSwitch browser={browser} />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Turn on" }));
    expect(await screen.findByRole("button", { name: "Turn off" })).toBeInTheDocument();
    expect(sent).toEqual({ path: "/me/push", body: PHONE });
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByRole("button", { name: "Turn on" })).toBeInTheDocument();
    expect(sent).toEqual({ path: "/me/push/off", body: { endpoint: PHONE.endpoint } });
    expect(browser.offHere()).toBe(true); // turned off here: not offered again here
  });

  it("says so when the browser blocks notifications or cannot show them", async () => {
    const fetcher = fakeFetch([["GET", "/me/push", 200, { key: KEY, browsers: 0 }]]);
    renderWith(<PushSwitch browser={fakeBrowser(null, true, true)} />, fakeAuth(), fetcher);
    await userEvent.click(await screen.findByRole("button", { name: "Turn on" }));
    expect(await screen.findByText(/blocks notifications from the portal/)).toBeInTheDocument();
    cleanup();
    renderWith(<PushSwitch browser={fakeBrowser(null, false)} />, fakeAuth(), fetcher);
    expect(await screen.findByText(/add the portal to your home screen/)).toBeInTheDocument();
  });
});
