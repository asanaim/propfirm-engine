# Back office: admin console rules and their status

Source: the owners' review of the PropLab V2.0 admin (7 and 8 November
2026). Only concepts are adopted, rebuilt as our own; no code, layout,
text or icon mapping is copied. The full text of each rule is in the Prop
Firm project document `claude/backoffice-spec-admin-console.md` (version 3).
This file records what the engine does today for each rule.

Status words: **in place** (done and tested), **partial** (some of it),
**not started**, **not checked** (not yet compared with the code).

## Done in this change (branch p2/two-person-rule)

AC00, two person rule. In place for settings: every settings change is a
proposal until a second person, never its maker, approves it. The policy
file can no longer switch this off (`staff.settings_need_second_admin =
false` is refused). Rejecting needs the same authority as approving.

AC01, owners decide products. In place: a stage-limits change is proposed
by an owner (T5) and approved by the other owner. Admins can neither
propose nor approve it. With Keycloak roles only (no staff directory) there
are no owners, so no product change can be made: the directory must hold
the two owners (`STAFF_OWNERS`).

Stand-in approver (decided 8 Nov 2026). In place: one owner proposes an
admin (T4, never an owner or staff) as the owners' stand-in, for at most
`staff.stand_in_max_days` (30); the other owner approves the appointment.
While appointed, the stand-in may approve a product change in place of an
unavailable owner; never one of their own proposals and never a stand-in
change. Ending it early is the same two-owner decision (a null subject).
API: `GET` and `PUT /admin/owners/stand-in`. Database: settings migration
6 widens the kind check (run against PostgreSQL by the integration tests,
which need Docker).

## Already in the engine before this change

AC03, rule versioning (completed 4 Dec 2026, D-15.11). An order keeps a
copy of the program and money terms it was bought on (customers migration
43): every stage's rules, and the profit split and payout terms. Later
stages, the funded contract and payouts use that copy. A change of trading
conditions in the policy file waits until its notice is proposed, approved
by a second person and due (`PUT /admin/trading-notice`, back office:
Notification templates); the portal shows it on every page and
`GET /trading/notices` lists it. A notice is bound to the file's exact
conditions; the computed changes are its text, with an optional note
without figures, and it is refused while the engine publishes no
conditions or nothing differs (D-15.14). Removing a symbol is close only
(`[trading] close_only`). The retake is the reset (D-15.12). A change
purely in the trader's favour reaches existing orders when
`[catalogue] favourable_to_existing` is on (off by default, D-15.13);
the stage in progress keeps its rule set.

AC04, audit trail: in place (hash-chained, anchored, shipped to a SIEM).

Payouts, voids and profit removals: two people already (pass and
authorise, 31 Oct 2026). Staff grants and screening: two people already.

AC00 for reviews. In place: an identity (KYC) review and a funded review
are decided by two people. The first approve or deny is a proposal; a
second person, never the proposer, carries it out with the same decision
or rejects the proposal, and the review stays open. Customers migration 9.

AC28 icons. In place: the back office uses Lucide (`lucide-react`, ISC),
one distinct icon for every menu item and resource, at one size and line
weight, always beside its label; Material icons are removed.

AC16, locked security switches. In place: the policy file refuses to
turn off a trader's MFA for payouts, staff login MFA, approval step-up,
pre-employment screening and the two-person rule, or to let staff trade.
`GET /admin/security` lists each switch, its value and what it does. The
web server sends HSTS; the realm keeps a 12-character password policy,
brute-force lockout and SSL for external requests (tested). KYC before
money out holds by design: a funded account opens only after an approved
identity review.

AC10, versioned policy pages. In place: a new version of a page (terms,
privacy, trade policy or any other) is proposed by one owner and approved
by the other (no stand-in); every version is kept and dated
(`GET /policies`, `GET /policies/{slug}?version=n`). A trader must accept
the version in force of every page before buying (`/me/policies/pending`,
`POST /me/policies/{slug}/accept`; `POST /orders` answers 409
`policies_pending`); each acceptance is recorded per trader per version.
The portal shows the pages (plain text, never HTML), links them in the
footer and asks for acceptance on every page until given; the back office
has a "Policy pages" editor. Settings migration 7.

AC07 and AC08, the website's text with figures from the products. In
place for the home page sections hero, challenges and "How it works"
(fixed fields, and up to six steps): an admin or owner proposes new text
in the back office "Website" editor, which previews it filled; a second
admin or owner approves (AC00). `GET /site` (public) gives each approved
section with its figures filled; a section never edited keeps the site's
own words. A figure is written as a token (`{max_split}`, `{min_price}`,
`{max_allocation}`, `{first_target}` and others, listed in the editor) and
filled from the products and policy in force when read, so the site and
the products cannot disagree; text that types an amount or a percentage
is refused. Settings migration 9. The home page's questions and answers
(FAQ, up to 20, 11 Dec 2026, D-15.38) are a section too; the editor starts
from the site's own six. The footer's contact details are the `contact`
section. The About page (`/about`) and the payouts page
(`/how-payouts-work`) are sections too (11 Dec 2026, D-15.40): a heading,
a lead and up to ten items each, starting from the site's own words, with
a part of their own on the Website screen.

AC02, AC13 and AC14, payment and withdrawal methods and their secrets.
In place: a method (payment or withdrawal; provider adapter, enabled,
minimum, maximum, fixed and percent charge, instructions, fields the
trader fills) is attached, changed, enabled or disabled through a
proposal: an admin or owner proposes, an owner who is not the proposer
approves. Back office "Payment methods" screen. `GET /payment-methods`
(public) lists the enabled ones. Once a payment method is attached, a
purchase must name an enabled one whose provider is the checkout's, and
the list price must be within its limits; the portal shop offers the
choice. Charges round up to a whole cent. Secrets are sealed with
AES-256-GCM (key `PROPFIRM_SECRETS_KEY`, outside the database), bound to
their method, shown only as "set", and replaced by an owner-approved
proposal. Settings migration 10. Withdrawal methods are applied to
payout requests, limits and charge at request time (D-14.25, 20 Nov
2026). Not yet: a card processor (none chosen; cards come at
expansion). Rails `sandbox`,
`manual` (bank transfer, two-person receipts) and `nowpayments` exist
(D-14.24); NOWPayments still needs the operator's account (C6).

News impact (decided 8 Nov 2026). In place: the risk desk (one person,
as adding a news window) marks each release high, medium or low impact
(`POST /staff/news/events/{id}/impact`, kept append-only); a release not
marked is high. The public calendar shows the impact in words and that
the release is restricted; marking changes no restriction. Every release
on the calendar is a restricted one: medium and low releases from outside
FTMO's list would need a licensed calendar feed (not chosen).

AC05 settings hub and AC06 Ctrl+K search (8 Nov 2026). In place: a System
settings page (`/settings`, for `settings.view`) with one card per area and
its own search box. Open areas link to their screen (payment methods,
withdrawal methods, security, website, policy pages); General opens a read
only page of the deployment's basics (site name, base currency, trading
day, record time, versions), each with why it is fixed; brand, notification templates, KYC form, SEO, languages,
extensions and maintenance say which rule builds them. The Security page
lists the locked switches from `GET /admin/security`, read only. Ctrl+K
(Cmd+K on a Mac), or the Search button in the top bar, opens a search from
any screen over pages and settings the login may open, and opens a record
from its full reference (PO, CAS, ONB, PRG, TKT, ORD and 8 digits; CIF
opens that customer's cases; ORD opens the transaction log at that
purchase). Menu, hub and search read one catalogue
(`backoffice/src/places.ts`). It also looks up, for logins that may open
each screen: traders by name, email or CIF; support tickets by subject or
by TKT, CIF, ACC or PO reference; and money movements by one exact amount
such as 250.50 (11 Dec 2026, D-15.36). The transaction log filters by
reference and exact amount too.

AC17 maintenance mode and registration closed page (8 Nov 2026). In place:
the site mode (`maintenance`, `registration_open`), changed by a proposal a
second admin or owner approves (`PUT /admin/site-mode`; settings migration
11), and two website sections, `maintenance` and `registration_closed`,
each with a title, a message and an optional image (a path on the site;
the content security policy loads images only from the site). While
registration is closed, `POST /me` is refused (409 `registration_closed`).
Under maintenance, registration and `POST /orders` are refused (409
`maintenance`), but sign in, trading and payouts carry on, so no trader is
kept from managing an open position. `GET /site/status` is public. The
portal shows the maintenance page to signed out visitors, the closed page
instead of the registration form, and a banner on every page during
maintenance. Uploading images from the console (11 Dec 2026, D-15.41): the
Website screen's Images tab takes a PNG, JPEG or WebP (at most 2 MB and
4096 pixels a side; not SVG), removes location and camera metadata, keeps
it in the settings schema (table `images`, migration 20, append-only) and
gives its address, `/api/site/images/<sha256>.<ext>`, to put in a section,
a partner's logo or the brand. The address serves the image only while an
approved setting in force names it, so publishing still takes a second
person's approval (AC00).

AC12 notification templates (9 Nov 2026). In place: a template per event
(subject and body with variables in braces) and one email wrapper around
every body (`{body}` once), each a setting a second admin or owner
approves (settings migration 12; `GET /admin/notices`, `PUT
/admin/notices/{event}`, `PUT /admin/notice-wrapper/email`). Until wording
is approved, the built-in wording is sent, word for word what was sent
before. The engine refuses a template that could not be sent: unknown
variables, stray braces, a missing required variable (the payout wallet
email must name the new wallet and the time), control characters, over
length. Values are never read as variables. Back office: Notification
templates screen with live preview on sample values. Events today
(D-14.1, D-15.8): payout wallet changed, stage passed, ticket answered,
purchase paid, account breached, account voided, client account
restricted, refund approved, chargeback received, payout approved, sent,
denied or not sent, and the weekly account statement (D-15.10). Browser
push (11 Dec 2026, D-15.42): each of these but the weekly statement is
also pushed to the browsers a trader turned on (profile page, "Browser
notifications"), with the email's subject as the title; off until an
owner approves the firm's push key pair (AC22's `push` slot). On by
default (D-15.43): once the key is in force, every trader is asked once to
allow them in each browser (Allow, Not now), and staff get the Office's own
notifications (the bell) the same way, from the directory logins they
reach. SMS: not
chosen (the owner chose push and email). Not yet: the per-customer notification
history screen (now on AC19's trader file: subjects and delivery state; the outbox already keeps every
email and each send attempt).

AC19 trader lists and file (12 Nov 2026). In place: a Traders screen for
staff who read customer records (an apprentice sees names, emails and
countries masked and searches by CIF only). Tabs by status, each with its
count: all, trading, funded, no account, identity pending, identity
declined, open case, blocked; a search by CIF, name or email; the list
shows accounts, identity status, total paid out and registration time.
One trader's file shows the registration, accounts, purchases, identity
checks, cases, payouts, emails sent (subjects and the latest delivery
state, not bodies) and registration events (`GET /staff/traders`, `GET
/staff/traders/{cif}`). Read only; segments are computed from the records,
never stored. Login history (11 Dec 2026, D-15.39): the file lists the
trader's 50 newest sign ins from the engine's own record (D-14.35): time,
device as a short hash, country and rough place, never the IP address
(apprentices see no country or place), and a chip with the devices and
countries of the sharing check's window against its limits, marked when
over. Not covered, because nothing records them here: email and mobile
unverified (Keycloak verifies email at sign up; no phone number is
collected), failed sign in attempts (kept by Keycloak); support tickets
(AC21) are on their own screen, Support tickets, searchable by TKT.
A Trading accounts screen (29 Nov 2026) lists every account with its
owner (CIF, linked to the trader's file), product, stage, live status,
balance, equity and trading days, filtered by stage, status and an ACC,
CIF or ORD reference (`GET /staff/accounts`); no names, so apprentices
see the same list. It reads the newest 2,000 accounts per request and
says so when more exist.

AC20 reports (12 Nov 2026; refunds and chargebacks 11 Dec 2026, D-15.37).
In place: a Transactions and emails screen. The transaction log lists
every purchase (money in), payout, refund, chargeback and chargeback fee
(money out) and won chargeback (money in), newest first, filtered by type,
status, trader, remark (product, discount code, failure, refund or
chargeback reason) and UTC dates; totals count money as the books' cash
view does (a purchase paid, a payout paid, a refund approved, a chargeback
and its fee when received, a won chargeback when decided). CSV export of the filtered log (at most
10,000 rows; money from integer cents, times in UTC; cells that a
spreadsheet would run as a formula are quoted) for staff with full view
only; an apprentice sees the log but does not export. The email log lists
every email sent to traders with its latest delivery state, subjects only
(`GET /staff/reports/transactions`, `GET
/staff/reports/transactions/export`, `GET /staff/reports/emails`).
Proposal and approval history are the Setting proposals, Setting changes
and Security log screens. Login history is on each trader's file (AC19,
D-15.39); failed sign in attempts stay in Keycloak.

AC23 system pages (12 Nov 2026). In place: a System information card on
the settings hub, admins and owners only (`GET /admin/system`): the
application version and build (`PIPRIDGE_REVISION`, passed by compose),
Python, PostgreSQL and Valkey versions with whether each answers, when the
API started, and the engine journal's head. Not built, deliberately:
"cache clearing" (no cache holds anything staff could need to drop:
settings, policies and website text are read fresh each time) and
"updates" from the console (code changes arrive by a reviewed pull
request and a redeploy; an update button would let one admin change
running code, against AC00).

AC11 SEO and generated sitemap (13 Nov 2026, review D10). In place: the
web server fills each portal page, before any script runs, with its title,
description, robots, canonical link and social card, and with the page's
text (home page, challenges on sale with their figures, tools, policy
pages), from the API (`GET /seo/head`, `GET /seo/body`). Editors set a
site wide title, description and card image, and per page overrides
(path, title, description, index or noindex) in the website section
`seo`; an empty field falls back to the site wide value, then to built in
wording. `/sitemap.xml` lists the public pages (noindex ones left out) and
`/robots.txt` points to it; the back office's robots.txt disallows
everything. With the API down the portal is served as before, without the
filled text. Not built: keywords (search engines ignore the tag).

AC15 identity checks (10 Nov 2026), decided: provider only, as FTMO and
FundedNext do. Identity checks run at the provider (Didit: photo ID and a
selfie); there is no staff-designed upload form, so no document images are
held by the firm. Staff edit the words traders see while a check is
required, pending or declined: the `kyc` website section (five fields,
approved by a second person; figures refused as in AC08). The attempts
count stays in code. KYC stays on: a funded account cannot open without an
approved check. The settings hub's KYC card opens the Website screen.

AC26 sign in with Google (10 Nov 2026), ready for the firm's keys: set
GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in `.env` (the redirect URI to
register is in `.env.example`) and the start-up setup job
(`config/keycloak/setup.sh`) turns on "Sign in with Google" on the trader
sign-in page. A Google sign-in is followed by the authenticator code (flow
`otp-after-social-sign-in`, recorded as `otp` in the token's amr), so the
second factor is never skipped. Staff pages hide the button. Without keys
the button is off. Sign in with Apple (11 Dec 2026, D-15.44) is built
switched off: the setup job adds it, with the same authenticator code step,
only once the Apple extension is installed and the four Apple values are
set (steps in D-15.44). The Office's "Sign-in options" card switches email,
Google and Apple on or off, a second person approving; at least one stays
on, and the API refuses a trader signed in a way that is off.

AC09 statistics (10 Nov 2026), ready for real figures: a `stats` website
section of up to four figures (such as "$500M+", "140+", "4.8/5"), each
with the evidence that backs it (the record and where it is kept). The
evidence is required, seen by staff and approvers, never sent to the
public site. No figures, no strip.

## Exceptions to AC00 decided by the owners (8 Nov 2026)

Decisions that stay with one person: confirming a customer block on a case
(`case.confirm`), adding a restricted news window and marking a release's
impact (`news.desk`). Both
only add restrictions; cancelling a news window still needs an admin.

AC18, language manager (5 Dec 2026, D-15.23). In place: languages besides
English added, changed and switched on or off from the back office
(Settings, Languages), each change a proposal a second admin or owner
approves; never deleted. A translation is keyed by the portal's English
text; a missing one shows the English. A translation keeps the
placeholders and the figures of the English and holds no markup, checked
by the engine. The portal offers a picker (only when a language besides
English is on), remembers the choice, and sets the page's language and
direction (right to left for Arabic, Urdu). Every portal text goes
through `t()` (657 texts, D-15.24, D-15.25), a sentence with a value or a
link as one text; the approved website sections are translated too, their
figures filled after translation. The style sheet uses logical directions,
so a right to left language lays out mirrored. Not covered: policy pages
and emails stay in English, the binding version; certificate titles stay
in English.

AC30, brand customisation by tokens (4 Dec 2026, D-15.18). In place: name,
three colours, font (seven open licence fonts) and logos, proposed and
approved under AC00 (Settings, Brand); shades derived; WCAG AA contrast
checked in both themes; the portal and the page titles follow. Not
covered: the back office's own name, emails and sign-in pages. Logos are
paths to images on the site; since D-15.41 a logo can be uploaded on the
Website screen's Images tab and its address used here.

AC29, list screen pattern (4 Dec 2026, D-15.17; 5 Dec 2026, D-15.19). In
place: one status pill for the five states; upload fields name types and
sizes; every list of records has a search box in its header, and Add New
opens the create or edit form in a popup (`backoffice/src/list.tsx`). A
test names the list screens and fails if one stops using these parts.

AC24, price data providers (4 Dec 2026, D-15.15). In place: a price router
between the providers and the engine; per symbol failover from the main to
the backup when the main falls silent, back when it is steady; a halt when
the two disagree; each failover and halt notifies the risk desk and is kept
(no prices). The pair of providers is a proposal a second admin or owner
approves (Risk, Price feeds). Main Twelve Data; backup OANDA once the owner
has its account and licence (none until then). Crypto: Twelve Data's REST
prices fill a silent websocket (D-15.16); a whole Twelve Data outage
freezes it. Two routers run, a leader and a standby (D-15.16).


AC25, subscribers with a consent record (28 Nov 2026, D-15.1). In place:
double opt-in from the portal footer; each consent keeps time, source, the
exact wording shown and its version, and the country; append-only events;
staff list and CSV export of confirmed addresses.
Marketing messages (11 Dec 2026, D-15.54): a channel of their own with a
consent record per trader and channel (portal notice, push, email); two
people publish; email stays off by policy; the trader turns each off on
the profile page.

AC22, extensions (28 Nov 2026, D-15.3). In place: three slots, live chat
(Crisp), captcha (Cloudflare Turnstile) and analytics (Cloudflare Web
Analytics), each switched and configured by a settings proposal; the
captcha's secret key is sealed and approved by an owner; Turnstile checks
the newsletter form; the portal loads the scripts only when a slot is on;
the content security policy names the three providers' hosts. A fourth
slot, browser notifications (`push`, D-15.42): the private key is its
secret, approved by an owner; the public key is checked against it before
it can be switched on; no third-party script or host.

AC27, deletion (28 Nov 2026, D-15.4). In place: every table refuses
DELETE and TRUNCATE, enforced by a test; remove actions are records.
Erasure of personal data by two owners after retention (D-15.5): the
Data erasure page; personal data overwritten, records kept.

AC09, evidence for claims (28 Nov 2026, D-15.6). In place: live
statistics counted from the records (typed ones need evidence);
testimonials written by traders with recorded consent, chosen by the
editors, withdrawn at will; partner logos only with written permission on
file. Website screen, tab "Testimonials and partners".

AC21, support tickets (29 Nov 2026, D-15.7). In place: the Support
tickets screen (Traders group): the queue by status (pending, answered,
closed), one thread per ticket with its files, reply, take, close and
reopen; a TKT reference opens a ticket from Ctrl+K. Disputes of a breach
or a denied payout are decided there by a specialist of the desk that
made the call, appeals by its team lead; a reversal or a remedy is then
carried out through the approval flows. Traders: Support in the portal
menu, a new ticket with up to three files, the thread, close and appeal.
