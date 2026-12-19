# Office manual

How staff use the Office, the firm's back office, page by page and desk
by desk. The Office shows each person only the pages their access allows;
the API checks the same rights again on every request, so a hidden page
is a convenience, not the control. Technical detail is in `README.md`
("Back office", "Staff directory and approvals", "Payouts", "Integrity,
fraud and compliance cases") and `docs/backoffice-spec.md`. Setting up the
server and the first owners: `deploy/README.md`.

## 1. Signing in

- Address: the Office's own address (`OFFICE_DOMAIN`), which may be open
  only from the firm's networks.
- Password and an authenticator app's code, always. The first sign in
  sets up the app and a new password, then asks for one more sign in with
  the app's code (`deploy/README.md`, "First owners").
- Approvals (marked "yes" under Approval in 2.3) need a recent second
  factor: the Office asks you to sign in again when yours is old.
- Your access, grants and where to change your password and app: Profile.
- If a sign in is refused, the sign in page says why (no staff access, no
  second factor, or a trader's login).

## 2. Access

### 2.1 Tiers

| Tier | Title | In short |
| --- | --- | --- |
| T0 | Apprentice | Sees records with personal data masked; proposes actions to a mentor, who carries them out |
| T1 | Associate | Works the first steps of their desk |
| T2 | Specialist | Passes and decides within their desk |
| T3 | Team lead | Appeals of their desk; the staff directory; adds staff and requests grants |
| T4 | Admin | Every desk; authorises voids, profit removals and passed payouts; proposes and approves settings |
| T5 | Owner | Everything an admin does; approves what only owners approve (payment secrets, policy pages, erasures, stage limits) |

### 2.2 Desks (sections)

support, kyc, risk, payouts, integrity, product, marketing, it. Below T4 a
permission tied to a desk needs that desk and a level in it; a person may
hold several desks at different levels. Grants add a permission for a
limited time and end on their own; admin powers given to a T3 or below
need two admins or one owner.

### 2.3 Permissions

| Permission | Lowest tier | Desk below T4 | Approval | What it allows |
| --- | --- | --- | --- | --- |
| `staff.view` | T1 | any | no | read back office records |
| `staff.view_masked` | T0 | any | no | read records with personal data masked |
| `apprentice.propose` | T0 | any | no | propose an action to the mentor |
| `progression.decide` | T2 | risk | yes | approve or deny a funded review |
| `onboarding.decide` | T1 | kyc | yes | accept or reject an identity |
| `case.work` | T1 | integrity | no | alerts, notes and decisions on cases |
| `case.pass` | T2 | integrity | no | propose a void or a profit removal |
| `case.confirm` | T2 | integrity | yes | confirm a customer block |
| `case.authorise` | T4 | | yes | authorise a void or a profit removal |
| `correction.approve` | T4 | | yes | approve a bad-price correction |
| `payout.pass` | T2 | payouts | yes | check and pass a payout |
| `payout.deny` | T2 | payouts | no | deny a payout |
| `payout.authorise` | T4 | | yes | authorise a passed payout |
| `ticket.work` | T1 | support | no | answer, take and close tickets |
| `dispute.breach` | T2 | risk | no | decide a breach dispute |
| `dispute.payout` | T2 | payouts | no | decide a payout dispute |
| `appeal.breach` | T3 | risk | no | decide a breach dispute's appeal |
| `appeal.payout` | T3 | payouts | no | decide a payout dispute's appeal |
| `news.desk` | T1 | risk | no | add restricted news windows |
| `incident.work` | T1 | any | no | open incidents and add to them |
| `incident.close` | T3 | any | no | close an incident after its review |
| `news.cancel` | T4 | | yes | cancel a news window |
| `settings.view` | T4 | | no | read settings and their history |
| `settings.change` | T4 | | yes | propose and approve business settings |
| `staff.directory` | T3 | any | no | read the staff directory and grants |
| `staff.manage` | T3 | any | no | add staff and request grants |

### 2.4 Rules on every page

- Four eyes: the person who proposes, passes or records something never
  approves, authorises or confirms it. The Office hides the button; the
  API refuses it anyway.
- Records are never edited or deleted. A mistake is corrected by a new
  record that refers to the old one (a reversal, a correction, a new
  version).
- Money is shown in dollars and cents and kept as whole cents; times are
  shown in your time zone and kept in UTC.
- Every action is in the security log with who did it and when.

## 3. Pages

Who sees a page: its permission (2.3) as the Office shows it. "Settings
view" means `settings.view`, which only admins and owners hold unless
granted.

### 3.1 Always

| Page | What it is for |
| --- | --- |
| My work | Your to do list from the work queues your access reaches, your duty sheet and any training due. Start here |
| Notifications | What reached you by your permissions or by name |
| Profile | Your tier, desks, grants and history; links to change your password and authenticator |
| Apprentice proposals | Mentors: approve (carried out in your name) or reject an apprentice's proposal |

### 3.2 Traders (staff.view; apprentices masked)

| Page | What it is for |
| --- | --- |
| Traders | Traders by status, and one trader's file: identity, accounts, orders, payouts, cases, tickets, documents, sign-ins (when, device, country, rough place; apprentices see no country or place) with the last 7 days' devices and countries against the sharing limits |
| Trading accounts | Every account with owner, stage and live state; filter by stage, status, or an ACC, CIF or ORD reference |
| Support tickets | The queue by status; a thread with its files; reply, take, close, reopen. A dispute is decided by the desk that made the call, an appeal by that desk's team lead; any reversal then goes through its own approval (not apprentices) |
| Identity reviews | Identities that differ from the record (KYC desk, T1+): accept or reject |
| Funded reviews | Passed evaluations waiting to become funded (risk desk, T2+): approve or deny |
| Cases | Integrity, fraud and AML cases: take, note, decide; a block is confirmed by a second person (T2+), a void or profit removal authorised by an admin |

### 3.3 Finance

| Page | Who sees | What it is for |
| --- | --- | --- |
| Scaling | staff.view | Scaling steps the hourly check proposes when every condition holds; one person approves and the engine adds the allocation |
| Coupons | settings view | Discount codes: create, switch off, see uses and what each gave away. A code takes off at most the product's cap, on a first account only |
| Liabilities | settings view | Payout reserve coverage: what the firm owes against what it holds, and what each coverage state means |
| Exposure | settings view | Scenario liability of funded accounts per symbol and bloc against the free reserve; lot cap cuts and their record |
| Transfers to send | settings view | Approved payouts of a manual withdrawal method: send the net amount from the firm's wallet, then record the transaction |
| Manual receipts | settings view | Orders paid by hand (bank transfer): one person records the money seen with the bank's reference, another confirms, and the account opens |
| Refunds and chargebacks | settings view | A refund is proposed by one person and decided by another; a chargeback ends the account, holds payouts by a case and stops purchases at once; another person records its outcome |
| Reconciliation | settings view | A processor statement matched line by line to orders and payouts; anything unmatched or missing is listed |
| Books | settings view | The operator ledger: trial balance, and operating expenses proposed by one person and approved by another |
| Referrals | settings view | The referral ledger: 10% of a referred trader's first paid account, available after the holdback; a clawback is a new entry. A commission whose partner and referred trader are in one identity cluster raises a self-referral alert on the partner's case, which holds the partner's commission until the case closes (D-15.113); if confirmed, propose the clawback |
| Payouts | staff.view | Payout requests: pass (payouts desk, T2+), then authorise (an admin, another person); deny with a reason (for the trader) and a ground (counted in the public monthly report, D-15.47) |
| Transactions and emails | staff.view | The transaction log (purchases, payouts, refunds, chargebacks and their fees) with filters, totals and CSV export, and the log of emails sent |
| Payment methods | settings change | Payment and withdrawal methods: limits, charges, instructions and sealed keys; an owner approves every change |

### 3.4 Risk

| Page | Who sees | What it is for |
| --- | --- | --- |
| News desk | news.desk | Sources the news collector cannot read and what to do, a form to add a missed release, the month's releases as a calendar, every window in the engine not over yet, whoever sent it, with Cancel window for an admin (news.cancel, second factor) on one not started, for a release that moved or was withdrawn (D-15.157); the desk's latest actions |
| Incidents | incident.work (closing: incident.close, team lead or above) | Open an incident (class, severity, what is known), then its timeline: notes, status open, contained, resolved, closed (forward only), commander, accounts affected, corrective actions and their completion, the review. It closes only after the review and every action; nothing is edited or deleted (D-15.102) |
| Price feeds | news.desk | The main and backup price providers, each symbol's active provider, failovers and halts. Changing providers is a proposal a second admin or owner approves (`docs/runbooks.md`, section 2) |
| Identity clusters | staff.view | Customers who are, or act as, one person (same verified identity, same payout wallet, matching trades, or one portal device); a cluster counts as one trader for the reserve's largest claim. A new wallet or device link opens a case on both customers |
| Trader classes | staff.view | The daily classes of funded accounts; a class set by a person stands until a newer fact. C and D: every payout reviewed, no scaling, no Instant purchase |
| Cohort alarm | staff.view | Pass rates against the zero edge bound; an alarm holds the cohort's payouts (and pauses an affiliate's commission) until cleared here |
| Price corrections | staff.view | One person flags a bad applied price and sees what reversing it does to each account; an admin approves with a second factor, and the engine corrects each balance and reinstates each account the bad price breached |
| Anomaly report | settings view | The weekly anomaly report |
| Data erasure | settings view | An owner proposes erasing a customer's personal data, the other owner approves, and it runs at once. Refused while the data must be kept (five years after the relationship ends, open money, an open case). Records stay; only personal data is overwritten |
| Security log | settings view | The security audit trail, newest first. A red banner here means the audit chain is broken: `docs/runbooks.md`, section 1 |

### 3.5 Team

| Page | Who sees | What it is for |
| --- | --- | --- |
| Staff | staff.directory | Members, their tiers, desks, grants and history; with staff.manage: Add staff, and on a member Change level (a section level or the firm-wide tier, up or down, approved by someone else) and Move (team or lead); mark a leaver (D-15.149). Training: each section's course, held or asked-for sections first; an assessor (T2+ in the section or an admin, never the trainee) uses Record a pass before a level of T1+ there can be approved. On a recommended apprentice an admin uses Graduate (a new Keycloak login, second factor) (D-15.151) |
| Access requests | staff.directory | Grants waiting for their approver, and every grant by status |
| Leaver cut-offs | staff.directory | Leavers' logins, disabled at the sign in server at once; a manual disable is confirmed here (T3+) |

### 3.6 Settings

Every change on these pages is a proposal: it applies only when a second
admin or owner approves it under Setting proposals (an owner, where 2.1
says so), and the proposer may withdraw it until then.

| Page | Who sees | What it is for |
| --- | --- | --- |
| System settings | settings view | One card per area, with its own search (3.7) |
| Setting proposals | settings view | Changes waiting for a second person: approve applies it; the author may withdraw it |
| Setting changes | settings view | Every change applied or due, newest first |
| Website | settings change | The public site's sections, the home page's questions and answers and the About and payouts pages included: edit, see it filled, propose. Figures come from product data, never typed. Also the identity check texts, search and link previews, and the maintenance and registration closed pages |
| Subscribers | settings view | Newsletter subscribers with their consent records (double opt in, the wording each saw); CSV of the confirmed list |
| Newsletter | settings view | One person proposes a campaign, another approves; it goes to every confirmed subscriber, a batch a minute |
| Marketing messages | settings view | One person proposes an offer (title, text, the portal page it opens), another approves; it shows on traders' home page and goes by push to those whose choice is on; email only if the policy switch is on |
| Notification templates | settings change | The wording of each email and the wrapper around them all |
| Policy pages | settings change | Terms, privacy and other policies: an owner proposes a new version, the other owner approves, traders accept it again |

### 3.7 Settings cards

| Card | What it is for |
| --- | --- |
| General | The firm's contact details shown on the website, and the address of the status page outside the server (linked as System status; D-15.103) (editable by proposal), and the fixed basics: site name, base currency, the 17:00 New York reset, versions |
| Brand | The site's name, logos, three brand colours and font, as tokens; text that would lose its contrast is refused |
| Notification templates | As 3.6 |
| Payment methods, Withdrawal methods | As 3.3. Payout requests do not yet apply a withdrawal method's limits or charges |
| Identity checks (KYC) | The checks run at the identity provider (photo ID and selfie); their texts are on the Website page. KYC stays on: no funded account without it |
| SEO | Title, description and link preview image per public page, on the Website page; the sitemap is generated |
| Languages | Languages traders may choose besides English, and each text's translation; placeholders and figures cannot change. A language is switched off, never deleted |
| Extensions | Live chat (Crisp), captcha (Cloudflare Turnstile), analytics (Cloudflare Web Analytics) and browser notifications (Web Push: the firm's own key pair, private key first); a secret is encrypted at once and an owner approves it |
| Products and sizes | Products and account sizes on sale, with the allocation cap and one Instant account per trader. Switching off stops new sales only |
| Maintenance | Maintenance mode and closing registration, each with its own page. Maintenance stops registration and sales; trading continues |
| Security | The security switches and what each does; read only, locked on in the policy file |
| Sign-in options | Switches for how traders sign in: email and password, Google, Apple. A second person approves, and one way always stays on. Google and Apple work only once their keys are set on the server, so keep email on until then. A trader signed in a way that is off is refused |
| System information | What is running and whether each part answers: version and build, Python, the database, Valkey, the engine journal. Updates come by a reviewed release, not from here |
| Website, Policy pages | As 3.6 |

## 4. Daily work by desk

Each desk starts at My work, which lists what its queues hold.

**Support.** Answer new tickets in order of age; take a ticket before
working it so nobody answers twice. A dispute about a breach goes to the
risk desk, about a payout to the payouts desk; tell the trader who
decides and when. Close a ticket only when the trader has an answer.

**KYC.** Identity reviews: compare the provider's verified identity with
the record; accept, or reject with the reason the trader will read. A
funded onboarding waits on this step.

**Risk.** Funded reviews (approve or deny, with reasons); breach disputes
and, for team leads, their appeals; the News desk (add a release the
collector missed, check sources it cannot read); Price feeds after any
alert; Trader classes, Cohort alarm and Identity clusters for the week's
changes; Price corrections when a bad price is reported.

**Payouts.** Pass or deny each payout: the page shows eligibility, holds
and the trader's class. A passed payout waits for an admin's
authorisation. Payout disputes and, for team leads, their appeals.

**Integrity.** Cases: take, investigate, note, decide. A block needs a
second person's confirmation; a void or profit removal needs an admin's
authorisation.

**Admins.** Authorise passed payouts and case decisions; review and
approve Setting proposals (never your own); Liabilities and Exposure
daily; Manual receipts, Transfers to send, Refunds and chargebacks and
Reconciliation as they arrive; the Anomaly report weekly; the Security
log after any alert.

**Owners.** What admins do, plus the approvals only owners give:
payment and withdrawal secrets, policy pages, erasures, stage limits, the
other owner's proposals. Staff and grants with the team leads.

**Team leads.** Staff and Access requests for your desk; Leaver cut-offs
on the day a person leaves; your desk's appeals.
