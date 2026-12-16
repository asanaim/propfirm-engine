import { formatDate } from "../lib/money";
import { screen, within } from "@testing-library/react";
import { OPEN } from "../components/SiteStatus";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { type Proof, ProofPage, utcDay, utcMinute } from "./ProofPage";

const PROOF: Proof = {
  on: true,
  as_of: Date.UTC(2026, 11, 11, 10, 28, 30),
  window_days: 90,
  min_payouts: 5,
  payout_times: { count: 12, median_hours: 7, slowest_hours: 30 },
  payouts_delayed: false,
  payouts_delayed_since: null,
  reserve: { k: "1.85", state: "normal" },
  rule_versions: [{ product: "one-step", name: "1 Step", stages: [{ stage: "s1", rsv_id: "one-step-s1-v4" }, { stage: "funded", rsv_id: "one-step-funded-v3" }] }],
  payouts: null,
};
const TX = "0x" + "0123456789abcdef".repeat(4);
const signedOut = fakeAuth({ status: "anonymous", session: null });

describe("the proof page (build plan step 6, D-15.45)", () => {
  it("shows the figures the records give", async () => {
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, PROOF]]));
    expect(await screen.findByRole("heading", { level: 1, name: "Proof from our records" })).toBeInTheDocument();
    expect(screen.getByText("In the last 90 days we paid 12 payouts. Half were paid within 7 hours of the request, and the slowest took 30 hours.")).toBeInTheDocument();
    expect(screen.getByText("Our reserve covers 1.85 times what we owe and may owe traders.")).toBeInTheDocument();
    expect(screen.getByText("Coverage: Normal")).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("1 Step: Stage 1 one-step-s1-v4, Funded one-step-funded-v3");
    expect(screen.getByText("Figures as of 2026-12-11 10:28 UTC.")).toBeInTheDocument();
  });

  it("shows no time until enough payouts were paid, and no reserve when none is published", async () => {
    const early: Proof = { ...PROOF, payout_times: null, reserve: null };
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, early]]));
    expect(await screen.findByText("Fewer than 5 payouts were paid in the last 90 days, so no time is shown yet.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Reserve coverage" })).not.toBeInTheDocument();
  });

  it("repeats a published payout delay", async () => {
    const late: Proof = { ...PROOF, payouts_delayed: true, payouts_delayed_since: Date.UTC(2026, 11, 9) };
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, late]]));
    expect(await screen.findByText(new RegExp(`Payouts are taking longer than usual since ${formatDate(Date.UTC(2026, 11, 9))}`))).toBeInTheDocument();
  });

  it("says so when nothing is owed, and when the page is switched off", async () => {
    const owed: Proof = { ...PROOF, reserve: { k: null, state: "normal" } };
    const { unmount } = renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, owed]]));
    expect(await screen.findByText("Nothing is owed to traders right now.")).toBeInTheDocument();
    unmount();
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, { on: false }]]));
    expect(await screen.findByText("This page is not published.")).toBeInTheDocument();
  });

  it("is linked from every page's footer", async () => {
    window.matchMedia = vi.fn(() => ({ matches: false }) as MediaQueryList);
    const { Layout } = await import("../components/Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), fakeFetch([["GET", "/site/status", 200, OPEN], ["GET", "/site", 200, {}]]));
    expect(within(screen.getByRole("contentinfo")).getByRole("link", { name: "Proof" })).toHaveAttribute("href", "/proof");
  });

  it("lists the last payouts paid with their transaction hashes (D-15.46)", async () => {
    const listed: Proof = {
      ...PROOF,
      payouts: [
        { paid_at: Date.UTC(2026, 11, 10, 23, 30), name: "Ada L.", amount_cents: 160000, currency: "USDT", network: "ERC20", tx: TX },
        { paid_at: Date.UTC(2026, 11, 9, 8), name: "Bo K.", amount_cents: 52050, currency: "USDT", network: "TRC20", tx: null },
      ],
    };
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, listed]]));
    const table = await screen.findByRole("table", { name: "Recent payouts" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("2026-12-10Ada L.$1,600.00 USDTERC20" + TX);
    expect(rows[2]).toHaveTextContent("2026-12-09Bo K.$520.50 USDTTRC20Not published");
  });

  it("says so when the list is empty, and shows none when it is not published", async () => {
    const empty: Proof = { ...PROOF, payouts: [] };
    const { unmount } = renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, empty]]));
    expect(await screen.findByText("No payout was paid in the last 90 days.")).toBeInTheDocument();
    unmount();
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, PROOF]]));
    await screen.findByRole("heading", { level: 1, name: "Proof from our records" });
    expect(screen.queryByRole("heading", { name: "Recent payouts" })).not.toBeInTheDocument();
  });

  it("shows the monthly reports, with the denials by ground (D-15.47)", async () => {
    const months: Proof = {
      ...PROOF,
      monthly_reports: [
        {
          month: "2026-11",
          payouts_paid: 6,
          amount_paid_cents: 1250050,
          payout_times: { count: 6, median_hours: 9, slowest_hours: 41 },
          payouts_denied: 3,
          denied_by_ground: [{ ground: "prohibited_strategy", count: 2 }, { ground: "not_given", count: 1 }],
        },
        { month: "2026-10", payouts_paid: 2, amount_paid_cents: 40000, payout_times: null, payouts_denied: 0, denied_by_ground: [] },
      ],
    };
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, months]]));
    const table = await screen.findByRole("table", { name: "Monthly reports" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("2026-116$12,500.509 hours41 hours3A forbidden trading practice: 2No ground recorded: 1");
    expect(rows[2]).toHaveTextContent("2026-102$400.00--0");
  });

  it("says so when no month is complete, and shows no report when none is published", async () => {
    const { unmount } = renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, { ...PROOF, monthly_reports: [] }]]));
    expect(await screen.findByText("No month is complete since our first payout request.")).toBeInTheDocument();
    unmount();
    renderWith(<ProofPage />, signedOut, fakeFetch([["GET", "/site/proof", 200, PROOF]]));
    await screen.findByRole("heading", { level: 1, name: "Proof from our records" });
    expect(screen.queryByRole("heading", { name: "Monthly reports" })).not.toBeInTheDocument();
  });

  it("writes days in UTC", () => {
    expect(utcDay(Date.UTC(2026, 0, 2, 23, 59))).toBe("2026-01-02");
  });

  it("writes times in UTC to the minute", () => {
    expect(utcMinute(Date.UTC(2026, 0, 2, 3, 4, 59))).toBe("2026-01-02 03:04 UTC");
  });
});
