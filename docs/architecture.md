# Architecture, as built

What runs, how data moves between the parts and where trust changes hands.
Written from the code and the Compose files on 14 Dec 2026 (data room item
11, D-15.91). The design intent is in `docs/functional-outline.md`; the
dated decisions are in `docs/decisions.md`; the tables are in
`docs/data-dictionary.md` and the HTTP operations in `docs/api-reference.md`,
both generated from the code and checked in CI.

## 1. Processes

One Linux host runs every process as a container (`compose.yaml`, with
`compose.live.yaml` and `compose.prod.yaml` in production; `deploy/install.sh`
starts them).

| Service | Runs | Writes | Reads |
| --- | --- | --- | --- |
| `edge` | Caddy: HTTPS for three names (site, Office, sign in), certificates from Let's Encrypt | nothing | requests from the internet |
| `portal` | The trader site: the built React app served by Caddy, `/api` forwarded to `api` | nothing | `api` |
| `backoffice` | The Office (staff app): as `portal` | nothing | `api` |
| `keycloak` | Sign in for traders and staff (OpenID Connect), its own PostgreSQL database | its database | `postgres` |
| `api` | FastAPI (`propfirm.api.main`): every HTTP operation | customer, settings, staff and audit schemas; engine inputs (Valkey stream) | all schemas, the live state in Valkey |
| `engine` | The rule engine (`propfirm.service.engine`): the only writer of the journal | `engine` schema (journal, checkpoints, ledger); live state in Valkey; anchors file | the Valkey input stream |
| `projector` | Per-account history and one-minute bars from the journal | `engine_read` schema | `engine` schema |
| `scheduler` | Clock ticks (every second) and checkpoints (every 10 minutes) into the engine's input stream | the Valkey input stream | |
| `twelvedata` | Licensed prices (production) | the Valkey stream (candidates when routed), its own licensed price store | Twelve Data |
| `router` | Chooses the active price provider per symbol and alone writes prices to the engine's stream (AC24, D-15.15) | the Valkey input stream | provider candidates |
| `auditor` | Checks the security audit chain and writes its anchors | anchors file | `audit` schema |
| `feeder` | Synthetic prices, development only; never started in production (`compose.live.yaml`) | the Valkey input stream | |
| `postgres` | PostgreSQL: every schema below; in production with pgBackRest, archiving every WAL segment to Backblaze B2 (D-15.99) | the B2 repository, encrypted | |
| `valkey` | Valkey: the engine's input stream, the live state, caches, rate limits | | |
| `prometheus` | Prometheus (production): scrapes every process's metrics on port 9100 and the host; evaluates the alert rules (`deploy/monitoring/`, D-15.96) | its own volume, 30 days | the processes above, `node-exporter` |
| `alertmanager` | Sends alerts by email through the platform's SMTP (`ALERT_EMAILS`) | its own volume | `prometheus` |
| `node-exporter` | The host's disk, memory and CPU; the last backup's time | nothing | the host (read only), `backups/metrics/` |
| `grafana` | Dashboards for staff, on the server's own address only | its own volume | `prometheus` |

## 2. Data flow

```mermaid
flowchart LR
  subgraph Internet
    T[Trader browser]
    S[Staff browser]
    TD[Twelve Data]
    PAY[Payment and KYC providers]
  end
  subgraph Host
    E[edge: Caddy]
    P[portal]
    O[backoffice]
    K[keycloak]
    A[api]
    V[(valkey)]
    EN[engine]
    PR[projector]
    SC[scheduler]
    TW[twelvedata]
    RT[router]
    AU[auditor]
    DB[(postgres)]
    AN[(anchors file)]
  end
  T --> E --> P --> A
  S --> E --> O --> A
  T & S --> E --> K
  TD --> TW --> V
  V --> RT --> V
  SC --> V
  A -- inputs --> V
  V -- inputs --> EN
  EN -- journal, ledger --> DB
  EN -- live state --> V
  EN --> AN
  V -- live state --> A
  DB -- journal --> PR --> DB
  A <--> DB
  PAY -- signed notices --> E --> A
  A -- invoices, checks, payouts --> PAY
  AU --> DB
  AU --> AN
```

**Trading.** A trader's order reaches `api`, which checks the token and the
account's owner, then adds an input to the Valkey stream through the gateway
(`propfirm.service.gateway`). The engine reads inputs in stream order,
decides, appends the record to the journal in PostgreSQL and republishes the
live state to Valkey; the gateway finds the outcome by the stream entry id
and answers. Prices, clock ticks and policy changes reach the engine by the
same stream, so the journal alone replays to the same state (CLAUDE.md:
same inputs, identical outputs).

**Reading.** Account pages read the live state from Valkey; history and
bars come from `engine_read`, rebuilt from the journal by the projector at
any time.

**Money.** An order creates an invoice with the payment rail (sandbox,
manual or NOWPayments; `customers/rails.py`). The provider's signed notice
marks it paid; the account is then opened through an engine input. Payouts
are approved by staff, taken from the account by an engine input and sent
by the payout rail. The double-entry ledger in the engine schema is the
record of each account's money; the firm's books (`customers/books.py`) are
in the customer schema.

## 3. Stores

| Schema | Holds | Written by |
| --- | --- | --- |
| `engine` | Journal (hash chained), checkpoints, the ledger | `engine` only |
| `engine_read` | Account history, bars; rebuildable from the journal | `projector` |
| `customers` | Customers (personal data), orders, accounts, payouts, tickets, books, notices; 58 migrations, mostly append only | `api` |
| `settings` | Administrator setting changes and their proposals, policy pages, news | `api` |
| `staff` | Staff directory, grants, desk messages | `api` |
| `audit` | Security audit trail, hash chained | `api`; checked by `auditor` |
| Licensed prices | Twelve Data updates keyed by update id, purgeable within 30 days of cancelling (CLAUDE.md) | `twelvedata` |

Append only tables carry a trigger that refuses UPDATE and DELETE; a
correction is a new linked record. Personal data is erased by the erasure
job (`customers/erasure.py`) in the tables built for it.

## 4. Trust boundaries

| Boundary | Control |
| --- | --- |
| Internet to host | Only the edge listens (ports 80 and 443); every other port binding is removed in production (`compose.prod.yaml`). HTTPS with HSTS. Grafana listens on 127.0.0.1 only (an SSH tunnel); metrics ports stay inside the Compose network. |
| Internet to the Office | The Office name answers only from the allowed addresses (`OFFICE_ALLOW`); others get 403 at the edge. |
| Internet to Keycloak | Its administration console is refused at the edge; it is administered on the host. |
| Browser to API | Every operation but the public ones needs a Keycloak access token, checked by `api` (`api/auth.py`): trader roles for `/me` and an account's owner for its records; staff permissions from the staff directory for `/staff` and `/admin`. Money and setting changes need a second person where the policy says so (`customers/four_eyes.py`, settings proposals). Sensitive steps need a fresh second-factor sign in. |
| Providers to API | Payment notices are accepted only with a valid signature (HMAC, compared in constant time); the KYC result likewise. |
| API to engine | The API never writes the journal; it only adds inputs. The engine decides. |
| Database operators | The journal and the audit trail are hash chained, and their heads are copied to anchors outside the database; a rewrite or roll back before the latest anchor is detected at start and by the auditor. In production the anchors are also written to a Backblaze B2 bucket with Object Lock in compliance mode, which no one, the account owner included, can change or delete for six years (D-15.100). |
| Secrets | Created new by `deploy/install.sh` for each installation; the start refuses a missing one; none has a production default. CI scans the tree for secrets. |

## 5. What is not here

- One host only: no replica, no second site. Backups and restore:
  `deploy/backup.sh`, `deploy/restore.sh`, `deploy/restore-offsite.sh`
  (to about a minute before a loss, from Backblaze B2), `docs/runbooks.md`.
- Monitoring from outside the host runs on two outside services, not on
  a second host of the firm's: a heartbeat (Healthchecks.io) pinged every
  minute by Alertmanager, and site checks (UptimeRobot) (D-15.97).
- The anchor bucket, and the real payment, payout and identity accounts
  (NOWPayments, Didit), await the operator.
