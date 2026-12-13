import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { LiveAccount, Me, Product } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { navigate } from "../router";
import { AccessPage, trialEnds } from "./AccessPage";
import { FirstAccount } from "./OverviewPage";

vi.mock("../router", async (original) => ({ ...(await original<typeof import("../router")>()), navigate: vi.fn() }));

const DAY = 86_400_000;
const OPENED = Date.UTC(2026, 11, 1, 9, 30);

const ME: Me = {
  cif: "CIF00000001",
  email: "a@example.com",
  full_name: "Ada Trader",
  date_of_birth: "1990-01-01",
  residence_country: "DE",
  status: "registered",
  created_at: 0,
  accounts: [
    { acc: "ACC00000001", ord: "ORD00000001", product_id: "lite", rsv_id: "lite-s1-v3-trial", size_cents: 1_000_000, stage: "s1", progression: null, onboarding: null, created_at: OPENED },
  ],
  orders: [],
  progressions: [],
  onboardings: [],
};

const LIVE = {
  account_id: "ACC00000001",
  status: "active",
  initial_balance_cents: 1_000_000,
  rules: { stage: "s1" },
} as unknown as LiveAccount;

function server(me: Me = ME) {
  const stream = `event: account\ndata: ${JSON.stringify(LIVE)}\n\n`;
  return vi.fn<typeof fetch>((input) => {
    const url = input as string;
    if (url.endsWith("/stream")) return Promise.resolve(new Response(stream, { status: 200 }));
    if (url === "/api/me") return Promise.resolve(new Response(JSON.stringify(me), { status: 200 }));
    if (url === "/api/trial") return Promise.resolve(new Response(JSON.stringify({ on: true, product_id: "lite", size_cents: 1_000_000, days: 14 }), { status: 200 }));
    return Promise.reject(new Error(`no route ${url}`));
  });
}

it("ends a trial the trial's days after it opened (D-15.81)", () => {
  expect(trialEnds({ created_at: OPENED }, 14)).toBe(OPENED + 14 * DAY);
});

it("tells a trial trader how to reach the account and when it ends, with no separate password", async () => {
  renderWith(<AccessPage acc="ACC00000001" />, fakeAuth(), server());
  const access = (await screen.findByRole("heading", { name: "Trading access" })).closest("section") as HTMLElement;
  expect(access).toHaveTextContent("Account numberACC00000001");
  expect(access).toHaveTextContent("Starting balance$10,000.00");
  expect(access).toHaveTextContent("PlatformPipridge web terminal, in this portal");
  expect(access).toHaveTextContent("There is no separate trading login or password to keep.");
  expect(within(access).getByRole("link", { name: "Open the terminal" })).toHaveAttribute("href", "/accounts/ACC00000001");
  const trial = (await screen.findByRole("heading", { name: "Free trial" })).closest("section") as HTMLElement;
  await waitFor(() => {
    expect(trial).toHaveTextContent("Ends");
  });
  expect(trial).toHaveTextContent("no payout and no next stage");
  expect(screen.getByRole("link", { name: "Access" })).toHaveAttribute("aria-current", "page");
});

it("shows no trial card on a paid account", async () => {
  const paid = { ...ME, accounts: ME.accounts.map((a) => ({ ...a, rsv_id: "lite-s1-v3" })) };
  renderWith(<AccessPage acc="ACC00000001" />, fakeAuth(), server(paid));
  expect(await screen.findByRole("heading", { name: "Trading access" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Free trial" })).not.toBeInTheDocument();
});

const LITE = { id: "lite", name: "Lite", sizes: [{ size_cents: 500_000, price_cents: 2_400 }, { size_cents: 1_000_000, price_cents: 4_400 }] } as unknown as Product;

it("gives a trader with no account the trial and the challenge, and opens the trial's access page", async () => {
  const fetcher = fakeFetch([
    ["GET", "/trial", 200, { on: true, product_id: "lite", size_cents: 1_000_000, days: 14 }],
    ["GET", "/catalogue", 200, [LITE]],
    ["POST", "/me/trial", 201, { ord: "ORD00000001", acc: "ACC00000001", status: "provisioned" }],
  ]);
  renderWith(<FirstAccount />, fakeAuth(), fetcher);
  const user = userEvent.setup();
  expect(await screen.findByText(/From \$24\.00/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Choose a challenge" })).toHaveAttribute("href", "/shop");
  await user.click(await screen.findByRole("button", { name: "Start free trial" }));
  await waitFor(() => {
    expect(navigate).toHaveBeenCalledWith("/accounts/ACC00000001/access");
  });
});

it("shows only the challenge when the trial is off", async () => {
  renderWith(<FirstAccount />, fakeAuth(), fakeFetch([["GET", "/trial", 200, { on: false, product_id: "lite", size_cents: 1_000_000, days: 14 }], ["GET", "/catalogue", 200, [LITE]]]));
  expect(await screen.findByText(/From \$24\.00/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Start free trial" })).not.toBeInTheDocument();
});
