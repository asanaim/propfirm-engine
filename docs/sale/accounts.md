# Accounts and how each moves to a buyer

Data room item 15, owner to-do B4 (D-15.105; the owner confirmed the list on 16 Dec 2026, D-15.107). Every account the platform
needs, who should hold it, and how a buyer takes it over. The principle
(review v3): no account depends on the seller; the buyer opens its own
wherever a vendor's terms tie an account to a business, and the seller
holds only what can move.

| Account | Needed for | Holder today | Rule | How it moves |
| --- | --- | --- | --- | --- |
| GitHub repository `asanaim/propfirm-engine` | The code and its history | The owner | Seller's until the sale | Transferred to the buyer's GitHub account or organisation (repository settings, transfer), or delivered as a full clone with history |
| Domain names (`pipridge`) | The site, Office and sign-in addresses | Not registered (O2) | Registered on a registrar account in the owner's name | Registrar transfer with its authorisation code, or a change of the account's holder |
| Server (OVHcloud or another) | Hosting | Not opened (O1) | The buyer's own | Not moved: the buyer installs on its server and restores from the offsite backup (`deploy/restore-offsite.sh`) |
| Backblaze B2, backup bucket | Offsite database backup | Not opened (O14) | The operator's | The buyer opens its own and takes a first full backup; the seller's bucket is deleted after handover |
| Backblaze B2, anchor bucket (Object Lock) | Tamper evidence (D-15.100) | Not opened (O16) | The operator's | Locked objects cannot be deleted for six years: the account itself is handed over (its email and keys changed to the buyer's), or kept by the seller as a read-only record and the buyer starts its own |
| Amazon Web Services (SES) | Email | Not opened (O4) | The operator's, tied to the sending domain | The buyer opens its own and verifies the domain (SPF, DKIM, DMARC; `docs/email-authentication.md`) |
| Twelve Data | Prices | Not opened (O8) | Licensed per subscriber: always the operator's own (CLAUDE.md, data licensing) | Not moved: the buyer subscribes; prices stored under the seller's key are purged within 30 days of its cancelling |
| NOWPayments | Crypto payments | Not opened (O9) | The operator's (merchant identity checks) | Not moved: the buyer opens its own and enters its keys in the Office |
| Didit | Identity checks | Not opened (O10) | The operator's | Not moved: the buyer opens its own; its keys in `.env.prod` |
| Healthchecks.io, UptimeRobot | Monitoring from outside | Not opened (O5, O6) | The operator's | Not moved: the buyer makes them again (15 minutes, `deploy/README.md`, section 12) |
| Keycloak administrator, Grafana, the Office owners | Sign-in and administration | Made by `deploy/install.sh` on each server | The operator's | Made anew on the buyer's server; the seller keeps none |

Secrets: every key and password lives in the server's `.env.prod`, never
in the repository. On a sale the buyer generates its own; the seller
destroys its copies after handover and confirms it in writing.
