# Price and terms sheet: for counsel

Data room item 23 (D-15.105). The owner confirmed these figures and terms
as they stand on 16 Dec 2026 (D-15.107); counsel writes them into a
contract (items 24 and 25). Nothing here is an offer until that contract
is signed.

## 1. What is sold

The pipridge platform: the source code of the engine, API, portal and
Office; the deployment files; the documents in `docs/` (architecture,
runbooks, data dictionary, API reference, Office manual, decision
register, legal drafts); the brand "pipridge" and its logo, if the owner
holds them on the day (item 5).

Not sold, and not included in any price: trading capital, a brokerage or
any licence to operate, price data (Twelve Data licenses each subscriber
itself), the vendor accounts (each opened by the buyer;
`docs/sale/accounts.md`), hosting.

## 2. Two forms

| | A. Licence | B. Outright sale |
| --- | --- | --- |
| The buyer gets | A non-exclusive, non-transferable right to run the platform for one firm brand, with the source code | Ownership of the code, documents and brand; the seller keeps no right to use or sell them again |
| Price, before the evidence run | Setup 7,500 dollars; then 1,990 dollars a month, minimum 12 months; no revenue share | 60,000 dollars |
| Price, after the evidence run | Setup 7,500 dollars; then 2,490 dollars a month | 120,000 dollars |
| Paid | Setup on signing; monthly in advance; 12 months paid ahead: two months free | 30% on signing, 40% on acceptance (section 4), 30% at the end of handover |
| Updates | Fixes and changes for the term, released monthly | The code as delivered; later work by separate agreement |
| Ends | 90 days' notice after the minimum term; the buyer may keep running the version it has for 90 days, then stops | Does not end |

Why these figures:

- Licence: under every comparable rental, as the strategic review set
  (review v3, H3). Match-Trader publishes 2,500 dollars a month for its
  basic white label and 4,000 for turnkey; a stand-alone prop CRM starts
  at 1,500 dollars a month; industry guides put white-label setup at 5,000
  to 50,000 dollars. pipridge brings no branded trading terminal, so it
  prices between a CRM and a white label, and takes no share of revenue,
  where some rivals take up to 50% of net profit.
- Sale: the review's bounds are a rental of 90,000 to 180,000 dollars over
  three years and a cost to recreate of 100,000 to 320,000 dollars, less a
  buyer's discounts for no production record, one maintainer and no
  outside platform. The evidence run removes the first discount, so the
  price doubles after it; before it, the floor is about a third of the
  lowest cost to recreate.
- Confirmed by the owner on 16 Dec 2026. The review holds that no single
  price is defensible before the evidence run (stage 3); the two price
  rows reflect that.

## 3. Handover (both forms)

- 60 days from signing, up to 40 hours of the seller's time: install on
  the buyer's server with `deploy/install.sh`, a walk through the
  runbooks and the Office manual, answers in writing.
- Beyond 40 hours, or after 60 days: 60 dollars an hour, by separate
  order.
- The buyer opens its own vendor accounts (`docs/sale/accounts.md`); the
  seller shows where each setting goes.

## 4. Acceptance

On the buyer's server, within 10 working days of the install:
`deploy/install.sh` completes with its checks, the journal and the audit
trail verify (`deploy/README.md`, section 7), the load test passes at a
99th percentile of 100 ms or less (acceptance test 6, section 11), and a
restore from the offsite backup succeeds on a second empty server. A failure the seller cannot fix within 10 more working
days: the buyer may end the agreement and the acceptance payment is not
due.

## 5. Warranty and liability

- 90 days from acceptance: defects against the documents are fixed at no
  charge.
- No warranty of trading results, pass rates, payout ratios, profit, or
  that the platform meets any law where the buyer operates; the buyer's
  counsel decides how it operates.
- The seller warrants it has the right to license or sell what it
  delivers (item 1, chain of title) and that no third-party code is
  included against its licence (`docs/licences-python.md`,
  `docs/licences-images.md`).
- Liability capped at the fees paid in the 12 months before the claim; no
  indirect or consequential loss.

## 6. Other terms for counsel

- Governing law and disputes: as counsel advises on export and the
  seller's capacity (item 24).
- Payment through a bank, in US dollars (item 26).
- Licence: source code escrow is not offered (the licensee holds the
  source); no right to sublicense to another firm.
- Sale: assignment of copyright and the brand on the final payment;
  until then, a licence on the terms of form A.
