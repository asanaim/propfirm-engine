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
| O17 | Search Console (SEO engine M5) | 1. search.google.com/search-console: add a Domain property for the site's domain and verify it with the DNS TXT record at the registrar. 2. console.cloud.google.com: a project, enable "Google Search Console API", then IAM and Admin, Service accounts: create one and add a JSON key. 3. Back in Search Console, Settings, Users and permissions: add the service account's email as a Restricted user. 4. On the server: the key file where the engine can read it, `SEO_GSC_SERVICE_ACCOUNT_FILE` set to its path and `SEO_GSC_PROPERTY=sc-domain:<domain>` in `.env.prod` | free | `docs/modules/M5.md` |
| O18 | Bing Webmaster Tools (SEO engine M5) | 1. bing.com/webmasters: sign in and add the site, or import it from Search Console (after O17), and verify it. 2. Settings, API access: generate the API key. 3. `SEO_BING_API_KEY` (or `SEO_BING_API_KEY_FILE`) and `SEO_SITE_URL=https://<domain>` in `.env.prod` | free | `docs/modules/M5.md` |
| O19 | Funded contract terms | Once counsel settles C2: the contracting company's legal name and the governing law in `config/policy.toml`, `[contract] firm_name` and `governing_law`, then `deploy/release.sh`. Until both are set no funded contract is issued outside the sandbox: funded onboardings wait at "contract", the Office says so on each one and on admins' work lists, and they continue by themselves on the next round after the release (D-15.153) | none | `config/policy.toml`; counsel C2 |
| O20 | Google API key for page speed (SEO engine M3) | 1. console.cloud.google.com, the same project as O17: APIs and Services, enable "PageSpeed Insights API" and "Chrome UX Report API". 2. Credentials: create an API key and restrict it to those two APIs. 3. `SEO_GOOGLE_API_KEY` (or `SEO_GOOGLE_API_KEY_FILE`) and `SEO_SITE_URL=https://<domain>` in `.env.prod` | free | `docs/modules/M3.md` |
| O21 | Crawler log and index checks (SEO engine M4) | 1. In `deploy/Caddyfile`, give the site block `log { output file /var/log/caddy/access.log; format json }`, and behind Cloudflare set `trusted_proxies` to Cloudflare's ranges so `client_ip` is the visitor's address; release. 2. Mount the log folder read only into the engine's container and set `SEO_ACCESS_LOG=/var/log/caddy/access*.log` in `.env.prod`. 3. If the first `index_daily` run stops with HTTP 403, make the Search Console service account (O17) a Full user of the property | free | `docs/modules/M4.md` |
| O22 | DataForSEO account (SEO engine M6 to M8; Naim chose it 19 Dec 2026) | 1. dataforseo.com: open the account in the operator's name and pay the $50 minimum deposit. 2. API Access: copy the API login and password. 3. `SEO_DATAFORSEO_LOGIN` and `SEO_DATAFORSEO_PASSWORD` (or their `_FILE` forms) in `.env.prod`. The engine never spends more than `SEO_CAP_DATAFORSEO_CENTS` a month (default $20) | $50 deposit, about $2 a month | `docs/modules/M6.md` |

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

## 6. Owner: server files from the audit of 18 Dec 2026

These findings of the hard audit need changes only in the deployment files
(the compose files, `deploy/` and the CI workflows), which stay the owner's
(D-15.123, D-15.130, D-15.132, D-15.133, D-15.140). All code findings are
merged (D-15.117 to D-15.142). Do them before launch; S1 to S3 matter most.

| # | Audit | What | How | Where |
| --- | --- | --- | --- | --- |
| S1 | M7 | One database superuser for every service; Valkey has no password, on one network | A role per service: only the engine inserts into the journal and the ledger, the API reads them; a Valkey ACL user per producer; Keycloak, Grafana and the web containers on networks of their own | `compose.prod.yaml` (`x-db-url`), `compose.yaml` (valkey), `deploy/postgres-init.sh` |
| S2 | M15 | The edge trusts private addresses for `X-Forwarded-For`, so a visitor can set their own address, or behind Cloudflare all share one | Remove `trusted_proxies static private_ranges` from the edge; behind Cloudflare, trust only Cloudflare's ranges with `client_ip_headers CF-Connecting-IP`; `trusted_proxies_strict` on the inner Caddy. Test on the live server over IPv6 or Cloudflare (the audit could not) | `deploy/Caddyfile`, `web/Caddyfile` |
| S3 | M16 | A request straight to the server can name its own country once `PROPFIRM_COUNTRY_HEADER` is set (registration block, account sharing check, consent banner) | Before setting that variable: remove `cf-ipcountry`, `cf-iplatitude` and `cf-iplongitude` from requests that do not come from Cloudflare, and let only Cloudflare's ranges reach ports 80 and 443 | `deploy/Caddyfile`; the server's firewall |
| S4 | L8, L12 | A broken audit or journal chain raises no alert; the audit trail's copy goes only to stdout | Critical alerts on `propfirm_engine_chain_ok == 0` and on `propfirm_audit_chain_ok == 0 and propfirm_audit_checked_timestamp_seconds > 0` (the auditor's gauge, D-15.146), and a warning when `time() - propfirm_audit_checked_timestamp_seconds > 600` (no pass for 10 minutes); send the audit trail to a store off the server | `deploy/monitoring/alerts.yml` |
| S5 | M9 | Valkey has no memory limit | `maxmemory` with `maxmemory-policy noeviction`, and an alert on its memory use | `compose.yaml` (valkey) |
| S6 | M12 | Large requests still reach the API before it refuses them | `request_body { max_size 1MB }` on `/webhooks/*` and 25MB elsewhere, the API's own caps | `deploy/Caddyfile` |
| S7 | M11 | Backups keep licensed prices past the licence limit: local dumps 30 days, pgBackRest 28 days of WAL after the purge | Keep retention under the licence limit less the purge delay, or after a purge take a full backup, expire older ones and delete older local dumps | `deploy/backup.sh`, pgBackRest settings |
| S8 | M1 | The Office answers every address when `OFFICE_ALLOW` is unset (default `0.0.0.0/0 ::/0`) | Make it required in production (`${OFFICE_ALLOW:?}`) and set it (O11) | `compose.prod.yaml` |
| S9 | L10 | With the anchor bucket on, `restore.sh` always ends "rolled back", and nothing says so | Write the step down, or refuse the bucket without pgBackRest | `deploy/restore.sh`, `deploy/README.md` |
| S10 | L11 | `release.sh` puts the superuser address and password on the command line | Pass it by variable name or `--env-file` | `deploy/release.sh` |
| S11 | L13 | Images, the uv binary and CI actions are pinned by tag; workflows grant default permissions | Pin by digest; give each workflow `permissions:` with only what it needs | `compose.yaml`, `Dockerfile`, `.github/workflows/` |

Optional: a separate Keycloak realm for staff (D-14.19, D-15.135) also
keeps a trader's session out of the Office; the Office already asks again
for the password without it.

## 7. Code

None left from the review of 15 Dec 2026 or the audit of 18 Dec 2026: the
audit trail's chain gauge (audit L8) is D-15.146.
New work comes from the items above (the feed trial, the evidence run, the
penetration test's findings).
