/** Regressions from the second external audit pass (Dec 2026), portal:
D04 provider links, D05 one API client for the session, D09 the balance
curve, D10 loss limits of an account that ended, D11 daily candles, D12
orders and stops, D13 the API client and the stream, D14 the simulator. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserManager } from "oidc-client-ts";
import { ApiProvider, useApi } from "./api/ApiProvider";
import { ApiError, createApi, parseEvents } from "./api/client";
import type { LiveAccount, LivePosition, Market } from "./api/types";
import { useAccountStream } from "./api/useAccountStream";
import { AuthContext, AuthProvider } from "./auth/AuthProvider";
import { balancePoints } from "./components/Gauges";
import { SubscriptionLinkPage } from "./components/Newsletter";
import { OrderTicket } from "./components/OrderTicket";
import { PositionRow } from "./components/PositionRow";
import { Button } from "./components/ui";
import { outsideLink, SANDBOX_KYC, SANDBOX_PAYMENT } from "./lib/links";
import { simulate } from "./lib/simulator";
import { tradingDayStart } from "./lib/tradingDay";
import { objectives } from "./pages/AccountPage";
import { fakeAuth, fakeFetch, renderWith } from "./test-utils";

describe("D04: links from a provider", () => {
  it("takes only the API's own sandbox routes, exactly", () => {
    expect(SANDBOX_PAYMENT.test("/dev/payments/ORD00000001/complete")).toBe(true);
    expect(SANDBOX_KYC.test("/dev/kyc/sbx-1a2b/complete")).toBe(true);
    for (const bad of ["/dev/kyc/../../me/payouts/PO00000001/cancel", "/dev/../me/trial", "/dev/payments/x/complete/../../y", "/dev/kyc/a b/complete"]) {
      expect(SANDBOX_KYC.test(bad) || SANDBOX_PAYMENT.test(bad)).toBe(false);
    }
  });

  it("opens only https links", () => {
    expect(outsideLink("https://pay.example.com/i/1")).toBe("https://pay.example.com/i/1");
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "http://pay.example.com", "/me/trial", "not a url"]) expect(outsideLink(bad)).toBeNull();
  });
});

const events = { addUserLoaded: vi.fn(), addUserUnloaded: vi.fn(), removeUserLoaded: vi.fn(), removeUserUnloaded: vi.fn(), addAccessTokenExpired: vi.fn(), removeAccessTokenExpired: vi.fn(), addSilentRenewError: vi.fn(), removeSilentRenewError: vi.fn() };

describe("D05: one API client while sign-in settles or renews", () => {
  it("redeems a confirm link once and says so", async () => {
    window.history.pushState({}, "", "/subscribe/confirm");
    const manager = {
      getUser: vi.fn(() => Promise.resolve(null)),
      signinSilent: vi.fn(() => new Promise((_, no) => setTimeout(() => { no(new Error("login_required")); }, 30))),
      events,
    } as unknown as UserManager;
    let used = false;
    const fetcher = vi.fn(() => {
      const first = !used;
      used = true;
      return Promise.resolve(new Response(JSON.stringify({ confirmed: first }), { status: 200 }));
    });
    render(
      <AuthProvider manager={manager}>
        <ApiProvider base="/api" fetcher={fetcher as unknown as typeof fetch}>
          <SubscriptionLinkPage action="confirm" token="abcdefghij1234567890" />
        </ApiProvider>
      </AuthProvider>,
    );
    await act(() => new Promise((r) => setTimeout(r, 120)));
    expect(fetcher).not.toHaveBeenCalled(); // L20: sent only on the button
    fireEvent.click(screen.getByRole("button", { name: "Confirm my subscription" }));
    await act(() => new Promise((r) => setTimeout(r, 50)));
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/You are subscribed/)).toBeInTheDocument();
  });

  it("keeps the client when a silent renewal loads a new user", async () => {
    let loaded: (u: unknown) => void = () => {};
    const manager = {
      getUser: vi.fn(() => Promise.resolve({ expired: false, access_token: "a", profile: { sub: "u1" } })),
      signinSilent: vi.fn(),
      events: { ...events, addUserLoaded: (f: (u: unknown) => void) => { loaded = f; } },
    } as unknown as UserManager;
    const seen = new Set<unknown>();
    function Probe() {
      seen.add(useApi());
      return null;
    }
    render(
      <AuthProvider manager={manager}>
        <ApiProvider base="/api">
          <Probe />
        </ApiProvider>
      </AuthProvider>,
    );
    await act(() => new Promise((r) => setTimeout(r, 20)));
    act(() => { loaded({ expired: false, access_token: "b", profile: { sub: "u1" } }); });
    await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(seen.size).toBe(1);
  });
});

describe("D09: the balance curve", () => {
  it("follows corrections and scaling, from the balance as opened", () => {
    const pts = balancePoints(
      [
        { type: "AccountOpened", ts: 1, initial_balance_cents: 100_000 },
        { type: "PositionClosed", ts: 2, pnl_cents: 2_000 },
        { type: "BalanceCorrected", ts: 3, amount_cents: 5_000, balance_cents: 107_000 },
        { type: "AccountScaled", ts: 4, add_cents: 25_000, initial_balance_cents: 125_000, balance_cents: 132_000 },
        { type: "CommissionCharged", ts: 5, commission_cents: 500 },
      ],
      125_000, // the account's initial balance now, after the scaling step
    );
    expect(pts.map((p) => p.cents)).toEqual([100_000, 102_000, 107_000, 132_000, 131_500]);
  });
});

describe("D10: loss limits of an account that ended", () => {
  const base = { balance_cents: 1_000_000, equity_cents: 1_000_000, daily_floor_cents: 950_000, max_floor_cents: 900_000, target_balance_cents: 1_080_000, trading_days: 1, consistency_ok: true, rules: { min_trading_days: 0, consistency_percent: null } };
  it.each([
    ["expired", "not broken · the trial ended", "done"],
    ["voided", "not broken · the account was voided", "done"],
    ["breached", "breached", "failed"],
  ])("%s", (status, detail, state) => {
    const items = objectives({ ...base, status } as unknown as LiveAccount);
    for (const label of ["Daily loss limit", "Maximum loss"]) expect(items.find((i) => i.label === label)).toMatchObject({ detail, state });
  });
});

describe("D11: daily candles", () => {
  // as the API buckets them (PostgreSQL, the projector's _TRADING_DAY), across both clock changes
  it.each([
    [1_763_744_400_000, 1_763_676_000_000],
    [1_763_762_399_000, 1_763_676_000_000],
    [1_763_762_400_000, 1_763_762_400_000], // 17:00 New York opens the next day
    [1_773_003_600_000, 1_773_003_600_000], // daylight saving starts (8 Mar 2026)
    [1_773_007_200_000, 1_773_003_600_000],
    [1_762_059_600_000, 1_762_030_800_000], // daylight saving ends (2 Nov 2025)
    [1_762_117_200_000, 1_762_030_800_000],
  ])("%i starts at %i", (at, start) => {
    expect(tradingDayStart(at)).toBe(start);
  });
});

describe("D12: orders and stops", () => {
  const MARKET: Market = { source: "synthetic", attribution: { text: "x", link: null, url: null }, symbols: [{ symbol: "EUR/USD", digits: 5 }, { symbol: "USD/JPY", digits: 3 }], intervals: ["1m"] };
  const QUOTES = { "EUR/USD": { symbol: "EUR/USD", bid: 109_995, ask: 110_005, mid: 110_000, source_ts: 1, digits: 5, frozen: false, blocked: false } };

  it("a busy Button stays disabled whatever the caller passes", () => {
    render(<Button busy disabled={false}>Buy</Button>);
    expect(screen.getByRole("button", { name: "Buy" })).toBeDisabled();
  });

  it("a double click sends one order; Enter sends none; each order has its own id", async () => {
    let release = () => {};
    const bodies: unknown[] = [];
    const fetcher = vi.fn<typeof fetch>((_, init) => {
      bodies.push(JSON.parse(init?.body as string));
      return new Promise((ok) => {
        release = () => { ok(new Response(JSON.stringify({ status: "done", events: [] }), { status: 200 })); };
      });
    });
    renderWith(<OrderTicket acc="ACC00000001" market={MARKET} quotes={QUOTES} disabled={false} />, fakeAuth(), fetcher);
    fireEvent.submit(screen.getByLabelText("Volume (lots)").closest("form") as HTMLFormElement);
    expect(fetcher).not.toHaveBeenCalled();
    const buy = screen.getByRole("button", { name: "Buy 0.10 EUR/USD at market" });
    fireEvent.click(buy);
    fireEvent.click(buy);
    await act(() => new Promise((r) => setTimeout(r, 0))); // the request goes out after the token
    expect(fetcher).toHaveBeenCalledTimes(1);
    await act(async () => { release(); await new Promise((r) => setTimeout(r, 0)); });
    fireEvent.click(buy);
    await act(async () => { release(); await new Promise((r) => setTimeout(r, 0)); });
    const [first, second] = bodies as { order_id: string }[];
    expect(first?.order_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(second?.order_id).not.toBe(first?.order_id);
  });

  it("switching symbol clears prices typed for the other one", async () => {
    renderWith(<OrderTicket acc="ACC00000001" market={MARKET} quotes={QUOTES} disabled={false} />, fakeAuth(), fakeFetch([]));
    await userEvent.type(screen.getByLabelText("Stop loss (optional)"), "1.095");
    await userEvent.selectOptions(screen.getByLabelText("Symbol"), "USD/JPY");
    expect(screen.getByLabelText("Stop loss (optional)")).toHaveValue("");
  });

  it("the stops form opens with the live stops, not an earlier draft", async () => {
    const fetcher = fakeFetch([["PUT", "/accounts/ACC00000001/positions/P1/stops", 200, { status: "done", events: [{ type: "StopsModified" }] }]]);
    const pos = { position_id: "P1", symbol: "EUR/USD", side: "buy", volume: 10, open_price: 110_000, opened_at: 1, stop_loss: 109_500, take_profit: 111_000, current_price: 110_100, pnl_cents: 1_000 } as unknown as LivePosition;
    const auth = fakeAuth();
    const ui = (p: LivePosition) => (
      <AuthContext.Provider value={auth}>
        <ApiProvider base="/api" fetcher={fetcher}>
          <table><tbody><PositionRow acc="ACC00000001" position={p} digits={5} canTrade /></tbody></table>
        </ApiProvider>
      </AuthContext.Provider>
    );
    const { rerender } = render(ui(pos));
    await userEvent.click(screen.getByRole("button", { name: /change stops/i }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    rerender(ui({ ...pos, stop_loss: 109_800 })); // the trailing stop moved it
    await userEvent.click(screen.getByRole("button", { name: /change stops/i }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(JSON.parse(fetcher.mock.calls[0]?.[1]?.body as string)).toEqual({ stop_loss: 109_800, take_profit: 111_000 });
  });
});

describe("D13: the API client and the stream", () => {
  it("turns a proxy's HTML error into an ApiError", async () => {
    const api = createApi("/api", () => Promise.resolve(null), () => Promise.resolve(new Response("<html>502 Bad Gateway</html>", { status: 502 })));
    const err = (await api.get("/catalogue").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code]).toEqual([502, "unreachable"]);
  });

  it("reads events with CRLF line ends", () => {
    const seen: unknown[] = [];
    const rest = parseEvents('event: account\r\ndata: {"ok":true}\r\n\r\nevent: quotes\r\ndata: {}', (n, d) => { seen.push([n, d]); });
    expect(seen).toEqual([["account", { ok: true }]]);
    expect(rest).toBe("event: quotes\ndata: {}");
  });

  it("opens no stream when not signed in", async () => {
    const fetcher = vi.fn<typeof fetch>(() => Promise.resolve(new Response("{}", { status: 401 })));
    function Probe() {
      useAccountStream("ACC00000001", false);
      return null;
    }
    renderWith(<Probe />, fakeAuth({ status: "anonymous" }), fetcher);
    await act(() => new Promise((r) => setTimeout(r, 30)));
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("D14: the simulator", () => {
  it("a blown curve stays at zero", () => {
    const res = simulate({ capital: 100, winRate: 50, rrr: 2, trades: 50, lines: 10, risk: { kind: "amount", value: 100 }, seed: 1 });
    expect(res.curves.some((c) => c.includes(0))).toBe(true);
    for (const c of res.curves) {
      const z = c.indexOf(0);
      if (z >= 0) expect(c.slice(z).every((v) => v === 0)).toBe(true);
    }
  });
});
