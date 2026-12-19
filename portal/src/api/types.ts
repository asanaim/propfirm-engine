/** Shapes the API returns (see src/propfirm/api/app.py). Money is integer
cents, times integer UTC milliseconds, percentages exact text. */

export interface Stage {
  stage: "s1" | "s2" | "funded";
  rsv_id: string;
  profit_target_percent: string | null;
  max_loss_percent: string | null;
  max_loss_kind: "static" | "trailing" | "trailing_eod"; // trailing_eod: on the balance at each 17:00 New York close
  daily_loss_percent: string | null;
  min_trading_days: number;
  consistency_percent: string | null;
  consistency_at_pass: boolean;
  target_basis: "closed_balance" | "equity";
  flat_to_pass: boolean; // no open position or pending order to pass
  tie_rule: "breach_wins" | "pass_wins";
  news_restricted: boolean; // restricted news windows bind this stage (funded only, as FTMO)
  floor_restarts_after_payout?: boolean; // trailing loss: a payout lowers the floor again (older Instant only)
  news_breaches?: boolean; // funded: entries cancelled when a news window opens; a fill inside ends the account
  flat_before_breaks?: boolean; // funded: made flat shortly before a market break of 2 hours or more
  floor_locks_at_start?: boolean; // trailing loss: the floor stops rising at the starting balance
}

export interface Product {
  id: string;
  name: string;
  profit_split_percent: string;
  split_after_payouts?: number | null; // the ladder: the payout rung, after this many paid payouts
  split_percent_after_payouts?: string | null;
  code_discount_max_percent: string | null;
  repeat_discount_percent: string[];
  retake_discount_percent?: string | null; // one retake after a breach, same size
  code_free_sizes_cents?: number[]; // sizes on which no discount code is valid
  addons?: { id: string; price_percent: string }[]; // on sale with this product
  fee_refund_with_payout: number | null;
  sizes: { size_cents: number; price_cents: number }[];
  stages: Stage[];
}

export interface Order {
  ord: string;
  product_id: string;
  size_cents: number;
  list_price_cents: number;
  discount_kind: string | null;
  discount_percent: string | null;
  discount_code: string | null;
  price_cents: number;
  rsv_id: string;
  status: string;
  acc: string | null;
  failure: string | null;
  created_at: number;
  paid_at: number | null;
}

export interface PlacedOrder extends Order {
  /** where to pay: the sandbox, or the provider's hosted page; empty for a method paid by hand */
  pay_url: string;
  /** a method paid by hand (a bank transfer): how to pay, and the reference to quote (D-14.24) */
  pay_instructions?: string;
  pay_reference?: string;
  /** paid at once with the partner's commission (D-15.59) */
  paid_with?: "commission";
}

export interface AccountRecord {
  acc: string;
  ord: string;
  product_id: string;
  rsv_id: string;
  size_cents: number;
  stage: string;
  progression: string | null;
  onboarding: string | null;
  created_at: number;
}

export interface Customer {
  cif: string;
  email: string;
  full_name: string;
  date_of_birth: string;
  residence_country: string;
  status: string;
  created_at: number;
}

/** A stage passed (PRG): the evaluation account and what it led to. */
export interface Progression {
  prg: string;
  ord: string;
  product_id: string;
  size_cents: number;
  from_acc: string;
  from_stage: string;
  to_stage: string | null;
  status: string;
  to_acc: string | null;
  passed_at: number;
}

export interface Me extends Customer {
  accounts: AccountRecord[];
  orders: Order[];
  progressions: Progression[];
  onboardings: Onboarding[];
}

/** One row of the public leaderboard. */
export interface LeaderboardRow {
  rank: number;
  name: string;
  country: string;
  product_id: string;
  size_cents: number;
  gain_cents: number;
  gain_basis_points: number;
  equity_cents?: number; // D-15.85
}

/** One account size's own board (D-15.85). */
export interface LeaderboardSize {
  size_cents: number;
  rows: LeaderboardRow[];
}

/** Funded onboarding (ONB): identity check, review, contract, signature. */
export type OnboardingStatus =
  | "verification"
  | "verification_declined"
  | "checks"
  | "review"
  | "rejected"
  | "contract"
  | "signature"
  | "signed"
  | "provisioned"
  | "failed";

export interface Onboarding {
  onb: string;
  cif: string;
  source: string;
  prg: string | null;
  ord: string | null;
  product_id: string;
  size_cents: number;
  rsv_id: string;
  status: OnboardingStatus;
  kyc: string | null;
  kyc_attempts: number;
  acc: string | null;
  contract: string | null;
  failure: string | null;
  created_at: number;
  verification_url?: string | null;
}

export interface Contract {
  contract: string;
  template: string;
  sha256: string;
  draft: boolean;
  body: string;
  created_at: number;
}

export interface Wallet {
  wal: string;
  network: string;
  address: string;
  added_at: number;
  /** When payouts may first go to it (the policy's cooling-off; D-15.76). */
  usable_at?: number;
}

export interface EligibilityCheck {
  name: string;
  status: string; // "pass", "fail", ...
  detail: string;
}

export interface Eligibility {
  acc: string;
  as_of: number;
  eligible: boolean;
  basis: string;
  payable_cents: number;
  split_percent: string;
  trader_share_cents: number;
  firm_share_cents: number;
  fee_refund_cents: number;
  trader_amount_cents: number;
  debit_cents: number;
  trading_days: number;
  opens_at: number | null;
  checks: EligibilityCheck[];
}

export type PayoutStatus =
  | "requested"
  | "approved"
  | "debited"
  | "sent"
  | "paid"
  | "denied"
  | "cancelled"
  | "failed";

export interface Payout {
  po: string;
  acc: string;
  cif: string;
  wal: string;
  requested_at: number;
  trader_amount_cents: number;
  debit_cents: number;
  status: PayoutStatus;
  approvals: number;
  debited_at: number | null;
  paid_at: number | null;
  provider_ref: string | null;
  failure: string | null;
  /** D-14.25: the withdrawal method, its charge, and what reaches the trader */
  method_id?: string | null;
  charge_cents?: number;
  net_cents?: number;
}

export interface Registration {
  full_name: string;
  date_of_birth: string; // YYYY-MM-DD
  residence_country: string; // ISO 3166-1 alpha-2
}

export interface LivePosition {
  position_id: string;
  symbol: string;
  side: "buy" | "sell";
  volume: number; // hundredths of a lot
  open_price: number; // points
  opened_at: number;
  stop_loss: number | null;
  take_profit: number | null;
  current_price: number; // what it would close at now (bid for a buy, ask for a sell)
  pnl_cents: number; // floating, at current_price (display)
}

export interface LivePendingOrder {
  request: {
    order_id: string;
    symbol: string;
    side: "buy" | "sell";
    order_type: "market" | "limit" | "stop";
    volume: number;
    level: number | null;
    stop_loss: number | null;
    take_profit: number | null;
  };
  placed_at: number;
}

/** A working trailing order (M09): a trailing buy or sell (`entry`), or a
position's trailing stop. Levels, distance and step are integer points. */
export interface LiveTrailingOrder {
  order_id: string;
  symbol: string;
  side: "buy" | "sell"; // the position's side: opened by an entry, protected by a stop
  kind: "entry" | "stop";
  volume: number | null; // entries only
  position_id: string | null; // stops only
  distance: number;
  step: number;
  level: number; // the current trigger level
  moved_at: number; // engine time of the price that set the level (ms UTC)
  moved_seq: number; // that price update's id
  placed_at: number;
}

/** GET /accounts/{acc} and the stream's `account` event (engine live state). */
export interface LiveAccount {
  account_id: string;
  rsv_id: string;
  status: "active" | "breached" | "passed" | "voided" | "expired";
  locked: boolean;
  balance_cents: number;
  equity_cents: number;
  used_margin_cents: number;
  free_margin_cents: number;
  initial_balance_cents: number;
  daily_floor_cents: number;
  max_floor_cents: number;
  daily_loss_limit_cents: number;
  max_loss_limit_cents: number;
  next_reset_ts: number;
  next_daily_floor_cents: number;
  consistency_ok: boolean;
  target_balance_cents: number | null;
  rules: Stage;
  trading_days: number;
  positions: LivePosition[];
  pending_orders: LivePendingOrder[];
  trailing_orders: LiveTrailingOrder[];
  engine_ts: number;
  loss_warnings?: LossWarnings | null; // absent from older servers; null when switched off
}

/** One loss limit's early warning: share used (rounded down) and the warning level reached. */
export interface LossWarning {
  used_percent: number;
  level: number | null;
}

/** Early warnings before a breach (D-15.48): a portal notice only. */
export interface LossWarnings {
  levels: number[];
  daily: LossWarning;
  max: LossWarning;
}

/** One day or one symbol in the best day meter: profit and its share (rounded up). */
export interface BestDayRow {
  cents: number;
  share_percent: number | null;
}

/** The best day rule meter (D-15.49): a portal view of the consistency rule. */
export interface BestDayMeter {
  limit_percent: string;
  applies: "pass" | "payout" | "none";
  since_day: number | null;
  total_cents: number;
  best_day: number | null;
  best_cents: number;
  best_share_percent: number | null;
  met: boolean;
  trading_days: number;
  days: (BestDayRow & { day: number })[];
  symbols: (BestDayRow & { symbol: string })[];
}

/** GET /accounts/{acc}/days (D-15.67): the account's statistics and one row
per trading day, named by the New York date it closes on. */
export interface DailyResults {
  stats: {
    trades: number;
    wins: number;
    losses: number;
    win_rate_percent: string | null;
    net_cents: number;
    avg_profit_cents: number;
    avg_loss_cents: number;
    reward_to_risk: string | null;
    profit_factor: string | null;
    expectancy_cents: number;
    sharpe_per_trade: string | null;
    lots: number; // hundredths of a lot
  };
  days: {
    day: number; // the day's 17:00 New York start, ms UTC
    date: string; // "YYYY-MM-DD", the New York date it closes on
    trades: number;
    wins: number;
    losses: number;
    lots: number;
    result_cents: number; // the engine's daily figure: closes, commissions and swaps
  }[];
}

/** One fill in the breach replay: an opening or a close (prices in points). */
export interface ReplayTrade {
  ts: number;
  fill: "open" | "close";
  position_id: string;
  symbol: string;
  side: "buy" | "sell";
  volume: number;
  price: number;
  pnl_cents: number | null;
  reason: string | null;
}

/** The breach replay (D-15.60): the one minute prices around a breach, the
fills and the limit figures, for the screen only (no download). */
export interface BreachReplay {
  breach: {
    ts: number;
    reasons: string[];
    equity_cents: number;
    daily_floor_cents: number;
    max_floor_cents: number;
    rsv_id: string;
  };
  day: { ts: number; base_cents: number; daily_floor_cents: number; max_floor_cents: number } | null;
  window: { start: number; end: number };
  interval: string;
  trades: ReplayTrade[];
  prices: { symbol: string; digits: number | null; bars: Bar[] }[];
}

/** One answer set of "Help me choose" (D-15.51) and the product and size it leads to.
`budget_cents` 0: no limit. `reasons`: why the pick differs from the answers. */
export interface ChooserPick {
  stages: number;
  big_days: boolean;
  budget_cents: number;
  product_id: string;
  size_cents: number;
  price_cents: number;
  reasons: ("best_day_rule" | "stages" | "budget" | "over_budget")[];
}

/** "Help me choose" on the challenges page (D-15.51): the answers offered and every pick. */
export interface Chooser {
  on: boolean;
  stages: number[];
  budgets_cents: number[];
  picks: ChooserPick[];
}

export interface Quote {
  symbol: string;
  bid: number | null;
  ask: number | null;
  mid: number | null;
  source_ts: number | null;
  digits: number;
  frozen: boolean;
  open?: boolean; // inside its trading hours (absent from older servers: open)
  blocked: boolean;
}

/** The price source, to show beside every chart and price table. */
export interface Attribution {
  text: string; // e.g. "Data provided by Twelve Data"
  link: string | null; // the part of the text that links ("Twelve Data")
  url: string | null;
}

export interface Market {
  source: "synthetic" | "twelve_data";
  attribution: Attribution;
  symbols: { symbol: string; digits: number }[];
  intervals: string[];
}

export interface Bar {
  time: number; // ms UTC, the bar's start
  open: number; // points
  high: number;
  low: number;
  close: number;
  updates: number;
}

/** The trader's referral code and what it earned (D-14.15). */
/** One line of the commission statement (D-15.53): an accrual is held until
`available_at`, then available, unless taken back; a clawback is negative. */
export interface ReferralLine {
  ord: string;
  kind: "accrued" | "clawback";
  amount_cents: number;
  available_at: number;
  ts: number;
  status: "held" | "available" | "taken_back";
}

/** A partner's own identity check for cash out (D-15.145). */
export interface PartnerIdentity {
  status: "none" | "pending" | "declined" | "not_matching" | "attempts_used" | "verified";
  verification_url: string | null;
  attempts_left: number;
  reasons: string[];
}

export interface Referrals {
  on: boolean;
  code: string | null;
  commission_percent: string;
  holdback_days: number;
  referred: number;
  bought: number;
  earned_cents: number;
  taken_back_cents: number;
  held_cents: number;
  accrued_cents: number; // earned less taken back
  available_cents: number;
  entries: ReferralLine[];
  /** the traders referred, newest first, numbered, no name (D-15.82) */
  traders: ReferredTrader[];
  /** commission used (D-15.59): spent on challenges, cashed out in USDT */
  spend: boolean;
  cashout: boolean;
  cashout_min_cents: number;
  spent_cents: number; // less refunds returned as commission
  cashed_cents: number; // cash outs not denied or cancelled
  usable_cents: number; // available less spent less cashed out
  cashouts: CommissionCashout[];
  spends: CommissionSpend[];
  /** staff stopped this partner's commission (D-15.62): nothing new is
  earned, spent or cashed out until two of them resume it */
  stopped: boolean;
  /** a case is open on the partner (D-15.113): commission is still
  earned but not spent or cashed out until staff close the case */
  held: boolean;
}

/** A trader the partner referred (D-15.82): numbered by sign-up order;
commission on their first paid account, if earned, and if taken back. */
export interface ReferredTrader {
  n: number;
  signed_up_at: number;
  earned_at: number | null;
  commission_cents: number | null;
  taken_back_at: number | null;
}

/** A partner's USDT cash out of commission (D-15.59). */
export interface CommissionCashout {
  cco: string;
  amount_cents: number;
  requested_at: number;
  status: "requested" | "approved" | "denied" | "cancelled" | "sent" | "paid";
  waiting_for_second: boolean;
  history: { kind: string; ts: number }[];
}

/** An order paid with commission, and what a refund returned of it. */
export interface CommissionSpend {
  ord: string;
  amount_cents: number;
  ts: number;
  returned_cents: number;
}

/** The free trial on offer (D-13.17). */
export interface TrialOffer {
  on: boolean;
  product_id: string;
  size_cents: number;
  days: number;
}

/** A breached account the trader may retake at the retake price. */
export interface RetakeOffer {
  of_ord: string;
  product_id: string;
  size_cents: number;
  list_price_cents: number;
  discount_percent: string;
  price_cents: number;
}
