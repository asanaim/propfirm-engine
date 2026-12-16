import { screen } from "@testing-library/react";
import type { Me } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { OffersPage, trialUnused } from "./OffersPage";

const ME = { cif: "CIF00000001", email: "ada@example.com", full_name: "Ada Trader", date_of_birth: "1990-05-17", residence_country: "DE", status: "active", created_at: 0, accounts: [], orders: [], progressions: [], onboardings: [] } as unknown as Me;
const REFERRALS = { on: true, spend: true, stopped: false, held: false, usable_cents: 4_400 };

describe("my offers (D-15.77)", () => {
  it("knows whether the free trial was used", () => {
    expect(trialUnused({ accounts: [] })).toBe(true);
    expect(trialUnused({ accounts: [{ rsv_id: "lite-trial" }] } as unknown as Me)).toBe(false);
  });

  it("lists the retake, the trial, spendable commission and the code hint", async () => {
    renderWith(
      <OffersPage />,
      fakeAuth(),
      fakeFetch([
        ["GET", "/me", 200, ME],
        ["GET", "/me/retakes", 200, [{ of_ord: "ORD00000001", product_id: "lite", size_cents: 1_000_000, list_price_cents: 5_500, discount_percent: "10", price_cents: 4_950 }]],
        ["GET", "/trial", 200, { on: true, product_id: "lite", size_cents: 1_000_000, days: 14 }],
        ["GET", "/catalogue", 200, [{ id: "lite", name: "Lite" }]],
        ["GET", "/me/referrals", 200, REFERRALS],
      ]),
    );
    expect(await screen.findByRole("heading", { name: "Retake $10K Lite" })).toBeInTheDocument();
    expect(screen.getByText(/\$49\.50 instead of \$55\.00: 10 % off/)).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Free trial" })).toBeInTheDocument();
    expect(await screen.findByText(/\$44\.00 of your partner commission/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Discount code" })).toBeInTheDocument();
  });

  it("says so when nothing is on offer", async () => {
    renderWith(
      <OffersPage />,
      fakeAuth(),
      fakeFetch([
        ["GET", "/me", 200, { ...ME, accounts: [{ acc: "ACC00000001", rsv_id: "lite-trial" }] }],
        ["GET", "/me/retakes", 200, []],
        ["GET", "/trial", 200, { on: true, product_id: "lite", size_cents: 1_000_000, days: 14 }],
        ["GET", "/catalogue", 200, []],
        ["GET", "/me/referrals", 200, { ...REFERRALS, usable_cents: 0 }],
      ]),
    );
    expect(await screen.findByText("No offers for you right now.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Free trial" })).not.toBeInTheDocument();
  });
});
