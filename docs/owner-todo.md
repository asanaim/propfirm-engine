# Remaining work

Everything left before launch and sale, on 15 Dec 2026: what the owner,
counsel or a third party must do, and what code remains. Tick an item by
removing it in the pull request that records it. The data room index
(`docs/data-room.md`) stays the buyer's view; this list is the working one.

## 1. Owner: accounts and setup

Accounts are opened in the name of whoever will run the firm (the buyer
wants his own name at first, no company); each must be transferable
(data room item 15).

| # | What | How | Cost | Where |
| --- | --- | --- | --- | --- |
| O1 | Server | OVHcloud, Europe: 2 vCPU, 4 GB, 40 GB, Ubuntu 24.04 or Debian 13 | the provider's price | `deploy/README.md`, 1 |
| O2 | Domain and DNS | Register `pipridge` names on a transferable registrar account; three A records to the server | the registrar's price | `deploy/README.md`, 2 |
| O3 | Install | `deploy/install.sh` on the server, then the first owners | none | `deploy/README.md`, 3 and 4 |
| O4 | Email (SMTP) | Amazon SES: verify the domain (SPF, DKIM, DMARC records), leave the sandbox, put the SMTP settings and `MAIL_FROM` in `.env.prod` | 0.10 dollars per 1,000 emails | `docs/email-authentication.md`; `.env.prod` |
| O5 | Heartbeat | Healthchecks.io free: one check, period 5 minutes, grace 5 minutes, email the alert addresses; its ping URL as `HEARTBEAT_URL` | free | `deploy/README.md`, 12 |
| O6 | Uptime checks | UptimeRobot free: the four monitors listed; its public status page, its address in the Office (General, Status url) | free | `deploy/README.md`, 12 |
| O7 | Alert addresses | `ALERT_EMAILS` in `.env.prod` (else `ACME_EMAIL` gets them) | none | `.env.prod` |
| O8 | Prices | Twelve Data paid key in `TWELVE_DATA_API_KEY`; then the 12 day feed trial (item 18) | the plan the trial needs | `docs/data-room.md`, 18 |
| O9 | Payments | NOWPayments account (crypto, USDT on TRC-20); its API key and notice secret as the payment method's secrets in the Office. Payouts are sent by hand from its dashboard at launch (D-14.25) | 1% per payment (vendor-stated, D-14.24) | Office, Settings, Payment methods |
| O10 | Identity checks | Didit account; `DIDIT_API_KEY`, `DIDIT_WORKFLOW_ID`, `DIDIT_WEBHOOK_SECRET` in `.env.prod` | per check | `.env.prod` |
| O11 | Office access | The staff's public addresses in `OFFICE_ALLOW`; unset, the Office answers everyone (sign in still required) | none | `.env.prod` |
| O12 | Backups | The nightly cron line (`deploy/backup.sh`); copy each night's `backups/<time>/` (the anchors) off the server | storage | `deploy/README.md`, 6 |
| O13 | Load test | Run it on the production server during the forex week; it passes at a p99 of 100 ms or less (D-15.97); record the line in item 10 | none | `deploy/README.md`, 11 |
| O14 | Offsite backup | Backblaze B2: private bucket, lifecycle "keep only the last version", an application key for it; the `PGBACKREST_REPO1_*` settings in `.env.prod`, then `deploy/install.sh` | 6.95 dollars per TB a month, first 10 GB free | `deploy/README.md`, 6 |
| O15 | Secrets off the server | A copy of `.env.prod` with the firm's secrets (a password manager): the backups cannot be read without it | none | `deploy/README.md`, 6 |
| O16 | Anchor bucket | Backblaze B2: a second private bucket with Object Lock on, an application key without delete; the `PROPFIRM_ANCHOR_S3_*` settings in `.env.prod`, then `deploy/install.sh` | within the free 10 GB | `deploy/README.md`, 13 |

## 2. Owner: brand and ownership

| # | What | Who | Where |
| --- | --- | --- | --- |
| B1 | Trademark search and filing for "pipridge": pick an agent, approve classes and countries, pay, sign (plan and knockout screen: `docs/sale/trademark-plan.md`) | owner, trademark agent | data room 5 |
| B2 | Signed statement of title, in the form counsel sets (draft: `docs/sale/statement-of-title-draft.md`) | owner, counsel | data room 1 |
| B3 | Confirm in writing that no AI tool but Claude produced material in the repository (stated 13 Nov 2026); counsel reads the provider's terms on output | owner, counsel | data room 4 |
| B4 | Name each holder in `docs/sale/accounts.md` as the accounts are opened (list confirmed 16 Dec 2026) | owner | data room 15 |

## 3. Counsel

| # | What | Where |
| --- | --- | --- |
| C1 | Opinion on the seller's capacity to sell and on export of the software (gate G0); brief: `docs/sale/counsel-brief.md` | data room 24 |
| C2 | Settle the legal drafts: firm name, company number, address, contact and privacy emails, governing law, arbitration rules and seat, data protection representative, supervisory authority, transfers, hosting provider and country, version and date | `docs/legal/` |
| C3 | Write the confirmed price and terms sheet (`docs/sale/terms-sheet-draft.md`, owner confirmed 16 Dec 2026) into a contract | data room 23 |
| C4 | Licence and sale agreements from the outlines in `docs/sale/agreement-outlines-draft.md` | data room 25 |
| C5 | Tax on the proceeds and receipt through a bank; brief: `docs/sale/counsel-brief.md`, section 3; note the ICT exemption ends 30 June 2027 under current law | data room 26 (with a tax adviser) |
| C6 | Confirm the licence reasons and any source offer for images | data room 3 |

## 4. Third parties

| # | What | Where |
| --- | --- | --- |
| T1 | Independent code review and penetration test, no high finding left open; send `docs/sale/pentest-scope.md` to two or three firms for quotes | data room 9 |
| T2 | Install from an empty server by someone other than the developer, on a real server with public DNS | data room 7 |

## 5. After the feed trial

| # | What | Where |
| --- | --- | --- |
| E1 | Evidence run (stage 3): pass rates, detector results, latency, uptime; the pass rate then goes into the risk disclosure (`{PASS_RATE}`) | data room 19 |

## 6. Code

None left from the review of 15 Dec 2026. New work comes from the items
above (the feed trial, the evidence run, the penetration test's findings).
