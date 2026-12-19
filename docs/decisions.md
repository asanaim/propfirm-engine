# Owner decisions

Dated records of the decisions the owners took on the strategic review
(Prop Firm project document `claude/pipridge_strategic_review_v3.md`, 12 Nov
2026). Each record says what was decided and where it stands in the code.
A later decision supersedes an earlier one by a new record that names it;
records are never edited away.

## 12 Nov 2026

Q1, model. Approved: pipridge is completed as a platform and sold or
licensed to a foreign operator. The seller does not operate a firm, host
the platform or take trader money.

K1, payments. Card and crypto payment rails are both built as adapters the
operator switches on. Status: not built (work package WP6).

K2, catalogue. Lite (two step), 1 Step and Instant are sold, with a free
trial; Classic is off. Status: not built (product switches, free trial).

K3, daily loss. The trading day resets at 17:00 New York, from the higher
of balance and equity. Status: in place (unchanged).

K4, repeat discount. None. Status: not built (removal).

K5, instruments. No indices. Status: in place (none are listed).

K6, swaps. Charged per symbol per night. Status: not built (work package
WP3).

K7, Instant floor. Once the trailing floor reaches the starting balance it
stays there; a payout does not restart it. Status: in place from Instant
rule set version 2 (`instant-funded-v2`, `floor_restarts_after_payout =
false`): a payout may not take the account to or below the floor, and the
payable profit is capped to leave it above. Accounts opened on version 1
keep the restart they were sold with.

Q3 to Q7 (legal opinion, first buyer, named buyer, feed budget, IP
signatory): in progress with the owner.

Also decided, for the work order: fix review defects D1, D2, D3, D4, D9 and
D10. D4 with an allocation cap of 400,000 dollars of funded capital per
trader and one active Instant account per trader, and owners or admins
switching each account size (10K, 25K, 50K, 100K, 200K, 400K) on or off.

## 13 Nov 2026

Source: build plan and checklist (Prop Firm project, 13 Nov 2026), section
1, every row approved by the owner; product line version 1 of the same
date. Status on each record is as of `main` at pull request 86.

Status updates to 12 Nov records (the records above stand):

- K2: Classic off and per-size switches are in place (#82). Free trial: not
  built (step 2).
- K4: no repeat discount is in place (#82). A retake discount after a
  breach is decided below (D-13.6); it is a different rule.

D-13.1, profit split. Lite and 1 Step: 80% at funding; 85% after 3 paid
payouts with no confirmed case; 90% from the first scaling step. Instant
fixed at 80%. Website and contract read the figures from the product.
Status: not built (step 2).

D-13.2, scaling. One step when all hold: 10% net profit since the last
step, at least 3 paid payouts, at least 60 days since the last step, risk
class A or B. Each step adds 20% of the starting balance, up to 400,000
dollars of funded capital per trader. A daily job proposes the step; a
second person approves. Status: values in the policy file; job not built
(step 2).

D-13.3, bookkeeping. An operator ledger for income, expense, profit and
loss, beside the trader ledger in the same double-entry engine; no new
dependency. Status: not built (step 3).

D-13.4, Classic. Off at launch; stays a switch. Reopened only if measured
payouts stay at or below 0.65 of FTMO's 2024 level for six months. Status:
off (#82).

D-13.5, two step. Lite is the two step product and the core of the line;
only Classic is off. Status: in place.

D-13.6, retake after a breach. 10% off the list price, one retake at a
time; the figure is an owner setting. Supersedes nothing (K4 still holds:
no discount for a second or third account bought while one is active).
Status: not built (step 2).

D-13.7, reserve. At each sale a fixed share of the fee goes to a separate
reserve account (base model: Lite 72%, 1 Step 66%, Instant 27%). Payouts
are paid from it. Surplus above 1.3 times the computed need returns
monthly. Replaces the rule of 1.8 times monthly sales. Status: not built
(step 3).

D-13.8, short holds. Not an automatic ban. Funded accounts: the share of
profit from trades closed by the trader in under 60 seconds is measured;
above 50% the account moves to class C and the payout is held for review;
two people decide a void. The 60 seconds and the 50% are settings.
Status: not built (steps 1 and 5).

D-13.9, news rule. Follows FTMO in full, funded accounts only: resting
entry orders are cancelled when a window opens; a new order is refused;
any fill inside the window, a stop loss or take profit included, closes
the account and voids the trade. A position opened more than 2 minutes
before the release may be held through it. Swing add-on accounts are
exempt. Supersedes the news exit rule of pull request 6 (exits stand,
profit excluded), which was never merged. Status: refusal of new orders
in place; the rest not built (step 1).

D-13.10, prices. Bid and ask enter the price type now. The Twelve Data
trial measures real delay against a second clock; a second source is
chosen on the trial data. No vendor is named before the trial. Status:
quote age limit and sanity filter in place (#81); bid and ask not built
(step 1); trial waits for a key (step 8).

D-13.11, live execution. Not built. A venue interface and the class A
list are built so a licensed buyer can add it; live execution needs the
buyer's licence and capital. Status: not built (step 9).

D-13.12, platforms. cTrader, DXtrade, Match Trader and MT5 stay options.
A venue interface is built in step 9; no adapter until a buyer commits.

D-13.13, support. Tickets are built into the back office (rule AC21); live
chat goes through the extensions slot (AC22), the operator's choice.
Status: built (step 6, 29 Nov 2026; D-15.7).

D-13.14, tests. A nightly full run in CI with real services, a coverage
figure and a browser test that opens every back office screen; pytest,
Vitest and Playwright only. Status: built weekly, not nightly (step 7,
12 Dec 2026; D-15.63).

D-13.15, ownership. A proprietary licence notice naming the owner and an
ownership record listing every contributor and AI tool. Status: step 0.

D-13.16, sale to a foreign buyer. The build proceeds; whether the owner
may sell stays with his lawyer. Status: legal work in progress.

D-13.17, product line version 1. Free trial (Lite stage 1 rules, 14 days,
one per identity, no funded account); Lite 10K to 200K at 55, 109, 215,
389 and 779 dollars, 6% then 6% target, 6% static loss, 3% daily; 1 Step
10K to 200K at 95, 199, 299, 499 and 999 dollars, 10% target, 10% loss
trailing at end of day and locked at the starting balance, 3% daily, fee
refunded with the third payout; Instant 5K, 10K and 25K at 109, 199 and
479 dollars, 5% trailing loss locked at the starting balance, no restart,
80% split, one active per trader. 5K evaluations removed. Discount codes
at most 10%, none on Lite 10K. Every value is an owner setting and a
change applies to new purchases only. Status: entered by pull request 98
(13 Nov 2026; see the status update under D-13.22); the free trial and
coupons followed in D-14.13 and D-14.14.

D-13.18, add-ons. Each a switch with a price in percent of the fee and a
rule change: 90% split from the first payout (Lite, 1 Step; 20%); Swing,
weekend and news holding at leverage 1:30 (Lite, 1 Step; 15%); swap free
for the first 5 nights of a position (all products; 10%). A weekly payout
add-on was proposed and is rejected. Status: not built (step 2).

D-13.19, swaps. Costly side only, never credited; nightly at 17:00 New
York; charge = position value times annual rate / 360. Forex: rate
difference minus 1.0%, floored at zero; gold and silver long: USD rate
plus 1.0%, short zero; oil 4.0% long, zero short; triple on Wednesday;
crypto 15% both sides every night. Eight central bank rates are owner
settings. Markup, oil and crypto rates to be checked against one broker's
published table (step 8). Status: built by pull request 95 (step 1); the
check against a broker's published table stays open for step 8.

D-13.20, 1 Step loss floor. FTMO's version: the 10% end-of-day trailing
floor keeps rising with the highest end-of-day balance and is not capped at
the starting balance (`max_loss_kind = "trailing_eod"`,
`floor_locks_at_start = false`). Supersedes the lock in D-13.17 for 1 Step;
Instant keeps its lock (K7). Status: the fields exist (#92); the product
change is entered in step 2.
Replaced by D-14.10 (14 Nov 2026): the floor stops at the starting balance.

D-13.21, trading hours (review D6). Taken under the owner's instruction to
choose the most sustainable option where no decision exists: New York time;
forex Sunday 17:00 to Friday 17:00; metals and oil Sunday 18:00 to Friday
17:00 with a daily break 17:00 to 18:00; crypto every minute; closed 24 Dec
17:00 to 25 Dec 17:00 and 31 Dec 17:00 to 1 Jan 17:00 for forex, metals
and oil. Outside hours: no new order, close or stop change; pending orders
and stops wait; prices are not applied. Every value is a policy setting
(`[trading.hours]`), to be checked against the price source's hours in the
feed trial (step 8). Status: built (step 1).

D-13.22, closed markets and holidays (amends D-13.21, owner question of
13 Nov 2026 on market practice). On a closed market a pending order cannot
be cancelled either, as MetaTrader at FTMO and FundedNext refuses every
request then. Holidays: metals and oil follow the CME Globex holiday
schedule (halts, early closes, full closures) for the rest of 2026 and for
2027; forex closes for Christmas and New Year's Day only; crypto never
closes. Two 2026 early-close times are assumed from 2027's pattern and
marked [A] in the policy file. Status: built (step 1).
Status update, 13 Nov 2026: product line version 1 (D-13.17, D-13.20) is
entered in the policy file: Lite and 1-Step from 10K at the new prices,
1-Step on FTMO's end-of-day trailing loss without a lock. Still to build
in step 2: the free trial, the split ladder, the add-ons, the retake price
and the Lite 10K code block.

D-13.23, market break rule (build plan step 1, line 5). Taken under the
owner's instruction to follow FTMO and choose the most sustainable option
where no decision exists. Funded accounts (Lite, Classic, 1-Step, Instant)
are made flat before every closed period of 2 hours or more on a market
(the weekend, a holiday halt): 5 minutes before the close their positions on
that market are closed at the last price and their pending orders cancelled,
and in those 5 minutes no new order opens there (`market_break`). The daily
1 hour break of metals and oil does not count. Evaluations hold over breaks,
as FTMO. The Swing add-on (step 2) will lift the rule per account.
Settings: `[trading.hours] flat_before_break_minutes = 5`, `long_break_minutes
= 120`; per stage `flat_before_breaks`. Versions: trading-v8; lite-funded-v3,
classic-funded-v2, one-step-funded-v3, instant-funded-v3 (accounts on the
earlier versions keep them and are not bound). Owner decision, 13 Nov
2026: an automatic close, not a breach. The email first added for it
(#101) is withdrawn by D-14.1: the closing shows in the trader's history
and the rules page explains it. Status: built (step 1).

D-14.1, automatic emails (owner decision, 14 Nov 2026). The firm emails a
trader automatically only on serious matters, not on every event:
- a rule violation or breach that ends or restricts an account;
- a ban, a void or an account closed by staff;
- payments: a purchase paid, a refund or chargeback, each payout stage
  (approved, sent, denied or held);
- a change of payout method or wallet, and other security changes
  (already sent for the wallet).
Routine events send no email: a market-break closing, a trade, a stop, a
pass of an evaluation stage, a trading-day count. Each serious email is
built with the feature that raises it, from a notification template
(rule AC12). Supersedes the email of D-13.23; amends the step 6 line
"notification events" to this list. Status: built (29 Nov 2026, D-15.8).

D-14.2, news rule as FTMO (build plan step 1, line 6; section 1 news row,
decided 13 Nov 2026). On funded accounts (`news_breaches`, new versions
lite-funded-v4, classic-funded-v3, one-step-funded-v4, instant-funded-v4):
- when a restricted window opens on a symbol, the account's pending and
  trailing entries on that symbol are cancelled (`news_window`); a window
  the engine steps over entirely cancels nothing, since nothing can fill in
  it;
- orders and closes stay refused inside the window, as before;
- a stop loss, take profit or trailing stop that fills inside the window
  breaches the account (`BreachReason.NEWS`): its other positions close and
  it is locked. The trade is not paid out because a breached account is
  not. The integrity case is still raised, so staff see it.
Affected symbols follow the instrument map (CURRENT_MAP, ftmo-1). The
Swing add-on (step 2) will lift the rule per account. Evaluations and the
earlier funded versions keep the earlier behaviour. The trader's email on
the breach follows D-14.1 with the breach emails.

D-14.1 amended (owner, 14 Nov 2026): an evaluation stage passed is emailed
too (template `stage_passed`), with the next step: the Stage 2 account
after a short review, or the identity check and the trader agreement for
a funded account. Written to the outbox in the same transaction as the
progression record, so a pass is never missed or emailed twice.

D-14.3, short holds (build plan step 1, line 8; section 1, 13 Nov 2026).
Not an automatic ban. Per funded account and payout period (since the
last payout, or since funding): the share of profit from trades the
trader closed within 60 seconds of opening. A stop loss or take profit
never counts as short; losses do not offset profit; a partial close is
its own trade. Above 50 percent, a payout request raises one integrity
case for the period (source `short_hold`) and is held while it is open;
staff decide, a void needs two people. The measure is shown on the staff
payout page. Settings `[payouts] short_hold_seconds = 60`,
`short_hold_share_percent = 50` (0: off). If the trade history cannot be
read the request is not held, since staff approve every payout anyway.
The class C step of section 1 follows with the trader classes (step 5).

D-14.4, bad-price corrections (build plan step 1, line 7; review D9, second
half). One person flags an applied price (symbol and price number) with the
price it should have been, and a reason; the system lists each account a
fill at that price touched and the amount that reverses it; a second
person approves (never the proposer). The engine then corrects each
balance (CorrectBalance, signed, once per account and correction) and
reinstates each account the bad price breached (ReinstateAccount: active
and unlocked; only when above its floors once corrected). Positions the
bad price closed stay closed. A correction for a price of today counts in
today's result; for an earlier day it moves the day's base, and a
reinstated account starts today from its current balance.
Amount: a fill's result is scaled linearly to the good price, fills moving
with the mid (spread kept); exact for US dollar quotes, conversion taken as
unchanged for cross pairs; rounded half to even to the cent. Fills that
cannot be scaled (closed at the open price; a position opened at the bad
price still open) are listed for staff to handle by hand.
Not covered: a trailing loss limit's high-water mark raised by a bad
price is not lowered (a reinstated trailing account keeps it); flag such
cases by hand until the trader classes and risk desk exist (step 5).

D-14.5, trader classes, first use (owner: "take the most profitable,
sustainable decision", 14 Nov 2026). An account flagged for short holds
(D-14.3) becomes class C from then on, recorded with its reason. A class
C or D account has every payout reviewed: each payout period raises an
integrity case (source `risk_class`) even when its short-hold share is
below the threshold, so a repeat pattern cannot slip through a quiet
period. Staff set the class back (case.work, with a reason; every change
is kept). Lot caps and the daily classing of step 5 build on this record.
Why: a review costs minutes; an unreviewed payout to a short-hold trader
is paid from the reserve. Classing is not a breach, so a fair scalper loses
nothing but time.

D-14.4 amended (14 Nov 2026), gaps closed:
- A negative correction (a windfall taken back) lowers a trailing loss
  limit's high-water mark by the same amount, never below the starting
  balance. A positive one (a loss given back) leaves it: the floor never
  rises from a correction.
- Price corrections show an account's fills with the price number each
  used ("Find the price number"), so staff need not read the journal.

D-14.6, profit split ladder (build plan step 2, line 3; section 1 decided
13 Nov 2026). Lite, Classic and 1-Step: 80 % at funding; 85 % from the
payout after 3 paid payouts on the order's accounts while no case of the
trader has been confirmed (closed as actioned); 90 % from the first
scaling step (`[scaling] split_after_step = 1`, was 2). Instant stays at
80 %. A rung is never lost by a later case once paid, but the 85 % rung
is not reached while a confirmed case stands. Settings per product:
`split_after_payouts`, `split_percent_after_payouts` (both or neither,
the second above the first split). The contract (template v3) and the
shop state the ladder from the same settings. The scaling rung applies
once the scaling job (step 2, line 4) records steps.

D-14.7, standing rule (owner, 14 Nov 2026). Where a decision is left open,
take the most cost-effective one: lowest cost, profitable for the firm and
sustainable. Record the choice and its reason here.

D-14.5 confirmed (owner, 14 Nov 2026): class C means staff review of every
payout.

D-14.4, trailing loss limit after a correction, confirmed under D-14.7
(owner, 14 Nov 2026). A windfall taken back lowers the high-water mark by
the same amount, never below the start; a loss given back leaves it.
Reason: keeping a floor raised by the firm's own bad price would breach
traders for profit they never had; each such breach is a dispute, a likely
chargeback and a public complaint, which cost more than the payout risk.
The floor never rises from a correction, so the firm's exposure is never
increased by one.

D-14.4 amended (14 Nov 2026): staff no longer look up a price number.
Price corrections lists suspect prices (a move of 0.2 % or more and
straight back) of the last 3 days with the fills each caused; "Use" fills
the form with the price between its neighbours (rounded down) as the good
price. The account search stays as a second way.

D-14.8, scaling job (build plan step 2, line 4; section 1, 13 Nov 2026).
Funded Lite, Classic and 1-Step accounts; Instant is not scaled. One step
when all hold: 60 days since funding or the last step (`review_days`;
section 1 says 60 days, the policy file had 4 months: the approved row
wins), net profit of at least 10 % of the starting balance in the period
(balance now plus payout debits, less the period's opening balance), at
least 3 payouts paid in the period, class A or B (unclassed counts as B),
active and unlocked, and room under the $400,000 trader cap. A step adds
20 % of the account's first starting balance, rounded down to the cent, to
the balance and to the starting balance the loss limits use; the day's base
and the high-water mark move with it. A check runs hourly and proposes; one
member of staff with the progression decision right approves (D-14.7: the
conditions are mechanical, so one reviewer is enough; the engine refuses a
step twice). The split ladder's 90 % rung reads the steps applied. The
contract (v3) states the period in days.

D-14.9, retake price and the Lite 10K code block (build plan step 2;
D-13.6, D-13.17; details taken under D-14.7). A breached account gives one
new account of the same product and size at 10 % off the list price
(`retake_discount_percent`, an owner setting), rounded down to the cent.
Same size only: a cheap account breached on purpose must not buy a discount
on a large one. One retake per breach, and one at a time: no retake price
while another retake order is unpaid in its hold or its account still holds
capital; a failed or lapsed retake order frees the breach. None on Instant
(0 %: its fee must cover a no-skill withdrawal, as with codes). A retake
never combines with a code (codes are for first accounts) and takes the
place of a repeat discount (none on sale, K4). Discount codes are refused
on the sizes in `code_free_sizes_cents`: Lite 10K. The trader sees the
offer in the shop (`GET /me/retakes`). No minimum price per product is set:
no decision asks for one, and with codes at most 10 % and none on Instant
the existing limits already hold the fee above cost.

D-14.10, 1 Step loss floor (owner, 14 Nov 2026; replaces D-13.20). The 10 %
end-of-day trailing floor stops rising at the starting balance
(`floor_locks_at_start = true`), and on the funded stage a payout does not
lower it again (`floor_restarts_after_payout = false`), as on Instant (K7).
New versions `one-step-s1-v4` and `one-step-funded-v5`; accounts sold on
`one-step-s1-v3` and `one-step-funded-v4` keep those rules. Why (the
owner's standing rule: most cost effective, profitable, sustainable): the
product line and its margin were modelled without a restart, while the
code restarted the floor. A simulation of 14 Nov (40,000 traders, typical
losing trader, $100,000 account; an estimate, not a measurement) gives a
payout cost per order of about $163 with the lock and no restart, $150
with no lock and no restart, and $379 with a restart. No lock saves a
little more but leaves the trader less room after every payout. FTMO's own
1-Step has no lock; this is a deliberate difference.

D-14.11, CI minutes (owner, 15 Nov 2026: continue without a paid plan;
D-14.7). The repository is private, so GitHub Actions minutes are billed:
2,000 a month on the free plan, and 1 to 14 November used them all (about
12 minutes a run, run twice per change). CI now runs once per pull request
and not again on the merge to main; the engine (`ci`: test, security),
`portal` and `backoffice` workflows each run only when their own files
change; a newer push cancels the older run; the security job alone also
runs on Mondays, for advisories published since the last change. Expected
use: about 600 minutes a month. Risk accepted: a pull request merged
without updating to the latest main is not retested after the merge. While
minutes are exhausted, every check is run locally before each pull request
and the results are written in its description; the runtime image scan
(Grype) waits for the next run on GitHub. The Actions budget stays at $0.

D-14.12, add-ons built (build plan step 2; D-13.18; details taken under
D-14.7, 15 Nov 2026).
- What: 90 % split from the first payout (Lite, 1-Step; +20 %); Swing:
  no news rule and no market break rule, leverage at most 1:30, an
  instrument's own lower leverage kept (Lite, 1-Step; +15 %); swap free on
  each position's first 5 nights (every product; +10 %). Prices, products,
  the split, the leverage and the nights are policy settings (`[addons]`).
- Price: each add-on is its share of the list price, rounded down to the
  cent. A discount (code, retake, repeat) comes off the list price only,
  never off an add-on: the add-on prices the extra risk, which a discount
  does not reduce.
- Rules: an account with add-ons runs on a derived rule set, the stage's
  id followed by the add-on ids in a fixed order
  (`lite-funded-v4-swing-swapfree`). Every rule outcome names them, and they
  go with the account to each next stage and to funded. Every combination
  is published with each stage, so an admin's change of limits carries them
  too.
- Swap free counts each night of a position, Wednesday's 3 included, and
  charges only the nights past the free ones; other accounts are not
  counted.
- Switches: each add-on is switched on or off with the products and sizes
  (one proposal, a second admin or owner approves); off stops new sales,
  and accounts keep theirs. A screen that sends no add-on switches leaves
  them as they are.
- Contract template v4 names the add-ons bought; with the split add-on it
  states 90 % and no ladder. Template v3's header named itself v2 (a typo);
  v3 is left as issued.
- Not built: the free trial, coupons screen and referral ledger (later
  lines of step 2).

D-14.13, free trial built (build plan step 2; D-13.17, K2; details taken
under D-14.7, 15 Nov 2026).
- What: Lite stage 1 rules on Lite 10K, 14 days, free, one per customer;
  practice only: it never progresses, is never funded, pays nothing and
  ranks nowhere (the leaderboard ranks funded accounts only). Product,
  size, days and the switch are policy settings (`[trial]`).
- Size: 10K, the smallest Lite. Accounts are simulated, so a larger size
  costs the firm nothing, but the trial is meant to sell the 10K first
  purchase, and a 10K trial matches it exactly.
- Rules: its own rule set, the stage's id with `-trial`
  (`lite-s1-v3-trial`), published with the stage, so a trial can never
  be mistaken for a paid account and every outcome names it.
- One per customer: enforced by the database (a unique index on the
  customer's trial orders, a failed one excepted), so two requests at once
  cannot open two. No sanctions screening for a trial: no money moves;
  screening stays at the first paid purchase.
- Recorded as an order at the size's list price with a 100 % `trial`
  discount, price 0, so reports show what was given away.
- Not a first account: a welcome code and the "first account" rules still
  apply to the first paid purchase; a breached trial gives no retake.
- End: an hourly job sends `ExpireAccount` once 14 days have passed since
  opening (looking back 30 days further); the engine closes the positions
  at the current prices and locks the account, status `expired` ("Trial
  ended"). Not a breach, so no email (D-14.1).

D-14.14, coupons screen (build plan step 2; D-13.17; details taken under
D-14.7, 19 Nov 2026). Finance > Coupons lists every discount code with
its state (valid, off, ended, used up), uses, paid uses and the discount
given on paid orders. Staff who may change settings (admins, owners)
create a code and switch it on or off, each with a reason; every change is
kept (who, when, why). A code may have an end date and a use limit; a use
is an order with the code that has not failed, so an unpaid order holds
its use until it fails. A code is capped at the highest code discount any
product allows (10 %); checkout still applies each product's own cap
(none on Instant or Lite 10K) and the first-account rule. One approver,
not two: a code cannot exceed the cap the owners set, so the exposure is
bounded by policy. Accepted: two orders placed at the same instant can
both take a code's last use.

D-14.15, referral ledger (build plan step 2; the commission model was open,
D41 and M27; taken under D-14.7, 19 Nov 2026).
- Every trader has a referral link (`/?ref=CODE`, 8 letters and digits).
  A new customer's code is taken once, at registration, and never
  changes; a refused code does not stop the registration.
- Commission: 10 % of what the referred customer paid for their first
  paid account (after any discount, with add-ons), rounded down; none on
  a free trial and none on repeat accounts (CONFIRMED). One accrual per
  referred customer, available 30 days after payment (holdback: refunds
  and fraud checks). Why: a share of a first purchase costs nothing
  unless a sale happened, and a first purchase is what a referral brings.
- Refused (C8): referrers and referred customers resident in Bangladesh
  or India; a trader's own code; a code of a blocked customer.
- The ledger is append-only; a clawback (refund, self-referral, fraud) is
  a new negative entry linked to the order, with who and why. Staff:
  Finance > Referrals.
- Not built: paying commission out (with the affiliate programme, after
  KYC or KYB, M27); self-referral detection by device or payment wallet
  (M17).

D-14.16, operator ledger (build plan step 3, lines 1 and 2; section 1
"bookkeeping" row approved 13 Nov; details taken under D-14.7, 19 Nov
2026).
- The firm's own books: double entry in US cents, append-only, in the
  customer database beside the trader ledger. The engine's trader ledger
  is unchanged and only the engine writes it.
- Chart of accounts: cash; payouts payable, commissions payable, other
  payables; owner's equity; fee income, discounts and fee refunds per
  product (the last two as contra income); trader payouts, affiliate
  commissions, processor fees and operating expenses by category
  (hosting, market data, software, identity checks, legal, marketing,
  staff, other).
- Entries from the records, each with a fixed id so a sync posts once:
  a paid order (cash in the price; income at list price plus add-ons;
  the discount as contra income; a free trial posts nothing); a payout
  as an expense when the engine debits it and as cash when it is paid
  (so the accrual and cash views of step 3, line 3, both read the book);
  a referral commission and its clawback. The sync runs at most once a
  minute.
- Operating expenses: one member of staff with the settings right
  proposes, a different one approves; approval posts the entry at once,
  against cash (paid) or payables (owed). Processor fees are entered this
  way until the payment adapters report them (step 4).
- Not yet: the income statement, liability desk, reserve, reconciliation,
  refunds and chargebacks (step 3, lines 3 to 7).

D-14.17, income statement (build plan step 3, line 3; details taken
under D-14.7, 19 Nov 2026). Read from the operator ledger (D-14.16), by
calendar month in UTC and by product, with every product together as
"all". Months are UTC: the books are kept in UTC like every time in the
engine, and a month in New York time would move each month's edge by
hours with the clocks; the trading day's 17:00 New York reset is not an
accounting period.
- Accrual view, when earned or owed: fees (list price plus add-ons),
  less discounts and fee refunds, is net revenue; less trader payouts
  (when the engine debits them) and affiliate commissions (when
  accrued), is contribution per product; less operating expenses (of no
  product), is profit.
- Cash view, when paid: received from orders, payouts paid, commissions
  paid, expenses paid, net cash. Commissions are not paid out yet
  (D-14.15), so that line stays 0 until they are.
- The product of an entry comes from its source record (the order, or
  the payout's order), so the ledger stores no product column.
- CSV of every product in the range, amounts in dollars with two
  decimals. Up to 120 months per request.

D-14.18, liability desk (build plan step 3, line 4; details taken under
D-14.7, 19 Nov 2026). What the firm owes or may owe traders, read on
demand, nothing stored:
- Certain: payouts approved, taken from the account or sent and not yet
  paid; plus commissions payable from the operator ledger.
- Open: payouts requested and not yet decided.
- Expected: for each active funded account, what it would receive if it
  asked now, by the payout rules' own amount (share, fee refund,
  maximum), with the eligibility checks (days, wallet, identity)
  ignored, because a claim not yet due is still a claim; less any payout
  of the account already counted above and still in its balance, so no
  claim is counted twice.
- The largest single claim and the 20 largest, by account. An account
  whose claim cannot be read is listed, not silently left out.
- Who: the settings view right (admins, owners), as the books. Payout
  staff do not see the firm's totals.
- Reading every funded account on each request is acceptable at launch;
  a cached figure comes with the reserve (line 5) if it grows slow.

D-14.20, payout reserve and coverage K (build plan step 3, line 5; D-13.7
built; details taken under D-14.7, 20 Nov 2026; formula from strategic
review v3, D3).
- Sweep: at each paid sale the product's share of the price (Lite 72%,
  1 Step 66%, Instant 27%; `[reserve]` in the policy file) moves from
  cash to the reserve account in the operator ledger, rounded up to the
  cent. A free trial sweeps nothing. The share is read when the books
  sync (at most a minute after the sale) and the amount is recorded in
  the entry. Classic is off sale and has no share; it needs one before
  it opens (the policy check refuses a product on sale without one).
- Draw: a paid payout is drawn from the reserve in full. A reserve drawn
  below zero is shown as a shortfall owed to it, not hidden.
- Requirement R* = owed on closed profit (the liability desk's certain,
  open and expected tiers) + 0.5 x the traders' share of open profit +
  1.5 x expected payouts on active evaluations (price x sweep / 1.25) +
  the most one customer could claim now. K = reserve / R*. The weights
  and thresholds are policy values.
- States: normal at K >= 1.3, amber from 1.1, red from 1.0, breach below.
  K is shown rounded down to two decimals; R* is rounded up to the cent.
- Shown on the liability desk to the settings view right, with what
  could return to operating cash above 1.3 x R*.
- Simplifications, each on the safe side or flagged: one customer stands
  in for an identity cluster until clusters exist (step 5); no cohort
  decay is applied to evaluations, which overstates the requirement; the
  reserve is a ledger account, and moving the money to a separate bank
  account is an operating task.
- Not yet: the automatic response of each state (amber: no promotion
  below list, scaling frozen, Instant capped; red: new funded accounts
  queue, owners alerted, repricing proposal; breach: published delay),
  owners' capital top-ups, and the monthly release of the surplus. They
  follow as their own pull request.
D-14.19, staff and trader sign-ins kept apart (owner, 19 Nov 2026: the
back office accepted a trader's login and the portal a staff login;
"follow the standard and safe protocol").
- Separate entry points stay: the trader portal and the back office are
  two apps with two Keycloak clients and, in production, two addresses.
  One login page that sends each user to the right app by their ID was
  considered and not taken: it puts the staff sign-in on the public
  site, where phishing and password guessing aim, and shares one session
  between the two. Workforce and customer sign-ins are kept apart as
  standard practice.
- The API binds each token to the app it was issued to (OIDC `azp`):
  portal tokens reach only trader endpoints, back-office tokens only
  staff endpoints; anything else is refused with `wrong_app`. Clients
  per app are settings (`OIDC_PORTAL_CLIENTS`, `OIDC_OFFICE_CLIENTS`);
  `dev-cli` is listed for development and absent from the production
  realm.
- The back office always asks for the password and second factor
  (`prompt=login`), so a Keycloak session opened in the portal is never
  reused there; a login that is not staff (`not_staff`) is signed out at
  once and told to use the trader portal. The portal tells a staff login
  that staff do not hold accounts there (the existing ban, 6 Nov 2026).
- Not done here, and recommended before launch: a separate Keycloak
  realm for staff, so the two user lists and sessions share nothing.
  It needs a running Keycloak to build and test, which this workspace
  lacks; the binding above already closes the hole at the API.

D-14.21, reconciliation (build plan step 3, line 6; details taken under
D-14.7, 20 Nov 2026). A processor's statement matched line by line to the
firm's records.
- Input: a CSV uploaded by staff with the settings change right, for one
  provider and one period, saying whether it covers money in (sales),
  money out (payouts) or both. Columns: date (ISO 8601 with a zone),
  reference, direction, amount, currency, optional fee. Amounts are
  dollars with at most two decimals, never rounded. One neutral format,
  not each processor's own: no processor is contracted yet (step 4), and
  its export columns would be guesses. A converter per processor comes
  with its adapter.
- Refused whole, with the line numbers, when any line is bad (outside the
  period, a direction not covered, a third decimal, no time zone). The
  same file twice for one provider is refused.
- Each line gets one status: matched, amount differs, not settled,
  unmatched, repeated. Money in matches an order by its provider and
  provider reference; money out a payout by its provider reference.
  Missing: paid orders of the provider and paid payouts in the period
  that the statement leaves out.
- Stored append-only (`recon_runs`, `recon_lines`, migration 22); to
  match again, upload again. Read by the settings view right.
- Amounts are compared in cents as written, whatever the currency; a USDT
  line is compared at par with the dollar record [A]. Fees are shown per
  statement; posting them as processor fees stays a staff expense entry
  (D-14.16) until the adapters report fees.

D-14.22, refunds and chargebacks (build plan step 3, line 7; details
taken under D-14.7, 20 Nov 2026; FTMO practice: a chargeback ends the
account).
- Refund: proposed by one member of staff with the settings change right
  (an amount and a reason), approved or rejected by a different one.
  Approved and proposed refunds plus open and lost chargebacks never
  exceed the price paid; no refund while a chargeback on the order is
  open. A refund in full ends the order's account if active (the engine
  closes its positions and locks it; not a breach) and takes back any
  referral commission. A part refund (goodwill, an add-on) leaves the
  account alone.
- Chargeback: recorded by staff until the payment adapters report
  disputes (step 4), with the processor's case id, amount, fee and the
  day the money was taken. At once, without a second person, because a
  restriction never waits: a high-severity fraud alert on the customer's
  case (which holds payouts, funded reviews and contracts while open),
  the order's account ended, the referral commission taken back, and
  new purchases refused while it is open or lost. A different member of
  staff records the outcome, won or lost; won allows purchases again.
  The case is decided on its own four-eyes path; an ended account is not
  reopened automatically.
- Books: `refund:<RFD>` (refunds, contra income, against cash);
  `chargeback:<CBK>` (chargebacks, contra income, and the processor fee
  as an operating cost, against cash); `chargeback-won:<CBK>` (the amount
  back; the fee is not). Both lower net revenue; the cash view has
  refunds paid and chargebacks lines.
- A referral commission no longer accrues on an order refunded or
  charged back before it accrued.
- Not changed: the reserve keeps the sweep of a refunded order (the safe
  side; the monthly release returns any surplus).

D-14.23, reserve states acted on (completes build plan step 3, line 5;
details taken under D-14.7, 20 Nov 2026; responses from strategic
review v3, D3).
- Watch: the API loop computes coverage K at most once a minute and
  records each change of state (append-only `reserve_states`), alerting
  the settings change audience (urgent in red and breach); a return to
  normal closes the alert. Requests read the last recorded state, never
  the desk. With the reserve off the state is normal.
- Each state adds its limits to the ones before:
  - amber: discount codes refused at checkout (`promotions_paused`);
    scaling neither proposed nor approved; Instant sales capped per UTC
    day at the trailing 30 day daily average, rounded up, at least one.
    Retake and repeat prices are product rules and stay.
  - red: Instant sales stopped (`sold_out_today`): a paid Instant order
    would open a funded account at once, so it is not sold rather than
    sold and queued; passed traders' funded accounts queue after
    signing and open by themselves when the state improves. The alert
    names the product with the highest share of its 90-day sales paid
    out in the same days, for repricing.
  - breach: a payout delay notice on the trader site (`/site/status`,
    the Payouts page), with the date it began. Payouts continue in
    request order, as they already are.
- Top-ups (owners' capital into the reserve: reserve against owner's
  equity) and releases (reserve back to cash, at most what lies above
  1.3 x R*, checked again at the decision) are proposed by one member of
  staff with the settings change right and decided by another; the
  books post them.
- Not built: class C payouts reviewed by hand in amber (trader classes
  come in step 5); a generated repricing proposal (the alert names the
  product; the price change goes through the settings proposals as now).

D-14.24, payment rails (build plan step 4, lines 1 and 3; details taken
under D-14.7, 20 Nov 2026; vendors from the functional outline: USDT on
TRC-20 through NOWPayments, no cards until a prop-specialist processor
at expansion).
- Interface: a rail creates an invoice on the provider's hosted page (no
  card or wallet data reaches pipridge) and reads the provider's signed
  notices as one event: paid, refunded, disputed, or nothing. Each
  payment method names its rail and holds its secrets (AC13, AC14), so
  the method is the switch in the back office. An order records its
  method as its provider; webhooks arrive at
  `/webhooks/payments/<method>`.
- Paid opens the account once, however often the notice comes, and only
  for the order's exact price; another amount opens nothing and alerts
  finance. A dispute is recorded as a chargeback at once (D-14.22). A
  refund reported by the provider alerts finance to record it; refunds
  are not sent through the rails (NOWPayments has no refund call).
- NOWPayments: invoices in USD, paid in `usdttrc20` only (the 1%
  single-currency fee, vendor-stated, not the 1.5% multi-currency one);
  notices checked by HMAC-SHA512 over the key-sorted JSON, as JavaScript
  writes it (checked against Node), compared in constant time; only
  `finished` is money received. Its sandbox API is used when
  PROPFIRM_SANDBOX=1. Not yet proven against the vendor's sandbox: that
  needs the operator's account (C6) and network access this workspace
  does not have.
- Manual (bank transfer or any payment checked by hand): the order shows
  the method's instructions and its own number as the reference; one
  member of staff records the receipt (exact price, bank reference), a
  different one confirms it, and only then is the order paid. Off until
  an owner attaches such a method; the launch configuration has no bank
  wire.
- Production purchases need a method once the sandbox is off.
- Not built: the card adapter (no processor chosen; cards come at
  expansion); payout rails without a fixed network and withdrawal
  limits and charges (step 4, lines 4 and 5).

D-14.25, payout rails and withdrawal methods (build plan step 4, lines 4
and 5; with the open points of D-14.24 settled by the universal rule,
owner's instruction of 20 Nov 2026: "take the most suitable decision").
- Payout interface: a payout order carries the withdrawal method, a
  destination as the method needs it (for USDT a network and an
  address), the amount that reaches the trader and the currency. No
  network is fixed by the interface; the only destination stored today
  is a USDT TRC-20 wallet, as the functional outline confirms. Another
  network needs its own wallet type first.
- Withdrawal methods at request time (rule AC13): once any is on, a
  payout must name one; the trader's amount must be inside its limits;
  its charge (fixed plus percent, rounded up to the cent) is taken from
  the amount and recorded on the payout. With none on: the sandbox in
  development; in production the request is refused until an owner
  attaches one.
- Rails at launch: `manual`. After two approvals and the engine's debit,
  finance sends the net amount from the firm's wallet or the
  NOWPayments dashboard and records the transaction; the payout is paid
  at the next round. Automatic NOWPayments payouts are not built: their
  payout call needs a second-factor code per batch (a person's act) and
  an API key able to move funds, which a server should not hold at
  launch volumes. Revisit when payouts exceed what one person sends in
  a day.
- Books: cash out is what was sent; the charge, kept by the firm, lowers
  the payout cost; the reserve is drawn by what was sent.
- Settled points of D-14.24: no card processor at launch (the outline's
  choice; Stripe-class processors refuse prop firms, and a high-risk
  processor's fees and rolling reserve cost more than crypto at launch
  volumes); crypto through NOWPayments once the operator opens the
  account (owner action, C6); bank transfer stays off.

D-14.26, payout networks as gates (owner, 20 Nov 2026: "create some more
gates for next addition", on the flag that payouts could only go to USDT
on TRC-20).
- Built, each with its own address check: TRC20 (Base58Check), ERC20,
  BEP20 and POLYGON (0x and 40 hex digits; a mixed-case address must
  carry its EIP-55 checksum, computed with Keccak-256 written here and
  checked against published vectors). All USDT.
- The gate is a policy switch, `[payouts] networks`, changed by a
  settings proposal: only TRC20 is open, as the functional outline
  confirms. Open a network only once finance can send on it.
- A trader picks the network with the address; the wallet keeps it, the
  payout order carries it, and the transfer page shows it. A network
  closed later takes no new wallets; wallets on it are still paid.
- Another network (Solana, a second coin) is code: its address check and
  its name in `customers.networks`, then the switch.

D-14.27, identity clusters (build plan step 5, line 1; thresholds from
strategic review v3, D4, as starting values; details taken under D-14.7,
20 Nov 2026).
- Links between two customers, each with its evidence, looked for at
  most hourly by the API loop:
  - identity: the duplicate identity alert raised at funding (same date
    of birth and name as another verified customer);
  - wallet: the same payout address on the same network (EVM addresses
    compared without case); a new link raises a medium fraud alert on
    both customers, which opens a case and holds their payouts until
    staff decide;
  - trades: at least 5 positions opened within 2 seconds of one another
    on the same symbol, either side, in the last 30 days.
- A cluster is the connected set; its id is its lowest CIF, so the same
  links always give the same clusters. Links are derived and
  rebuildable, so a link's evidence and last sighting are updated.
- Used now: the reserve's largest claim of one trader (D-14.20) sums a
  cluster. Next: the allocation cap and the Instant limit (D2 of the
  review), and the detectors (line 3) read clusters.
- Not yet: device and payment instrument links. The platform keeps no
  device fingerprint, and hosted payment pages give it no card or payer
  wallet. Each comes with its source.
- Read by staff with case work rights (Identity clusters page).

D-14.28, daily trader classes (build plan step 5, line 2; thresholds from
strategic review v3, D5, as starting values in `[classes]`; decided by the
owner's rule of 20 Nov 2026, "take the most suitable decision").
- Built on D-14.5: one record, `account_class_changes`; no second table.
  The daily job (API loop, once a day) classes every active funded
  account and records a change only when the class or its reasons
  change, set by "system", the reason "daily: <reasons>; <measures>".
- A, proven: 60 trading days, 200 trades, t statistic of daily results
  above 2, profit factor above 1.3, 3 payouts paid, under 20% of profit
  from short holds, no case ever actioned. Tested exactly in fractions.
- C, watch: over 50% of profit from holds under 60 seconds; a chargeback
  not won; a trades link in an identity cluster (D-14.27).
- D, restricted: a case on the customer actioned in the last 90 days.
- B: everyone else, and every account with no record. D wins over C, C
  over A.
- A person's decision stands: a class set by staff or by the payout
  check is changed by the job only to a worse class on a fact newer than
  it (a chargeback, a cluster link, an actioned case). Short holds carry
  no date, so they never override staff. The job lifts only classes it
  set itself.
- In force now for C and D: every payout reviewed in a case and no
  scaling (D-14.5, already built); no Instant purchase (403
  `instant_not_offered`; an evaluation is still sold).
- Not yet, flagged:
  - lot caps halved for C and close only for D need an engine input
    journaled with the risk policy version (line 6);
  - A's lighter payout review and first place for scaling widen the
    baseline; they need a second person's approval (D10 of the review);
  - markout and news window measures need the second price source and
    the release calendar join.
- Read by staff with case work rights (Trader classes page).

D-14.29, behaviour detectors, first: hedging across accounts (build plan
step 5, line 3; thresholds from strategic review v3, D6, as starting
values in `[detectors]`; decided by the owner's rule of 20 Nov 2026).
- The detectors run in the API loop at most hourly. Each finding raises
  one high fraud alert per account (keyed, never repeated). The alert
  opens a case on the customer, so their payouts are held until staff
  decide. Voiding needs two people (the case rules).
- Hedging across accounts: two positions on one symbol, on opposite sides,
  on two accounts of one customer or of customers in one identity
  cluster (D-14.27), opened within 120 seconds of each other, and open
  together for at least half the shorter position's holding time. Three
  such pairs on one pair of accounts in 30 days make a finding. A
  position still open counts as held until now. The review's "overlapping
  half the holding time" is read as half the shorter hold. That is the
  strict reading: a quick hedge inside a long position still counts.
- Order of the remaining detectors, by expected loss, with what each
  waits for:
  - stale price: the second price source (step 8);
  - copy cluster: already covered by the trades link (D-14.27) and class
    C (D-14.28);
  - account sharing: device and sign in records, which the platform does
    not keep yet;
  - gap trading, consistency gaming, request rate and payment risk: next,
    from records the platform already has.

D-14.30, gap trading and consistency gaming detectors (build plan step 5,
line 3; thresholds from strategic review v3, D6, as starting values in
`[detectors]`; decided by the owner's rule of 20 Nov 2026).
- Gap trading: a profitable closed position counts if either holds:
  - it was opened at most 2 hours before a long market break (the market
    break rule's, 120 minutes or more) and closed after the market
    reopened;
  - it was opened within 5 minutes of a listed release affecting its
    symbol (either side, inclusive; the news rule's symbol map), at a
    volume above twice the account's median volume over 30 days.
  Each such position raises one low integrity alert. Staff may remove the
  profit (two people). Positions at a loss are not flagged: they cost the
  firm nothing. Releases are read from the news calendars, so a release
  added by hand on the news desk is not seen yet.
- Consistency gaming: one trade (same account, symbol and side) closed
  before the 17:00 New York boundary and opened again within 60 seconds
  after it. Three in 30 days raise one medium integrity alert a month per
  account.
- The payout's consistency check merges the two trading days of every
  re-entry, whatever the count. A re-entry within a minute is one trade
  split by the clock, so merging is fair to an honest trader and closes
  the gain to a gaming one. This applies only to rule sets that have the
  consistency rule, and only while the detector is on.
- Remaining detectors: request rate and payment risk.

D-14.31, request rate, and payment risk closed for now (build plan step 5,
line 3, last part; review v3, D6; decided by the owner's rule of 20 Nov
2026).
- Request rate:
  - every order request counts: placing an order, a trailing entry, a
    cancel, a close, stops and a trailing stop;
  - the count is per account per trading day (17:00 New York);
  - the API refuses request 2,001 and every one after it that day with
    429 `request_rate`; the portal shows the message;
  - the first refusal of a day is recorded (`rate_days`, migration 29);
  - the second throttled day within 30 days raises a medium integrity
    alert, which opens a case.
- The count is kept in memory in the API process. That is free and right
  for the one API process at launch. With more than one process, the
  limit applies per process: move the count to Valkey before scaling out.
- Payment risk, part by part:
  - chargebacks: already handled by D-14.22. A chargeback ends the
    account, holds purchases, claws back commission and opens a case;
  - declared country against IP country, and declared country against the
    identity document: already gated at registration and KYC (country
    gating);
  - card country and one card on more than 2 identities: these need card
    data, and there is no card processor at launch (D-14.25). They wait
    for the card adapter, which must supply the card's country and a card
    fingerprint;
  - the same payout wallet on two identities: already a cluster link
    (D-14.27).
- Line 3 is done, except stale price (needs the second price source, step
  8) and account sharing (needs device and sign in records).

D-14.32, exposure desk (build plan step 5, line 4; strategic review v3,
D4, starting values in `[exposure]`; decided by the owner's rule of 20 Nov
2026).
- Every 5 minutes the API loop revalues each active funded account with
  open positions, exactly as the engine values them: P&L in the quote
  currency converted to USD, with the conversion rate moved too when the
  scenario moves its symbol. Equity is floored where the account's loss
  limit would close it.
- The firm's added liability in a scenario is
  sum s x [(E^k - I - V)+ - (E - I - V)+], using the payout rules' own
  split, baseline and violations. The worst case is rounded up to the
  cent.
- Scenarios:
  - each held symbol at plus and minus 1 and 3 standard deviations of
    the last 60 daily returns (from the projected daily bars; rounded up
    to a basis point, exactly);
  - with under 20 days of history, plus and minus the asset class stress
    move (forex 1.5 %, metal 3 %, oil 6 %, crypto 10 %);
  - blocs: USD 1.5 % with gold 3 % the same way as CUR/USD; crypto 10 %;
    oil 6 %; each both ways.
- Limits, on the free reserve (reserve less certain liability): one
  symbol 25 %, a bloc 50 %.
  - At 80 %: the risk desk is alerted (settings change audience).
  - At 100 %: lot caps halved for classes B and C on that symbol and the
    side that wins.
  - At 150 %: lot caps quartered for all classes.
  - Restored after 24 hours continuously under 60 %.
  - Open positions are never touched. Class D is already close only.
- With the reserve off, scenarios are shown and nothing is limited.
- Records: `exposure_moves` (migration 30, append-only) holds every
  raise, under, over and restore, with the settings version it was
  decided under. The cuts in force are a replay of it. Settings gain
  `version()`.
- Not yet: the engine does not apply the cut levels. That needs a lot cap
  input journaled with its policy version (step 5, line 6). Until then
  the levels are shown to staff on the Exposure page, and staff can lower
  caps by a settings change.
- Simplification: a symbol's scenario moves only that symbol, plus the
  conversion rate it is itself the route for. Correlation between symbols
  is captured only through the blocs.

D-14.33, cohort alarm (build plan step 5, line 5; strategic review v3, D3
and D6; starting values in `[cohorts]`; decided by the owner's rule of 20
Nov 2026).
- Zero edge bounds per product:
  - Lite 25 %, 1 Step 37.5 % and Instant 36.8 %, from the pricing study;
  - Classic 27.35 %: 8/18 x 8/13 for its two static loss stages. Its
    daily loss limit is ignored, so this is an upper bound and alarms
    less often.
- Cohorts, one result per order:
  - each product's orders bought in a calendar month (UTC);
  - each affiliate's referred orders of a product, all time.
- Results:
  - a challenge passes when its last evaluation stage passes. This is
    counted at the pass, not at funding, which waits on a review;
  - it fails when an evaluation account is breached or expires;
  - Instant succeeds when its trailing floor locks at the starting
    balance before any breach;
  - running and voided orders are not results.
- Alarm: at least 10 results, a rate above the bound, and an exact one
  sided binomial tail of 1 % or less, computed in integers. Checked every
  6 hours.
- On an alarm:
  - every account of the cohort fails the new payout check "cohort";
  - for an affiliate, commission stops accruing, and the orders left out
    accrue once cleared;
  - a high fraud alert opens a case on the affiliate, where two people
    may end the partnership;
  - the risk desk is told.
- Staff with case rights clear an alarm with a reason (Cohort alarm
  page). Alarms and clears are append-only (migration 31).
- A cleared cohort alarms again only after 10 more results.
- Instant lock is read from the daily reset and breach events. A lock
  inside the day counts from the next 17:00 New York reset.

D-14.33a, cohort alarm flags resolved (owner, 28 Nov 2026: "solve all the
flag").
- The Classic bound is exact, not loose. With zero edge, equity is a
  martingale stopped at the target or the loss limit, so a stage passes
  with probability at most L / (T + L) under any strategy (optional
  stopping). A daily loss limit only adds more ways to stop. Classic has
  no time limit, so a trader can keep daily risk small and approach the
  static figure as closely as they like. The supremum is therefore
  8/18 x 8/13 = 32/117 = 27.35 %. The same argument fits the other
  bounds.
- An Instant lock inside the day now counts at once. For a running
  Instant account with no lock in its events, the live view's floor is
  read; a lock is never undone.
- Clearing an alarm needs two people. One asks with a reason; a second,
  different person confirms (409 `same_person` otherwise). Requests are
  append-only (migration 32). Payouts stay held until the confirmation.
D-14.34, automatic risk limits journaled and replayed (build plan step 5,
line 6; decided by the owner's rule of 20 Nov 2026).
- One engine input, `SetRiskLimits`, carries the whole set: each account
  not in class B with its class, the percent of lot caps each class keeps
  (C 50 %, D 0 %, meaning close only), and every exposure cut (symbol,
  side, percent, classes). It also carries the settings version it was
  decided under. Each set replaces the last. The engine records
  `RiskLimitsSet`, and the set is part of its state snapshot, so replay
  and restart give the same refusals.
- The engine applies the set to new exposure only: market, pending and
  trailing entries at placement.
  - The lot caps are scaled to the smallest percent that applies (a class
    percent, or a cut listing the account's class), rounded down to whole
    hundredths of a lot. Two reasons do not compound.
  - Refusals: `risk_limit` (within the normal caps, above the cut) and
    `close_only` (percent 0).
  - Closes, stop changes and open positions are never limited.
  - A working order placed before a cut fills as placed, because the
    normal caps are rechecked at the trigger but the cut is not.
- The API loop builds the set every minute from the classes in force
  (D-14.5, D-14.28, staff or system) and the exposure cuts in force
  (D-14.32: halve leaves 50 % for B and C, quarter 25 % for all). It
  sends the set only when it changed, and once after start.
- This resolves the flags of D-14.28 (lot caps for C, close only for D)
  and D-14.32 (cuts not applied). The portal explains both refusals.
- Step 5 is complete except stale price (needs the second price source,
  step 8) and account sharing (needs device and sign in records).

D-14.35, account sharing detector (build plan step 5, line 3; strategic
review v3, D6; decided by the owner's rule of 20 Nov 2026 and the request
of 28 Nov 2026, "complete all of step 5").
- Sign ins: a trader's sign in is one authentication of their login (the
  token's `auth_time`) on one device. The API records it the first time
  it sees it (migration 33, append-only):
  - the device: a 32 character hash of the portal's random id (header
    `X-Device-Id`, kept in local storage), or of the user agent when the
    browser keeps no storage;
  - the country (`PROPFIRM_COUNTRY_HEADER`) and the rough place
    (`PROPFIRM_LATITUDE_HEADER`, `PROPFIRM_LONGITUDE_HEADER`, rounded to
    0.1 degree, about 11 km) set by the proxy. On Cloudflare these are
    `cf-ipcountry`, `cf-iplatitude` and `cf-iplongitude`, from the free
    "Add visitor location headers" managed transform;
  - never the IP address. Recording never fails a request.
- Rules over the last 7 days, checked at each new sign in:
  - more than 3 devices, or more than 3 countries: a medium fraud alert;
  - two sign ins over 500 km apart within an hour (great circle): a high
    fraud alert.
- One alert per rule per 7 days. The alert opens a case, which holds
  payouts.
- Each alert also records a step up: the customer's next payout request
  or wallet change needs a second factor entered after it (401
  `reauth_required` with max_age=0, which the portal turns into a fresh
  sign in).
- Staff with case rights read a customer's sign ins and last step up:
  `GET /staff/customers/{cif}/sign-ins`.
- Without the location headers the travel rule cannot fire; the device
  and country rules still work.

D-14.36, stale price detector and the reference price source (build plan
step 5, line 3; strategic review v3, D6; decided by the owner's rule of 20
Nov 2026 and the request of 28 Nov 2026, "complete all of step 5").
- Reference source: OANDA's v20 price stream (bid and ask). The practice
  server is free with a demo account, which is the lowest cost
  available; a paid vendor can replace it by writing to the same window.
  - It covers forex, metals and oil. Crypto is not on OANDA's global
    practice server, so crypto fills are not checked yet.
  - The connector (`python -m propfirm.service.reference`, compose
    profile `reference`) keeps each symbol's quotes for 10 minutes in
    Valkey and trims the rest.
  - These prices never reach the engine or price anything. Rounding widens
    them: bid down, ask up.
- Check: every minute the API loop takes the fills of the last minutes
  that the trader timed (market opens and client closes; stops, limits
  and forced closes are left out). Each is compared with the last
  reference quote at or before it, at most 2 seconds older.
  - A fill better for the trader than the quote's same side by more than
    one reference spread is stale.
  - It is kept as evidence with the quote (`stale_fills`, migration 34;
    never updated; deleted only by the reference purge).
- Action: 5 stale fills on an account in 30 days raise a high fraud alert
  (a case holds payouts) and set class C as the system, so lot caps are
  halved in the engine (D-14.34) and the daily job does not lift it. Two
  people decide a void or a profit removal on the case.
- A fill outside the 10 minute window cannot be checked, for example
  when the API was down. It is logged, not guessed.
- Purge, within 30 days of cancelling:
  `python -m propfirm.service.reference --purge --confirm "purge reference prices"`
  deletes the window and the stale fill evidence.
- Owner action, flagged:
  - create an OANDA practice account and set `OANDA_TOKEN` and
    `OANDA_ACCOUNT`; without them the check finds no quotes and does
    nothing;
  - OANDA's API licence is written for the licensee's own trading. Use as
    an internal reference that is never shown or redistributed should be
    confirmed with OANDA, or replaced by a paid data licence, before paid
    launch.

D-14.36a, OANDA kept for later (owner, 28 Nov 2026: "keep door open for
oanda, we will do it in future"). The reference connector and the stale
price check stay in the code, switched on in policy but idle: with no
`OANDA_TOKEN` the `reference` service is not started and the check finds
no quotes. Starting it later needs only the account, the two variables and
the compose profile.

D-15.1, subscribers with a consent record (build plan step 6, line 1;
rule AC25; decided by the owner's rule of 20 Nov 2026).
- The portal footer asks for an email beside one wording from policy
  (`[subscribers] wording`). The visitor's request names the wording's
  version, and an older version is refused, so a record never names
  wording the visitor did not see.
- Each step is an append-only event (migration 35):
  - subscribed: time, source, wording, version and country;
  - confirmed: by the emailed link (double opt-in; links last 7 days);
  - unsubscribed: by the link in every email.
- Only confirmed addresses are on the list. Tokens are random and stored
  only as hashes.
- Abuse limits: a second request for the same address within 24 hours
  sends nothing; at most 200 confirmation emails an hour. The answer
  never reveals whether an address is known.
- Staff with settings rights read the consents and export the confirmed
  list as CSV (back office, Subscribers).
- Sending campaigns is out of scope: the CSV goes to any mailing tool.

D-15.2, newsletter sending (owner, 28 Nov 2026: "build newsletter sending
engine"; rules AC00 and AC25).
- A campaign is a subject and a plain text body. Sending is publishing, so
  one person with settings rights proposes it and a different one
  approves or rejects it. Its maker alone may cancel it before a
  decision.
- On approval the audience is fixed: every address confirmed at that
  moment. Unconfirmed addresses never receive a campaign.
- The API loop sends 60 emails a minute (`[subscribers] per_minute`),
  within common mail provider limits. A failed send is tried again, up
  to 3 attempts per address. An address that left the list before its
  turn is skipped.
- Every email ends with its own unsubscribe link (a random token, stored
  as a hash and honoured by the same unsubscribe endpoint) and with the
  firm's name and postal address from the website's contact section, as
  US and EU anti-spam law requires.
- Records: campaigns, decisions, audience and every attempt are
  append-only (migration 36).
- Back office: a Newsletter page to propose, approve, reject or cancel,
  with each campaign's progress.
- Plain text only, which is the lowest cost and has no HTML injection
  risk. A rich template can come later through the notification
  wrapper (AC12).

D-15.3, extensions (owner, 28 Nov 2026: "next ac22"; rules AC00, AC02,
AC14 and AC22; universal rule of 20 Nov 2026, lowest cost).
- Three slots, one provider each, all free: live chat Crisp (free plan),
  captcha Cloudflare Turnstile (free; most visitors see no puzzle),
  analytics Cloudflare Web Analytics (free, no cookies, so no consent
  banner).
- A slot is switched on or off and given its public id (Crisp website id,
  Turnstile site key, analytics token) by a settings proposal; a second
  admin or owner approves. Ids are checked against each provider's shape
  on the API and again in the portal before any script loads.
- The captcha's secret key is write only, encrypted like a payment
  method's secret, and approved by an owner (AC02, AC14). It is never
  returned; the back office shows only whether it is set.
- With the captcha on and its secret in force, the newsletter form needs
  a good Turnstile token; a network failure at Cloudflare refuses the
  form (fail closed). On without its secret, forms pass unchecked and the
  back office warns.
- `GET /site/extensions` (public) lists the slots switched on with their
  public ids only. The portal loads a provider's script only when its
  slot is on.
- The content security policy names the three providers' fixed hosts.
  Another provider would need that policy changed in code, by design.

D-15.3a, extensions flags closed (owner, 28 Nov 2026: "fix those flags").
- The captcha is switched on only when its secret key is already in force:
  a proposal to switch it on before then is refused (`secret_first`). If
  the secret were ever missing while the captcha is on, forms are refused,
  not passed (fail closed). This replaces the D-15.3 line that let forms
  pass unchecked.
- The server's content security policy still names all three providers
  (Caddy's header is fixed). The portal adds a second policy at start,
  naming only the slots switched on; browsers apply both, so a provider
  whose slot is off cannot run a script.
- Crisp branding stays: every free hosted chat (Crisp, Tawk.to) shows
  its brand, and removing it costs a paid plan; self-hosting an open
  source chat (Chatwoot) costs a server. Lowest cost wins (universal rule
  of 20 Nov 2026) until revenue justifies an upgrade.

D-15.4, deletion (owner, 28 Nov 2026: "go AC27"; rule AC27).
- Records are never deleted. Every table of the customer, settings,
  staff and audit stores refuses DELETE and TRUNCATE at the database
  (a trigger per table). A test fails while any table, including one
  added later, lacks its guard.
- Exceptions: licensed price tables, which the data licence requires to
  be purgeable within 30 days of cancelling. Each carries a table comment
  starting "licensed:"; today only `stale_fills` (OANDA reference
  prices, D-14.36) in the customer store, and the journal's own price
  tables. The test pins this list.
- Existing direct erasure of notification emails by DELETE is withdrawn;
  erasure runs through the two owner workflow (D-15.5).
- A remove action is a new record. The leaderboard opt-out, the only
  delete in the code, is now a record of each choice, latest wins
  (customers migration 37); existing opt-outs carry over.
- Hard deletion applies to personal data only, by owner proposal and
  second owner approval, after the retention period. It comes in the
  next change (D-15.5).

D-15.5, erasure of personal data (owner, 28 Nov 2026: "go AC27"; rules
AC00, AC01 and AC27; D35 retention; functional outline M03 and M20).
- Hard deletion means one thing: a customer's personal data overwritten
  in place. Rows are never deleted; the ledger, orders, payouts, cases and
  the audit trail stay and no longer name a person.
- One owner proposes, the other owner approves; the owners' stand-in
  never acts. The erasure runs at approval, in the same transaction, and
  records what it overwrote. A proposal can be rejected (other owner) or
  cancelled (its proposer).
- Refused, at proposal and again at approval, while the data must be
  kept: less than `[retention] aml_years` (5, the FATF R.11 minimum, never
  lower) after the last activity on record, counted in calendar years
  and rounded up (29 February moves to 1 March); an account holding
  capital; a payout not settled; an open case (the legal hold). Every
  dated customer record and each account's last trading day count as
  activity.
- Overwritten: name, email, date of birth, login subject (the customer
  is blocked); KYC session ids, links, names and vendor detail; screening
  detail; sign-in devices and places; wallet addresses; copies of emails
  sent; contract texts (hashes stay as proof); newsletter records of the
  address. Kept: country of residence and of documents, which name
  nobody alone and keep statistics and tax records true.
- The append-only guard lets an UPDATE through only for the personal data
  tables, inside an approved erasure's own transaction, before its run
  is recorded. DELETE stays refused everywhere.
- By hand, listed in the result: the identity provider's login
  (Keycloak). Backups age out on their own schedule.
- Counsel to confirm (outline M20): whether an offshore operator's AML
  retention rests on GDPR Art. 17(3)(b) or (e).

D-15.6, evidence for claims (owner, 28 Nov 2026: "do next"; rule AC09;
the US FTC rule of 2024 on fake reviews and testimonials).
- Statistics: a figure is either live, a token (`{traders}`,
  `{funded_traders}`, `{payouts_paid}`, `{paid_out}`, `{countries}`)
  counted from the records when the page is read (at most once a minute),
  or typed with its evidence on file. Live figures are rounded down,
  never up: exact below 100, else two significant digits and a plus
  (1,234 shows "1,200+"). A live figure with nothing to count yet is not
  shown.
- Testimonials: written by the trader in the portal (Profile), with a
  consent whose exact wording and version are kept with it. Only a
  registered trader with at least one account writes one, one at a time.
  Amounts and percentages are refused: an earnings claim needs evidence
  a sentence cannot carry. The editors choose which to show by number
  (a site proposal a second person approves); the words, the name
  ("Ada T."), the country and a verified label (on a challenge, funded,
  paid out) come from the records when the page is read. Withdrawing
  consent takes a testimonial off the site at once, and a withdrawn one
  cannot be chosen. The site calls them testimonials, not reviews: they
  are a selection, not every opinion. An erasure (D-15.5) overwrites the
  words and name and withdraws it.
- Partner logos: each with where the written permission is kept and its
  date, both required and never public; the logo is an image on the site.
- Records: testimonials and withdrawals are append-only (customers
  migration 39).

D-15.7, support tickets, disputes and appeals (owner, 29 Nov 2026: "do
next"; rule AC21, D-13.13; outline M24). Defaults chosen by the universal
rule (lowest cost, FTMO and FundedNext practice); each is configuration.
- Tickets (TKT): a category (general, billing, technical, rules, identity
  check, payout, access, complaint, breach dispute, payout dispute), a
  subject, a thread, optionally one of the trader's accounts or payouts.
  Status is derived from the records: closed, answered (the firm wrote
  last) or pending (the trader did). At most `[support] open_tickets`
  (5) open at once. A closed ticket takes no reply; staff may reopen it.
- Files: PNG, JPEG or PDF, judged by their first bytes, at most three a
  message, 4 MiB each, 20 a ticket; stored in PostgreSQL with their
  SHA-256 (no file store to run or pay for); served only as downloads,
  never shown inside the page.
- Email: one notice, `ticket_answered`, on a staff reply and on each
  decision; it names the ticket, never its words (template, rule AC12).
- Disputes: a breach or a denied payout, once each, within `[support]
  dispute_days` (30, the outline's confirmed window): for a breach from
  the end of the account's last trading day (the records keep no breach
  time apart from the engine journal), for a payout from its denial. A
  specialist of the desk that made the call decides (risk: breach;
  payouts: payout): upheld, reversed or goodwill remedy, with a rationale
  the trader reads.
- Appeal: once, within `[support] appeal_days` (14), to a team lead of
  that desk who did not make the first decision; that decision is final
  and closes the ticket.
- A decision is a record, not an action: a reversal (reinstating an
  account, paying a payout) or a remedy (a free retake, a discount) is
  carried out through the approval flows that change balances and states
  (outline M25). Support roles never write balances or states.
- Permissions: `ticket.work` (support, T1), `dispute.breach` (risk, T2),
  `dispute.payout` (payouts, T2), `appeal.breach` (risk, T3),
  `appeal.payout` (payouts, T3). Apprentices do not see tickets: their
  words are not masked.
- Records: tickets, messages, files and steps are append-only (customers
  migration 40). An open ticket blocks an erasure; an erasure (D-15.5)
  overwrites subjects, messages and file contents, keeping hashes and
  sizes.
- Not built: replies by email (a trader answers in the portal), the
  replay evidence pack (outline M14) attached to a dispute, staff macros
  and satisfaction surveys.

D-15.8, the serious events emailed (owner, 29 Nov 2026: "do next";
D-14.1; build plan step 6, line 3). Each is a template (rule AC12) written
to the outbox once, in the transaction of the record it reports, except
where noted:
- `purchase_paid`: the first payment of an order; a free trial is not a
  purchase and sends nothing.
- `account_breached` (the rule broken, in words, and how to dispute it)
  and `account_voided`: read from the engine journal with the passes,
  cursor in the same transaction.
- `customer_blocked`: a block decided on a case, without its reasons. A
  block from a screening hit is not emailed: compliance writes to that
  customer by hand, so nothing a sanctions review must keep back is
  disclosed.
- `refund_approved` (naming the account when a full refund ended it) and
  `chargeback_recorded`: written right after the account is ended, so
  the email can say so; a crash between the two leaves the email unsent
  (the refund and the chargeback stay recorded).
- `payout_update`: a payout reaching approved (every approval in),
  sent, denied (the reason is on the Payouts page; dispute in Support)
  or failed before any money moved. Paid sends nothing more (sent told
  the trader); a cancel is the trader's own step.
- Not emailed: the held state of D-14.1 (a payout waiting on an open
  case has no record of its own yet); an erased customer.
- Customers migration 41 widens the outbox's kinds.

D-15.9, newsletter content (owner, 29 Nov 2026: "we will send
newsletter, like important news events (restricted events), a written
summary after a market overhaul, an analysis of each and every
account"). Read as three sends; the first two are newsletters, the third
an email to each trader about their own accounts (D-15.10).
- Restricted news: a draft from the calendar files for a week (Monday to
  Sunday, UTC), each release with its time, currency, title, the symbols
  it blocks and the window, and releases whose time is not set yet. It
  says the rule binds funded accounts only.
- Market summary: a draft for a past week with its restricted releases
  and sections a person writes, marked `[[ ]]`. A campaign that still
  holds a mark is refused, so a skeleton is never sent. No prices are
  quoted: licensed prices may not be passed on (data licensing), so the
  words about the market are a person's own; it ends "not investment
  advice".
- Both are drafts only: a person edits, proposes, a second approves
  (D-15.2, AC00). Back office: two buttons on the Newsletter page.
- Not automatic: no draft is proposed or sent on a schedule. One click a
  week is the lowest cost, and a person checks every claim before it goes
  out.

D-15.11, rule versioning (AC03; 4 Dec 2026). Taken as the cheapest
sustainable reading, checked against FTMO and FundedNext, which keep
existing accounts on their bought rules and announce condition changes
with an effective date.
- An order's terms are copied when it is made. Orders made before this
  change get the terms in force at the first start after it.
- A new order, including a retake, takes the current terms.
- Security and process switches are not terms: the current ones apply.
- Notice of a trading condition change: 3 days (`[trading] notice_days`;
  0 switches the gate off). Swap rates and holiday closures need none.
- A new trading config version that mixes exempt and notified changes
  waits whole.
- A change in the trader's favour is not applied to existing accounts
  automatically.
- Not bound by the copy: scaling step and review terms other than the
  profit split.

D-15.12, rule versioning completed (AC03; 4 Dec 2026). Supersedes the last
bullet of D-15.11.
- Removing a symbol means close only: `[trading] close_only`. No new
  position opens on it, working entry orders are cancelled, stops and
  closes work as before. It needs a notice like any condition change. The
  30 launch symbols are fixed in code, so none is deleted outright.
- Reset: no separate reset product. The retake (D-14.9) is the reset: it is
  a new order and takes the terms in force. Cheapest reading: no new
  product, price or account state. D27's 80 % reset price is not offered.
- The scaling plan (period, profit, payouts, step, allocation cap) is part
  of an order's copy. Copies written before this hold none and follow the
  plan in force.
- A notice is bound to a digest of the notified conditions in the policy
  file and carries the changes computed against those in force. A file
  edited afterwards waits for a new notice. The summary stays the
  proposer's words; the second approver checks them against the list.

D-15.13, terms in the trader's favour reach existing orders (AC03; 4 Dec
2026). Closes the last open point of D-15.12.
- `[catalogue] favourable_to_existing`, default false. When true, the
  terms in force replace an order's copy if they differ from it purely in
  the trader's favour: better in at least one term, worse in none. Better
  is fixed per term (a higher split, a lower target, a wider loss limit,
  sooner and smaller payout thresholds, a fee refund given sooner, no
  consistency cap). A term whose direction is not plain (a basis, a tie
  rule, a loss floor kind, an added or removed split ladder) must be equal,
  so such a change never applies to bought orders.
- Reach: later stages, the funded rule set, payouts, the split and the
  scaling plan. The stage an account is running keeps its rule set: the
  engine binds each account to one rule set version, and every outcome
  records it.
- Default false: AC03 permits the switch and does not require it. FTMO
  keeps changes non-retroactive; this is also the cheaper reading for the
  firm. FundedNext applied trader-favourable trading conditions to all
  accounts; those already reach every account through the notice gate.
- Timing: such a change applies once it is in force, without advance
  notice. Notice protects traders from a change against them; this one
  removes nothing. AC03's wording ("with the same notice") is met
  only by announcing it on the site when it is made.

D-15.14, the trading notice is the computed list (AC03; 4 Dec 2026).
Supersedes the last bullet of D-15.12.
- A notice is proposed only while the engine publishes its conditions
  (409 `conditions_unknown` otherwise) and only when the policy file
  differs from them (409 `nothing_to_announce`).
- The computed changes are what traders read. The proposer's words are an
  optional note beside them, with no figures (422 `typed_figure`, the
  AC08 rule), so the note and the list cannot disagree.
- A notice approved before notices were bound to conditions names none.
  It never releases a version, is not shown to traders, and is listed to
  staff as needing a new notice.

D-15.15, main and backup price providers (rule AC24; 4 Dec 2026). The
functional outline's upgrade path (second vendor, divergence halts new
orders) and D-14.36 are its sources.
- A price router (`propfirm.service.router`) is the only writer of prices
  to the engine's input in live mode. The connectors offer their prices to
  it (`<stream>:candidates`). Per symbol it forwards the active provider's
  prices with its own contiguous sequence numbers, continued from the
  connector's. The engine is unchanged: one feed, the same guards, and
  replay is as before.
- Failover per symbol: the main silent for `failover_ms` (10 s) while the
  backup is fresh. Back to the main after `recover_ms` (30 s) without such a
  silence, or at once when the backup falls silent. A closed market (both
  quiet) switches nothing.
- Divergence: while both are fresh, each main price is compared with the
  backup's price of at most 2 s before. Beyond 50 bp for 3 prices in a row
  the symbol is halted: nothing is forwarded, so market orders are refused
  once the quote age limit (3 s) passes and no stop or limit triggers. It
  resumes after 3 prices within the limit, or when the backup falls
  silent. 50 bp and 10 s are defaults to calibrate from the feed trial;
  per-symbol limits are in `[feeds] divergence_bp_by_symbol`.
- Staff: each failover and halt notifies the risk desk (news.desk holders
  and admins) and is kept in `feed_events` (settings migration 17). The
  record holds no prices, because those are licensed. Back office: Risk,
  Price feeds.
- The pair of providers is a setting: an admin or owner proposes it, a
  second approves (AC00, AC24). The file starts with main Twelve Data and
  no backup, so nothing changes until the owner acts.
- Backup provider: OANDA's v20 stream, already built for the stale price
  check (D-14.36). Cost: free with a practice account, the cheapest option.
  Crypto has no backup, because OANDA's practice server lists none; crypto
  symbols freeze on a main outage as before. The functional outline's paid
  candidates (iTick Professional, TraderMade) can replace it behind the
  same candidate stream. Neither has a verified protocol or redistribution
  licence on file: iTick's legacy docs are unmaintained and a third-party
  guide says its data cannot be redistributed.
- Owner actions, flagged:
  - Using OANDA as the backup sends its prices to traders. OANDA's API
    licence is written for the licensee's own trading, so use as a backup
    needs OANDA's written consent or a paid licence. Until then, keep the
    backup "none".
  - The router is one more process on the price path: if it stops, no
    price reaches the engine (the gap guard freezes symbols). It restarts
    by itself (`restart: unless-stopped`), and the Price feeds page shows
    when it is not running.
- Licensed data: the candidate stream is capped at 10,000 entries and
  deleted by the licensed purge with the input stream.

D-15.16, the two price feed gaps of D-15.15 (AC24; 4 Dec 2026). Each is
closed by the option with no new running cost.
- Crypto backup: Twelve Data's REST latest price fills a symbol that its
  websocket has gone silent on for 5 s, every 5 s, while the market is
  open (`[feeds] rest_fill_*`; the five crypto symbols). It uses the same
  subscription and licence, so no new contract is needed. It costs 1 API
  credit per symbol and poll, spent only during a silence.
  - Guards: a symbol is filled only by the hours the engine applies, so a
    closed market never looks open; before hours are published, crypto
    only. A price unchanged for 6 polls (30 s) stops the fill, as a
    stalled source. The engine still refuses a price with more decimals
    than the symbol's digits; REST asks for exactly those (`dp`).
  - Covers: a websocket or stream failure, the common case. Does not
    cover: a whole Twelve Data outage. Crypto then freezes as before: no
    order fills and no stop triggers at a stale price.
  - Rejected: free exchange feeds (Coinbase, Kraken). Coinbase's market
    data terms forbid redistributing or displaying the data; its
    redistribution is sold through partners. A paid second crypto vendor
    stays open for a buyer.
- Router single point of failure: two routers run (`deploy.replicas: 2`).
  They share a lease in Valkey (`[feeds] router_lease_ms`, 3 s), renewed
  every second by the leader. Every router reads every price, so a
  standby's state is current. Only the lease holder writes, and the write
  checks the lease inside Valkey in the same step (a script), so a
  stalled former leader can never write after a takeover. The new leader
  numbers from the input as stored, keeping the sequence contiguous.
  Cost: one more small container on the same host. A host or Valkey
  failure still stops prices; that is the warm standby host of the
  strategic review (D8), not built here.

D-15.17, status pills (AC29; 4 Dec 2026). The five states each have one
look on every screen: enabled green outlined, pending approval amber
filled, approved green filled, rejected red outlined, disabled grey
outlined. Rejected was grey on four screens and amber on one; red is the
common convention and keeps it apart from disabled. A back end word maps to
one of the five (proposed, recorded and awaiting are pending; applied,
confirmed and done are approved; off, cancelled and ended are disabled).
States of their own (a breach, an open chargeback, a ticket's state) keep
their screen's colours. The decorative menu terrain now loads after the
first paint, freeing about 1.8 KB of the back office's 330,000 byte first
download budget (328,166 used).

D-15.18, brand customisation by tokens (AC30; 4 Dec 2026).
- Seven tokens: name, three colours (ink, pip, paper), a font and two
  logo paths (light and dark theme). Raw CSS is never accepted; a proposal
  with any other field is refused. A second admin or owner approves
  (AC00); settings migration 18.
- Every other shade is derived from the three colours, rounding half up:
  ink lifted 12 % toward white for hover and focus, ink taken 55 % toward
  black for the dark background, pip lifted 20 % for its hover. A choice is
  refused when any of ten text and background pairs falls below 4.5 to 1
  (WCAG 2.2 AA) in either theme. The fixed secondary greys are included.
- Fonts: Inter plus six SIL OFL fonts the portal serves itself (Manrope,
  DM Sans, IBM Plex Sans, Source Sans 3, Nunito Sans, Plus Jakarta Sans),
  loaded only when chosen; no font is fetched from another site.
- With no brand approved, the portal sets no token and its style sheet's
  own values apply, so the built-in look does not move by a pixel. The
  portal sets only values that are colours or a plain font name.
- The name replaces "pipridge" in the server-written page titles,
  descriptions and the social card's site name. Not changed by the token:
  the back office's own name, emails and sign-in pages (set at
  deployment, `VITE_BRAND` and the Keycloak theme); logos are paths to
  images already on the site (no upload).

D-15.19, the list screen layout (AC29; 5 Dec 2026). Completes D-15.17.
- One set of parts (`backoffice/src/list.tsx`): a search box and, where
  staff create records, an Add New button in each list's header; the
  create or edit form opens in a popup.
- Search filters the rows the screen has already read, every word, case
  ignored; it does not ask the server again. Accounts and Traders keep
  their server searches (they page through more rows than a screen
  holds).
- Popups: coupons, newsletter campaigns, erasures, expenses, refunds,
  chargebacks, reserve top-ups and releases, and payment methods (attach
  and change).
- Search: those lists and orders waiting for payment, recorded payments,
  payouts to send, the referral ledger, subscribers, tickets and trader
  classes.
- Not converted, by design: reports and single-record views (statements,
  trial balance, exposure, cohorts, clusters, scaling reviews, a ticket's
  thread) are not lists of records to create or find. A test names the
  list screens and fails if one stops using the parts.

D-15.20, sale readiness evidence (strategic review v3, section H1; 5 Dec
2026). What a buyer's technical diligence asks for first, now produced by
the repository itself rather than stated.
- Test coverage: measured by pytest-cov on every pull request, lines and
  branches of `src/propfirm`. Measured 89.27% on 5 Dec 2026; the floor is
  89% (`[tool.coverage.report] fail_under`), so coverage cannot fall
  without a change to that line. Lowest modules then: `audit/service.py`
  0%, `api/main.py` 22.6%, `demo/seed.py` 32.8%, `service/reference.py`
  44.5%. Raise the floor as those are covered; never lower it.
- Python licences: `scripts/licences.py` lists the runtime packages as
  locked in `uv.lock`, licences read from each package's own metadata,
  into `docs/licences-python.md`; CI fails on a licence that is unknown or
  not on the accepted list. 26 packages on 5 Dec 2026: all permissive
  except certifi (MPL-2.0, file-level copyleft) and pycountry
  (LGPL-2.1-only), both used unmodified as separate packages, which those
  licences allow in a proprietary product. No GPL, AGPL or SSPL package.
  Replacing pycountry would remove the only LGPL package; not done, as the
  obligation (ship it replaceable, unmodified) is already met.
- Secrets in history: `scripts/history_secrets.py` writes every file
  version ever committed (every branch and tag) to a temporary folder and
  scans it with detect-secrets 1.5.0, the scanner CI already pins. On 5
  Dec 2026: 2,635 file versions, 394 commits, no secret outside the
  reviewed baseline; nine values present only in older versions were
  reviewed and listed with reasons in `security/history-accepted.json`
  (the referral code alphabet, a test signature, two public Keccak test
  vectors, a malformed sample address, three placeholders in this
  change's first commit). That list holds hashes only, so the pull
  request scan excludes it, as it does the baseline. CI runs the history
  scan weekly and on demand (full clone); pull requests are covered by
  the existing baseline scan.
- gitleaks, the more common history scanner, was not used: its release
  binary is a download outside the pinned toolchain. detect-secrets
  scans the same content with the scanner already reviewed for CI.

D-15.21, no copyleft package in the engine (5 Dec 2026). Supersedes the
licence part of D-15.20, at the owner's direction to remove the two
copyleft packages rather than rely on their exceptions.
- pycountry (LGPL-2.1) is replaced by `propfirm.customers.countries`: the
  249 ISO 3166-1 alpha-3 and alpha-2 codes as a table in the repository.
  The engine used pycountry for one thing, turning a KYC provider's alpha-3
  issuing country into alpha-2. Country codes are facts, not a work; a
  test checks the alpha-2 set against `iso3166.tab` of the IANA time zone
  database (public domain, shipped in the `tzdata` runtime package).
  Behaviour is unchanged: the same codes map, Kosovo's `XKX` (not assigned
  by ISO) still maps to nothing.
- certifi (MPL-2.0) is replaced by `packages/certifi`, a workspace package
  of our own with the same name, so httpx and httpcore install it in place
  of the published one. Its `where()` returns the operating system's
  certificate authority file (OpenSSL's default, which honours
  `SSL_CERT_FILE`, then the Debian, Fedora and macOS locations) and raises
  when there is none, so a connection is never made unverified. On the
  Linux image that file is Debian's `ca-certificates` (also Mozilla's
  list), updated by the security upgrade each build already runs.
- The accepted licence list now holds permissive licences only; a weak
  copyleft licence (LGPL, MPL) fails CI like a strong one. 24 runtime
  packages remain, all permissive (MIT, MIT-0, BSD, Apache-2.0, PSF-2.0).
- The web apps were already permissive only: their build refuses a
  shipped package that is not, and writes the notices those licences ask
  for to `third-party-notices.txt` (portal and back office).
- `uv export` for pip-audit and the licence list leaves out workspace
  packages (`--no-emit-workspace`): the stand-in is our code, not a
  dependency with advisories.

D-15.22, start-up paths under test; the API creates the read model (5 Dec
2026). Follows D-15.20's lowest covered modules.
- The production start-up of the API (`propfirm.api.main.lifespan`, from
  the environment alone, sandbox mode) and the auditor service and audit
  check (`propfirm.audit.service`) now run in the integration tests:
  every service built against PostgreSQL and Valkey, the background
  rounds run with no logged failure, and a clean shutdown. `api/main.py`
  rose from 22.6% to 67%, `audit/service.py` from 0% to 86%; the total
  from 89.27% to 90.27%, and the floor from 89% to 90%.
- Defect found by those tests and fixed: on a new database the API's
  cluster, detector and cohort rounds failed every second until the
  projector, a separate service with no start-up order against the API,
  had created the read tables (`account_events`). The API now creates
  them at start-up with the projector's own statements
  (`ensure_read_model`, idempotent, serialised by a transaction lock so
  both may run at once).
- Not covered: after a licensed-data purge drops the read tables, those
  rounds fail until the projector recreates them; the purge is a rare,
  deliberate step (CLAUDE.md data licensing, D-15.4), and the errors are the signal that
  replay is stopped.
- The audit service's `_main` takes an optional stop event; production
  still stops on SIGTERM or SIGINT.

D-15.23, language manager (rule AC18; 5 Dec 2026). The last back office
rule not started.
- A language is a setting (`language`, settings migration 19): code,
  name for staff, name on the picker, direction (ltr or rtl), on or off,
  and its translations. A second admin or owner approves each change
  (AC00); off, not deleted (AC27). English is built in and cannot be
  added, changed or switched off.
- Translations are keyed by the English text itself, as PropLab's
  "keywords" and gettext do, not by invented ids: the portal calls
  `t("Sign in")`, and a missing translation shows the English, never a
  blank. `scripts/i18n_keys.py` lists every `t()` and `tk()` text into
  `src/propfirm/settings/language_keys.json`; a test fails when the list
  is stale, and a proposal may translate only listed texts.
- What a translation may not change, checked by the engine on proposal:
  the placeholders (`{when}`, once each), the numbers written in the
  English (the same values, in any script's digits, so ৮০ for 80 passes:
  AC08, figures are never typed), and markup (no `<` or `>`).
- Public: `/site/languages` (the picker; English first, languages on) and
  `/site/languages/{code}` (approved translations of current texts). The
  portal picks the trader's earlier choice, else the browser's language,
  else English, and sets `lang` and `dir` on the page.
- Scope now: the portal's frame (navigation, header, footer, banners,
  newsletter), 43 texts. The pages themselves, approved website
  sections, policy pages and emails stay English; each page is converted
  by wrapping its texts in `t()`, with no other change. The consent
  wording of the newsletter stays as approved, since it is the record
  (AC25). Right to left: the page direction is set, but the style sheet
  still uses left and right in places, so an rtl layout needs review
  before an rtl language is switched on.

D-15.24, the portal's pages translatable (rule AC18; 5 Dec 2026).
Follows D-15.23, which covered the portal's frame only.
- Every page's visible texts now go through `t()`: 519 texts (from 43).
  They were wrapped by a one-off transform over the source (not kept in
  the repository), then reviewed: element text, display attributes
  (aria-label, placeholder, title, alt, label and similar), strings shown
  as children, and messages a component sets or returns.
- A sentence holding a value or an element is one text with placeholders,
  never fragments: `See {link} for your onboarding.`, the link filled in
  as an element. Translators then order the words as their language
  needs, which fragments cannot allow (the practice of ICU MessageFormat
  and of gettext's guidance on not splitting sentences). `t` returns text
  when every value is text, and nodes when one is an element.
- A message kept in state is stored as its English and translated where
  it is shown, so a later change of language applies to it too.
- Not covered: about 80 texts held in module constants (chart and
  calculator labels, the price library's words, some statuses) still
  show in English; each is converted by marking it with `tk()` and
  showing it through `t()`. Placeholder names made by the transform are
  sometimes plain (`{value}`); the back office shows each key whole, so
  the translator sees the sentence around it. The third party notices
  page stays as written (licence text).

D-15.25, the portal's menu grouped; translation gaps closed (5 Dec
2026; owner: "not classified in fewer main options, like the back
office").
- Menu: after sign in, five places instead of thirteen links: Overview;
  Trading (Accounts, Funded, Challenges, Certificates); Payments (Payouts,
  Billing); Insights (News, Analysis, Tools, Leaderboard); Support. Profile
  and Security move to an Account menu beside Sign out (Security had no
  link before). A group opens a short list (the disclosure pattern:
  `aria-expanded`, closed by Escape, a click elsewhere or a move to
  another page), marked when the page shown is in it. Before sign in the
  public site keeps its five links. FTMO and FundedNext group their
  dashboards the same way.
- Texts held in constants (statuses, labels, the engine's refusals, chart
  and calculator names) are marked with `tk()` and shown through `t()`:
  657 portal texts, from 519; none known left in English.
- Fragmented sentences were rewritten whole: where a clause was added in
  English inside a value ("for EUR/USD", "orders", "met"), each case is
  its own sentence, so translators see full sentences. Placeholder names
  say what they hold (`{price}`, `{count}`, `{stage}`), not `{value}`.
- Website sections (AC07) are translated with the same mechanism: their
  approved English texts are keys, listed on the Translate screen with
  where they are shown; `/site?lang=` returns them translated, with the
  product figures filled after translation (AC08 holds: the tokens are
  placeholders the translation must keep). When a section's English is
  changed, its old translation no longer matches and the English shows
  until the new words are translated.
- Right to left: the style sheet uses logical properties (start and end,
  not left and right); a centred mark, a full width backdrop and chart
  labels stay physical, as charts are not mirrored.
- Not covered, by choice: policy pages and emails stay in English, the
  version that binds (as FTMO publishes its terms); certificate titles
  stay in English, the certificate being a record.

D-15.26, documents and verifiable certificates (owner, 5 Dec 2026:
"create the certificates and other documents").
- The portal's Certificates page becomes Documents: certificates of each
  stage passed, each funded account opened (new) and each payout paid;
  the signed funded agreement of each onboarding (new); the invoices. All
  drawn from the records by `/me/documents`; nothing stored apart.
- Each certificate carries a check code: its record id and an HMAC tag
  under `PROPFIRM_DOCUMENTS_KEY` (`PRG00000012-K7Q2M9X4ZP3A`), printed with
  a QR code of its public check page (`/verify/<code>`). The check needs no
  stored copy and reads the records as they stand: a pass the funded review
  denied, or a payout no longer paid, does not verify. It shows the first
  name and the last name's initial only. FundedNext and FTMO offer such a
  check because shared certificates are otherwise easy to fake.
- The sandbox uses a fixed development key; production without the key
  shows certificates without a code (and the check answers 503).
  Changing the key voids every printed code.
- QR codes are drawn by the API with segno 1.6.6 (BSD, pure Python, no
  dependencies; within the permissive only rule of D-15.21).
- The agreement is shown as signed (never translated) with the SHA-256
  fingerprint of its text. Certificates and agreements print to one page
  each, or save as PDF from the browser.

D-15.27, "Office" and sign-in failures explained (owner, 5 Dec 2026:
"rename Back Office to Office"; "the office portal did not log in").
- Every name staff and traders see reads "Office": its sign-in page and
  header, the page title, the Keycloak staff theme, the trader portal's
  message to a staff login and the API's wrong-app refusal. The code's
  folder and client id (`backoffice`) are unchanged.
- A sign-in that the API does not accept no longer returns silently to the
  sign-in page or leaves a blank Office: the Office signs out and states
  why on its sign-in page (no second factor; the API refused the token,
  with the identity settings to check; the API unreachable). A proxy's
  error page is read as "the API did not answer" rather than failing to
  parse. The owner's failure itself was not reproduced here: the logs
  showed every service healthy, and its exact symptom was asked.

D-15.28, fixes after the owner's test (5 Dec 2026: "Sign-in failed: No
matching state found in storage"; "the drop down menu not working").
- Portal menu: every group's list showed at all times. Cause: the rule
  that lays a list out (`.topbar nav ul.dropdown-list { display: grid }`)
  outranked the one that hides a closed list, so `hidden` had no effect;
  the jsdom tests read the attribute, not the computed style. A list is
  now in the page only while open, so no style can show it; checked in
  Chrome (one list at a time; Escape, a click elsewhere and a link close
  it).
- Office sign-in: "No matching state" means the answer Keycloak sent back
  to `/callback` had no sign-in waiting for it in this browser: the page
  was reloaded or reopened from history after the sign-in was used, the
  sign-in was started in another browser, or it took longer than the
  library's 15 minutes (a first authenticator set-up can). The Office then
  showed a dead page. Now: sign-ins stay valid for 30 minutes (Keycloak's
  own login timeout), and a callback that cannot be redeemed returns to
  the sign-in page with the reason and a fresh Sign in. The portal leaves
  such a callback for its home page and signs in through the Keycloak
  session when one is alive.
- Documents key: nothing to set before going live. The API makes the key
  once, at random, and keeps it in the customer database (migration 44,
  `document_key`: one row, never changed, in the backups); a key given as
  `PROPFIRM_DOCUMENTS_KEY` wins. The sandbox key of D-15.26 is gone, so
  codes no longer depend on the mode.
- The Office's trader file lists the trader's documents with their check
  codes, so staff can confirm one a trader or a third party asks about.

D-15.29, the demo seed and the reference connector under test (5 Dec
2026; D-15.20's next lowest modules).
- `demo/seed.py` (32.8% to 87%): the staff directory it builds runs
  against real stores twice (the same people, screened, the KYC
  associate's request left for an owner); the Keycloak import posts the
  fixed ids with OVERWRITE; traders register, buy and pay once, staff
  sign in with a code, the demo case opens once; a refusal stops the seed
  naming the trader and the step.
- `service/reference.py` (44.5% to 84%): a stream fills the 10 minute
  window (a bad line skipped, other instruments ignored, a heartbeat
  storing the batch) and, as the backup provider, offers each quote to
  the router at its mid; a lost connection is retried with backoff until
  stopped; silence ends a connection; the OANDA request carries the
  account's stream path, the instruments and the bearer token, and an
  error status ends it; the command line refuses a missing token, an
  instrument OANDA lacks, and a purge without the exact confirmation.
- Coverage 90.25% to 91.01%; floor 90 to 91. No defect found.

D-15.30, production deployment: install, owners, backup, restore, with a
rehearsed run (5 Dec 2026; the sale readiness evidence of the strategic
review, section H).
- One Linux server, Docker Compose: `compose.prod.yaml` over `compose.yaml`
  and `compose.live.yaml`. Only the edge (Caddy) listens, on 80 and 443,
  for three names: the site with the API under `/api`, the Office
  (addresses limited by `OFFICE_ALLOW`), the sign in server (its `/admin`
  refused). Certificates from Let's Encrypt, renewed by Caddy. Every
  service restarts after a reboot. Industry standard for a single host
  launch; the outline's OVHcloud Europe host is unchanged.
- Keycloak in production mode on its own PostgreSQL database and login,
  its issuer the public address; its set up job (production only) sets the
  apps' real addresses, removes the development client and the demo logins
  and gives the staff cut off service account its own secret.
- `deploy/install.sh` writes `.env.prod` (owner readable only, ignored by
  git) with random secrets, builds, starts, sets up the sign in server and
  checks the four entry points. Every secret is required: a missing one
  stops the start. Sandbox payments off, Twelve Data prices only.
- `deploy/owner-login.sh`: an owner's login with a one time password, its
  own password and authenticator required at the first sign in; the ids go
  in `STAFF_OWNERS`.
- `deploy/backup.sh`: anchors, then every database (`pg_dumpall`), with
  checksums; folders older than 30 days deleted (licensed prices).
  `deploy/restore.sh`: checksums verified, refused on a server that holds
  data. pgBackRest with WAL archiving to Backblaze B2 (outline) is not yet
  in place: until it is, a server failure can lose up to a day.
- Rehearsal on an empty Docker host: install 148 s, update 27 s, restore
  plus install 77 s, a trader and an owner signed in (`deploy/README.md`,
  section 10). Defects found and fixed: the set up job's first admin login
  answered 503 (now retried for two minutes); the API refused a first sign
  in when two requests fetched the signing keys at once (one fetch now
  serves both); the install's checks went through a proxy; `.env.prod` was
  not ignored by git; the Office lost the reason for a refused sign in
  across Keycloak's sign out reload (now kept for the tab).

D-15.31, data room index and the evidence it lacked (strategic review v3,
section H; 6 Dec 2026).
- `docs/data-room.md`: the review's 26 diligence items with their state,
  evidence, gap and supplier, and the room's folders. 8 done, 8 partial,
  10 open (the review: 3, 7, 16 on 12 Nov). A test holds the counts to the
  rows and every repository path it names to an existing file.
- Data dictionary: `scripts/data_dictionary.py` creates every schema under
  a temporary prefix with the services' own start-up code, reads the
  catalogue (columns, constraints, indexes, triggers) and writes
  `docs/data-dictionary.md` (6 schemas, 118 tables); an integration test
  fails when a migration changes the structure without it.
- API reference: `scripts/api_reference.py` writes the application's
  OpenAPI description (`docs/api/openapi.json`) and an index of its 259
  operations (`docs/api-reference.md`); a test fails when a route changes
  without it. 74 operations have no description of their own.
- Restore check: `python -m propfirm.service.verify` verifies the journal's
  hash chain and replays every record from the setup; any difference exits
  1. After a purge of licensed prices the replay is reported as not
  possible, the chain still checked. `deploy/restore.sh` ends with it.
  Rehearsal: 3,641 records, chain intact, replay identical, restore 11 s.
  This is the identical replay gate G1 asks of the restore drill; the drill
  on the staging server remains.
- Load probe recorded (development sandbox, 2 vCPU): 1,600 accounts on one
  symbol, 99th percentile 19.17 ms per price update; 5,000 accounts on 30
  symbols, 27.00 ms. Not acceptance test 6, which runs end to end on the
  production server against a bound not yet set.
- `OWNERSHIP.md` counts refreshed (218 commits other than merges, all with
  a Claude co-author line; three Claude models named).
- Not found: `model_v3.py`, which the review lists as done, is in neither
  this repository nor the project's documents; the owner places it in the
  room.

D-15.33, runbooks for incident, price feed outage, keys and secrets
(6 Dec 2026; data room item 12). `docs/runbooks.md`, written against what
the platform does today and naming what it lacks rather than assuming it:
no monitoring stack, no incident record (outline M30), no automatic time
extension after an outage the firm caused (M11), no re-encryption of the
Office's stored secrets under a new `PROPFIRM_SECRETS_KEY` (each is entered
again). The documents key is not rotated: every issued certificate is
checked with it. Data room: 9 done, 7 partial, 10 open.

D-15.34, the Office manual (6 Dec 2026; data room item 13).
`docs/office-manual.md`: signing in, the six tiers, the eight desks, all
23 permissions with tier, desk and whether each is an approval, every menu
page and settings card with who sees it and what it is for, and the daily
work of each desk. Written from the Office's own page list
(`backoffice/src/places.ts`, `screens.ts`) and the staff model;
`tests/test_office_manual.py` fails when a page, card, permission, tier or
desk is added without the manual. Data room: 10 done, 7 partial, 9 open.
D-15.32, host ports of the development databases are settings (6 Dec
2026). The owner's start script stopped: `git pull` refused to overwrite a
local edit of `compose.yaml` that had moved PostgreSQL to host port 55432,
because Windows reserves 5432 on that PC (28 Nov). `POSTGRES_HOST_PORT`
and `VALKEY_HOST_PORT` (defaults 5432 and 6379) now move them from `.env`,
which git ignores. The web and sign in ports stay fixed: the sign in
redirect addresses name them. On the owner's PC: `.env` sets 55432, the
local edit is undone, and the start script keeps any local edit of a
tracked file aside (a named `git stash`) before pulling, instead of
stopping.

D-15.35, the sign in server's and the API's host ports are settings too
(6 Dec 2026). After D-15.32 the owner's start failed on 8080, also reserved
by Windows on that PC. `KEYCLOAK_HOST_PORT` (default 8080) moves the
published port and every address that names it: the issuer Keycloak writes
into tokens, the API's issuer check, the set up job's issuer, both web
apps' content security policy and the sign in address built into them;
inside Docker every service still uses keycloak:8080. `API_HOST_PORT`
(default 8000) moves the API's host port. The portal and Office ports stay
fixed (the realm's redirect addresses). `scripts/dev_token.py` and the
Keycloak test login read the same setting. A test resolves the compose
file with and without the settings. On the owner's PC the start script
checks Windows' reserved ranges before starting and moves a movable port
into `.env` by itself.

D-15.36, Ctrl+K search over support tickets and money movements (11 Dec
2026; rule AC06, build plan Table B). AC03 was already built (D-15.11 to
D-15.14), so this is the next Table B item. Ctrl+K already found pages,
settings, record references and traders by name, email or CIF; it now also
finds:
- Support tickets, by text of 2 to 80 characters: the subject holds it
  (case is ignored; `%`, `_` and `\` match themselves) or the ticket's TKT,
  CIF, ACC or PO reference is it. `GET /staff/tickets` takes `q` and `limit`
  (1 to 200). Only for logins that open the tickets screen, so not for
  apprentices (tickets are never masked).
- Money movements, by one exact amount: "250", "250.50", "$1,234.56" or
  "1234.56 USD". More than two decimals is no amount: nothing is rounded,
  and the digits become integer cents as text, never through a float.
  `GET /staff/reports/transactions` and its CSV export take `amount_cents`
  (0 to 1,000,000,000,000 cents, a bound of 10 billion dollars) and `ref`
  (ORD or PO and 8 digits). An amount matches only to the cent; no range or
  near match, which would need a policy on tolerance that nobody has asked
  for.
- A purchase reference (ORD and 8 digits) opens the transaction log at that
  one movement, as PO, CAS, ONB, PRG and TKT already opened their records.
Each lookup waits for a 200 ms pause in typing and returns 5 hits at most.
The transaction log gains Reference and Amount filters, and a link can name
the reference (`/transactions?ref=...`). The search results are loaded only
when Ctrl+K first opens, which keeps the Office's first download at 325,301
bytes gzip (was 327,177; budget 330,000). Staff only: nothing reaches a
trader, so the rule on serious emails (14 Nov) does not apply.

D-15.37, refunds and chargebacks in the transaction log (11 Dec 2026; rule
AC20, build plan Table B). The refund and chargeback records exist since
D-14.22 and the books post them, but the transaction log still listed only
purchases and payouts, so its money out read too low against the cash view
of the income statement. The log now holds one row per cash movement, as
the cash view counts it:
- A refund (RFD reference, money out), shown from its proposal; it counts
  once approved, on its decision. A proposed or rejected refund is listed
  and counts nothing.
- A chargeback (CBK reference, money out) and, when the processor charged
  one, its fee as a separate row (`chargeback_fee`, money out, same CBK).
  Both count from the day received, whatever the outcome, because the
  processor takes them at once (the books post amount and fee to cash then).
- A won chargeback's return (`chargeback_won`, money in, same CBK), on the
  day decided. The fee is not returned, as in the books.
The fee is a row of its own, not added to the chargeback, so an exact
amount search (rule AC06) still finds the disputed amount and the fee stays
visible; the three rows share the CBK reference, so one reference search
shows the whole case. The trader and account come from the order. The
remark carries the order, the case and the reason, so remark search finds
them. Statuses gain proposed, rejected, open, won and lost; the reference
filter and the Ctrl+K search take RFD and CBK. A test checks that the log's
refund and chargeback totals equal the cash view's refunds paid and
chargebacks lines. It reports money the books already hold: nothing
changes for traders, and no cost is added.

D-15.38, the questions traders ask are edited in the Website screen (11 Dec
2026; rule AC07, build plan Table B). The home page's six questions and
answers were written in code, so changing an answer (a payout term, how to
join) needed a developer. They are now a website section, `faq`, edited and
approved like the others:
- A heading and up to 20 items, each a question (at most 150 characters)
  and an answer (at most 1,000). Twenty keeps the home page readable; the
  leading firms show a short list on the home page. A separate help centre
  page is not built: it would add a page to maintain for no sale.
- An answer names a figure by its token (`{max_split}`,
  `{first_payout_days}` and the others, rule AC08); a typed amount or
  percentage is refused, as in every section. Times such as 17:00 New York
  are words, not figures, and pass.
- One admin or owner proposes, a second approves (AC00). Removing an item
  is part of the next proposal; the earlier version stays in the settings
  history, so nothing is lost (AC07's soft delete).
- Until a list is approved the site shows its own six questions, and the
  editor's form starts from them, so staff edit rather than retype.
- The approved list replaces the built-in one on the home page, in the text
  written for search engines (AC11) and on the Translate screen (AC18),
  with figures filled after translation.
Nothing changes for traders until staff approve a list; no cost is added.
About and payouts pages remain open under AC07: the portal has no such
pages yet.

D-15.39, login history on the trader's file (11 Dec 2026; rule AC19,
build plan Table B). The trader's file said login history was kept by
Keycloak and not shown. The engine already records each trader sign in
for the account sharing check (D-14.35), so the file now reads that
record; Keycloak is not read:
- The section Sign-ins lists the 50 newest sign ins, newest first: the
  time (UTC), the device as the first 8 characters of its hash (enough to
  tell a trader's devices apart; an erased trader's rows keep their
  erasure label), the country, and the rough place in degrees to one
  decimal, written from the stored tenths without a float. Never an IP
  address, which is not stored.
- A chip sums up the sharing check's window as the check counts it: the
  devices and countries of the last `window_days` (7) against
  `max_devices` and `max_countries` (3 each), read from the policy in
  force; it is marked when over a limit. With the check off, the chip says
  sign ins are not recorded.
- Apprentices see the times and devices but not the country or place
  (`sign_in_country` and `place` are masked fields).
Why this and not Keycloak's events: the realm does not store login events
today, and reading them would need event storage turned on and a service
account with its own secret (keys are not changed in this work); the
engine's record costs nothing more, is append-only and is erased with the
trader (D-14.35). FTMO's terms forbid sharing an account; this shows
staff the same evidence the sharing alert was raised on, and
backs an answer to a dispute about a void for sharing. Not covered: failed
sign in attempts, which only Keycloak sees. Staff only: nothing changes for
traders, and no cost is added.

D-15.40, the About and payouts pages (11 Dec 2026; rule AC07, build plan
Table B). D-15.38 left these two pages open: the portal had neither. They
are now two public pages, each drawn from one website section and edited
and approved like the others:
- Addresses `/about` and `/how-payouts-work`. Not `/payouts`: that is the
  trader's own payouts page, behind sign in and kept out of search
  (robots.txt `Disallow: /payouts` matches every address that starts so).
- Each is a heading (at most 80 characters), a lead (600) and up to ten
  items, each a title (80) and a text (1,000). Ten keeps a page short
  enough to read on a phone.
- The site's own words for both pages are in the engine (`BUILT_IN` in
  `settings/site.py`), not in the portal, so the portal, the text written
  for search engines (AC11), the editor's starting form and the Translate
  screen (AC18) all read one copy. They pass the same checks as approved
  text, so every figure is a token: the payouts page names the split, the
  scaled split, the first payout's wait, the interval and the minimum by
  token, filled from the products and policy in force.
- They claim only what the engine enforces whatever the switches: identity
  checked before a funded account opens, staff checking every payout
  before it is sent, two people on every change of rules, prices or
  website, an account keeping the rules it was bought under, notice before
  a trading condition changes, and USDT as the payout destination (the only
  one stored today, D-14.25). A held payout is described without a reason
  (no tipping off).
- Until text is approved the pages show their own words; approving one
  page replaces that page only. Both are in the sitemap, linked from the
  footer and shown signed in or not. The Office's Website screen has a part
  of its own for them.
Why: FTMO and the other leading firms publish an About page and a payout
explainer; a buyer reads the payout terms before paying, and support is
asked these questions daily. No cost, key or provider is added.

D-15.41, images uploaded from the console (11 Dec 2026; rule AC17, build
plan Table B). AC17 left one part open: an image for the maintenance or
registration closed page had to be placed on the site before a section
could name it. The same held for the link preview image (AC11), partner
logos (AC09) and the brand's logos (AC30). Staff now upload it in the
Office:
- Where it is kept: in the engine's own PostgreSQL, settings schema, table
  `images` (settings migration 20), one row per distinct content, named by
  its SHA-256. Append-only like every record here (AC27): no update, no
  delete. No outside storage, provider, account or key, so nothing is added
  to the monthly cost and nothing new needs a secret.
- What is taken: PNG, JPEG or WebP, told by the file's first bytes, not its
  name; at most 2 MB and 4,096 pixels a side (the same 2 MB the Office's
  upload fields state, AC29). SVG is refused: it is a document that can run
  script. A JPEG's EXIF, XMP, IPTC and comments and a PNG's text, EXIF and
  time chunks are removed before the file is kept, so a photo does not
  publish where it was taken; a WebP carrying EXIF or XMP is refused rather
  than rewritten. The picture itself is never decoded or re-encoded.
- Who: staff who may change settings upload; staff who may read them list
  and preview (`/admin/site-images`). The upload is audited like any other
  change.
- Publishing: the public address `/api/site/images/<sha256>.<ext>` serves
  an image only while an approved setting in force names it (a section's
  image field, a partner's logo, a brand logo). An upload alone publishes
  nothing; the usual proposal and a second person's approval (AC00) still
  decide what the site shows, and an image no setting names any more stops
  being served. The address fits the existing image rule (a path on the
  site), so the content security policy and the web server are unchanged.
  It is served with its own type, `nosniff`, a sandboxing policy and a
  day's cache (the address changes when the content does).
Why: FTMO and the other leading firms change their maintenance, partner
and brand images without a deploy; keeping the files in the database the
platform already backs up costs nothing and keeps the two person rule over
what the public sees. Images are small and few, so the database is the
cheapest store; a CDN can be put in front later without changing the
addresses.

D-15.42, browser notifications beside the emails (11 Dec 2026; rule AC12,
build plan Table B). The owner chose browser push and email for trader
alerts, over SMS (11 Dec 2026, his answer to the three options: browser
push, SMS through Amazon, email only). This settles the outline's open SMS
and push providers (functional outline M23): no SMS for now; push is Web
Push, sent by the platform itself.
- What is pushed: every notice the email outbox already holds for a trader
  (wallet changed, stage passed, ticket answered, purchase paid, account
  breached or voided, customer blocked, refund approved, chargeback
  recorded, payout update), to each browser the trader turned on before
  the notice was written. The title is the email's subject, then one fixed
  line ("Open the portal for the details.") and the portal page a tap
  opens; no figure or detail beyond the subject leaves the platform. The
  weekly statement stays email only. The email is still sent and is the
  record; push is an extra channel.
- How: RFC 8291 encryption and RFC 8292 (VAPID) signing in
  `customers/webpush.py`, checked against the RFC's own example. Sent only
  to the browsers' push services (Google, Mozilla, Apple, Microsoft hosts),
  over HTTPS, without following redirects. A notice not sent within a day
  is dropped, so switching push on never floods a phone; a failure is tried
  again after a minute, at most five times; a browser its push service
  says is gone (404, 410) is ended. Every attempt is recorded, append-only
  (customers migration 46).
- Off until the owner adds the key: push is the fourth extension slot
  (`push`, provider `webpush`, AC22). Its private key is the slot's secret,
  sealed like a payment method's and approved by an owner (AC02, AC14);
  the public key is its public id, switched on by a proposal a second
  person approves (AC00), and refused unless it matches the private key.
  No key is made, kept or shipped in the code, and nothing changes in the
  deployment: no new variable, service or account. Until both are in force
  `/me/push` gives no key, the portal shows no switch and nothing is sent.
  The contact named in each signature is the portal's own HTTPS address.
- The trader: a "Browser notifications" card on the profile page turns them
  on or off for this browser (at most ten browsers each); a browser another
  trader turns on moves to them. iPhones and iPads get them once the portal
  is added to the home screen (iOS 16.4 and later), so the portal now has
  a web app manifest; its service worker only shows notifications and
  caches nothing. Erasure (AC27) blanks a trader's push addresses and ends
  them.
Why: browser push costs nothing per message and needs no provider account
or monthly fee, unlike SMS (a US number alone is $2 to $10 a month before
per-message charges). FTMO alerts its traders through its mobile app;
browser push gives a like alert on phone and desktop without an app store.
SMS can be added later as a fifth slot if the owner decides so.

D-15.43, browser notifications on by default, for traders and staff (11 Dec
2026; rule AC12, build plan Table B; amends D-15.42). The owner asked for
browser notifications "on by default for trader and staff" (11 Dec 2026).
- What on by default means: a browser shows nothing until its own person
  clicks Allow in the browser's prompt, and the prompt may only be opened
  by a click on the page. So the setting starts on for everyone, and once
  the firm's key pair is in force: a browser where the person already
  allows the site's notifications is turned on without a question; any
  other browser shows a banner across the page ("Notifications are on for
  your account. Allow them in this browser ...") with Allow and Not now.
  Not now, Turn off on the profile page, and a block in the browser are
  kept in that browser (local storage), so the banner is not shown there
  again; a browser that blocks notifications is never asked.
- Traders: the portal's banner and the profile card of D-15.42; nothing
  else changes. The weekly account statement stays email only: it is a
  digest, not something to act on.
- Staff: the Office's own notifications (the bell) are also pushed, to
  each browser a staff login turned on, through the Office's own service
  worker and web app manifest. A notification goes to a browser while it
  reaches that login (its permission, or addressed to the member), is
  open, is not acknowledged by them, was written after the browser was
  turned on, and is at most a day old; whom it reaches is worked out when
  it is pushed, so a leaver, or someone whose permission was withdrawn,
  gets nothing more. The title is the notification's own title, then one
  fixed line ("Open the Office for the details."); a tap opens the Office.
  Urgent notifications go as urgent. Only logins in the staff directory
  get pushes: a login known only by its sign-in role (the fallback while
  the directory is filled, `STAFF_LEGACY_ROLES`) has no record to end when
  it leaves, so it is never offered them. Same banner (Allow, Not now) and
  a "Browser notifications" card on My profile. Every push is recorded,
  append-only (staff migration 10); the bell is unchanged and stays the
  record.
- Still off until the owner adds the key: the same key pair and the same
  `push` slot as D-15.42 serve both. No key is made, kept or shipped in the
  code, and nothing changes in the deployment.
Why: on by default reaches more traders with payout and breach alerts and
staff with urgent work, at no cost per message. Asking once with a banner,
and remembering Not now, keeps the browser's own prompt from being spent
or blocked on a first visit, which would stop that browser from ever
being asked again.

D-15.44, sign in with Apple, built switched off, and an admin switch for
each way of signing in (11 Dec 2026; rule AC26, build plan Table B). The
owner chose to build Apple sign in switched off rather than drop it, and
then that traders may sign in with Apple, Google or email, an admin
choosing which are on (11 Dec 2026, his words).
- The switch: a new setting, `sign_in` (settings migration 21), lists the
  ways on: `email` (email and password), `google`, `apple`. All three are on
  by default. An admin proposes a change on the Office's "Sign-in options"
  card, `PUT /admin/sign-in`, and a second admin or owner approves it
  (AC00), as every setting. At least one way always stays on: the setting
  itself refuses an empty list, so a proposal, an approval and a stored
  record can never switch every way off (422 at the API).
- Enforced by the API, not only the page: the portal's tokens now carry the
  `idp` claim (the same mapper the Office has had since D06). A token
  signed in a way that is switched off is refused on every trader route
  (403 `sign_in_method_off`), so a trader still signed in, or one who
  reached the sign-in page another way, cannot go on. The sign-in page
  hides the switched-off buttons and the email form (`/site/status` names
  the ways on), but that is for the trader's eyes only. Staff sign-in is
  not affected.
- Apple stays unusable until the owner sets it up himself: Keycloak has no
  Apple provider of its own, so the start-up setup job adds it only when
  the Apple extension (klausbetz/apple-identity-provider-keycloak, Apache
  2.0, 1.17.0 or later for Keycloak 26.5 and later) is installed and all
  four Apple values are set: APPLE_SERVICES_ID, APPLE_TEAM_ID,
  APPLE_KEY_ID and APPLE_PRIVATE_KEY (the .p8 key). No key, ID, account or
  extension is made, kept or shipped in the code, and no deployment file
  changes. Removing the values later switches Apple off in Keycloak; it is
  never deleted, so traders keep their links. Like Google, an Apple
  sign-in is followed by the authenticator code (`otp-after-social-sign-in`).
- What the owner does to turn Apple on: join the Apple Developer Program;
  make a Services ID, a Sign in with Apple key (.p8) and note the Team ID
  and Key ID; register the return address
  `https://<sign-in server>/realms/propfirm/broker/apple/endpoint`; register
  the sending email domain for Apple's private relay addresses; put the
  extension's jar into Keycloak's `/opt/keycloak/providers`; pass the four
  values to the `keycloak-theme` job and set them in `.env`; restart the
  job; then switch Apple on in the Office.
Why: email and Google cost nothing more, and Apple costs only the Apple
Developer Program fee ($99 a year), paid when the owner decides. Signing
in with an account the trader already has shortens sign-up, which suits a
firm selling challenges, and the authenticator code still follows, so it
does not weaken the second factor FTMO-style firms rely on. Whether FTMO
itself offers Apple sign-in was not confirmed. Keeping one way always on
means an admin
cannot lock every trader out. The words "Sign in with Apple" are Apple's
own button text for its service, not the portal's branding; the design
rule against Apple names (D44) is about the portal's own look.

D-15.45, the public proof page (11 Dec 2026; build plan step 6, "Public
proof page, read from live data", approved with the plan on 13 Nov 2026;
section 10's payout time line). The owner asked for the next open plan
item, choosing where nothing is decided by profit, cost, sustainability and
FTMO (D-14.7). Built at `/proof`, public, linked from every page's footer,
read by `GET /site/proof`:
- Payout times: the payouts paid in the last `window_days` (90), from the
  trader's request to paid: how many, the median and the slowest, in whole
  hours rounded up. The median of an even count is the slower of the two
  middle payouts, never an average, so the published time is never better
  than the real one. With fewer than `min_payouts` (5) paid in the window
  no time is shown, and the page says why. This is the measured time the
  payout time promise (section 10) waits for; no promise is made here.
- Reserve coverage: the ratio K of the reserve to what is owed and may be
  owed (D-14.20), rounded down to two decimals, and its state, while
  coverage is on. Never an amount. A published payout delay (D-14.23) is
  repeated on the page.
- The rule versions in force: each product's stages and their rule set
  versions, the versions every pass and breach records.
- Read from the records at most once a minute; nothing on the page is
  typed. Switched by `[proof]` in the policy file (`on`, `window_days`,
  `min_payouts`, `show_reserve`); no migration, no new key, provider or
  cost. The search engine text is the page's heading and description; the
  figures are drawn by the browser.
- Not built here, left open: the plan line's "replay file offered with
  every breach notice". A replay file holds the prices the account traded
  on, and licensed prices may be stored only while subscribed and kept in
  their own store (data licensing rules), so what such a file may carry is
  for the owner to settle first. The other proof lines of section 10 (the
  public payout list with transaction hashes, the monthly transparency
  report) are separate items.
Why: it reads records the platform already keeps, so it costs nothing to
run, and it answers the question a buyer asks first (do they pay, and how
fast) with figures a reader can trust because they are rounded against the
firm. It changes no rule a trader trades under, so it stays consistent
with the FTMO-like rules already decided.

D-15.46, the public payout list (11 Dec 2026; build plan section 10,
"Public payout list with transaction hashes for crypto payouts, on the
proof page; trader shown by first name and initial only (step 6)",
approved 14 Nov 2026). The owner asked for the next open plan item,
choosing where nothing is decided by profit, cost, sustainability and FTMO
(D-14.7). The section's first line, the payout time promise, waits on the
measured times D-15.45 publishes, and the breach replay file waits on the
owner's licence decision, so this line comes next. Built on the proof page
(`/proof`, `GET /site/proof`, field `payouts`):
- The last `list_size` (20) payouts paid in the page's window
  (`window_days`, 90), newest first. Each row: the day paid (UTC), the
  trader's first name and the initial of the last name (the leaderboard's
  form, never a country, email or account), the amount sent (the trader's
  share less the payout charge, in cents), the currency and network, and
  the transaction hash.
- The hash is shown only when the recorded reference has the form of a
  chain transaction hash (64 hex digits, `0x` allowed); anything else, such
  as a sandbox reference or a staff note on a manual payout, is "Not
  published" and the payout is still listed. Nothing typed is published.
- A trader who hides from the leaderboard is hidden from this list too:
  one choice, now worded on the profile as covering both public lists.
  Hiding drops the page's one minute cache, so the trader leaves the list
  at once. Erased customers are never listed.
- `[proof] list_size` in the policy file sets the length, 0 to 100; 0
  publishes no list. No migration, no new key, provider or cost.
- Names and hashes together (owner, 11 Dec 2026): a hash leads on chain to
  the trader's wallet, its history and balance, so a name beside it can
  single a trader out, and the list is opt out, not opt in. Told this, the
  owner chose to keep both. Dropping names or hashes later is a change to
  this decision, not a setting.
Why: a payout anyone can find on the chain is the strongest proof a prop
firm can give that it pays, it costs nothing to run because it reads
records the platform already keeps, and the leaderboard's name form and
opt-out keep it within what traders already agreed to. It changes no rule
a trader trades under, so it stays consistent with the FTMO-like rules.

D-15.47, the monthly transparency report (11 Dec 2026; build plan section
10, "Monthly transparency report generated from the ledger: payouts, count,
median and slowest processing time, denials with reasons (step 6, after
step 3)", approved 14 Nov 2026). The owner asked for the next open plan
item, choosing where nothing is decided by profit, cost, sustainability and
FTMO (D-14.7). The payout time promise still waits on measured times and
the breach replay file on the owner's licence decision, so this line comes
next. Built on the proof page (`/proof`, `GET /site/proof`, field
`monthly_reports`):
- One report for each of the last `report_months` (12) completed calendar
  months in UTC, newest first. The current month is never reported, and no
  month before the first payout ever requested, so a new firm publishes no
  empty months.
- Payouts paid and the amount sent: from the operator ledger's
  `payout_paid` entries (D-14.16), the cash that left the firm (the
  trader's amount less the payout charge). An entry counts in the month it
  records.
- Median and slowest time from request to paid of the payouts paid that
  month, by the proof page's rule (D-15.45): whole hours rounded up, the
  median of an even count the slower middle payout, and no time for a
  month with fewer than `min_payouts` (5) paid.
- Payouts denied, counted by ground. Denying a payout now needs a ground
  beside the written reason: a trading rule or payout condition not met, a
  forbidden practice, identity or ownership not confirmed, the wallet or
  method could not be used, or other. The written reason goes to the
  trader only and is never published, because it may name the trader's
  account, wallet or circumstances. A denial recorded before grounds
  existed counts as "no ground recorded". A payout the automatic run
  stopped (failed, rechecked) is not a denial and is not counted.
- Read with the rest of the page at most once a minute; nothing is typed.
  `[proof] report_months` in the policy file sets how many months, 0 to 36;
  0 publishes no report. No migration, no new key, provider or cost.
Why: a month by month record of what was paid, how fast and how often a
payout was refused, and on what ground, is the proof a buyer looks for
beyond a single good week, and it costs nothing to run because it reads
the ledger and payout records the platform already keeps. Grounds rather
than written reasons keep traders' details private while still showing
why payouts are refused. It changes no rule a trader trades under, so it
stays consistent with the FTMO-like rules.

D-15.48, early warnings before a breach (11 Dec 2026; build plan section 10,
"Early warnings before a breach at 50, 75 and 90 percent of the daily and
total limit used; portal notice only, no email; thresholds are settings
(step 6)", approved 14 Nov 2026). The owner asked for the next open plan
item, choosing where nothing is decided by profit, cost, sustainability and
FTMO (D-14.7). The payout time promise still waits on measured times, the
payout list is D-15.46 and the transparency report is D-15.47, so this
line comes next. The plan settles every choice it needs:
- For each loss limit (daily and maximum), the share used is the limit less
  the room left above its floor (equity less floor), held between 0 and the
  limit. The share shown is rounded down to a whole percent; the level
  reached is judged on the exact share (used x 100 >= level x limit), so a
  trader at 89.99 % sees 89 % and no 90 % warning. A trailing or reset
  floor is used as the engine publishes it.
- `[warnings] levels` in the policy file holds the levels, default 50, 75
  and 90: one to five whole percents from 1 to 99, rising. `on = false`
  switches the warnings off. Only an active account is warned; a breached,
  passed, closed or ended account shows the shares with no level.
- The API adds `loss_warnings` to the live account (`GET /accounts/{acc}`
  and the account stream); the portal's account page shows one notice per
  limit that has reached a level, as an alert at the highest level.
- A portal notice only: no email, no push, no record. It is worked out when
  the page is served, outside the engine's decision code, so it changes no
  rule outcome and nothing in replay. Push for these warnings is plan
  section 10, line 7 (installable portal), and stays open.
Why: a trader who sees the limit coming can cut risk before a breach, which
keeps more accounts trading toward a funded stage and a payout, and it costs
nothing to run because it reads the figures the engine already publishes. It
changes no rule a trader trades under, so it stays consistent with the
FTMO-like rules.

D-15.49, best day rule meter (11 Dec 2026; build plan section 10, "Best day
rule meter on 1 Step accounts: share of the best day, and the days and
symbols that carry the profit (step 6)", approved 14 Nov 2026). The owner
asked for the next open plan item, choosing where nothing is decided by
profit, cost, sustainability and FTMO (D-14.7). The payout time promise still
waits on measured times, and lines 2 to 4 are D-15.46 to D-15.48, so this
line comes next. The choices it needed:
- Shown on every account whose rule set has the consistency rule (today
  1 Step stage 1 and funded, and Instant funded, all 50 %), not 1 Step
  alone, since the same rule binds the Instant funded payout. `applies`
  says which check reads it: "pass" where the stage needs it to pass
  (`consistency_at_pass`), "payout" on a funded account, "none" otherwise.
- The period is the one the engine reads: every day of an evaluation; on a
  funded account the days since the last payout, the payout's own day
  counting only what came after it (D06), or every day before the first
  payout. The days are the engine's daily figures (realized profit net of
  commission and swaps per 17:00 New York day); the symbols split the same
  amounts by symbol from the account's journal events after the last
  payout, so both lists add up to the same profit.
- The best day's share and every row's share are rounded up to a whole
  percent, so a share is never shown smaller than it is; whether the rule
  is met is judged on the exact share (best x 100 <= limit x profit). With
  a whole percent limit, a share shown at or under the limit is exactly a
  met rule. A tie between days shows the earlier day.
- The meter shows the days as traded. Where the consistency gaming
  detector links two days by a re-entry (D-14.30), the payout check joins
  them; the meter does not, and a joined pair can only make the best day
  larger at the payout check.
- `[best_day]` in the policy file: `on` (default true) and `rows`, how many
  days and symbols are listed (1 to 20, default 5).
- The API adds `GET /accounts/{acc}/best-day` (owner and employees), which
  returns `{"meter": ...}`, null without the rule or when off; the portal's
  account page shows it as a card under the account's figures and reads it
  again when the balance moves.
- A portal view only: no rule, decision or record reads it; it is worked
  out when asked, outside the engine's decision code, so replays are
  unchanged.
Why: traders fail the consistency rule without seeing it coming, and seeing
which day and which symbol carry the profit lets them spread it before a
pass or a payout is refused. That keeps more accounts passing and paid out,
cuts support questions about refused payouts, costs nothing to run because
it reads figures the engine already keeps, and changes no rule a trader
trades under, so it stays consistent with the FTMO-like rules.

D-15.50, early warnings pushed to the browser (11 Dec 2026; build plan
section 10, "Installable portal with push messages for the early warnings;
no app store (step 6, completes the push part of AC12)"). The owner asked
for the next open plan item, choosing where nothing is decided by profit,
cost, sustainability and FTMO (D-14.7). The payout time promise still waits
on measured times, lines 2 to 5 are D-15.46 to D-15.49, and line 6 (the
read only trader API) comes after step 7, so this line comes next. The
portal is already installable from the browser, with no app store (its
manifest and service worker, D-15.42). The choices it needed:
- A new notice kind, `loss_warning`, pushed to every browser the trader
  turned on, through the same outbox and sender as the other notices
  (D-15.42, D-15.43). Never emailed: the email outbox skips it. The title is
  "Account {acc}: {level} of {limit} used" (an Office template like the
  others), and a tap opens the accounts page.
- Sent once per level: for the daily loss limit once per level per trading
  day, for the maximum loss limit once per level per maximum floor (a
  trailing floor that moves up starts the levels again). A jump past
  several levels sends one notice, for the highest. The level is the exact
  share the portal shows (D-15.48).
- What was sent is read back from the outbox (the notice's detail holds the
  account, the limit, the day or floor, the level and the settings
  version), checked again under a lock per account, so a restart or a
  second process never sends a level twice. No new table.
- Watched every 15 seconds, only for active accounts of traders with a
  browser turned on, and only while the push key pair is in force; with
  push off nothing is read or written.
- `[warnings]` in the policy file gains `push` (default true), so the
  pushes can be switched off while the portal warnings stay.
- The portal's notification texts now name the early warnings.
- Not done: PNG icons for older browsers and the home screen of Apple
  phones; the portal's icon is the SVG one of D-15.42.
- A notice only: no rule, decision or engine record reads it, so replays
  are unchanged.
Why: a warning seen only when the portal is open misses the trader who is
away from it, which is when a breach costs the most. A push at 50, 75 and
90 percent gives that trader time to cut risk, so more accounts stay alive
and keep paying fees or reach a payout, and fewer breaches turn into
complaints. It reuses the browser push already built, so it costs no
provider, no message fees and no app store, and it changes no rule a
trader trades under, so it stays consistent with the FTMO-like rules.

D-15.51, "Help me choose" on the challenges page (11 Dec 2026; build plan
section 10, "'Help me choose' on the challenges page: three questions lead
to one product and size (step 6)"). The owner asked for the next open plan
item, choosing where nothing is decided by profit, cost, sustainability and
FTMO (D-14.7). The payout time promise still waits on measured times, lines
2 to 5 and 7 are D-15.46 to D-15.50, and line 6 (the read only trader API)
and line 9 (the status page) come with step 7, so this line comes next. The
choices it needed:
- The three questions: how many evaluation stages before a funded account
  (two, one, or none; only the counts on sale are offered), whether a few
  big days carry most of the trader's profit, and the most the trader wants
  to spend.
- The answer is read from the products and sizes on sale and their list
  prices, never from a list of its own, so a product or size switched off
  is never picked and a price change needs no second edit. The product: the
  nearest number of stages; on a tie the one with more stages (the lower
  fee), then the lower starting price, then the id. "Yes" to big days
  offers only products without the consistency rule while one is on sale
  (today Lite), because a 50 % best day rule would hold that trader back.
- The size: the largest on sale within the budget. When no size of that
  product fits, the next product in the same order that has one; when
  nothing fits, the first product's cheapest size, said to be over the
  budget. Each pick says why it differs from the answers.
- Budgets are `[chooser] budgets_cents` in the policy file ($100, $250,
  $500, $1,000, then "no limit"), set at the price points on sale; `on =
  false` hides the questions.
- `GET /site/chooser` (public) returns every combination's pick at once
  (30 today), so the page answers without a request per click. The pick's
  button places the same order as the product card, with no add-on; the
  allocation cap and the one Instant rule are checked as for any order.
- Advice only: no rule, decision or record reads it, so replays are
  unchanged.
Why: a visitor who cannot tell Lite from 1-Step from Instant leaves or buys
the wrong one and breaches on a rule they did not expect. Three questions
lead to a product that suits how they trade and a size they can afford,
which turns more visits into sales and keeps more accounts alive to a
payout. It is built from the catalogue already served, so it costs nothing
to run or keep current, and it changes no rule or price, so it stays
consistent with the FTMO-like product line.

D-15.52, where each order came from (11 Dec 2026; build plan section 11,
"Source fields on every order: channel, partner, campaign; kept in the order
record and shown in reports (step 2)"). The owner asked for the next open
plan item, choosing where nothing is decided by profit, cost,
sustainability and FTMO (D-14.7). Section 10's open lines wait on measured
payout times (line 1) or on step 7 (lines 6 and 9), so section 11 comes
next, and this is its first line and the one the partner area, the partner
quality report and any spending on ads depend on. The choices it needed:
- The landing: the portal keeps the first page of each browser session,
  its link tags (`utm_source`, `utm_medium`, `utm_campaign`) and the
  referring site's host when that is another site, in session storage (no
  cookie; the sign-in server is never a referrer), and sends it with each
  order and free trial.
- Kept with the order, in its own append-only table written in the same
  transaction (`customers.order_sources`): the channel, the partner, the
  source, medium and campaign, and the referring host. The engine cleans
  every value (lower case, spaces as `_`, a short tag or a host name) and
  drops what does not fit; an order is never refused for its tags and no
  free text is kept. Orders placed before this keep no row and are
  reported as not recorded.
- The partner is the referral code the customer registered with
  (D-14.15), read by the engine, never sent by the browser, so a link
  cannot claim a partner. A referred customer's orders are always the
  partner's channel, whatever the link, as the commission already is.
- The channel, first rule that applies: partner; then the link's medium in
  `[sources]` `paid_mediums` (paid), `email_mediums` (email) or
  `social_mediums` (social); then the referring host in `search_hosts`
  (search) or `social_hosts` (social); then any other tag or referrer
  (other); nothing at all is direct. The lists are in the policy file, so
  a new ad network or site needs no release.
- The report: `GET /staff/books/sales-by-source?from=YYYY-MM&to=YYYY-MM`
  and the Office Books page, orders placed in those UTC months by
  channel, partner, source and campaign, with how many were paid and what
  was paid. Free trials are left out (they are not sales); refunds and
  chargebacks by partner are left to the partner quality report (line 6).
- Reporting only: no rule, price, decision or commission reads it, so
  replays and payouts are unchanged.
Why: without the source of each sale there is no way to tell which
partners, campaigns and sites bring paying traders, so ad money and
partner commission go out blind. Recording it at the order costs nothing
to run (no analytics vendor, no cookie, no new key) and is what the partner
area and partner quality report will build on. It changes no rule or
price, so it stays consistent with the FTMO-like product line.

D-15.53, the partner area (11 Dec 2026; build plan section 11, "Partner
area: links, codes, sales and a commission statement; commission at the
rate above on the first paid order only; automatic reversal on refund or
chargeback; entries posted to the operator ledger"). The owner asked for
the next open plan item, choosing where nothing is decided by profit, cost,
sustainability and consistency with FTMO. Commission on the first paid
account only (D-14.15), reversal on a full refund or chargeback (D-14.22)
and posting to the operator ledger (D-14.16) were built before; this adds
what the partner sees and the owner's ceiling.
- A portal page, `/partner` (menu: Payments), for every trader: their link
  (the code is part of it), the terms in plain words, the figures (traders
  signed up, traders who bought, commission earned, taken back, held,
  available) and the statement, newest first, up to 200 lines, each entry
  with its status: held until the holdback ends, available, or taken back.
  The profile's referral card links to it.
- Read from the referral ledger only (`statement_of`, a pure function of
  the entries and the time), so it adds no table, write or job, and the
  figures always add up: earned less taken back is what the trader is
  shown as earned on the profile; available is earned, past the holdback
  and not taken back.
- Corrected with it: an accrual taken back while still held counted against
  the available figure, which could then show below zero; a taken back
  accrual now leaves both held and available.
- The ceiling the owner set on 14 Nov: commission is a setting, 10 % as
  standard, and a policy file with more than 15 % is refused when read.
- The page shows no name, email or order detail of the traders brought:
  counts and amounts only, since those traders did not agree to be shown
  to the partner.
- Left open, not built: paying commission out (needs KYC or KYB of the
  partner and a money flow, the owner's to decide), a code typed at sign
  up (the code works through the link only), and sales by partner
  campaign (the order sources report of D-15.52 already has them for
  staff).
Why: a trader who can see what each referral earned and when it becomes
available refers more, and FTMO and its peers give affiliates the same
dashboard. Commission is only on a first paid account and is taken back on
a refund or chargeback, so every dollar shown is backed by a sale that
stood. It reads data already kept, so it costs nothing to run, and the
15 % ceiling keeps the program inside the margin the owner set.

D-15.54, marketing messages as a channel of their own (11 Dec 2026; build
plan section 11, "Marketing messages as a separate channel with a consent
record (AC25): portal notice and push; an email switch exists for the
operator and stays off; the trader can switch them off"). The owner asked
for the next open plan item, choosing where nothing is decided by profit,
cost, sustainability and consistency with FTMO.
- A marketing message is a title (3 to 80 characters), a text (10 to 600)
  and one portal page it opens, picked from a fixed list (`/`, `/shop`,
  `/accounts`, `/news`, `/tools`, `/analysis`, `/leaderboard`,
  `/partner`). The text may hold no web address and no unfinished `[[ ]]`
  placeholder, so a message can only send a trader into the portal.
- Sending is publishing, so it follows the newsletter (D-15.2): one person
  with settings rights proposes it, a different one approves or rejects
  it, and its maker alone may cancel it before a decision (back office,
  Settings, Marketing messages).
- Three channels per trader: portal notice, push and email. Each choice is
  an append-only record with the time and the exact wording shown, by its
  version (a hash of the wordings), so a record never names wording the
  trader did not see; a stale version is refused. A trader with no record
  has the policy's default: notice and push on, email off.
- The trader switches each one on the profile page ("Offers and news").
  The email row shows only while the operator's email switch is on.
- On approval the message shows on the portal home page (dismissible, for
  `keep_days`, 30 by default, at most 90) to traders whose notice choice
  is on, and goes to the push outbox for registered, not erased traders
  whose push choice is on and who have a browser subscribed (so push also
  needs the browser's own Allow, D-15.42). It never goes by email unless
  the policy's `[marketing] email` switch is on, and then only to traders
  whose email choice is on, each email ending with where to turn it off.
- Marketing kinds are their own notification kinds (`marketing`,
  `marketing_email`), apart from account, payout and ticket notices, so
  turning marketing off never silences a notice about the trader's money.
- Policy `[marketing]`: `on`, `notice_default`, `push_default`, `email`
  (false) and `keep_days`. Turning the whole channel off hides the card
  and the notices and refuses new choices to turn on.
- Migration 49: `marketing_choices`, `marketing_messages`,
  `marketing_events`, all append-only.
Why: offers inside the portal and by push cost nothing per message, reach
only traders who have an account and have not turned them off, and keep
marketing apart from rule notices so a trader never misses a warning by
silencing offers. Email stays off as the plan says, which keeps the
sending domain's reputation for the emails that matter. Open for the
owner: notice and push are on until the trader turns them off; in the EU
and UK marketing by electronic means may need an opt in, which is the
policy's `push_default = false` (and `notice_default = false`).

D-15.55, marketing messages are opt in (owner, 11 Dec 2026: "Opt in",
choosing between opt in and keeping opt out for D-15.54).
- `[marketing] notice_default` and `push_default` are now false: a trader
  gets marketing notices in the portal and marketing pushes only after
  turning each on on the profile page. Email was already off by default
  and stays off by the operator's switch.
- A trader who never made a choice is treated as off; no record is added
  or changed for them, so the consent record holds only choices traders
  made themselves. A choice already recorded keeps its value.
- Account, payout, ticket and loss warning notices are not marketing and
  are not affected.
Why: in the UK and EU, marketing by electronic means generally needs the
person's consent first, and a complaint or a regulator's finding costs more
than the reach lost; consented readers also respond better. The two
settings stay in the policy file, so the choice can be changed later
without new code.

D-15.56, review request after a paid payout (11 Dec 2026; build plan
section 11, "Review request after a paid payout: a portal notice with the
link, no reward offered"). The owner asked for the next open plan item,
choosing where nothing is decided by profit, cost, sustainability and
consistency with FTMO.
- Policy `[reviews]`: `url`, the firm's public review page (https, a host
  and a plain path; no query, fragment or credentials, so the link carries
  nothing about the trader), `show_days` (14, 1 to 60) and `gap_days` (90,
  0 to 365). `url` is empty in the policy file, so no trader is asked until
  an owner sets the page.
- The portal's home page asks about the trader's most recently paid
  payout while it was paid within `show_days`. It is a portal notice only:
  no email and no push (emails only for serious matters, 14 Nov 2026).
- The notice names the payout's amount, asks for an honest review, good or
  bad, and says nothing is offered for it. It opens the review page in a
  new tab or is set aside with "Not now".
- Either answer is an append-only record, one per payout (migration 50,
  `review_answers`; the first answer stands). A payout with an answer is
  never asked about again, and after any answer no new request shows for
  `gap_days`, so a trader paid often is not asked after every payout.
- The request is worked out from the payouts and the answers when the
  portal asks; nothing is written before the trader answers. It is not a
  marketing message (D-15.54): it offers nothing and shows only in the
  signed in portal, so the marketing choices do not switch it off.
- Left open for the owner: which review page to use, and whether to ask
  every trader whose account ended as well (decided in D-15.57). The large
  review sites (Google and Trustpilot among them) forbid asking only the
  customers likely to be pleased, and asking only after a paid payout may
  be read that way.
Why: a trader who was just paid is the most likely to write a review, and
public reviews are the cheapest trust signal a new firm can earn. Nothing
is paid or offered, so no review is bought and the cost is nil. The pause after each answer keeps the request
from becoming a nuisance, and an empty page setting keeps it off until the
owner chooses the site.

D-15.57, review requests also after an account ends, with the trader's
choice (owner, 11 Dec 2026: "Also ask ended accounts and keep an optional
consent.", answering the question left open in D-15.56).
- An account that ended in a breach is an occasion for the request, as a
  paid payout is: the home page asks about the trader's latest occasion of
  either kind within `show_days`. The account ended when the engine's
  breach reached the customer records (the `account_breached` notice, at
  the time it was written). The notice reads "Your account ACC... has
  ended." with the same honest-review wording and nothing offered.
- A void (rule abuse) is not an occasion: it ends in a finding against the
  trader, not in trading, and the dispute route is the place for it.
- Answers are one per payout or per account (`review_answers` now holds
  `po` or `acc`, exactly one of them). An answer about either kind starts
  the `gap_days` pause for both.
- The optional consent: a trader can turn review requests off, and back on,
  on the profile page, or with "Don't ask again" on the notice itself. Each
  choice is an append-only record (`review_choices`), the latest stands;
  turning off hides the request at once. `[reviews] ask_default` (true) is
  what applies to a trader who never chose: asked until they turn it off.
  Set it to false to ask only traders who turned requests on.
- Both tables are in migration 50, which was not yet merged, so no second
  migration is needed.
Why: asking after a breach too keeps the request from being selective,
which the review sites forbid and could remove reviews for; a firm whose
reviews are removed loses more than a few critical reviews cost. The
request is a notice inside the signed in portal, not an email or a push,
so it is not electronic marketing and needs no prior consent; asking by
default with an easy way to stop keeps the number of reviews up at no
cost, and the setting lets the owner switch to asking only those who opt
in.

D-15.58, a consent banner before keeping where a visit came from (owner,
12 Dec 2026: "Banner, tags and codes", choosing a banner for EU and UK
visitors covering link tags and referral codes; then "so build them").
Until now every page load kept the link's tags, the referring site
(D-15.52) and a `?ref=` code (D-14.15) in the browser's session storage,
with no question.
- The portal reads the tags, the referring site and the code on each page
  load and holds them in memory only. They are kept in session storage, as
  before, at once when the visitor allowed it earlier, or when the engine
  says this visitor is not asked; for a visitor who is asked, only after
  they pick Allow. Decline, or leaving before choosing, keeps nothing, and
  their orders count as direct sales and their sign up as unreferred.
- Who is asked: `GET /site/tracking` (public, not cached) answers `ask`
  from the policy's `[tracking]` table and the visitor's country as the
  proxy gives it (`PROPFIRM_COUNTRY_HEADER`; on Cloudflare `cf-ipcountry`,
  free with the "Add visitor location headers" managed transform, already
  used by D-14.35). `ask_countries` is the EU 27 and the UK; a visitor
  whose country the proxy does not give is asked (`ask_unknown = true`),
  so nothing is kept without a yes where the country is not known. The
  browser can never name its own country. While no policy is loaded the
  defaults apply. No country is stored.
- A page with nothing to keep asks nothing and calls nothing, so direct
  visitors never see the banner. If the engine cannot be reached the
  visitor is asked.
- Allow and Decline are the same size and equally easy. The choice is kept
  in local storage with its expiry (`remember_days`, 180, at most 395),
  then asked again; it holds no data about the visit. Raising the portal's
  `CHOICE_VERSION` asks everyone again after a change of wording. Once a
  visitor has chosen, "Tracking choices" in the footer opens the banner to
  change it; a change to Decline removes what an earlier Allow kept.
- Changed with it: a first page with nothing to keep no longer leaves an
  empty marker in the session, so a later tagged page in the same session
  counts (before, the empty first page won).
- Not covered, left for the owner: the live chat extension (AC22, Crisp),
  which may set its own cookies once switched on, and Cloudflare Web
  Analytics, which Cloudflare describes as cookieless.
Why: in the EU and UK, keeping information in a visitor's browser that is
not needed for the service they asked for needs their consent first
(ePrivacy Directive art. 5(3), UK PECR reg. 6), and a complaint or a
regulator's finding costs more than the attribution lost. Asking only
visitors from those countries, and only when there is something to keep,
leaves attribution unchanged everywhere else, costs nothing to run (a
header the proxy already gives, no consent vendor, no cookie) and needs no
key. The countries, the switch and the time a choice is kept are in the
policy file, so they can change without new code.

D-15.59, partner commission spent on a challenge or cashed out in USDT
(owner, 12 Dec 2026, build plan section 11, line 2 follow-up: "USDT payout
on request and Credit toward next challenge, he choose one"; "credit: we
can offer them point, which can be cashed or buy challange"; on its value
and expiry "follow ftmo on thi sregard"; then "Keep the spend option").
- No points: commission stays in US dollars (cents), as FTMO keeps its
  affiliate commission in money, and it does not expire. What a partner
  may use is what is available on their statement (past the holdback, not
  taken back, D-15.53) less what they spent and cashed out (`usable`).
- Spend (`[referrals] spend`, on): the partner pays the whole price of one
  challenge with usable commission ("Pay with my commission" in the shop,
  `commission: true` on `POST /orders`). The order's provider is
  `commission`; it has no invoice, is paid at once and opens like any paid
  order. A part payment with the rest at the crypto checkout is not offered:
  pending orders never lapse, so commission held against an unpaid
  invoice could stay locked. An order paid with commission earns no
  referral commission for anyone, since no new money came in. A refund of
  it returns the amount as commission, not cash; a clawback after a spend
  can leave the usable amount below zero until new commission covers it.
- Cash out (`[referrals] cashout`, off until the USDT payout provider,
  NOWPayments C6, is set up): USDT to the partner's payout wallet, from
  `cashout_min_cents` ($50, FTMO's affiliate minimum is EUR 50) up to what
  is usable, one request at a time, with the authenticator code as for
  payouts. First an approved identity check on record (Tier 2) and a clear
  sanctions screening (screened once if none is on record; a hit blocks
  the customer, as at a first purchase); the wallet must be past its
  cooling-off period. Two members of staff decide it (rule AC00: one
  proposes, a second carries it out; never one's own record); the partner
  may cancel it until then. Approved cash outs are sent by the payout
  provider (idempotent on the CCO id) and confirmed paid.
- The books: an order paid with commission debits commissions payable, not
  cash; its refund credits commissions payable; a paid cash out moves cash
  to commissions payable (`commission-paid:CCO...`). The reserve sweep
  still takes its share of such an order, since its account can reach a
  funded payout like any other.
- Records are append-only: `commission_spends`, `commission_cashouts` and
  their events (migration 51).
Open: the identity check exists today only within funded onboarding, so a
partner who never reached a funded account has no way yet to pass it; a
partner identity check route is needed before cash out is switched on.
Why: spending on a challenge costs the firm no cash and keeps the partner
trading with the firm, so it is the cheapest use and is on now; cash out
matches FTMO's cash commission and is ready to switch on with the USDT
payouts, with the same identity, sanctions and two-person checks as trader
payouts so the referral program cannot be used to move money out.

D-15.60, the breach replay in the portal (owner, 12 Dec 2026: "Replay view
in the portal", choosing it over a replay file; then "so build them").
D-15.45 left the plan line's "replay file offered with every breach notice"
to the owner, because a file the trader keeps holds the licensed prices,
and the licence on record covers display to signed in users and
non-display use, with storage only while subscribed (CC-5; whether a file
is covered is part of counsel question C8). Built as a view on screen:
- On a breached account's page the portal shows a "Breach replay" card:
  the breach's time and rule, the equity at the breach, the daily and
  maximum floors it was judged against, the day's start (time and level)
  and the rule set version; the one minute candles of each symbol traded
  in the window, with every fill marked at its exact price and the breach
  marked on its minute; and a table of the fills (time, opened or closed,
  symbol, side, lots, price, profit, close reason).
- The window: from `minutes_before` (60) the breach, moved earlier to the
  opening of any position closed in it (the losing trade is often older),
  never more than `max_minutes` (720) before; to `minutes_after` (10) after.
  A position opened before the window is listed with its opening in the
  table; the chart shows the window only. Every figure is an integer the
  records hold; nothing is rounded.
- Nothing new is stored. The view reads the two projections the platform
  already keeps and shows signed in traders (the account's journal events,
  the one minute bars), both deleted by a licensed-data purge, so the replay
  ends with the licence; after a purge the card says no replay is kept.
  There is no download, export or print view, and the answer is sent with
  `Cache-Control: no-store`.
- The API adds `GET /accounts/{acc}/replay` (owner and employees), which
  returns `{"replay": ...}`, null when the account has no breach in its
  history or the replay is off. Staff can read the same view for a
  dispute.
- The breach email now says to sign in and open the account to replay the
  prices, the trades and the limits; it carries no link and no prices.
  An email template an admin already edited keeps its own words.
- `[replay]` in the policy file: `on`, `minutes_before` (1 to
  `max_minutes`), `max_minutes` (1 to 900), `minutes_after` (0 to 60), so
  the longest window fits one read of at most 1,000 bars.
- A portal view only: no rule, decision or record reads it, so replays of
  rule outcomes are unchanged.
- Noted, not changed: the History page's "Export CSV" of closed trades
  already gives the trader a file with open and close prices, which the
  licence (fill prices count as reconstructable prices) may treat as a
  file of licensed prices; that is for the same counsel question C8.
Why: a trader who sees the prices, the trades and the floor side by side
can check the breach for themselves, which cuts disputes and support time;
it costs nothing to run (no new storage, provider or key) and stays inside
the price licence because the prices only reach a signed in user's screen.
It changes no rule a trader trades under, so it stays consistent with the
FTMO-like rules.

D-15.61, unpaid order reminder (12 Dec 2026; build plan section 11,
"Unpaid order reminder: shown in the portal on the next sign in, no
email"). The owner asked for the next open plan item, choosing where
nothing is decided by profit, cost, sustainability and consistency with
FTMO.
- A notice on the portal's home page, worked out when the portal asks
  (`GET /me/unpaid-order`); no email and no push, so it costs nothing to
  send and needs no consent. It replaces the home page's old "Complete
  payment" step, which pointed at the shop and could not resume the order.
- It is for the trader's latest order still waiting for payment, placed
  within `[unpaid] remind_days` (7, 1 to 30). Not for an order paid with
  commission (paid at once), not once an order placed after it was paid
  (the trader bought since), and not once the trader chose "Not now" for
  it (`POST /me/unpaid-order/{ord}/not-now`; one record per order,
  append-only, `unpaid_dismissals`, migration 52). `[unpaid] on` switches
  it off.
- It brings the trader back to the same order and the same payment: the
  provider's page is now kept with the invoice record (`pay_url` in the
  `invoiced` event's detail), or, for a method paid by hand, its
  instructions and the order number as the reference. Price, discount and
  invoice are unchanged. An order invoiced before this change has no kept
  link and gets no reminder.
- Shown only while the order could be placed again today: its product and
  size on sale, and within the allocation cap and the one Instant account
  rule, leaving the order itself out (`Checkout.placeable`). An unpaid
  order keeps room under the cap only for `unpaid_hold_hours`, so a late
  payment must not take the trader over a limit. Also not shown while
  challenges are not on sale or the trader's purchases are held (an open
  or lost chargeback).
Open: whether the payment provider's invoice is still payable after
several days is not confirmed; the provider's help page says an invoice
can be used more than once and states no lifetime. If invoices turn out to
expire, `remind_days` can be shortened in the policy.
Why: the order and its payment link already exist, so bringing a trader
who started paying back to it is the cheapest way to recover the sale; a
portal notice needs no email provider, no consent record and reaches only
traders who sign in again. A week is a default kept in the policy, and
"Not now" stops the notice for that order.

D-15.62, partner quality report and commission stop switch (12 Dec 2026;
build plan section 11, "Partner quality report in the back office:
refunds, chargebacks, detector hits and payout ratio per partner; a switch
to stop a partner's commission"). The owner asked for the next open plan
item, choosing where nothing is decided by profit, cost, sustainability
and consistency with FTMO.
- The report (`GET /staff/partners/quality`, read rights) has one line per
  partner who referred anyone, all time: traders referred and who bought,
  paid orders and sales (free trials and orders paid with commission left
  out), refunds approved, chargebacks opened and lost, detector alerts on
  referred traders, paid payouts to referred traders, commission earned
  and taken back, an open cohort alarm (D-14.33) and the switch's state.
- Payout ratio = paid payouts / net sales, where net sales = sales less
  approved refunds less lost chargebacks; in basis points, rounded down;
  no ratio when net sales are zero or less. Lines are sorted costliest
  first (highest ratio), then by sales.
- The switch (`POST /staff/partners/{cif}/stop` and `/resume`, case rights,
  a reason each time, never on one's own CIF): one person stops a
  partner's commission, as the cohort alarm protects at once; resuming
  takes two people, one asks and a different one confirms, as for clearing
  a cohort alarm. Each step is one append-only record
  (`partner_commission_events`, migration 53).
- While stopped: no commission is earned on a referred trader's first paid
  order paid in that time, ever (it is not earned later on resume);
  commission cannot be spent on a challenge or cashed out, a cash out
  waiting for approval cannot be approved (it can still be denied), and an
  approved one is not sent until the commission is resumed. Commission
  already earned is kept; taking it back stays the per-order clawback with
  two people (D-14.15). The partner sees a notice in the partner area.
Why: the report reads records that already exist and the switch adds one
small table, so it costs nothing to run; showing the payout ratio per
partner finds the partners whose traders cost more than they pay, and a
stop that one person can apply at once limits the loss, while two people
to resume keeps one person from restarting commission alone.

D-15.63, the full run and the browser pass over every Office screen (12
Dec 2026; build plan step 7, "Nightly full test run, coverage figure,
Playwright pass over every back office screen"; D-13.14). The owner asked
for the next open plan item, choosing where nothing is decided by profit,
cost, sustainability and consistency with FTMO. Step 7's first four lines
(backups with pgBackRest, metrics and alerts, rate limits at Caddy, the
staging profile) change the deployment, which the owner's request leaves
out, so this line comes next.
- The browser pass (`backoffice/e2e`, Playwright 1.66.0, Apache-2.0, a
  development package only): the platform as `docker compose --profile
  platform up` starts it (synthetic prices, sandbox payments, the built
  Office behind Caddy with the production Content-Security-Policy), the
  demo data, then a demo owner signs in at Keycloak with the password and
  an authenticator code and Chromium opens the dashboard, the 11 resource
  lists, the 39 other screens and the first record of each of the 5 lists
  with a record screen when the demo data has one.
- A screen fails on a script error, a console error (a request the
  Content-Security-Policy blocks included), an API answer of 400 or more,
  a call that fails, the error page, a sign-out, or a screen still loading
  after 15 seconds. Every problem of every screen is reported together.
- `src/e2eScreens.test.ts` holds the pass's list of screens to the routes
  of `src/App.tsx` on every pull request, so a new screen cannot be left
  out of a pass that does not run on pull requests.
- When: Mondays, in the run that already scans for new advisories, only
  when `main` has changed since the last scheduled run that passed (a job
  of a few seconds asks GitHub); and on "Run workflow". The full test run
  (pytest with PostgreSQL, Valkey and Keycloak, and the coverage floor)
  runs in the same scheduled run, on `main` after its merges, which closes
  the risk D-14.11 accepted (a pull request merged without updating to the
  latest main is not retested).
- Weekly, not nightly: this repository's Actions minutes are the free 2,000
  a month (D-14.11, budget $0), and 1 to 12 December already used about
  1,420 of them in pull request runs. A nightly run would cost about 550
  minutes a month (a test run and a browser pass of about ten minutes
  each); weekly costs about 80, and nothing when `main` did not change.
  Nightly is a one line change of the schedule.
Why: a buyer's technical review asks for proof that every screen works
against the real services, and the unit tests render screens against
stand-ins only; the pass uses the compose file, the demo seed and the
realm already in the repository, so it costs no new service, key or
licence, and running it weekly keeps it inside the free minutes.

D-15.64, API split by domain and a published API description under /v1
(12 Dec 2026; build plan step 7.7, "Split `api/app.py` by domain; publish
OpenAPI under `/v1`"). The owner asked for the next open plan item,
choosing where nothing is decided by profit, cost, sustainability and
consistency with FTMO.
- `api/app.py` keeps `create_app` and the two middlewares only. Routes
  move, code unchanged, into 18 modules under `api/routes/` (public,
  trader, payouts, risk, finance, partners, public_lists, onboarding,
  checkout, trading, cases, records, settings, website, marketing,
  support, news, staff), each with `register(app)`; shared pieces sit in
  `api/deps.py`, `api/bodies.py`, `api/views.py` and `api/common.py`.
  Modules are added in the order their routes were first added before, so
  where two routes match one path the same one answers; the full API
  description is byte for byte the same (`docs/api/openapi.json`).
- The framework's own `/openapi.json`, `/docs` and `/redoc` are off: they
  listed every staff, admin and sandbox route to anyone who asked.
- `GET /v1/openapi.json` (through the site: `/api/v1/openapi.json`) serves
  the published description: every path except those under `/staff`,
  `/admin`, `/dev` and `/webhooks`, only the schemas those paths use, and
  the server `/api`. Today that is 99 operations on 89 paths. A copy is
  kept in `docs/api/openapi-v1.json`, rewritten by
  `scripts/api_reference.py --write` and checked in CI with the rest.
- The routes themselves keep their present paths; `/v1` is only where the
  description lives. Versioned route paths come with the read-only trader
  API (plan step 7), if it needs them.
Why: smaller files cost nothing to run and make each later change touch
one domain; publishing the public and trader part lets partners and
traders build on the API without opening the back office's map, and
turning off the framework pages removes that map from the public site.
Operation texts name decision numbers (for example D-15.59); those are
internal references, not secrets, and say nothing about how a decision
is reached.

D-15.65, read-only trader API with personal tokens the trader can revoke
(12 Dec 2026; build plan section 10, line 6, "Read only trader API with a
personal token that the trader can revoke: accounts, trades, objectives,
payouts (after step 7)"). The owner asked for the next open plan item,
choosing where nothing is decided by profit, cost, sustainability and
consistency with FTMO.
- A trader makes a token on the portal's profile page (`POST
  /me/api-tokens`, a name of 1 to 40 characters) and sees it once: `pip_`
  and 32 random bytes. The platform keeps its SHA-256, its name and its
  first eight characters only, so a token can be recognised but never read
  back. `POST /me/api-tokens/{tok}/revoke` ends it at once; a revocation is
  a row of its own and the first one stands (migration 54, append-only).
- With a token (`Authorization: Bearer pip_...`) a program reads the
  trader's own records, and nothing else: `GET /v1/accounts`, `GET
  /v1/accounts/{acc}` (objectives and limits now: target and what is left,
  daily and maximum loss floors with the room above them, trading days,
  consistency), `GET /v1/accounts/{acc}/trades` (closed trades in a time
  window, 1,000 a page at most) and `GET /v1/accounts/{acc}/payouts`.
  Every `/v1` route is a read: none trades, asks for a payout or changes a
  setting. Another trader's account answers 404. A personal token is
  accepted on `/v1` only, and a sign in token is not accepted there.
- No price is in any answer: no fill, quote or position price, and no open
  positions. The Twelve Data licence covers display to signed in users,
  not a feed to a program, and counsel question C8 on files with fill
  prices is open; trades give symbol, times, volume, result and reason.
- Policy `[trader_api]`: `on` (default true; off refuses every token and
  makes none, deleting nothing), `max_tokens` live per trader (default 5,
  1 to 20), `days` a token lives (default 90, 1 to 365), `per_minute`
  requests per token (default 60, 1 to 600; past it 429 with Retry-After
  until the minute ends). The per-minute count is kept in the API
  process's memory: it shapes load and decides nothing.
- A token stops working when it is revoked or expires, while the API is
  off, and whenever its trader is not registered (blocked, or erased).
  Staff get no token screen: blocking the trader stops every token.
- The first use of a token each UTC day is recorded (one row per day), so
  the trader sees when each token was last used and can revoke one used
  where they did not expect.
- Making a token needs a signed in trader, not a recent second factor:
  a token reads only what the portal already shows that trader, and
  cannot move money. The paths carry the version (`/v1`) so a later
  change can be `/v2` beside it.
Why: a read-only API costs nothing to run beyond requests already capped
per token, lets traders build their own journals and dashboards on their
own figures, and keeps price data and every write out of reach. Whether
FTMO offers traders such an API was not checked; reading only, the API
gives nothing the client area does not already show.

D-15.66, the venue interface (12 Dec 2026; build plan step 9, line 1,
"Venue interface: today's engine becomes `OwnVenue`; every replay test
passes unchanged"; D-13.11 and D-13.12 said a venue interface is built in
step 9 and no adapter until a buyer commits). The owner asked for the next
open plan item, choosing where nothing is decided by profit, cost,
sustainability and consistency with FTMO.
- `Venue` (`propfirm.trading.venue`) lists everything the rules
  supervisor, the journal and the services use from the place where trades
  execute: accounts and their rule-set switches, prices and time, orders
  and positions, the rules hooks (`close_all`, `lock_account`), money
  outside trading (payouts, corrections, allocations), queries and the
  snapshot. The supervisor takes a `Venue`, not the engine class.
- The order engine is renamed `OwnVenue` (`venue_kind` "own").
  `TradingEngine` stays as an alias, so no test and no journal changes:
  the journal setup, its fingerprint and every recorded event are as
  before. No migration, no setting, no API change.
- The type checker proves `OwnVenue` keeps the interface. A test runs
  seeded rule sessions (breaches, the news block, a voided account) through
  a wrapper that offers only the interface's members and gets the same
  events and ledger as the engine itself; another test fails when the
  engine gains a public member that is not in the interface, so the
  boundary is decided each time.
- The contract an adapter keeps is written in the module: inputs carry
  their own time, refusals are events, money moves through the ledger in
  cents, the rules hooks act through freezes and blocks, and fills that
  come from outside are recorded as journal inputs so a replay reads them
  instead of asking the market again.
- Not built: any adapter, the broker feed connector (line 2), a platform
  adapter (line 3), mirroring hooks for class A traders (line 4). The
  snapshot is still `EngineState`; an adapter whose state differs changes
  that signature and the journal's snapshot together.
Why: a buyer who wants live execution or a platform (Q1: the platform is
sold or licensed) needs a seam to plug into, and drawing it now adds no running cost and
changes no behaviour. Which platforms FTMO offers today was not checked;
the interface keeps every platform option of D-13.12 open.

D-15.67, statistics tiles, a daily summary and a month calendar on the
account page (12 Dec 2026; build plan section 9, part A, line 1, "Account
page: statistics tiles, a daily summary table and a month calendar of
daily results", step 6). The owner asked for the next open plan item,
choosing where nothing is decided by profit, cost, sustainability and
consistency with FTMO.
- `GET /accounts/{acc}/days` (owner and employees, as the best day meter)
  answers the account's statistics and one row per trading day. The
  statistics are the trader's analysis (`analysis.summary`) over the
  account's closed trades, with the lots traded: trades, wins, losses, win
  rate, average profit and loss, reward to risk, profit factor, expectancy,
  Sharpe per trade, lots in hundredths.
- A day is the 17:00 New York trading day, named by the New York date it
  closes on (the portal's `tradingDayLabel` already did so). Its result is
  the engine's own daily figure (`day_pnl`: closes, commissions and
  swaps), the figure the daily loss and best day rules read, so the day
  shown is the day the rules saw; its trades, wins, losses and lots count
  the closes in it. A day with only a commission or a swap shows with no
  trades. Without a daily figure (an older view) the closes' results are
  summed.
- The portal's account page shows, under the cards: eight tiles (trades,
  lots, win rate, average profit, average loss, reward to risk, profit
  factor, expectancy); the daily summary, newest first, ten days and a
  button for all; a calendar of one month, Monday first, each day with its
  result and trades, green above zero and red below, the month's total
  beside its name, and buttons to the months that have trading days. It
  is fetched again when the balance moves. Weekday and month names follow
  the browser's language; the other texts are language keys.
- A portal view only: nothing is recorded, no rule reads it, no setting,
  no migration, and no price is in the answer.
Why: the plan's comparison with the FTMO and FundedNext screens (section
9, 14 Nov) lists these three parts as missing from our account page;
FTMO's current page was not checked again here. The figures already exist
(the engine's daily results, the analysis), so it costs one read of the
account's journal per balance change and nothing to run. Not built here:
the other lines of part A (more analysis filters, reports by weekday and
hour, and the rest).

D-15.68, filters on the trader's analysis (12 Dec 2026; build plan section
9, part A, line 2, "Analysis filters: date range, product, result, accounts
left out", step 6). The owner asked for the next open plan item, choosing
where nothing is decided by profit, cost, sustainability and consistency
with FTMO.
- FTMO's own description of its Trader's Analysis (its blog, read 12 Dec
  2026) names the filters: a date range, the account type, the account
  status ("successful, unsuccessful, or just the ones you are still
  trading on") and excluded accounts, combined, all accounts by default.
  The portal's analysis had the date range and one account; this adds the
  rest.
- `GET /me/analysis` takes `product` (a product id), `stage` (s1, s2 or
  funded: FTMO's account type is its phase, so both are offered), `result`
  (ongoing, passed or failed) and `exclude` (account numbers, repeated).
  Filters combine; an account number the trader does not own, named or
  left out, is refused as unknown. The answer keeps `accounts` (the ones
  counted) and adds `choices`: every account the trader owns with its
  product, stage and outcome, so the filters list what there is to pick
  and do not shrink as they narrow.
- An account's outcome is read from its own journal: the last of a stage
  passed (passed), a breach, a void or an expiry (failed), or a
  reinstatement after a bad price (ongoing again, D-14.4) decides; none of
  these is ongoing. A funded account trading is ongoing. Nothing is stored.
- Every account's journal is read once per request, as "all accounts"
  already did; a single account chosen now reads them all too, to give
  each its outcome.
- The portal's analysis page shows product, stage and result selectors
  beside the dates and a "Leave accounts out" list with each account's
  product, stage and outcome. New texts are language keys.
- A portal view only: no rule reads it, no setting, no migration, no price
  in the answer.
Why: FTMO offers these filters and a trader compares the accounts they
passed with the ones they lost; the figures exist, so it costs reads only
and nothing to run. Not built here: the other lines of part A (monthly
charts of every figure, reports by weekday and hour, and the rest).

D-15.69, charts by month and each symbol's share of trades on the trader's
analysis (12 Dec 2026; build plan section 9, part A, line 3, "Analysis
charts by month: number of trades, win rate, reward to risk, expectancy,
average holding time; share of trades by symbol", step 6). The owner asked
for the next open plan item, choosing where nothing is decided by profit,
cost, sustainability and consistency with FTMO.
- `GET /me/analysis` already answered, per UTC calendar month, the trades,
  result, win rate, reward to risk, expectancy and average holding time
  (minutes, rounded half-even). Each month now also carries `wins`, and
  each symbol `share_percent`: its trades as a percent of all trades in
  the answer, rounded half-even to two places (each on its own, so the
  shares need not add up to exactly 100). No parameter changed.
- The portal's analysis page replaces "Result by month" with "By month":
  a figure picker (result, number of trades, win rate, reward to risk,
  expectancy, average holding time) and one bar per month, named in the
  browser's language, with the month's trades under it. A month with no
  winning trade shows "None" for reward to risk and draws no bar, as the
  reward to risk tile does. A new "Share of trades by symbol" card sits
  beside "Result by symbol". Bar lengths are drawn from the figures for
  the eye only; the text shown is the answer's own. New texts are language
  keys.
- The filters of D-15.68 and the date range apply to the charts as to
  every other figure on the page.
- A portal view only: nothing is recorded, no rule reads it, no setting, no
  migration, no price in the answer.
Why: the plan's comparison with the FTMO and FundedNext screens (section 9,
14 Nov) lists these charts as missing; FTMO's current page was not checked
again here. The figures exist, so it costs nothing to run. Not built here:
the other lines of part A (reports by weekday, hour, side, holding time and
lot size, and the rest).

D-15.70, reports from closed trades by weekday, hour, side, holding time
and lot size on the trader's analysis (12 Dec 2026; build plan section 9,
part A, line 4, "Reports from closed trades: by weekday, hour, side,
holding time and lot size", step 6). The owner asked for the next open
plan item, choosing where nothing is decided by profit, cost,
sustainability and consistency with FTMO.
- `GET /me/analysis` adds `reports`: the trades grouped five ways, each
  group with its trades, wins, win rate, result and expectancy, the same
  figures and rounding as the summary. Only groups with trades are listed,
  in their own order.
- Weekday (Monday 1 to Sunday 7) and hour (0 to 23) are those of the
  position's open, the moment the trader chose to trade; every part
  closed counts as a trade, as everywhere on the page. They are read in
  the time zone the new `tz` parameter names (IANA, UTC by default); the
  portal sends the browser's own zone. A well formed zone this server's
  pinned time-zone data does not know is read as UTC, and
  `reports.zone` names the zone used, so the page never fails on a newer
  browser; a malformed name is refused (422). Months stay UTC calendar
  months, as D-15.69 decided.
- Side is the position's, buy or sell, from the close event.
- Holding time, open to the close of the part, in seven bands: under 1
  minute (the short-hold default of D-13.8), 1 to 15 minutes, 15 minutes
  to 1 hour, 1 to 4 hours, 4 to 24 hours, 1 to 7 days, 7 days or more.
  Lot size, of the part closed, in six bands: 0.01 to 0.09, 0.10 to 0.49,
  0.50 to 0.99, 1.00 to 4.99, 5.00 to 9.99, 10.00 or more. The bands are
  fixed in code; they decide no rule and change no figure, only how the
  page groups them.
- The portal's analysis page adds a "Reports" card: a report picker
  (weekday of the open, hour of the open, side, holding time, lot size), a
  figure picker (result, number of trades, win rate, expectancy) and one
  bar per group. Weekday names follow the browser's language; the other
  texts are language keys. The note under the card names the zone used.
- A portal view only: nothing is recorded, no rule reads it, no setting,
  no migration, no price in the answer.
Why: the plan's comparison with the FTMO and FundedNext screens (section
9, 14 Nov) lists these reports as missing, and section 9's "left out"
table keeps the gauges of Funded Trader Markets out because this line
covers their content; FTMO's current page was not checked again here. The
figures exist, so it costs nothing to run. The browser's zone is used
because a trader's profile time zone is a later line of part A (line 9);
when it is built the portal can send it instead. Not built here: the
other lines of part A (swap calculator, live ticker and the rest).

D-15.71, swap calculator on the public tools page (12 Dec 2026; build plan
section 9, part A, line 5, "Swap calculator; the rates exist since pull
request 95", step 6). The owner asked for the next open plan item,
choosing where nothing is decided by profit, cost, sustainability and
consistency with FTMO.
- `GET /tools/instruments` (public) adds `swap` per symbol: the swap in
  force (D-13.19), or null for a symbol with none. `long_percent` and
  `short_percent` are the annual charge rates as exact percent text;
  `nights` the nights each 17:00 New York close charges, by its New York
  weekday, Monday first (forex, metals, oil 1, 1, 3, 1, 1, 0, 0; crypto 1
  every day). These are the firm's own settings, worked out from central
  bank rates and markups, not licensed prices, so they are public (part
  B, line 2 already plans them on the public symbols page). Swap rates change at once (no notice,
  rule AC03), so the policy's own terms are shown.
- The calculators page adds an "Overnight swap" tab: symbol, lots,
  direction, the price the trader types (no licensed price is shown, as
  for the margin tab), the weekday of the first close held through and
  the number of daily closes held (1 to 3,650). The answer is the swap in
  dollars and the nights charged: each close charges value x annual rate
  x nights / 360, rounded half to even to the cent per close, as the
  engine does, never credited. The note under it gives the rates per side
  and the nights per weekday. An estimate: the engine values each close
  at that close's midpoint.
- No rule reads it, nothing is recorded, no setting, no migration.
Why: the plan's comparison with the FTMO and FundedNext screens (section
9, 14 Nov) lists the swap calculator as missing; FTMO's current page was
not checked again here. The rates exist, so it costs nothing to run.
Not built here: the swap-free add-on (D-14.12)
in the calculator, swap columns on the symbols page (part B, line 2), and
the other lines of part A (live ticker and the rest).

D-15.72, live ticker on the symbols page for signed-in users (12 Dec
2026; build plan section 9, part A, line 6, "Live ticker: bid, ask and
spread per symbol (shows real sides once the feed delivers them, step 8)",
step 6). The owner asked for the next open plan item, choosing where
nothing is decided by profit, cost, sustainability and consistency with
FTMO.
- The symbols page (`/tools/symbols`) adds a "Live prices" table above the
  specifications: per symbol in the tab or search shown, the bid, the ask,
  the spread and the state (open, news window, no price, market closed).
  The spread is ask minus bid, shown in the symbol's own pip ("1.2 pips"
  for EUR/USD) where a pip is a whole power of ten points, so the figure
  is exact (the decimal point moves, nothing is rounded); otherwise in
  points. The price source line (Twelve Data's attribution) sits under it.
- The prices are the engine's own quotes, the ones orders fill at, read
  from the existing `GET /quotes` every 2 seconds while the page is in
  view (none while the browser tab is hidden) and once for `GET /market`.
  The feed sends one price, so the sides are the engine's spread model;
  when the feed sends real sides the engine already widens to them
  (D-13.10), and the ticker shows them with no change here. With no
  Twelve Data key (development) it shows the synthetic prices; nothing
  waits on a key.
- Signed-in users only: the licence on record covers display to signed-in
  users (D-15.60), so a visitor sees a sign-in button and the page asks
  for no price. FTMO shows its ticker to visitors (spread benchmarks, 29
  Oct); doing the same needs a display licence for the public, which is
  not on record.
- The account page's price table adds the spread in points.
- A portal view only: no API change, no setting, no migration, nothing
  recorded, no rule reads it.
Why: the plan's comparison of screens (section 9) lists "symbols and
ticker" in FTMO's client area, the signed-in place this one matches, and
a trader looks at the spread before trading; FTMO's current pages were not
checked again here. It runs on prices the platform
already holds, so it costs one small read per signed-in viewer every 2
seconds and no new provider or key. Not built here: swap columns on the
symbols page (part B, line 2) and the other lines of part A (accounts list
tabs and the rest).

D-15.73, tabs and a hide switch on the accounts list (13 Dec 2026; build
plan section 9, part A, line 7, "Accounts list: tabs for active, passed,
funded, breached and trial; a hide switch per closed account"). The owner
asked for the next open plan item.
- Tabs Active, Passed, Funded, Breached and Trial, each with its count;
  every account sits in exactly one: a free trial (rule set `*-trial`)
  under Trial; breached, voided or expired under Breached; a passed stage
  under Passed; a live funded account under Funded; the rest, an account
  the engine has not taken up yet included ("Opening"), under Active. The
  list opens on the first tab that holds an account. Columns add the live
  status and balance. FTMO's accounts page has the same tabs less Trial
  (Active, Upgraded, Funded, Breached; screenshot of 14 Nov).
- `GET /me/accounts/states`: every account of the signed-in trader with its
  status, balance, equity and starting balance (null while the engine holds
  no state), in one call, so the list costs one request, not one per
  account.
- Hide: a closed account (passed, breached, voided, expired) can be hidden
  and shown again; "Show hidden accounts" lists them. The choice is kept in
  the browser only: it changes no record, nothing reads it, and a server
  side preference would need a migration and a store for a view choice.
  Another browser shows every account.
Not built here: the other open lines of part A and part B.

D-15.74, the agreements list gives each signed agreement's version and a
download (13 Dec 2026; build plan section 9, part A, line 8, "Agreements
page: every signed contract with date, version and download"). The
Documents page already listed each signed funded agreement with its date
and showed the signed text with its SHA-256 (D-15.26); what was missing:
- Version: `/me/documents` gives an agreement the template signed
  (`version`, for example `funded-agreement-v4`; null for other kinds); the
  list shows it ("version v4"), the agreement page names the template.
- Download: "Download the text" saves `ONB…-funded-agreement-vN.txt`: a
  header (agreement, template, signer, date, onboarding, the fingerprint)
  and then the text exactly as signed, so its SHA-256 still matches the one
  recorded. "Print or save as PDF" stays for a PDF.
Signed contracts here means the funded agreements, the only contracts a
trader signs. Policy pages accepted at sign in (AC10) are versioned
acceptances, not signatures; they are not listed.

D-15.75, profile preferences: time zone, language and notice choices per
event and channel (13 Dec 2026; build plan section 9, part A, line 9).
- Time zone: the profile lists every IANA zone, default the browser's own.
  Stored per trader (`time_zone_choices`, append-only, latest stands) and
  kept in the browser too, so the first paint after a reload uses it. The
  portal's dates and times (lists, history, positions, news, analysis,
  sign in time) follow it; the trading day still resets at 17:00 New York,
  and emails keep UTC.
- Language: the existing picker (AC18, D-15.23) also shown in the profile;
  the choice stays in the browser as before.
- Notices: per kind and channel (email, browser push), stored per trader
  (`notice_choices`, append-only). A notice obeys the choice in force when
  it was written, so turning a channel back on never sends old notices.
  Always emailed, not switchable: payout wallet changed, purchase paid,
  account breached or voided, profile blocked, refund, chargeback, payout
  stages (security and money; the firm's "emails only for serious matters"
  rule, and FTMO and FundedNext do not let these be switched off). Their
  browser copy may be switched off, except a wallet change and a block
  (security alerts). Stage passed and ticket answered may be switched off
  on both; the loss warning is pushed only. The weekly statement and
  marketing keep their own switches (D-15.10, D-15.54).
- `GET /me/preferences`, `PUT /me/preferences/time-zone`,
  `PUT /me/preferences/notices` (409 for an always sent channel, 422 for an
  unknown kind or zone). Customer migration 55.

D-15.76, the payout wallet in the profile (13 Dec 2026; build plan section
9, part A, line 10, "Saved payout destinations in the profile; a change
needs the second factor and a waiting time before first use").
- Already built (D-14.26, M04, M06): one payout wallet per trader (USDT on
  the open networks), a change only from a login that used the second
  factor within `step_up_minutes` (5), an email to the registered address
  on every change, and a waiting time, `[payouts]
  wallet_cooling_off_hours`.
- Added: the wallet card is also on the Profile page; `/me/wallet` gives
  `usable_at`, when payouts may first go to it, and the card shows it while
  the wait runs.
- The waiting time stays 0 in the shipped policy, as decided on 30 Oct with
  FTMO, FundedNext and The5ers (none waits; the wallet is given with the
  request, confirmed by the second factor). A buyer who wants Binance's
  practice (24 hours after a new withdrawal address) sets the switch by a
  settings proposal; the portal then shows the date.
- One wallet, not several: payouts go to the wallet in use, and only one
  network (TRC20) is open. A list of saved destinations would add choices
  with nothing to choose between; revisit when a second payout rail opens.

D-15.77, a discount code field at checkout and a My offers page (13 Dec
2026; build plan section 9, part A, line 12, "My offers page and a code
field at checkout (step 2, with the coupon screen)"). Line 11, the trader
side of support tickets, was already built (AC21, D-15.7).
- `POST /me/quote`: what an order would cost now, with the checkout's own
  offer, add-on, code and retake checks and the same price function, and
  nothing placed. The checkout and the quote share one pricing step, so
  they cannot disagree. A code's last use can still go to another order
  first (as D-14.14 accepts).
- Challenges page: a "Discount code" field (signed-in, registered
  traders), filled from a link's `?code=`. Apply asks the server for each
  card's price; a card shows the saving, or that the code does not apply
  to that product or size (Lite 10K, Instant, a repeat account). An order
  carries the code only where the quote accepted it, so a refused code
  never blocks a purchase.
- My offers (`/offers`, Trading menu): the retakes open to the trader with
  their price, the free trial while unused, commission that pays a whole
  challenge, and where to enter a code. Each opens the challenges page,
  where it is bought. Codes are not personal (D-14.14), so none is listed.

D-15.78, a discount code once per trader (owner, 13 Dec 2026: "one code
used only once"). A trader may use a given code on one order only, on any
product: a second order or quote with it is refused (409 `code_used`;
"You have used this code already."). An unpaid order holds the use until
it fails, as a use of a code's limit does (D-14.14); another trader may
still use the code within its use limit. A code usable by one trader in
all is still made with a use limit of 1 on the Coupons screen.

D-15.79, an order summary with two consent boxes before paying (13 Dec
2026; build plan section 9, part A, line 13, "Checkout configurator:
product tabs, size tiles, the objectives beside the choice, add on
switches, a summary with the two consent boxes").
- Already on the challenges page: size tiles, each stage's objectives on
  the card, add-on switches with their price, and (D-15.77) the code's
  effect per card.
- Added: Buy (and Retake, and the "Help me choose" pick) opens an order
  summary: challenge and size, add-ons, code, price, profit split. Two
  boxes must be ticked before "Confirm and pay": the policies in force
  (each linked, refunds included), and that the accounts trade simulated
  money and the fee pays for an evaluation, not a deposit or an
  investment. "Change" closes it with nothing ordered.
- Product tabs not built: the owner chose the three products side by side
  on 28 Nov ("display the products in column"); tabs would hide two of
  them. That later instruction stands over the plan line.
- The boxes are a gate in the portal, not a record: what the trader
  accepted is already recorded per policy version at sign in (AC10), and
  the second box restates the risk text the policies hold. A buyer who
  needs a per-order record adds a field to the order.

D-15.80, the two open points of D-15.79 closed (14 Dec 2026; owner: "resolve
all these").
- What the buyer agreed to is now kept with each order, in the order's own
  transaction (customer migration 56, `order_consents`, append only): each
  policy page in force as (slug, version), all accepted already (AC10), and
  whether the two checkout boxes were ticked. The portal sends
  `consent: true` only from the summary's confirm. `GET /orders/{ord}`
  shows it; orders from before carry none.
- An order without the boxes (an API client) is still accepted and kept as
  not ticked, not refused: the policy pages are enforced already (AC10,
  409 policies_pending), and refusing would change every existing client.
  To refuse instead is one check in `POST /orders`.
- Product tabs: a filter above the grid, "All challenges" first and chosen,
  then one choice per product; with one product it is not shown. The three
  products stay side by side by default (owner, 28 Nov), and a trader can
  narrow to one, as tabs would. Free trials keep no consent: nothing is paid.

D-15.81, the free trial on the overview and an access page per account (14
Dec 2026; build plan section 9, part A, line 14, and part C, "Overview for a
trader with no account: two cards, free trial and challenge").
- Overview with no account: the free trial card (only while the trial is
  on; it starts at once and opens the trial's access page) beside the
  challenge card (lowest price in the catalogue, to the challenges page).
- "Credentials page": other firms send a platform login and password.
  Pipridge has none by design (outline: traders trade in the portal under
  their Keycloak sign in), so there is nothing secret to show or to leak.
  Each account gets an Access tab beside Dashboard, History and Rules:
  account number, account, starting balance, platform (the portal's web
  terminal), sign in (the trader's own, no separate password), status, and
  how a program reads the account (personal token, read only, D-15.65).
- A free trial adds when it opened and when it ends: opened plus the
  trial's days in force, as the hourly expiry check counts it, so the page
  says it closes within the hour after, open positions at the prices then.
- Portal only; no new API. The shop's "Open your trial" now opens the
  access page.

D-15.82, the referral page (14 Dec 2026; build plan section 9, part A,
line 15, "Referral page (step 2, with the ledger; off by default)").
- Already built as the partner area (D-15.53, D-15.59, D-15.62): link with
  copy, figures, commission statement, spending and cashing out.
- Added, as in the references' "refer and earn" pages: a "How it works"
  card in three steps, and "Traders you referred": each referred trader
  numbered by sign up order (Trader 1, 2, ...), when they signed up,
  whether they bought, the commission, and whether it was taken back. No
  name, email or country: a partner learns only whether the link worked.
  At most 200, newest first.
- Off by default: the menu now shows "Partner area" only while the program
  is open to the trader (switched on and the country not refused), read
  from a new `GET /me/referrals/open`, which makes no code. Before, the
  entry showed to everyone and led to "not open to your account".

D-15.83, plan section 9, part B, lines 1 and 7 (14 Dec 2026).
- Sign-in pages: the pipridge theme (terrain, glass card, brand favicon)
  and the Google and Apple buttons, each switched on in the Office once its
  keys exist (AC26, D-15.44), were already built. What remained: the realm
  file's name "pipridge (development)" was never replaced in production, so
  the live pages and tab would have said it. The production setup now sets
  the name to `SIGN_IN_NAME` (default "pipridge"; a buyer sets the brand).
- D-13.17 and D-13.19 now say entered by pull request 98 and built by pull
  request 95; the broker check of D-13.19 stays open for step 8.

D-15.84, the symbols page (14 Dec 2026; build plan section 9, part B,
line 2, "trading hours per symbol with open or closed state and time to the
close, swap long and short, contract size").
- Contract size, pip, leverage and commission were already on the page;
  the swap was public since D-15.71 but not shown there.
- `GET /tools/instruments` adds `hours` per symbol: the weekly window in
  New York time (open, close, daily break, or every day), open now or not,
  when that next changes (`next_change`, ms UTC; none within 16 days for
  crypto), and the holiday closures ending within 60 days. Read from the
  same schedule the engine trades by (D-13.21, D-13.22), so the page and
  the engine agree. The route reads the clock; no rule reads the answer.
- The table adds swap long and swap short (annual percent, "—" where the
  side pays nothing: swaps are never credited), hours in New York time,
  and the market: "Open, closes in 3 h 12 min" or "Closed, opens in 2 d
  4 h", with the next holiday closure in the trader's time zone. The time
  left counts down every 30 seconds; when it passes, the page reads the
  list again.

D-15.85, the leaderboard (14 Dec 2026; build plan section 9, part B,
line 3, "tabs per account size, the first three set apart, equity and
profit columns").
- `GET /leaderboard` adds `sizes`: one board per account size, each ranked
  on its own (top 20), smallest first, sizes with no ranked account left
  out; read in the same once-a-minute pass as the board of all sizes, which
  stays in `rows`. Each row adds `equity_cents`.
- The page: "All sizes" then one tab per size; the first three as cards
  above the table (the first framed in the accent colour) and bold in it;
  columns rank, trader, country, account, equity, gain, profit.
- The gain in basis points was computed through a float; it is now integer
  division toward zero (the repository's rule: no float), with the same
  results for every size in use.

D-15.86, certificates (14 Dec 2026; build plan section 9, part B, line 4,
"download as image, share link with a public check code, nickname choice,
certificates not yet earned shown grey").
- The public check code and its page existed (D-15.26).
- Name on certificates: the trader's full name (default, as before), first
  name and initial, or a nickname (2 to 24 letters, digits, spaces, dots,
  dashes, apostrophes; starting with a letter or digit). Customer migration
  57, `certificate_names`, append only, latest stands; `PUT
  /me/certificate-name`. The public check shows the nickname, or else the
  first name and initial, never the full name. Not moderated: a nickname
  is checked for its characters only; staff have no screen to refuse one.
- Download as image: the certificate is drawn as SVG from the page's own
  words and the API's QR code, then saved as a PNG (1600 x 1130) in the
  browser. No upload, no library. The image uses the device's sans-serif
  font unless Inter is installed: an SVG drawn as an image cannot load the
  page's web font.
- Share: the system share sheet with the check link where the browser has
  one, otherwise the check link is copied.
- Certificates to earn: Stage 1 passed, Stage 2 passed, Funded trader and
  First payout, earned ones in colour, the rest grey and dashed. A product
  without a second stage (1 Step, Instant) still shows Stage 2 grey.

D-15.87, billing (14 Dec 2026; build plan section 9, part B, line 5,
"status filter and a pay button on an unpaid order").
- Filter: All, Paid, Awaiting payment, Failed, each with its count.
- Pay: on an order awaiting payment, `GET /me/orders/{ord}/payment` gives
  where to pay it now (the provider's page, or a method paid by hand with
  its instructions and reference), as the unpaid reminder does (D-15.61)
  but for any of the trader's pending orders, whatever its age, whether its
  reminder was set aside, and whether reminders are on. Refused while
  challenges are not on sale or the trader's purchases are held, for an
  order not theirs (404), not pending or paid with commission, with no way
  to pay kept, or that could not be placed today (over a limit or off
  sale; 409). The order and its price are unchanged.
- A provider's hosted page may have expired for an old order; the trader
  then sees the provider's own message. A new order is then the way.

D-15.88, payouts (14 Dec 2026; build plan section 9, part B, line 6,
"tabs for requested, paid and rejected, lifetime totals, an invoice per
payout").
- `GET /me/payouts`: all the trader's payouts, every account, newest first
  (at most 1000), with lifetime totals: what reached the trader (the net of
  paid payouts, after the method's charge), how many, what is in progress
  (requested, approved, taken from the account or sent), and the first and
  last paid dates. Integer sums.
- The page: the request card per funded account stays; the history moves
  below into one "Payout history" card with the totals and three tabs:
  In progress, Paid, Not paid (denied, cancelled, failed). It opens on Paid
  when nothing is in progress. Cancel stays on a payout being approved.
- "Invoice per payout": the firm does not invoice the trader for a payout,
  so each paid payout has a printable statement (`/payouts/PO...`): from
  and to, the account, the trader's share, the method's charge, what was
  sent and the transfer reference, saying it is a reward on a simulated
  account, not a return on a deposit or an investment.

D-15.89, part C: the menu and the header (14 Dec 2026; build plan section
9, part C).
- Left menu: not built. The owner chose, on 5 Dec (D-15.25), the menu as
  five places in the top bar, grouped as the back office's; that later
  decision stands over the plan's left menu. Its groups already hold the
  plan's places (Trading, Payments, Insights, Support; Profile and Security
  in the account menu), and Tools is one place in Insights, its own tool
  list on the Tools page.
- Phone: below 720 px the menu is a drawer behind a menu button
  (`aria-expanded`), the groups opening in place, closed on moving to
  another page.
- Header, beside the theme switch and the account menu that existed: an
  account switcher (the latest eight accounts, newest first, to each
  dashboard, the one shown marked, then all accounts) and a notification
  bell. The bell lists the latest 30 notices written for the trader (the
  same rows that are emailed or pushed; a marketing message's email copy
  left out), counts those written since the trader last opened it, and
  marks them seen when opened (customer migration 58, `notice_reads`,
  append only). `GET /me/notices`, `POST /me/notices/seen`. Read every
  minute. The subjects are English, as the emails are (D-15.25).
- Overview with no account, two cards: done in D-15.81.

D-15.90, the left menu as a choice (14 Dec 2026; owner: "left menu
optional").
- The menu stays in the top bar by default (D-15.25). The account menu
  offers "Menu on the left" (and back, "Menu on top"); the choice is kept
  in the viewer's browser, not on the server.
- On the left: every place under its group's heading (Trading, Payments,
  Insights) with Overview and Support, all open at once; the current page
  marked; it folds to icons ("Fold to icons", each icon titled with its
  place), the fold also kept in the browser. The top bar then shows no
  menu on wide screens.
- Phones keep the drawer of D-15.89 whichever place is chosen.
D-15.91, data room item 11 closed (14 Dec 2026; strategic review v3, H1,
"architecture document, data dictionary, API reference, decision
records").
- `docs/architecture.md`: the as built architecture, written from the code
  and the Compose files: the processes, how trading, reading and money
  move between them, the stores and who writes each, and the trust
  boundaries with their controls. It names what is not there (one host, no
  metrics service, the production anchor store and real provider accounts
  awaiting the operator).
- The 75 API operations without a description of their own now have one,
  so the generated reference shows what each does instead of its
  handler's name.
- The data room index moves item 11 to done: 11 done, 6 partial, 9 open.

D-15.92, data room item 14: drafts of the terms of use, privacy notice and
risk disclosure (14 Dec 2026; strategic review v3, H1).
- Written by the developer in `docs/legal/` from what the software does,
  collects and keeps: products and rules, payment, refunds and chargebacks
  (D-14.22), the forbidden practices the detectors look for (D-14.29,
  D-14.36), payouts under the funded agreement, every kind of personal
  data stored, its recipients (identity, payment, email, push, captcha,
  chat, analytics, hosting), retention (5 years, D-15.5) and erasure,
  backups of 30 days, and the browser storage the portal uses.
- Each opens "DRAFT FOR COUNSEL. NOT IN FORCE. NOT LEGAL ADVICE." The
  operator's details are `{BRACES}`; decisions for the operator and
  counsel are marked `[CHOICE]`, with what the software does today first:
  refunds before the first trade, a country refused after registration,
  better terms for orders bought before, time lost to an outage, the
  liability cap, and where consumers may bring claims. Lawful bases are a
  starting point for counsel.
- No figure that changes in the Office (targets, splits, leverage) is
  written into the texts; they refer to the product's published rules.
  The pass rate is left as `{PASS_RATE}` until measured.
- A test keeps the draft notice on each and the two statements the
  checkout asks traders to confirm (D-15.79) in the terms and the risk
  disclosure.
- The data room index moves item 14 to done: 12 done, 5 partial, 9 open.

D-15.93, the legal choices of D-15.92 (owner, 14 Dec 2026: "follow ftmo
and funded next"). Read from FTMO's and FundedNext's published terms and
help pages on 14 Dec 2026; FTMO's full terms file refuses automated
reading, so FTMO points come from its help pages and reviews of them.
- Refund on request: in full within 14 days of payment if the account has
  no trade (FTMO's 14 days, the longer of the two; FundedNext allows 7),
  then none. A statutory right to withdraw is lost once the trader trades.
  Staff refund as before (D-14.22); the software does not test the 14 days
  or the trade, staff do.
- A country refused after registration: accounts may be suspended or
  ended, results cancelled, payouts held or taken back, no fee refunded
  (FundedNext 5.8 and 7.7.1). Nothing in the software ends them by itself.
- A later change of a product's rules, even in the trader's favour,
  applies only to accounts bought after it (as the software:
  `favourable_to_existing = false`, D-15.13).
- Outages: no liability for delays, price differences or outages; the
  trader reports in writing at once and owns results traded after
  noticing; the remedy is a fix or a reasonable price reduction; no
  extension or reinstatement for time or results lost (FundedNext 15,
  18.2, 25).
- Liability: limited to the amount paid for the service in question, per
  event or set of related events; no indirect loss or lost profit; claims
  within six months (FundedNext 18.1 to 18.8).
- Changes to terms: material changes notified; not accepting means
  closing, which by itself gives no refund or payout (FundedNext 22).
- Complaints answered within 30 days; disputes by written notice, then
  arbitration after 30 days before one arbitrator, consumer rules that
  cannot be set aside kept, no class actions (FundedNext 25, 27, 18.9).
  The seat and rules stay `{SEAT}` and `{ARBITRATION_RULES}`: they follow
  the operator's company.
- Where a visit came from: consent asked in the EU and the UK, legitimate
  interest elsewhere, as the software does (D-15.58); neither firm's
  published text settled this point.
- Not adopted: FundedNext's USD 25 chargeback fee (the software charges
  none).

D-15.94, data room item 3: licences of the container images (14 Dec 2026;
strategic review v3, H1).
- `docs/licences-images.md`: every image the platform pins (PostgreSQL,
  Valkey, Keycloak, Caddy; the two Pipridge builds on Debian with CPython
  and on Alpine with Caddy; Node and uv in build stages only), with its
  program's licence (all permissive), its base system, its role and who
  distributes it. A test fails when a Compose file or Dockerfile pins an
  image the list lacks, or with another reference.
- The base systems carry GPL and LGPL programs (BusyBox, the GNU C
  library, bash). They run unchanged as separate programs. Public images
  are pulled by the operator from their publishers; Pipridge's two images
  are built on the operator's host, not handed out. Should built images
  ever be given to others, the GPL packages in them are then distributed
  and their source is offered as those licences require; noted for
  counsel.
- Weekly CI (not on pull requests): Syft v1.57.1 reads every package in
  the six images that run, and `scripts/image_licences.py` writes the
  count per licence and the full package list as the artefact
  `image-licences`. Syft is pinned by tag, not by digest (its digest was
  not known when written); pin it at the first run.
- The data room index moves item 3 to done: 13 done, 4 partial, 9 open.

D-15.95, acceptance test 6's tool, and the live publishing it found slow
(14 Dec 2026; data room item 10; functional outline: "the 99th-percentile
time from price update to breach decision on the production server").
- `python -m propfirm.service.loadtest`: on the host under test, a second
  engine process on its own schema and stream (`loadtest_<n>`), the policy
  in force, N accounts with two positions each on the markets open now,
  then price updates one at a time, each timed from its write to the input
  stream to its journal row being readable (polled every 0.5 ms: errs
  high). Prints median, 95th and 99th percentile and the slowest; exits 1
  above `--bound-ms`, 2 when the run cannot be made. It then stops that
  engine and drops its schema, stream and live keys. The platform's data,
  engine and anchors are untouched. How to run: `deploy/README.md`,
  section 11.
- Found on its first run (5,000 accounts, 30 symbols, sandbox): p99 645
  ms, slowest 893 ms, against 25 ms with live publishing switched off. The
  engine wrote every account's live view on each publish (every 250 ms),
  holding the decision loop for some 700 ms at 5,000 accounts.
- Fixed: the machine notes which accounts each input or price touched (an
  account named by the input or its events; for a price, the accounts it
  revalues; every account after a change of trading settings, rule sets,
  news or an outage); never journaled, so replay is unchanged. The
  publisher writes at most 400 account views per publish, those touched
  first, oldest first, then a sweep slice so every account is refreshed at
  least every 20 publishes when the queue is empty; the first publish at
  start and the last at stop write every account. Result: p99 65.6 ms,
  slowest 117.8 ms (median 8.0 ms).
- Cost: under continuous prices on every symbol, an account's live view
  can be up to about 3 s old at 5,000 accounts (5,000 / 400 publishes of
  250 ms); at 1,000 accounts or fewer, as before. Breach decisions are not
  affected: they are made in the engine, not from the live view. The cap
  is `MAX_ACCOUNTS` in `propfirm/service/live.py`.
- Still open: the bound (owner) and the run on the production server.

D-15.96, monitoring and alerting on the production host (15 Dec 2026;
outline "Project configuration": Prometheus, Grafana and Uptime Kuma;
runbooks' list of what the platform lacks; data room items 12 and 19).
- Metrics: every long-running process serves Prometheus metrics on 9100
  inside the Compose network only (`propfirm.service.metrics`, client
  library prometheus-client, Apache-2.0 and BSD-2-Clause). The engine:
  price to decision time from the input's stream id to its journal
  commit (acceptance test 6's measure, kept continuously), inputs by
  kind, last commit, publish time, accounts, price age per symbol inside
  its trading hours, frozen symbols. The API: requests by method, route
  template and status class, answer time, the start of each background
  loop's round. Every process: errors logged, process resources. No
  prices, account ids or personal data in any metric; the runner only
  names what it committed, so replay is unchanged.
- Stack (industry standard, all free): Prometheus 3.17.0, Alertmanager
  0.35.1, node-exporter 1.13.1, Grafana 13.3.3 (AGPL-3.0, unmodified),
  pinned by digest, in `compose.prod.yaml`. Prometheus keeps 30 days, 2 GB
  at most. Grafana listens on 127.0.0.1 only (SSH tunnel), no sign-up, no
  anonymous access; its admin password is a new `.env.prod` secret.
- Alerts by email through the platform's existing SMTP to `ALERT_EMAILS`:
  no paid paging service. Critical repeats hourly, warnings every 4
  hours; the engine down holds back the alerts it causes. Fourteen alert
  kinds (`deploy/README.md`, section 12). Default thresholds: price to
  decision p99 above 250 ms for 10 minutes (about four times the sandbox's
  65.6 ms; D-15.95), price age above 2 minutes for 3, the engine silent 2
  minutes while markets are open, API 5xx above 2%, disk under 15% and
  5%, no backup in 26 hours (`deploy/backup.sh` now records its time).
- Checked in CI: `scripts/check_monitoring.sh` runs promtool (configuration,
  rules, rule unit tests) and amtool on the pinned releases, verified by
  SHA-256. The weekly licence scan covers the four new images.
- Not done: Uptime Kuma, or any check from outside the host. A host that
  is down sends nothing; the uptime figure for the evidence run (item 19)
  needs an outside check on a second host or a paid uptime service
  (owner: which, and the second host). Postgres and Valkey are watched
  through the services that use them, not by their own exporters.
- The outline's M11 (automatic time extension after an outage the firm
  caused) is not built: the draft terms give no extension (D-15.93,
  following FundedNext). The runbooks say so.

D-15.97, the choices D-15.95 and D-15.96 left to the owner (15 Dec 2026;
owner: "best decisions which will be sustainable and profitable for the
firm").
- Load test pass bound: a 99th percentile of 100 ms from price to decision
  committed (`propfirm.service.loadtest` default; exit 1 above). The
  sandbox gave 65.6 ms on 2 vCPU (D-15.95); a production server should do
  better, so 100 ms is met with margin and still catches a regression of
  the kind found in D-15.95 (645 ms). The monitoring alert stays at 250
  ms (D-15.96): a gate before launch is strict, a page in operation is not
  raised by short bursts.
- Alert recipients: `ALERT_EMAILS`, else `NEWS_ALERT_EMAILS`, else
  `ACME_EMAIL` (required at install). With SMTP set, alerts always reach
  someone. SMTP is Amazon SES, already the confirmed transactional email
  provider (outline: $0.10 per 1,000 emails); alerts add cents a month.
- Outside checks, at no cost and no second server:
  - heartbeat: Healthchecks.io, free plan (20 checks; no commercial
    restriction on its pricing page; open source, so it can be self-hosted
    later). Prometheus's always-firing Watchdog alert goes to
    `HEARTBEAT_URL` every minute; no ping for 5 minutes plus 5 of grace
    and Healthchecks emails. This reports the host down, cut off, or its
    monitoring broken, which nothing on the host can.
  - site checks: UptimeRobot, free plan (50 monitors, 5-minute checks;
    its terms allow commercial and business use): the site's health
    keyword, the site, the sign-in service, certificate and domain expiry.
    Its uptime history is the evidence run's uptime figure (data room
    item 19).
  - Rejected: Uptime Kuma on a second host (a server to pay for, patch
    and watch, for what two free services do); paid paging (PagerDuty,
    Better Stack paid) before there is a team on call; Better Stack's
    free plan (marketed for personal projects).
  - Setup is the operator's, about 15 minutes, no card: two accounts and
    `HEARTBEAT_URL` in `.env.prod` (`deploy/README.md`, section 12).
- M11 (automatic time extension after an outage the firm caused) stays
  not built: the terms give none (D-15.93, FundedNext). Remedy for an
  outage is the fix or a price reduction, decided case by case.

D-15.98, one list of remaining work; the legal drafts state the policy
in force (15 Dec 2026; owner: "keep it in to do list with all the other
remaining works").
- `docs/owner-todo.md` lists what remains by who acts: owner accounts
  and setup (server, domain, install, Amazon SES, Healthchecks.io,
  UptimeRobot, alert addresses, Twelve Data key, NOWPayments, Didit,
  Office addresses, backups, the load test on the server), brand and
  ownership, counsel, third parties, the evidence run, and the code
  still to write. The data room index stays the buyer's view.
- Legal drafts: the braces the platform already decides are filled from
  the policy and the confirmed vendors: change notice 3 days
  (`[trading] notice_days`), unpaid order hold 24 hours
  (`unpaid_hold_hours`), records kept 5 years (`[retention] aml_years`),
  Didit, NOWPayments, Amazon SES. A test fails if the policy and the
  drafts part. The braces left are the company's and counsel's.

D-15.99, continuous offsite backup of the database (15 Dec 2026;
`docs/owner-todo.md` D1; outline, Project configuration: "Backblaze B2 via
pgBackRest, $6.95/TB-month, first 10 GB free", confirmed).
- Production builds `deploy/postgres`: the same PostgreSQL 18.6 image
  (Alpine 3.24) with pgBackRest 2.58.0. Only the program is kept from
  Alpine's package: the package pulls in Alpine's own server, so it is
  installed, the program copied out and the package removed with what it
  pulled in, in one layer; its libraries stay. MIT licence.
- PostgreSQL archives every WAL segment through pgBackRest (archive_timeout
  60 s: a lost server loses about a minute). The archive command is named
  `pgbackrest-archive` because pgBackRest's own check requires the word.
  Unconfigured, it lets the segment go, as without archiving; configured
  and failing, PostgreSQL keeps the segment and retries (alert
  WalArchiveStale after 15 minutes: the disk fills slowly).
- Repository: Backblaze B2 (S3 interface), encrypted on the server
  (aes-256-cbc, passphrase made by install.sh) before upload; zstd.
  `deploy/backup.sh` takes a full backup each Sunday and a differential
  one the other nights; retention by time, 21 days of restore points, so
  with weekly fulls nothing older than 28 days is kept: inside the 30
  days licensed prices allow. B2's lifecycle keeps only the last version,
  so files pgBackRest expires are really deleted.
- Restore: `deploy/restore-offsite.sh`, onto an empty server only, to the
  end of the archive, never to an earlier moment (the engine refuses a
  journal older than its anchors); then a new full backup, the anchors of
  the latest copied folder, and the journal and audit verification.
- Proven: locally with PostgreSQL 16 and pgBackRest 2.50 (archive, lose
  the server, restore, every row back); in CI on every pull request with
  the production image (`scripts/check_pitr.sh`, a local repository in
  place of B2).
- Not proven here: the B2 connection itself (needs the operator's
  account). install.sh runs pgBackRest's `check` once it is set, which
  fails loudly on a wrong key, bucket or region.
- Owner: the B2 account and settings (O14), and `.env.prod` kept off the
  server (O15): without its passphrase the backups cannot be read.

D-15.100, the production anchor store (15 Dec 2026; the architecture's
open decision "where the anchors live in production"; `docs/owner-todo.md`
D1).
- The anchors (journal and audit trail heads) are also written to an
  S3-compatible bucket with Object Lock in compliance mode: Backblaze B2,
  the firm's offsite provider already (D-15.99), in a bucket of their own.
  Compliance mode: no one, the account owner included, can change or
  delete a locked version before its retention ends. Retention six years
  (the records' five plus one; `PROPFIRM_ANCHOR_S3_RETAIN_DAYS`). About
  10 MB a year: inside B2's free 10 GB. Industry practice for tamper
  evidence (SEC 17a-4-style WORM storage); no blockchain, no paid notary.
- Each anchor is one object named by itself
  (`journal/<fingerprint>/<seq>-<hash>`): one listing reads them all. The
  listing is of object versions, so a delete marker cannot hide an anchor.
  Two hashes for one record, or an object no writer makes, is tampering.
- The local file stays and is written first; the bucket gets each journal
  anchor one behind (when the next is written), so a server restored from
  the offsite backup (WAL up to a minute late) never lacks a record the
  bucket names. Reads take both, which must agree.
- Fail closed on reading: the engine does not start on anchors it cannot
  read (a B2 outage delays a restart; a running engine is unaffected).
  Publishing stays not fail-stop: anchors wait and are sent later; alert
  AnchorsNotPublished after 30 minutes.
- Requests are signed with Signature Version 4 in the code (httpx, no new
  dependency), checked against three of AWS's published S3 examples.
  `deploy/install.sh` runs `python -m propfirm.journal.anchor_remote
  --check`: a test object locked for a day must refuse deletion, else the
  install stops ("the bucket is not write-once").
- Not proven here: B2 itself (the operator's account; the install check
  covers it). The application key should lack delete; the code does not
  depend on that.
- Owner: the bucket and key (O16).
D-15.101, rotating the secrets key without entering every secret again
(15 Dec 2026; `docs/owner-todo.md` D1; runbook "Secrets and keys").
- The vault holds the current key (seals and opens) and, during a
  rotation only, the previous one (`PROPFIRM_SECRETS_KEY_OLD`: opens,
  never seals). Every secret keeps working throughout: no quiet hour, no
  provider secret entered again.
- `python -m propfirm.settings.rekey --by <name> --reason <why>`
  (`--dry-run` first) opens each secret in force that is not yet under
  the current key, seals it again with a fresh nonce, and records it as a
  new setting change in force at once, in the operator's name, reason
  prefixed "secrets key rotation:". Records stay append-only; the old
  sealed values remain in the history, unreadable once the old key is
  removed. A second run does nothing.
- No second approval: the value does not change (AC02 covers changes of
  value), and the tool runs only with server access and both keys. The
  setting history shows who ran it and when.
- A secret neither key opens is reported, left untouched, and the run
  exits 1: that secret is entered again in the Office.
- Industry practice (envelope-free symmetric rotation with a decrypt-only
  previous key, as in Rails' and Django's key rotation); no KMS, no new
  dependency or cost.

D-15.102, incident records in the platform (15 Dec 2026; outline M30;
`docs/owner-todo.md`, the last code item).
- An incident: class (the outline's eleven, plus other), severity sev1
  to sev3 (sev1: traders cannot trade or be paid), title, when it began,
  what is known. Every later fact is an event, folded in order: notes,
  status (open, contained, resolved, closed; forward only), severity,
  commander (the opener first), accounts affected, corrective actions
  with an owner and their completion, the post-incident review (root
  cause, impact on traders). Append-only tables in the customer schema
  (migration 59): nothing is edited or deleted.
- Closing needs the incident resolved, the review written and every
  corrective action done, and `incident.close` (team lead or above);
  everything else `incident.work` (any staff member from associate up),
  so whoever sees it first can open it. Industry practice (incident
  commander, timeline, blameless review, tracked actions).
- Not built, by decision: automatic time extension (D-15.93), status page
  and mass notices from the record (the outline's M23 step; notices go
  through the existing templates). Remediation of accounts stays in its
  own records (corrections, disputes, cases), linked by a note.
- Office: Risk, Incidents (list, open, timeline, add). Runbook section 1
  now uses it.

D-15.103, the status page (16 Dec 2026; build plan section 10, line 9,
"status page", approved 14 Nov 2026 with the market-check additions).
- The status page is UptimeRobot's free public page (D-15.97), not a page
  of the platform: a status page on the server it reports on goes dark
  exactly when it is needed. Industry practice is a page hosted apart
  (Atlassian Statuspage, Better Stack, UptimeRobot).
- The Office's General settings gain an optional "status url" (https
  only, no query; a second person approves, as every General field). Set,
  the site's footer links it as "System status" in a new tab; empty, no
  link. A contact section stored before reads with the field empty.
- What the platform itself already tells traders on the site (payment
  paused, maintenance, registration closed; `/site/status`) is unchanged;
  incidents are recorded in the Office (D-15.102), not published from
  there.
- Owner: publish the page with the UptimeRobot monitors and enter its
  address (O6).

D-15.104, an access sweep of every route, before the independent
penetration test (16 Dec 2026; data room item 9; broken access control is
the first risk of the OWASP Top 10).
- `tests/test_access_sweep.py` calls every route of the API, with every
  method, once without a token and once with a trader's token. Office
  routes (/staff, /admin; 200 at the time): 401 without a token; a trader
  gets 403, or 404/422 for a request malformed before the permission is
  read, never an answer or an internal error. A trader's own routes: 401
  without a token. Every other top path is public by decision and named
  in the test, so a new route fails CI until it is placed.
- Result on 16 Dec 2026: no route answered without the access it needs.
  The sandbox-only routes (/dev) need a trader's token and answer 404
  unless PROPFIRM_SANDBOX=1, which production refuses (test_deploy).
- It does not replace the independent test (item 9 stays open); it lowers
  what that test finds, and so its cost.

D-15.105, a draft price and terms sheet and the account register (16 Dec
2026; data room items 23 and 15; owner: take the most profitable and
sustainable option where a choice is open, D-14.7).
- Two forms, as review v3 set: a licence (setup fee and monthly fee, no
  revenue share) and an outright sale. Proposed: licence 7,500 dollars
  setup, then 1,990 dollars a month before the evidence run and 2,490
  after (minimum 12 months); sale 60,000 dollars before the evidence run
  and 120,000 after, paid 30, 40 and 30 percent against signing,
  acceptance and the end of handover.
- Basis (October to December 2026 published prices): Match-Trader's white
  label 2,500 dollars a month (basic) and 4,000 (turnkey); a stand-alone
  prop CRM from 1,500 a month; white-label setup 5,000 to 50,000 dollars;
  capital-backed platforms take up to 50 percent of net profit. pipridge
  has no branded trading terminal, so it prices between a CRM and a white
  label, with no revenue share. The sale price sits inside the review's
  bounds (rental 90,000 to 180,000 over three years; cost to recreate
  100,000 to 320,000) after a buyer's discounts; the evidence run removes
  the largest, so the price doubles after it.
- Handover 60 days and 40 hours, then 60 dollars an hour; acceptance on
  the buyer's server (install, verification, load test at 100 ms,
  offsite restore); warranty 90 days on defects; liability capped at 12
  months' fees; no warranty of trading results or legality where the
  buyer operates.
- Accounts: the seller holds only what can move (the repository, the
  domain); every account a vendor ties to a business (feed, payments,
  identity, email) is the buyer's own; the anchor bucket's account is
  handed over whole, its locks being permanent.
- Drafts for the owner, then counsel (items 24 and 25); not offers.

D-15.107, the owner confirms the price and terms sheet and the account
list (16 Dec 2026; owner: "Accept drafts as is").
- `docs/sale/terms-sheet-draft.md` stands as written in D-15.105: licence
  7,500 dollars setup, then 1,990 dollars a month before the evidence run
  and 2,490 after, 12 months minimum, no revenue share; outright sale
  60,000 dollars before the evidence run and 120,000 after, paid 30, 40
  and 30 percent; handover, acceptance, warranty and liability as there.
  Counsel writes it into the contracts (C3; data room items 23 and 25).
- `docs/sale/accounts.md` stands as written; the owner names each holder
  as the accounts are opened (B4).

D-15.108, the statement of title and the AI tools record (16 Dec 2026;
data room items 1 and 4).
- A statement of title for the owner to sign, drafted from
  `OWNERSHIP.md` in plain facts; counsel sets the form.
- `OWNERSHIP.md` records the owner's statement (13 Nov 2026) that no AI
  tool but Claude produced material, and summarises Anthropic's terms on
  output: consumer terms (8 Oct 2025) assign Anthropic's rights in
  Outputs, if any, subject to compliance; commercial terms say the
  customer owns its Outputs. Copyright in AI assisted work stays
  counsel's question.

D-15.109, trademark plan (16 Dec 2026; data room item 5).
- Knockout screen by web search found no "pipridge" mark; the official
  searches are the agent's.
- Word mark in classes 9 and 42, and 36 only if the buyer will trade
  under the name. National filings: Bangladesh is not in the Madrid
  system. United States (350 dollars a class; a US attorney is required
  for a foreign applicant), European Union, Bangladesh. What is sold is
  software, so 9 and 42 come first.

D-15.110, penetration test scope (16 Dec 2026; data room item 9).
- Grey box on a staging copy; OWASP ASVS 5.0 level 2 and the API Top
  10; money movement and access between roles first; retest and a
  closing letter required. Quotes from two or three firms.

D-15.111, brief for counsel and the tax adviser (16 Dec 2026; data room
items 24 and 26).
- Facts, questions and the public rules found: Bangladesh Bank's 22 Jul
  2026 circular for individual service exporters (no EXP form for
  nonphysical services; repatriation and reporting still apply;
  retention up to 50 percent for software); the ICT tax exemption to 30
  June 2027 on filing a return. The open point flagged: whether an
  outright sale of copyright and brand is a service export.

D-15.112, agreement outlines (16 Dec 2026; data room item 25).
- Heads of terms for a licence agreement and an asset sale agreement,
  each clause tied to the confirmed terms sheet; schedules listed.
  Counsel writes the agreements.

D-15.113, self-referral detection and a case holds commission (16 Dec
2026; D-14.15 and D-15.82 left it open: "self-referral detection by device
or payment wallet", outline M17; owner, D-14.7: take the most profitable
and sustainable option).
- Detector `self_referral` (policy `[detectors] self_referral`, on): a
  commission accrued and not taken back whose partner and referred
  customer are in one identity cluster (same verified identity, same
  payout wallet, trades placed together, or one portal device; D-14.27,
  D-15.114) raises a medium
  fraud alert on the partner, once per order, with the order, the
  referred customer, the amount and the cluster. The alert opens a case.
- A case not closed now holds the partner's commission as it holds
  payouts: no spend on a challenge (`commission_held`, 409), no cash out
  request, no approval, and an approved cash out is not sent until the
  case closes. Commission is still earned meanwhile. The partner page
  says the commission is held for review, without naming the alert.
- Staff take the commission back through the existing clawback (one
  proposes, another decides); nothing is taken back automatically.
- Why: the programme pays 10 percent on a first paid account, so an
  account opened by the partner for themself would buy at a 10 percent
  discount, and a payout wallet shared between them would cash it out.
  FTMO's affiliate rules (FAQ, read 16 Dec 2026) forbid registering or
  buying through one's own link and reject the commission on such
  orders; Prop Firm Match also excludes referrals the affiliate controls.
  It needs no new provider or record: the links exist.
- Not built: payer wallet links (hosted payment pages give none). Device
  links: D-15.114.

D-15.114, one portal device links two customers (16 Dec 2026; D-14.27
left device links open; owner, D-14.7).
- The sign in records of D-14.35 already hold each device as a hash.
  A device hash now says what it came from: 32 hex digits for the
  portal's own random device id, "ua" and 30 hex digits for a browser
  agent. Only the first can link customers: one browser version's agent
  is shared by millions.
- Identity clusters gain the reason `device` (migration 60): each of the
  two customers signed in on the same portal device in the last 30 days.
  The evidence is the first 8 characters of each shared hash. A new
  device link raises a medium fraud alert on both, as a wallet link does;
  the case holds payouts and commission (D-15.113) until staff decide.
- Why: one person running several customer records to pass more
  evaluations, to beat the allocation cap or to refer themself is the
  abuse the cluster exists to catch, and a shared device is the most
  common trace it leaves. It needs no provider and no new personal data:
  no IP address is kept.
- Limits: the id lives in the browser, so clearing it or using another
  browser avoids the link; two people sharing a home computer are linked
  and cleared by staff on the case. Payer wallet links stay open (hosted
  payment pages give none).

D-15.115, the request rate count shared in Valkey (16 Dec 2026; D-14.31
said to move it before scaling out; owner, D-14.7).
- Each order request is one INCR on `{customer schema}:rate:{account}:
  {trading day}` in Valkey, kept 2 days. Every API process shares the
  count, so the limit of 2,000 a trading day holds however many processes
  a buyer runs, and a restart or deploy no longer resets it to zero.
- Without Valkey the process count of D-14.31 is used (unit tests only).
  Valkey is already required: an order cannot reach the engine without
  it, so this adds no new way to fail.
- Why: a buyer scaling the API to more processes would otherwise multiply
  the limit by the number of processes, and each deploy would give every
  account a fresh allowance. Cost: one small key per active account a
  day.

D-15.116, request limits per client address (16 Dec 2026; build plan step
7, "Rate limits at Caddy and an order throttle per account"; the throttle
is D-14.31 and D-15.115; owner, D-14.7).
- Caddy's standard image has no rate limiter; one needs a plugin and a
  custom Caddy build to keep up to date. The limit is put in the API
  instead, counted in Valkey (one key per address and minute, kept 2
  minutes), so every API process shares it and no new image is needed.
- Every request from one address: 900 a minute (15 a second). The
  portal's most frequent poll is the live ticker, every 2 seconds (30 a
  minute), so many tabs or a household behind one address stay well
  inside it. Changes made without a sign-in
  (newsletter, contact, captcha posts, any write whose token failed): 30 a
  minute. Over either: 429 with Retry-After to the next minute. Both are
  settings (`PROPFIRM_EDGE_PER_MIN`, `PROPFIRM_EDGE_WRITE_PER_MIN`; 0 off).
- A write is counted after its answer, once it is known whether the
  sign-in held: a made-up Authorization header does not escape the limit.
- Not counted: payment and identity webhooks (signed, sent in bursts),
  `/health`, staff routes (the Office is reachable only from its allowed
  addresses, and an office shares one address), and calls without the
  proxy's header, which come from inside the platform's network (the demo
  seed, the load test).
- Sign-in is Keycloak's, which already locks an account after 10 failed
  attempts (`bruteForceProtected`).
- If Valkey cannot be reached, requests pass: the limiter never takes the
  API down. Valkey down already stops orders, and an alert fires.
- Why these numbers: high enough that no real trader meets them, low
  enough that one address cannot flood the API or fill the subscriber and
  contact records. A CDN in front can add its own limits; this one holds
  without it.

D-15.117, the release gate: a new revision replays the live journal first
(16 Dec 2026; build plan step 7, "Staging as a second compose profile; a
release is deployed only after staging replays the journal identically";
owner, D-14.7).
- `deploy/release.sh <revision>` replaces `git pull && deploy/install.sh`:
  a backup with the running code; the revision's engine image built under
  its own name (`pipridge-release`), so the running images stay as they
  are; its `python -m propfirm.service.release_check` against the live
  database; then, only when identical, the checkout and `install.sh`.
- The check copies the engine's journal (setup, records, ledger, stored
  prices and keys) into a scratch schema of the same database in one
  consistent snapshot, verifies the copy with the new code (hash chain and
  a full replay; `propfirm.service.verify`) and drops it, whatever the
  outcome (it holds licensed prices). The live journal is only read and
  the live engine keeps running. The copy takes the new code's table
  layout, so a journal migration in the release runs on the copy first.
- Refused, and nothing changes: a broken chain, a replay that differs, or
  a replay that is not possible after a licensed-price purge. Every run is
  logged in `backups/releases.log`.
- Read of "staging" taken, by cost: not a second full stack (a second
  database, sign-in server, feed and edge on the same server, or a second
  server's rent) but the part that proves what the line asks, a replay of
  the live journal by the code about to run it. The development profile
  (`docker compose --profile platform`) remains the place to try a
  release by hand. A buyer who wants a staging server can run
  `deploy/install.sh` on a second one; the gate needs nothing from it.
- Measured: the demo journal (318,535 records, 315,619 stored prices) was
  copied, verified and dropped in 85 s on a 2 vCPU sandbox: replay
  identical.
- Limits: the copy needs free disk about the journal's size for the minutes
  it exists; the check does not exercise the Office or the portal (their
  tests and the browser pass do, D-15.63).
  (Entry restored 18 Dec 2026: the merge of #277 dropped it.)

D-15.118, a scaling step moves the enforced loss limits (18 Dec 2026; hard
audit H1; D-14.8, D8).
- The daily loss limit, the maximum loss and the target are worked out
  from the starting balance when an account's rule state is made, and now
  again when a scaling step raises that balance. A Lite funded account
  (3 % daily, 6 % static maximum) of $100,000 scaled to $120,000 now has
  $3,600 of daily room and a floor of $112,800, as the portal, the trader
  API and the loss warnings already showed, not $3,000 and $114,000.
- The live view's limits and the next-reset floor read the same stored
  amounts, so what is shown and what is enforced cannot differ again.
- Why: before, a snapshot taken after a step rebuilt the limits from the
  new size while the running engine kept the old ones. The first day
  start after a restart then replayed differently and the engine stopped
  (fail-stop on replay divergence). D-14.8 already said the step adds to
  "the starting balance the loss limits use".
- Journals: nothing is live, so no journal holds a scaling step. A journal
  recorded before this change with a step in it would replay differently
  from its start; the release gate (replay of the live journal before a
  deploy) stops such a release instead of deploying it.

D-15.119, the payout baseline of a scaled account (18 Dec 2026; hard
audit H2; D-14.8, outline M18).
- The payout baseline B is the engine's starting balance: the first size
  plus every scaling step applied. It was the order's first size, which
  never changes, so on a scaled account the firm's added capital counted
  as profit.
- The trader is shown, staff approve and the engine debits the profit
  above the scaled balance only. Example: $5,000 scaled by $1,000 with
  $200 of profit shows $200 payable, not $1,200. The liability desk and
  the exposure check read the same figure, so they no longer count the
  added capital as owed.
- Why: before, every payout of a scaled account was refused by the
  engine after both approvals (the engine already measures profit above
  its starting balance), and the screens overstated what was owed. FTMO
  works the same way: a scaled balance is the new base; only profit above
  it is paid.

D-15.120, a refund or chargeback reaches every account of the order (18 Dec
2026; hard audit H3; D-14.22).
- A full refund and a chargeback end every active account bought on the
  order: the first, and a stage 2 or funded account opened on it after a
  pass. Before, only the order's first account was looked at; once the
  trader had passed it was no longer active, so the current account kept
  trading and could be paid. The refund or chargeback record lists every
  account ended.
- No later account of the order opens while it is refunded in full or a
  chargeback on it is open or lost:
  - a pass's next stage: held while a chargeback is open, failed
    (`order_refunded`, `order_charged_back`) once refunded in full or lost;
  - a funded onboarding: the same;
  - a first account or an Instant account not yet opened: held (the order
    stays paid, so the books and reconciliation keep it); a chargeback won
    releases it.
  An account that opens while a refund or chargeback is being decided is
  ended as soon as it opens.
- Payouts: an ended account is not active, so the payout checks refuse
  it and the engine refuses a debit already approved
  (`account_not_active`).
- Why: D-14.22 already says the order's account ends; FTMO ends the
  account on a chargeback. Money given back must not leave an account of
  the order able to earn a payout.

D-15.121, a chargeback's commission clawback needs a second person (18 Dec
2026; audit finding M18; owner, "Two people for clawback"; changes
D-14.22).
- D-14.22 took back the partner's commission at once when one admin
  recorded a chargeback. One admin could then enter a made-up chargeback
  and take a partner's commission with nobody else looking. Every other
  clawback already needs a second person (audit pass 3, D03).
- Now: recording the chargeback stays at once with one admin, with all its
  restrictions (the fraud case that holds payouts, the account ended,
  purchases refused). The commission clawback is proposed instead, by the
  admin who recorded it, and goes to the clawback queue
  (`/staff/referrals/clawbacks`). A different member of staff approves it
  (the commission is taken back) or rejects it.
- While a clawback of it is proposed and not decided, the commission is
  held: the partner's statement shows it as held, and it cannot be spent
  on a challenge or cashed out. This holds for clawbacks staff propose
  too. Rejected, it is available again (if past its holdback).
- A proposal already open (staff asked first) is kept as the one to decide;
  the chargeback adds no second one.
- A full refund still takes the commission back at once: the refund itself
  was approved by two people.
- A chargeback later won does not reject the proposal by itself; the
  second person rejects it. Lifting a restriction is never automatic
  (D-14.22).
- Why: the four-eyes rule on money moves (D03) with no gap, at no cost to
  the firm, since the commission is held while it waits. FTMO-consistent:
  the restriction on the trader is at once, the money decision has two
  people.

D-15.122, a purge boundary lets the engine start after the licensed-price
purge (18 Dec 2026; hard audit H4; CLAUDE.md data licensing; D-15.117).
- Before: the purge deleted every stored price and every snapshot. Start-up
  then replayed from the first record and stopped at the first price
  (prices unavailable): after cancelling Twelve Data the engine could
  never start again, and the release gate refused every release.
- Now the purge has two steps. First a `PurgeBoundary` input
  (`python -m propfirm.service.purge --boundary`, router and connectors
  stopped). The engine drops every value taken from a price (quotes,
  spread history, held updates, sequence numbers, last fresh times),
  freezes every symbol (`no_price`) until its next price, and journals
  that state with its digest. The state is kept in its own append-only
  table (`boundaries`), which the purge never deletes. Then `--licensed`:
  refused before anything is deleted unless a boundary follows the last
  stored price.
- Start-up resumes from the latest snapshot, checkpoint or boundary,
  checked against the digest in the hash chain. After a purge that is the
  boundary; a full replay from the setup still stops at the first purged
  price. The restore check and the release gate replay from the boundary
  (`identical from purge boundary <record>`).
- The boundary is refused while any account holds a position or a working
  order (`positions_open`, `orders_working`): their equity, stops and
  fills need a price, so the book must be flat. Sequence numbers restart,
  so the new source's first price (sequence 1) is taken, not dropped as a
  repeat.
- Owner decision (Naim, 18 Dec 2026): wait until flat. The boundary is
  refused until no account holds a position or a working order; there is
  no forced close-out or cancel at the boundary. It keeps every record and
  replay intact and never closes a trader's position on the firm's
  initiative.

D-15.125, the challenge fee is given back once (18 Dec 2026; audit finding
M3; changes D-14.22 and the fee refund with a payout).
- A product that refunds the fee with its n-th payout (1-Step, the 3rd)
  refunded the order's full price, whatever staff had refunded or a
  chargeback had taken back. A staff refund, in turn, did not count a fee
  already refunded with a payout. With D-15.120 (a full refund ends every
  account of the order) closing one path, a part refund followed by the
  payout, or the payout followed by a refund, still gave the fee back
  twice.
- Now: the fee refund with a payout is the price less approved refunds and
  chargebacks open or lost, never below 0.
- A staff refund counts every fee refund of the order's payouts from the
  payout's request on (one denied, cancelled or failed refunds nothing),
  so it can give back only what is left.
- A refund approved while a payout waits changes the payout's amount; the
  check before the debit then fails it, as for any change, and the trader
  asks again.
- Why: the fee is the firm's revenue; paying it back twice is a straight
  loss and an abuse path (refund, then payout). FTMO refunds the fee once,
  with the payout.

D-15.126, an order paid for whose account failed to open is a paid order
(18 Dec 2026; audit finding M4; changes D-14.16, D-14.21 and D-14.22).
- An order reaches failed only from paid: the customer paid, then the
  engine did not open the account. Such an order could not be refunded
  (refused as not paid), was never posted to the books and showed as not
  settled on the provider's statement.
- Now: an order with status failed and a payment time counts as paid for
  refunds and chargebacks, for the books (the sale and the reserve sweep)
  and for reconciliation (matched, and listed as missing when the
  statement leaves it out). One SQL predicate, `history.paid_sql`, is used
  by all three.
- Unchanged: partner commission and the sales reports still count only
  orders whose account opened or is still to open; staff refund a failed
  order in full in the usual way (two people).
- Why: the money was received; the books and the bank must agree, and the
  customer must be able to get it back. FTMO refunds a purchase whose
  account it cannot deliver.

D-15.135, the Office reuses only its own tab's sign-in (18 Dec 2026; audit
finding M14; tightens D-14.19).
- D-14.19 says the Office always asks for the password and second factor
  (prompt=login) so that no other Keycloak session is reused. But on each
  page load the Office asked Keycloak silently (prompt=none) for tokens,
  and any live session of the realm answered: an Office tab closed without
  signing out gave the next person at that computer the Office for up to
  Keycloak's 30 minute idle time, and a staff member's portal session
  could do the same.
- Now: when a sign-in made here with prompt=login (or a step-up, max_age=0)
  comes back, the Office records its Keycloak session id and sign-in time
  (`sid`, `auth_time`) in the tab's session storage. A silent result, or a
  user the sign-in library renewed by itself, is kept only when it is that
  same session and sign-in; anything else is dropped and the Office asks
  for the password. A new tab has no record and always asks. Signing out
  forgets the record. A sign-in without a session id is never reused.
- A separate staff realm (D-14.19's other option) would also close this;
  it is a Keycloak deployment change and stays the owner's choice. This
  fix needs no deployment change.
- Why: the second factor rule holds for every Office page load at no cost;
  a trader's or a colleague's open session never opens the Office.
  (Entry restored 18 Dec 2026: the merge of main into #288 dropped it.)



D-15.129, a journal with no anchors of its own is refused while the anchor
store holds another journal's (18 Dec 2026; audit finding M8; changes
D-15.100).
- Anchors are found by the journal's fingerprint, the hash of the setup
  stored in the same database they check. Whoever could replace the
  journal could also change the setup by one byte: the new journal then
  matched no anchor, and the start-up check (and `service.verify`) passed.
  The write-once bucket of D-15.100 did not help.
- Now: when the journal has no anchors, the check lists the journals the
  store holds anchors for (the file, and the bucket under its prefix). If
  any other journal is there, the start is refused. A new journal still
  starts with an empty store.
- Starting a new journal on purpose (a new setup, not a policy change,
  which arrives as an input) takes a new anchor file and bucket prefix:
  an operator step, outside the database.
- The anchor format and the audit chain's anchors (a constant chain id)
  are unchanged. Why: closes the gap at no cost and with no migration.

D-15.123, the staff API is not passed on by the public site (18 Dec 2026;
hard audit M1; changes D-15.116).
- Before: the public site's web server passed every `/api/*` path to the
  API, so `https://SITE_DOMAIN/api/staff/*` and `/api/admin/*` reached it
  from any address, outside the Office's address list (`OFFICE_ALLOW`).
  D-15.116 left staff routes out of the request limit on the ground that
  only the Office's addresses reach them, so an unsigned flood of them had
  no limit at all.
- Now the public site's web server (`web/Caddyfile`, profile `portal`)
  answers 404 for `/api/staff` and `/api/admin` and everything under them;
  the Office's (profile `office`) passes them on as before. CI starts both
  profiles and checks the answers.
- The request limit leaves out staff routes only for staff signed in (a
  whole office shares one address and polls). A staff request without a
  sign-in, of any method, counts against the limit for changes without a
  sign-in (30 a minute per address).
- Left for the owner (deployment files are his): `compose.prod.yaml` lets
  every address into the Office when `OFFICE_ALLOW` is not set
  (`0.0.0.0/0 ::/0`); the audit's fix makes it required in production. With
  it unset, the Office's address check does nothing, though staff still
  need a staff sign-in.
- Why: closes the route at no cost, with the change in the application's
  own web server rather than the deployment's edge.
  (Entry restored 18 Dec 2026: the merge of main into #283 dropped it.)

D-15.124, a refund's or chargeback's effects are recorded with it and
finished until done (18 Dec 2026; audit finding M2; changes D-14.22).
- The effects of a full refund (every account of the order ended, the
  commission taken back, the trader's email) and of a chargeback (the
  fraud alert, the accounts ended, the clawback proposed, the email) ran
  after the record was committed, with nothing to retry them. A timeout
  or database error in between left a refunded or charged back order with
  its account still trading, the commission kept or no alert.
- Now: the record carries `effects_pending`, set in the same transaction
  as the decision (every chargeback; a refund that returns the full
  price). The effects run straight after, as before; when they are all
  done the flag is cleared, and only then is the email written. A failure
  leaves the decision standing and the flag set, and the API's background
  round (every 10 seconds, with provisioning) finishes what is pending.
- Each effect is safe to repeat: an account already ended is left; a
  commission taken back or already proposed is not touched again; the
  fraud alert is raised once (its case is kept on the chargeback); the
  ended accounts are kept as soon as they end, so a later failure does
  not lose them. Clearing the flag is conditional, so two rounds at once
  write one email.
- A part refund has no effects beyond its email, so it is not marked.
- Why: a decision that is recorded but only half carried out is the worst
  case for a prop firm (a refunded trader still able to pass and be paid).
  Low cost: one column per table and one more step in an existing round.
  (Entry restored 18 Dec 2026: the merge of main into #284 dropped it.)

D-15.127, payouts are reconciled per provider, at what was sent (18 Dec
2026; audit finding M5; changes D-14.21).
- Payout lines were compared with the trader's amount, not what was sent
  (the trader's amount less the method's charge), so every payout with a
  charge showed amount_differs. A payout sent by hand was looked up by its
  internal reference (`<method>-<PO>`), which no wallet or exchange
  statement shows. Payouts were not filtered by provider, so one
  provider's statement listed every other provider's payouts as missing.
- Now: a payout belongs to the provider that sent it, as its rail named
  itself when sending (a method sent by hand is its own provider, named by
  its method id). Its line is matched by its provider reference or, for a
  payout sent by hand, by the transaction recorded for it, and compared at
  what was sent. Missing payouts are those this provider sent and paid in
  the period, shown with the transaction recorded and the amount sent.
- Why: the money out check of D-14.21 has to work on the first statement,
  at no cost; the transaction id is what every wallet and exchange
  statement carries.
  (Entry restored 18 Dec 2026: the merge of main into #287 dropped it.)

D-15.128, every realized result is in the account's daily figures
(18 Dec 2026; audit finding M6).
- The daily figures (`day_pnl`: realized profit net of commission and
  swaps, per trading day) feed the best day meter, the consistency check
  at payout and the trader's daily results. Three close-outs skipped them:
  the breach close-out, the news breach close-out and a close made before
  a market break that falls inside a day reset. A breached account showed
  no loss for its last day; an account reinstated after a bad price
  showed more profit than it made, which favoured the trader at payout.
- Now: those closes are recorded like every other close (void and expiry
  already were), on the day they happen. The days sum to what the balance
  moved.
- Replay recomputes the figures from the journal, so an account replayed
  from the start is corrected. A checkpoint stored before this change
  keeps the old figures until the account is replayed past it.
- Why: accuracy of the payout checks over a bug that favoured the trader;
  no cost; FTMO-consistent (their consistency and best day rules count
  every closed result).
  (Entry restored 18 Dec 2026: the merge of main into #289 dropped it.)

D-15.130, the engine's input stream keeps only what is not yet journaled
(18 Dec 2026; audit finding M9).
- Every input (prices, orders, the clock) is appended to one Valkey
  stream. Only the licensed-price purge trimmed it, so it grew without
  bound (the audit estimates 0.4 GB a day on a 4 GB host) and held a
  second copy of licensed prices.
- Now: after each acknowledgement the engine's reader trims the stream
  below the oldest entry any consumer group still needs (its oldest
  pending entry, else the first it has not read). Pending entries are
  kept, so a restart still receives them; the journal stays the record.
- Left to the owner (deployment files, not changed here): `maxmemory` with
  `noeviction` for Valkey and an alert on its memory use.
- Why: no cost, no data loss, and the licensed copy in Valkey now lasts
  only until the engine has journaled it.
  (Entry restored 19 Dec 2026: the merge of main into #291 dropped it.)

D-15.131, an unreadable anchor store is reported, not a lasting break
(18 Dec 2026; audit finding M10; changes D-15.100 as built).
- One read error from the audit anchor store (a bucket timeout) was
  stored as a chain break, and nothing cleared it: until a restart the
  auditor checked no new record, anchored nothing, shipped nothing new to
  the SIEM and reported the chain broken every pass. D-15.100 says an
  anchor outage never stops the trail.
- Now: an unreadable store is reported for that pass only, in a new
  `anchor_error` field of the auditor's status (shown in the Office's
  audit page as a warning). The chain-checked records are still trusted
  and shipped; nothing is anchored in a pass whose anchors were not read;
  the next pass that reads the store checks the latest anchor again.
- Unchanged: a corrupt store (content no anchor writer writes), a record
  that differs from its anchor and a rollback are still breaks.
- Why: keeps the trail and the SIEM going through an outage at no cost,
  without trusting an unchecked log for new anchors.
- Also audit L7: a failed anchor write is reported the same way. The
  auditor caught only `OSError` on publish; the bucket store raises
  `AnchorError`, which stopped the auditor and crash looped it. The next
  pass writes the anchor again.
  (Entry restored 19 Dec 2026: the merge of main into #292 dropped it.)

D-15.132, the purge also drops a release check's leftover copy (18 Dec
2026; audit finding M11, the code part; CLAUDE.md data licensing).
- The release check (D-15.117) copies the journal, licensed prices
  included, into a scratch schema and drops it when done. A check that was
  killed left the copy, and the purge did not look at it: licensed prices
  outlived the purge.
- Now: the purge drops that copy as its last step and reports whether one
  was there (`release_check_copy`).
- Left to the owner (deployment files, not changed here; the audit's
  numbers): local dumps are deleted after 30 days of age (live 31 to 32
  days), and pgBackRest keeps prices until the purge day plus 28 days of
  WAL. Either bound retention below the licence limit less the purge
  delay, or after the purge take a new full backup and expire the older
  ones, and delete local dumps older than the purge.
- Why: no cost; the one copy the code made is now covered by the purge.

D-15.133, request bodies are capped in the API (18 Dec 2026; audit
finding M12, the code part).
- Nothing limited a request's size, and the payment and identity webhooks
  read the whole body before checking its signature; they are also exempt
  from the address limit. One unauthenticated request of several gigabytes
  could exhaust the single API process, which also takes orders.
- Now: the API's outermost middleware refuses with 413 a body over its
  cap, at once when Content-Length says so, otherwise as soon as the bytes
  received pass it. Caps: 1 MiB on `/webhooks/` (providers send small JSON
  documents), 25 MB elsewhere (the largest body is a support ticket with
  three 4 MiB files in base64, about 17 MB).
- Left to the owner (deployment file, not changed here): the same caps in
  the edge proxy (`request_body max_size` in deploy/Caddyfile), so such a
  request never reaches the API.
- Why: no cost; no legitimate body comes near either cap.

D-15.134, open account streams per sign-in are capped (18 Dec 2026; audit
finding M13).
- An account stream lives up to 300 s and reads Valkey twice a second.
  Only the 900 a minute address limit bounded how many one login could
  hold open, so one trial account could open thousands and slow everyone's
  orders.
- Now: each `/accounts/{id}/stream` takes a slot for its login before it
  starts and gives it back when it ends (client gone, or `end` sent). At
  most `PROPFIRM_STREAMS_PER_LOGIN` (default 5) at once; the next is
  answered 429 `too_many_streams`. 0 turns the cap off.
- The slots are a Valkey sorted set per login, shared by every API process.
  A slot lapses 30 s after its stream's own end, so a process that dies
  without giving its slots back frees them by itself. Two streams racing
  for the last slot cannot both keep it.
- If Valkey cannot be reached the stream starts, as with the edge limit
  (D-15.116): the cap never takes the API down.
- Why 5: a trader with the portal open in a few tabs, or on a phone and a
  computer, stays well inside it; the cost of a stream is bounded per
  login at no cost to normal use. Lowest cost, no new service.

D-15.136, anonymous refusals are summarised in the audit trail (18 Dec
2026; audit finding M17).
- Every 401 and 403 was its own audit record, appended under the chain's
  one head row lock, and `/staff/` routes are not counted by the edge
  limit (D-15.116). A client with no token could append records without
  limit and make every audited request wait behind them.
- Now: a refusal with no signed-in login is recorded in full the first time
  in a minute for the same address, request (method and route) and status.
  The rest of that minute are counted, and one record
  `audit.anonymous_refusals` (target: the request, the count and the
  minute's start) is written with the next audited request after the
  minute ends. A signed-in login's refusals stay one record each, as
  before.
- Counts are kept in each API process (at most 10,000 keys a minute;
  beyond that new addresses count under "*"), so the number of records a
  minute is bounded whatever the traffic. A summary waits for the next
  audited request; a process stopped before then loses that minute's
  count, never a signed-in refusal.
- Not changed here: `/staff/` stays out of the edge limit. That exemption
  was for an office sharing one address; once M1 (the Office routes kept
  off the public site, PR #283) is merged, dropping it is a one-line
  follow-up.
- Why: the audit trail keeps who was refused and from where, at a bounded
  cost, with no new service.

D-15.137, sign-in keys and staff roles (18 Dec 2026; audit findings L14,
L21, L22).
- L14: the API kept the realm's signing keys until it restarted, so a key
  removed from Keycloak (a leaked key withdrawn) kept working. Now the key
  cache is fetched again once it is 5 minutes old; a key no longer
  published is refused from then on. If that fetch fails, the cached keys
  stand, so an outage of the sign-in server signs nobody out.
- L21: one 30 second throttle covered every unknown key id, so tokens with
  made-up key ids could hold back a newly rotated real key for up to 30 s.
  Now each unknown key id has its own 30 s backoff, and fetches as a whole
  are at most one a second, which still bounds the load on Keycloak.
- L22: `STAFF_LEGACY_ROLES` (Keycloak `staff` and `admin` roles count as
  staff access when a login has no directory record) defaulted to on;
  only compose.prod.yaml turned it off. Now it is off unless set, and on
  by default only with `PROPFIRM_SANDBOX=1`, so the development logins
  still open the Office before the demo seed. Production already set it
  off; nothing changes there.
- Why: closes the gaps at no running cost and with no deployment change.

D-15.138, staff money steps: own records, one reference, ids hidden (18
Dec 2026; audit findings L4, L15, L16).
- L4: a manual transfer or a bank receipt could be recorded or decided by
  the customer it pays (a staff member with their own trading account),
  and so could a bad price correction of their own account. Now refused:
  `own_payout`, `own_order`, `own_account` (403), as payouts and cases
  already were. One transaction reference proves one payout, and one bank
  reference pays one order (compared without case or surrounding spaces;
  a rejected receipt frees its reference): `tx_ref_used`,
  `reference_used` (409). Checked under a lock on the reference, so two
  staff recording the same one at once cannot both pass.
- L15: approving a payout and confirming a case read the record before the
  permission check, so any signed-in user could tell which ids exist
  (404 against 403). Now whoever may not approve or confirm at all gets
  403 before anything is read.
- L16: the e-signature record kept the proxy's address, not the signer's.
  It now keeps the client address the trusted proxy reported, as the
  audit trail and captcha do.
- Why: closes the gaps in the four-eyes rule and the evidence trail at no
  cost.

D-15.139, engine and rule set checks from the audit's low findings L1, L2,
L3, L6, L24 and L27 (18 Dec 2026).
- L6: the policy refused one approver only with `pass_authorise`; with
  `approval = "count"` it took 1. Now `approvals_required` is at least 2 in
  every mode. The shipped policy already has 2. Why: the four-eyes rule on
  payouts holds whatever the setting.
- L2: the live view, statements and trader API read consistency over every
  day; the payout check reads only the days since the last payout (the
  payout day less what it made before it, D06). The supervisor's
  `consistency_ok` now reads the same period. Display only; no rule
  outcome changes.
- L3: cancellations made by a rule (market break, news window, account
  lock, close only, position closed, a pending order refused at its
  trigger) now carry the trading settings version (`config_version`) that
  made them, like rejections. The field is added after records existed, so
  older records keep their text and hash and read as None; a trader's own
  cancel keeps None.
- L24: a risk cut above 0 percent that rounded a lot cap down to 0 refused
  every opening order as `risk_limit`, a halt that read as a limit. Now a
  cut keeps at least one step (0.01 lot); only 0 percent means close only.
  Caps depend on the account size, so a cut cannot be checked at load.
  Why: the desk's cut stays a limit, as configured; a full stop is the
  explicit 0.
- L27: a closure time, a daily break minute or a Sunday window minute that
  New York skips when the clocks go forward in March became another
  instant. The policy now refuses such a time (closures by a round trip
  through UTC; schedules against the skipped minutes of the pinned
  tzdata). The shipped hours are unaffected.
- L1: a bad-price correction did not enter the day results (`day_pnl`),
  so a loss it reversed still counted in the best day rule and the payout
  check. Owner decision (18 Dec 2026, "Count it in that day"): the
  correction now counts in the result of the bad price's own trading day,
  for a price of today and of an earlier day alike (D-14.4: it undoes that
  day's result). The day's base and the trailing floor work as before.

D-15.140, journal checks from the audit's low findings L9, L12 and L26
(18 Dec 2026).
- L9: a stream entry with an id at or before the journal head was taken
  as already journaled, acked and dropped. After Valkey lost its stream
  and came back with its clock behind, a new input could be dropped in
  silence, and the gateway could find an older record by the same id.
  Now an entry at or before the head is acked only when the journal holds
  a record from it (a redelivery after a restart); any other stops the
  engine, with the entry left pending. On every start the engine moves the
  stream's last id up to the journal head, so new entries come after it.
  An entry reusing the exact id of a journaled one before the engine
  restarts is still read as journaled: Valkey ids carry no content.
- L12: nothing re-read the journal while the engine ran. Now the engine
  re-reads its hash chain and anchors every `PROPFIRM_VERIFY_HOURS` (24;
  0 turns it off) on a read-only connection beside the writer, logs a
  failure and sets the gauge `propfirm_engine_chain_ok` (1 passed, 0
  failed) and `propfirm_engine_chain_checked_timestamp_seconds`. Trading
  goes on. An alert rule on the gauge belongs in the monitoring files,
  which this change does not touch (deployment, the owner's).
- L26: the journal store's note promised versioned migrations with the
  first change, but columns were added with `ADD COLUMN IF NOT EXISTS`.
  The note now says how the schema changes (idempotent additions), and a
  `schema_version` row holds the version it was brought to
  (`SCHEMA_VERSION` = 1). An engine older than the stored version refuses
  to start. Why: no migration tool for a schema that only grows, and an
  old engine can no longer write to a newer schema.

D-15.141, customer side Lows: commission fee refunds, chargebacks, site
figures, sandbox, re-key, Didit repeats, JPEG walk, test gaps
(18 Dec 2026; audit findings L5, L23, L25, L28, L29, L30, L34, L35; L17
recorded, not changed).
- L5: the 1-Step fee refund of an order paid with partner commission was
  paid as USDT with the payout, a way round D-15.59 (cash out off). Now
  the payout eligibility carries it as `commission_refund_cents`, not in
  the trader amount; once the payout is debited it counts as returned to
  the partner's commission (as an approved refund does), and the books
  post it from fee refunds to commissions payable. Cash-paid orders are
  unchanged.
- L23: a chargeback on an order paid with commission is refused
  (`commission_paid`): no card or processor paid it, and the books posted
  it against cash that never came in.
- L25: the website's first stage figures (`first_target`,
  `first_daily_loss`, `first_max_loss`) come from one product, the
  cheapest with an evaluation stage (first listed on a tie), named by the
  new `{entry_product}` token; before, from whichever product was listed
  first. `min_price`, `min_size` and `max_size` stay catalogue figures.
  With the shipped products the figures now read Classic's (10 %, 4 %,
  8 %) instead of Lite's 6 % target.
- L28: PROPFIRM_SANDBOX=1 is refused at start when the public URL, OIDC
  issuer, JWKS URL or staff sign-in URL is not a development host
  (loopback, a one label compose name, or a reserved test name). The demo
  seed reads the same check.
- L29: the re-key command takes `--by` as an owner's Office login id
  listed in STAFF_OWNERS, records the change under it, and marks the
  reason "owner named at the host shell, not signed in". A real sign-in
  from the host is not built: the host shell already holds the keys.
- L30: a valid Didit notice seen again within the 5 minute window is
  answered 200 and dropped, not read from Didit again. A notice whose read
  failed (503) may come again. Kept per API process.
- L35: website JPEGs are walked to the end: anything after the end of the
  image, a second frame header or a marker other than tables, restart
  interval or the next scan between scans is refused; EXIF and comments
  between scans are dropped.
- L34: tests added for the shipped staff screening switch, four payout
  requests at once (one payout), the market break's exact 2 hour edge,
  the feed alert's urgency and close reason, the shipped site figures as
  literals; the admin system page now reports a journal head it cannot
  read as unavailable instead of failing. The engine's duplicate payout
  refusal was already tested (tests/test_payout_flow.py).
- L17 (NOWPayments: the check compares the echoed price, not
  `actually_paid` or `pay_currency`) is recorded, not changed: what the
  provider sends for partial and over payments is not confirmed, and a
  wrong guess would refuse valid payments. To settle with the provider's
  sandbox before the first live payment.
- Why: each closes a confirmed gap at no cost; L5 keeps the cash out rule
  Naim chose (D-15.59) without taking the refund from the trader.
- Calls under Naim's rule of 18 Dec 2026 (where earlier decisions conflict,
  take the most sustainable and profitable path that follows market
  practice), listed for him to overrule:
  - L5: D-14.22 (the fee goes back with the 3rd payout) against D-15.59
    (commission cash out off). Taken: the refund goes back in the form the
    fee was paid, so the trader still gets it and no commission leaves as
    cash. No cash cost to the firm.
  - L25: no decision said which product the site's first stage figures
    come from. Taken: the cheapest product with an evaluation stage, so the
    figures come from one plan a visitor can buy, never mixed.

D-15.142, portal and Office page Lows: landing records, partner amounts,
newsletter links, push on sign out, translated rules text, downloads,
status colours (18 Dec 2026; audit findings L18, L19, L20, L31, L32, L33).
- L18: a page with no link tags and no outside referrer kept an empty
  landing record, and the first landing of a session wins, so a tagged
  page later in the same session lost its campaign. Now an empty landing
  is never kept.
- L19: the partner cash out field dropped every comma, so "75,50" read as
  $7,550. Now a comma is taken only as a thousands separator in groups of
  three; anything else is refused as not an amount.
- L20: the newsletter's confirm and unsubscribe pages acted on opening,
  so a mail scanner that opens links confirmed or unsubscribed for the
  reader. Now each page sends nothing until the reader presses its button.
  Sign out, in the portal and the Office, now drops this browser's push
  subscription and tells the API to forget its address, so a shared
  computer shows nothing of the account after sign out; the browser's
  "Not now" choice is left alone, so signing in again turns alerts back
  on as before (D-15.43). Sign out never waits more than 2 seconds for it.
- L31: the loss kind, the maximum loss floor sentence, the consistency
  line, the two trading day paragraphs on the Rules page and the sign in
  error messages were outside t(). Now each is a whole translatable text
  (one per loss kind and floor setting, so a translator sees the sentence
  as the trader reads it), and a failed account load shows one translated
  sentence instead of the raw error.
- L32: the four Office downloads (ticket files, transactions, income
  statement, subscribers) now share one helper that puts the link in the
  page, clicks it, takes it out and lets the file go a minute later. A
  fourth ticket attachment is no longer dropped silently: the page names
  the files left out. The weekly browser test stays on Chromium (adding
  browsers is a CI cost choice, not made here).
- L33: the status colour test (AC29) now reads every .ts and .tsx file of
  the Office whole, sub folders included, and finds each Chip element
  however it is wrapped. No screen breaks the rule today.
- Why: each closes a confirmed gap at no cost; none changes a rule a
  trader is measured by.

D-15.143, the SEO and AI search engine: where it is built and its core, M0
(19 Dec 2026; blueprint v1, Prop Firm project, "pipridge SEO and AI search
engine: blueprint v1").
- Naim asked to build the blueprint module by module, one draft PR each.
  This is the first: M0, the core every other module runs on (job runner
  with leases, retries and a dead letter state, quota ledger with monthly
  spend caps, a circuit breaker per provider, run log, metrics, secrets
  and configuration). Spec: `docs/modules/M0.md`. Nothing runs yet: M0
  registers no job, and no Compose service starts it (deployment is a
  later, separate step).
- Calls under Naim's rule of 18 Dec 2026 (where earlier decisions conflict,
  take the most sustainable and profitable path that follows market
  practice), listed for him to overrule:
  - Repository: the blueprint says a new repository, `pipridge-seo-engine`.
    Taken: this repository, as its own package (`propfirm.seo_engine`), its
    own schema (`seo`) and its own process. One repository keeps one CI,
    one set of checks (ruff, mypy strict, pytest, coverage floor), one
    licence and one handover for a buyer, and reuses the migration and
    deletion-guard helpers. The blueprint's isolation still holds: a test
    fails if the package imports anything from the trading, journal,
    ledger, customer, staff, settings or API packages.
  - Python: the blueprint says 3.12 or latest. Taken: the repository's pin
    (3.15), one version for the whole platform.
  - Scheduler: the blueprint names APScheduler. Taken: a small schedule
    of UTC slots in the engine itself (hourly, daily, weekly, monthly) over
    the PostgreSQL job table the blueprint already asks for. Same behaviour,
    one dependency fewer, nothing to licence or patch.
  - Vendor spend: the blueprint stores money as integer micro dollars;
    CLAUDE.md says money is integer cents. A SERP check costs $0.0006, so
    cents cannot meter it without rounding every call up 16 times over.
    Taken: vendor spend is metered in integer micro dollars, a meter of
    what the engine spent at a vendor and never a ledger amount; caps are
    set in cents and converted exactly; display rounds up by one named,
    tested function.
  - Module specs: the blueprint asks for the owner's approval of each
    module's spec before code. Taken: the spec ships in the same draft PR
    as the code, so Naim's merge approves both and no extra stop is
    needed.
- Prerequisite WP12 (public pages readable with scripts off): met in code
  by review D10 and rule AC11 (the API writes each public page's head and
  text into the page before any script runs; `propfirm.seo`). Checking it
  on the live domain is part of phase P0, with the accounts.
- Phase P0 is Naim's (operator accounts, kept by the operator): Search
  Console and Bing Webmaster Tools verified, an IndexNow key, a PageSpeed
  Insights API key, Ahrefs Free, DataForSEO with the $50 minimum top up,
  a DeepSeek key.
- Why: the cheapest base that keeps every later module inside its quota,
  its spend cap and the two person rule, at no running cost.

D-15.144, SEO engine M1: the inventory of public URLs (19 Dec 2026;
blueprint v1, module M1).
- The second module Naim asked for, after M0 (D-15.143, merged in #307).
  Hourly, the engine reads the site's sitemap and each page it lists, one
  request a second, and keeps every public URL with its type, HTTP status,
  title and when its text last changed. Changes are append-only events
  (added, changed, status, removed, returned); `seo.pages` is their cache.
  Spec: `docs/modules/M1.md`.
- Calls under Naim's rule of 18 Dec 2026, listed for him to overrule:
  - Source: the blueprint reads the sitemap and the website content
    manager API. Taken: the sitemap and the pages themselves, over HTTP,
    as a crawler does. The engine stays out of the platform's database
    (its isolation rule), and it sees what search engines see.
  - What counts as a change: the page's title and its prerendered text,
    not the whole HTML, so a new script file name is not a change.
  - Types are taken from the path (home, product, rule, trust, about, tool,
    legal, other); the blueprint's product link per page waits for product
    pages, which the site does not have yet.
- Off until `SEO_SITE_URL` is set; nothing runs until a Compose service
  starts the engine (a later, separate step).
- Why: free (own site only), and the list every later module joins on.

D-15.146, a gauge for the audit trail's chain (19 Dec 2026; audit finding
L8, owner to-do section 7).
- L8: the auditor stored a break in `audit_status` and sent an alert to
  its sinks, but exported no metric, so Prometheus could not alert on a
  broken staff audit trail the way it can on the journal
  (`propfirm_engine_chain_ok`, D-15.140). Now the auditor service sets,
  after every pass: `propfirm_audit_chain_ok` (1 intact, 0 broken),
  `propfirm_audit_checked_timestamp_seconds` (when the pass ended),
  `propfirm_audit_verified_seq`, `propfirm_audit_anchored_seq` and
  `propfirm_audit_anchor_error` (1 when the anchor store could not be read
  that pass, which is not a break, D-15.131). Prometheus already scrapes
  the auditor (`deploy/monitoring/prometheus.yml`, job `auditor`).
- The alert rules stay in `deploy/monitoring/alerts.yml`, a deployment file
  and the owner's (S4); owner to-do S4 now names the expressions. The
  timestamp gauge lets a rule also catch an auditor that stopped passing.
- Why: the same pattern as the journal's gauge, at no cost; Prometheus and
  Alertmanager are already running.

D-15.147, PNG app icons and a favicon for the portal and the Office (19
Dec 2026; the gap D-15.50 left open).
- Before: both apps offered only the SVG app icon (D-15.42), so browsers
  without SVG icons, tools that ask for `/favicon.ico`, and the home
  screen of Apple phones (which takes only a PNG `apple-touch-icon`) fell
  back to a blank or screenshot icon.
- Now each app's `public/` also holds `favicon.ico` (16, 32 and 48
  pixels), `brand/icon-192.png` and `brand/icon-512.png` (listed in the
  web app manifest beside the SVG) and `apple-touch-icon.png` at the root
  (180 pixels, on the icon's dark colour with no transparent corners,
  since the phone shows transparency as black and rounds the corners
  itself). `index.html` links the ICO and the SVG. Apple phones fetch
  `/apple-touch-icon.png` from the root without a link, so the portal's
  pages stay free of the vendor's name (its design clearance test, D44).
- Taken without asking (Naim's rule, market practice): the common set of
  the major sites and of the usual favicon guidance (ICO, SVG, a 180 pixel
  Apple icon, 192 and 512 pixel manifest icons). No separate maskable
  icon: Android then shows the icon whole on a white tile instead of
  filling its shape; one can be added when a designer makes a version with
  a safe zone.
- The SVG stays the source. `scripts/png_icons.py` makes every PNG and the
  ICO from it (`uv run --no-project --with resvg-py python
  scripts/png_icons.py`); `tests/test_png_icons.py` fails when the SVG
  changes without the PNGs being made again, and checks sizes, the Apple
  icon's opaque corner and the links.
- Why: a few kilobytes of static files, no cost, and a proper icon on the
  phones traders add the portal to for its notices (AC12).

D-15.149, Office forms to add staff, change a level and move staff (owner,
19 Dec 2026: "Yes, build the forms", after asking whether staff can be
created, promoted or demoted).
- Before: the API could add a member (`POST /staff/members`), ask for a new
  tier or section level (`POST /staff/grants`) and move a member
  (`POST /staff/members/{sid}/move`), but the Office had no form for any
  of them; only approving, denying, cancelling and revoking were on screen.
- Now, for an employee with `staff.manage` (T3 and above): "Add staff" on
  the Staff list (Keycloak user id, name, kind, a section and its level,
  an optional firm-wide tier for staff, team, lead, a mentor and last day
  for an apprentice, a sponsor and last day for a contractor, reason), and
  on an active member "Change level" (a level in one section, or the
  firm-wide tier, higher or lower) and "Move" (team, lead). Each form sends
  the API's own request, so every existing rule holds unchanged: the person
  who asks never approves, an admin approves levels and tiers, two owners
  an admin's or owner's tier, an owner a section outside the member's own,
  and a move to another section needs an admin. A new level replaces the
  one in force once approved; ending one without a replacement stays
  Revoke. The forms offer only the levels a kind may hold (an apprentice
  T0, a contractor T1 to T2), and the team defaults to the chosen section.
- Taken without asking (Naim's rule, market practice): the Keycloak login
  is still made by hand in Keycloak and its user id pasted in; creating
  logins from the Office would give the API a Keycloak service account that
  can create users, a wider right than today's disable-only account
  (`staff/cutoff.py`). Staff numbers are small, so the manual step costs
  little and keeps the identity server's admin rights out of the platform.
- Why: the directory's rules and four-eyes approvals were built but could
  only be used through the API; the forms make them usable at no cost.

D-15.148, a partner's own identity check for commission cash out (19 Dec
2026; closes the open point of D-15.59).
- Before: cash out needs an approved identity check (Tier 2), and the only
  way to one was funded onboarding, so a partner who never reached a funded
  account could not cash out at all.
- Now the partner area offers "Start identity check" in the cash out card
  (`POST /me/identity/verification`, `GET /me/identity`): a session with
  the same provider (Didit) and the same webhook and poll as onboarding,
  with no onboarding behind it. One session open at a time (the same link
  again), at most 3 sessions that ended (as `MAX_KYC_ATTEMPTS` in
  onboarding), then support decides. Each such KYC case is also listed in
  `partner_kyc` (migration 62, append-only).
- Taken without asking (Naim's rule, market practice: FTMO and other firms
  verify an affiliate with the same identity provider before the first
  commission payout, and pay only the verified account holder): a partner
  check counts for cash out only when the verified person is the customer
  on record. That is the same name and date of birth as the profile (names
  compared as onboarding compares them), the minimum age on the verified
  date of birth (read on the day verified, so replays agree), and a
  document country neither gated (when country gating is on) nor refused
  by the partner program (`[referrals] refused_countries`). A check that
  does not match does not count, the partner is told so, and staff get an
  alert (`partner_identity_mismatch`, fraud, medium); an identity that
  matches another customer's gets the `duplicate_identity` alert, as in
  onboarding. An open case holds the commission until staff close it
  (D-15.113). There is no employee override here: a profile that needs a
  correction is corrected by support, after which the same check counts.
- A check from funded onboarding still counts as before (onboarding ran its
  own checks and review). A partner check approved first is reused by a
  later funded onboarding, which then runs its checks on it.
- Sanctions screening, the wallet's cooling-off period and the two-person
  decision stay with the cash out itself (D-15.59).
- Cash out stays off (`[referrals] cashout = false`). It needs the USDT
  payouts (owner to-do O9) and Didit (O10); then `cashout = true` in
  `config/policy.toml`. Without an identity provider the route answers
  503 and only onboarding checks count.
- Why: it makes the cash out FTMO pays its affiliates possible without
  adding a provider (Didit is already paid per check), and it keeps the
  referral program from paying commission out to someone other than the
  verified partner.

D-15.150, SEO engine M5: Search Console and Bing search data (19 Dec 2026;
blueprint v1, module M5).
- The third module Naim asked for ("do next", 19 Dec), after M0 (D-15.143)
  and M1 (D-15.144). Daily, the engine fetches clicks, impressions and
  average position from Google Search Console (by date, query, page,
  country and device; the last 10 days, plus 31 days of history a run until
  16 months are stored) and from Bing Webmaster Tools (query and page
  statistics). Spec: `docs/modules/M5.md`. Account steps: owner to-do O17
  and O18. Each job is off until its account is set.
- Calls under Naim's rule of 18 Dec 2026, listed for him to overrule:
  - Google sign in without Google's client library: a service account JWT
    signed with pyjwt (already a dependency) and exchanged at Google's
    token address. One dependency fewer; the token address is fixed in the
    code, not read from the key file.
  - Positions are stored as integer thousandths, rounded half up from the
    decimal the source wrote (CLAUDE.md: no floats, explicit rounding).
  - Rows are replaced in place when the source revises a day, so a repeated
    run doubles nothing; rows are never deleted (rule AC27).
  - Raw API answers are not kept for 90 days as the blueprint says: rule
    AC27 forbids deleting records, so a 90 day store would grow forever.
    The parsed rows are kept, and Search Console can be fetched again for
    16 months.
  - The AI report imports (Search Console's generative AI report, Bing's
    AI Performance report) wait: their export formats are not confirmed,
    and there is no Office upload screen yet.
- Why: the free first party data the blueprint ranks first; no paid source.

D-15.151, the training gate's Office screen and the Graduate button (19 Dec
2026; gap G1 of the 19 Dec gap hunt, a launch blocker).
- Before: `training_gate = true`, so approving a section level of T1 or
  above, or graduating an apprentice, needs that section's course passed in
  the last 12 months. The API to record a pass (`POST
  /staff/members/{sid}/training`) and to graduate (`POST
  /staff/members/{sid}/graduate`) existed, but the Office had no screen for
  either, so every level asked for through the D-15.149 forms ended in a
  409 "training" and a recommended apprentice could not graduate.
- Now `GET /staff/members/{sid}` also returns `training_gate` and
  `training`: every section's course (from `config/staff/courses.toml`)
  with whether a level or role there is held or waits for approval, the
  pass in force, until when, and who assessed it; a pass lapsing within 30
  days shows as expiring (the same 30 days as the to-do list). The Office
  member page shows it as a Training table, held and asked-for sections
  first, with Record a pass on each row (the note says what was assessed).
  The API's rules are unchanged: the assessor is T2 or above in that
  section or an admin, never the trainee, and the member is active.
- On an apprentice the mentor has recommended, an admin sees Graduate: the
  new Keycloak login id (made by hand first, as for Add staff, D-15.149),
  an optional work email and a reason. It is an approval, so the form asks
  for the second factor again when the API wants it; the shared form dialog
  now offers that, as the action buttons already did. Recommend for
  graduation is no longer shown once recommended.
- Taken without asking (Naim's rule, market practice): no change to the
  gate itself. Courses stay required and recorded by a named assessor,
  which is what regulated firms do for staff competence (annual refresh);
  turning the gate off would have unblocked the forms at no cost but
  removed the control. A T2 assessor below lead cannot open the staff
  directory, so in the Office passes are recorded by leads (T3) and
  admins; a T2 can still record one through the API.
- Why: the staff forms from #309 could not finish without it, so no one
  could be given access in a section through the Office.

D-15.152, SEO engine M2: the page audit and the 15 minute watch (19 Dec
2026; blueprint v1, module M2).
- The fourth module of the blueprint Naim asked to build, after M0, M1 and
  M5 (D-15.143, D-15.144, D-15.150). A daily audit reads robots.txt, the
  sitemap, every page of the inventory and the internal links they point
  to, as a search engine does without scripts, and keeps findings by rule
  and severity as append-only events. A watch every 15 minutes checks
  robots.txt, the sitemap and the home page for the failures that take the
  site out of search. Spec and the 24 rules: `docs/modules/M2.md`.
- Calls under Naim's rule of 18 Dec 2026, listed for him to overrule:
  - The blueprint wants Critical alerts within 15 minutes but schedules
    the crawl daily. Taken: a separate light watch every 15 minutes (three
    requests), the full crawl daily.
  - Pages are read with the standard library's HTML parser, not advertools
    (Scrapy) as the blueprint suggests: at this site's size one parser and
    no new dependency do the same job, and nothing on the page is run.
  - robots.txt: a 5xx answer counts as every page blocked, as Google treats
    it; a 404 as everything allowed.
  - Alerts go to the log and a Prometheus counter and gauge for now; the
    engine imports no Office code (its isolation rule), so delivery to the
    Office and a staff channel comes with a later module.
- Off until `SEO_SITE_URL` is set. Free: only the own site is fetched.

D-15.153, funded contracts that wait for the firm name and governing law say
so (19 Dec 2026; gap G2 of the 19 Dec gap hunt, a launch blocker).
- Before: `[contract] firm_name` and `governing_law` ship empty, and
  outside the sandbox no funded contract is issued until both are set
  (outline M18, C14, counsel). Each onboarding that reached "contract" then
  waited with only a log line: nothing in the Office, no work item, and
  nothing on the owner's to-do list.
- Now `Onboarding.contract_ready()` says whether a contract can be issued
  (both values set, or the sandbox, which issues a DRAFT). A staff
  onboarding record (`GET /staff/onboardings/{onb}`) carries `waiting_for:
  "contract_terms"` while it waits for them, and the Office shows a warning
  on it. Admins and owners (`settings.change`, T4+) have a "Set the funded
  contract's firm name and governing law" item on My work for as long as
  either is missing, with the number of onboardings waiting, linked to
  them. Owner to-do O19 says where to set them.
- Unchanged: the values themselves. They are the owner's and counsel's
  (C2, C14) and are not invented here. When both are set and released, the
  waiting onboardings are issued on the next round, as before.
- Taken without asking (Naim's rule, market practice): no Office field to
  type them in. The contracting entity and governing law change only with
  counsel and a new contract template, so they stay in the versioned
  policy file and its release, like the template name beside them; gap G17
  covers Office forms for commercial settings.

D-15.154, SEO engine M3: page speed, lab and field (19 Dec 2026; blueprint
v1, module M3).
- The fifth module of the blueprint Naim asked to build, after M0, M1, M5
  and M2 (D-15.143, D-15.144, D-15.150, D-15.152). Weekly on Monday at
  04:00 UTC the engine measures a sample of pages with PageSpeed Insights
  (Lighthouse lab values and the page's own Chrome field values, phone and
  desktop) and the whole site with the Chrome UX Report API, and keeps the
  values as append-only rows. A field LCP that moves to poor raises a High
  alert. Spec: `docs/modules/M3.md`.
- Calls under Naim's rule of 18 Dec 2026, listed for him to overrule:
  - The blueprint measures per template; the engine has no template list,
    so M1's page type stands for it, and each type's most clicked pages
    (Search Console, last 28 days) are measured: 5 a type, 60 in all by
    default (120 calls a week), not the blueprint's ceiling of 2,000. The
    run must finish inside the 15 minute lease; sampling the top pages per
    template is how field-data tools commonly do it.
  - Values are whole numbers (milliseconds, CLS in thousandths, score in
    percent), rounded half up from the decimal the source wrote, by one
    named function (`units.scaled_half_up`), as CLAUDE.md asks.
  - A page Lighthouse cannot measure (PSI 400 or 500 for that page) is kept
    as a row with its error and the run goes on; 429 and gateway errors are
    the API's and are retried. A retry skips what the run already stored.
  - Samples are kept, not purged after two years as the blueprint says:
    rows are never deleted (AC27), and the volume is small.
  - "On template change" runs and the local Lighthouse fallback wait for
    the publish flow (M15) and a deployment step; deployment is untouched.
- Off until `SEO_SITE_URL` and the key `SEO_GOOGLE_API_KEY` are set (owner
  to-do O20). Free: both Google APIs cost nothing at this volume.

D-15.155, the news calendar after December 2026 and the gap trading check's
releases (19 Dec 2026; gap G3 of the 19 Dec gap hunt, a launch blocker).
Numbering: the SEO thread takes even numbers from D-15.154 and the gaps
thread odd ones, so two open pull requests never take the same number.
- Before: the calendar files stopped at `2026-12`. BLS (US jobs and CPI)
  refuses automated reads, so those releases came only from the files: from
  January no restriction window would open for them. The gap trading check
  (D-14.29) read only the files at start-up, so it never saw a release the
  collector or the desk sent, and no one was told a month was missing.
- Now `config/news/2027-01.toml` to `2027-12.toml` carry BLS's Employment
  Situation and CPI releases for every month of 2027, 08:30 New York, each
  from BLS's own schedule page (read 19 Dec 2026). The other releases on
  FTMO's list come from the collector, which reads each publisher's own
  schedule, as it already does for them in 2026.
- Each scheduling action now keeps the release it sent (`news_actions`
  gains `release_ts`, `scope` and `currency`, settings migration 22), and
  `NewsDesk.releases(since)` returns every release the engine accepted
  (calendar, collector, manual, published) and not cancelled, joined with
  the files', once per id. The gap trading check reads it each run, from
  the start of its window less the release minutes. Actions recorded before
  this change have no release kept and count only through the files.
- Two weeks before a month with no file, holders of `news.desk` get "Add the
  news calendar file for <month>" on My work (linked to News), so the
  monthly job has an owner and a reminder.
- Not done: RBNZ's 2027 decision dates. Its own pages refuse automated
  reads, and secondary sources disagree on February (17 February in its
  October 2025 announcement as republished, 10 February in a later
  summary), so none is listed; the desk adds each decision
  (`POST /staff/news/events`) once confirmed on RBNZ's site, and the
  collector's blocked-source alert keeps asking for it meanwhile.
- Taken without asking (Naim's rule, market practice): the year's files
  hold only what no machine can read, rather than a hand-copied list of
  every publisher. A hand copy of dates the collector reads anyway would be
  a second, staler source; FTMO and others publish one restricted list fed
  from the publishers.

D-15.156, SEO engine M4: indexing, sitemaps and crawler visits (19 Dec
2026; blueprint v1, module M4).
- The sixth module of the blueprint Naim asked to build, after M0, M1, M5,
  M2 and M3 (D-15.143, D-15.144, D-15.150, D-15.152, D-15.154). Daily at
  07:00 UTC the engine asks Google's URL Inspection API about each page of
  the inventory (up to 1,500 a day) and lists the sitemaps Google reads;
  daily at 03:00 it counts search and AI crawler requests in the web
  server's access log, verified against the ranges each crawler's owner
  publishes. High alerts: indexed pages down more than 10% from the last
  run; new sitemap errors. Spec: `docs/modules/M4.md`.
- Calls under Naim's rule of 18 Dec 2026, listed for him to overrule:
  - No IP address or user agent is stored: the address verifies the
    crawler in memory and is dropped. The blueprint keeps IPs for 30 days,
    which would need deletes that AC27 forbids; storing none is the
    stricter privacy practice.
  - Crawler hits are counted per day, crawler, verified state, path and
    status, not one row per request; a day read again replaces its counts.
  - "Index coverage drop above 10%" is read as the number of inspected
    pages Google indexes (verdict PASS) falling by more than 10% from the
    last run, in whole pages.
  - Bing as an index status source waits: its per URL answer is not
    confirmed, and bingbot's visits are in the crawler log already.
  - Caddy's access log and its client address behind Cloudflare are
    deployment steps; deployment is untouched (owner to-do O21).
- Off until the Search Console property and key are set (index checks) and
  `SEO_ACCESS_LOG` is set (crawler hits). Free: Google's and the crawler
  owners' APIs cost nothing.

D-15.157, cancelling a news window from the Office (19 Dec 2026; gap G10 of
the 19 Dec gap hunt, before launch).
- Before: when a publisher moves a release, the collector adds a second
  window at the new time (`<id>-at<HHMM>`) and the old one stays until an
  admin cancels it (`POST /admin/news/events/{id}/cancel`, `news.cancel`,
  T4, second factor). The Office had no screen for that, so the old window
  kept refusing orders and closes on its symbols at a time when nothing was
  released.
- Now `GET /staff/news` also returns `windows`: every window in the engine
  not over yet, whoever sent it (a calendar file, the collector or the
  desk), with its title, when it opens and closes, its symbols and whether
  it has started. The News desk shows them as "Windows in the engine", with
  Cancel window (a reason, kept with the record) for holders of
  `news.cancel` on each one that has not started. The engine's rule is
  unchanged: a window that has started cannot be cancelled.
- Why: a window at the wrong time stops traders for nothing and, for
  strict accounts, cancels their pending orders; the control existed in
  the API only.

D-15.158, SEO engine M6: keywords, clusters, intent and target pages (19
Dec 2026; blueprint v1, module M6).
- The seventh module of the blueprint Naim asked to build, after M0, M1,
  M5, M2, M3 and M4 (D-15.143, D-15.144, D-15.150, D-15.152, D-15.154,
  D-15.156). Weekly on Monday at 08:00 UTC the engine builds the keyword
  list from Search Console queries and, with DataForSEO, from seed
  expansion, looks up monthly volumes, groups keywords into clusters,
  labels each cluster's intent and maps it to the page that serves it.
  Spec: `docs/modules/M6.md`.
- Naim's choice (19 Dec 2026, "Use DataForSEO"): DataForSEO is the paid
  source for M6 to M8. Its calls stay off until the operator opens the
  account and sets the login (owner to-do O22); without it the job runs on
  Search Console alone. Every call is reserved at list price against the
  $20 monthly cap before it is made and settled at the billed cost.
- Calls under Naim's rule of 18 Dec 2026, listed for him to overrule:
  - Clusters by keyword signature (words without filler, plurals cut,
    sorted), not sentence-transformers and HDBSCAN as the blueprint
    suggests: no new dependency of several hundred megabytes in a 1.5 GB
    container, the same answer every run, and clustering by shared search
    results (the method commercial tools use) follows with M7's data.
  - Intent by rules on the query's words, not DeepSeek labels: free, the
    same every run; an LLM check can be added with M9.
  - Market for volumes and ideas: the United States, English (location
    2840), the largest English prop trading market; one setting changes it.
  - A week's paid calls at the defaults (4 idea calls, 1 volume task) cost
    at most about $0.46, inside the blueprint's $0.50 a week.
  - Keywords, seeds and clusters are kept as they stand and updated in
    place, with every volume read and every paid call in append-only
    tables; a cluster no keyword maps to is retired, never deleted (AC27).
