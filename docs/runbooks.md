# Runbooks: incident, price feed outage, keys and secrets

For a production server installed with `deploy/install.sh`. `dc` stands
for
`docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml`,
run in the repository folder on the server (`deploy/README.md`,
"Operations"). Other runbooks: deploy, update, backup, restore, rollback
(`deploy/README.md`); purge of licensed prices (`README.md`, "Twelve
Data"); leaver (`README.md`, "Staff directory"); first owners
(`deploy/README.md`).

Alerts come by email from Alertmanager (`ALERT_EMAILS`; D-15.96); each
names the section to follow. Grafana (`deploy/README.md`, section 12)
shows what the engine, the API, the price feed and the host are doing.

A host that is down or cut off is reported from outside: Healthchecks.io
when the heartbeat stops, UptimeRobot when the site stops answering
(D-15.97; set up in `deploy/README.md`, section 12).

Incidents are recorded in the Office (Risk, Incidents; D-15.102). There
is no automatic time extension after an outage, by decision: the terms
give none (D-15.93).

## 1. Incident

An incident is anything that stops traders trading, paying or being paid,
or that may expose data: the site or sign in unreachable, prices stopped,
wrong decisions, a broken audit chain, a leaked secret.

### 1.1 First 15 minutes

1. Open the incident in the Office (Risk, Incidents; D-15.102): class,
   severity (sev1: traders cannot trade or be paid), what is known. If
   the Office itself is down, keep a written log (time in UTC, what was
   seen, who did what) and copy it into the record once it is back.
2. Name one person in charge (the record's commander; the opener until
   another is named). Owners decide on anything that touches money or
   traders' accounts.
3. See what runs: the alert email, Grafana's "pipridge operations"
   dashboard, then
   ```
   dc --profile platform ps
   curl -fsS https://SITE_DOMAIN/api/health
   ```
   A service not `running` or not `healthy`: `dc logs --tail 200 <service>`.
4. Decide whether traders must be kept out while it is fixed. The
   maintenance page (Office, Settings, Website, "Maintenance and
   registration"; a second admin approves, rule AC17) stops registration and sales; trading continues. If trading
   itself must stop, stop the engine: `dc stop engine`. Open positions
   then keep their last price and nothing is decided until it starts
   again (outline CC-5). Do this only on an owner's decision.

### 1.2 By kind

| Seen | Where to look | Action |
| --- | --- | --- |
| A service restarts again and again | `dc logs <service>` | Fix the cause; `deploy/install.sh` restarts and checks all |
| Engine refuses to start: journal rolled back or replaced | engine log; anchors | Do not start it on that database. Restore the last good backup (`deploy/README.md`, Restore); the restore ends with the journal check |
| Engine does not start: "anchor bucket unreachable" or "anchors not listed" | engine log; B2 status page | Not tampering: the anchor bucket cannot be read (D-15.100). Wait for B2, or check the key and bucket in `.env.prod` (`deploy/install.sh` checks them). The engine retries on its own restarts |
| Red banner "audit chain broken" in the Office (Risk, Security log); `audit.chain_broken` in the SIEM | `dc exec auditor /opt/venv/bin/python -m propfirm.audit.service --verify` | Treat as a breach (1.3). Anchoring has stopped until it is resolved |
| Prices stopped or wrong | Office, Risk, Price feeds | Section 2 |
| Sign in fails for everyone | `dc logs keycloak`; `https://AUTH_DOMAIN/realms/propfirm/.well-known/openid-configuration` | Keycloak database or certificate; `deploy/install.sh` reruns its set up |
| Payment or payout provider fails | api log; Office, Finance, Payment methods | Disable the method by proposal (two person rule) so traders are not charged into a failing rail |
| Disk full | `df -h`; `docker system df` | `docker builder prune`; old backups go after 30 days by themselves |
| A secret leaked | | Section 3, for that secret, at once |

### 1.3 Data exposure or tampering

1. Keep evidence: copy `dc logs` of every service and take a backup
   (`deploy/backup.sh`) before changing anything.
2. Rotate every secret that may be known (section 3).
3. Owners decide on notice to traders and authorities. The duty and its
   deadline depend on the operator's country (for the EU's GDPR, 72 hours
   to the authority): the operator's counsel confirms.

### 1.4 After

- Traders whose accounts were hit by an outage the firm caused: no time
  is extended (D-15.93); a breach the firm caused is remediated through
  its own record (a bad-price correction, a dispute), linked to the
  incident by a note, and each account affected is added to the record.
- In the record: move it to resolved, write the review (root cause, what
  traders saw), add a corrective action for each change, each with an
  owner, and mark each done. A team lead or above then closes it; it
  cannot close before. A change of code or setting follows the usual pull
  request or proposal.

## 2. Price feed outage

The engine freezes a symbol whose prices stop (gap guard) and refuses
orders on a stale quote; positions keep their last price, nothing
triggers on a stale price, and checks resume on the first fresh price
(outline CC-5, M09). So an outage stops trading on the symbols hit; it
does not make wrong decisions.

### 2.1 What runs by itself

- Two price routers share a lease; if the leader stops, the other takes
  over within 3 s (D-15.16).
- With a backup provider set, each symbol fails over after 10 s of
  silence from the main and comes back 30 s after the main recovers
  (D-15.15). Every failover and halt notifies the risk desk and is kept in
  `feed_events`.
- Crypto: a silent websocket is filled from Twelve Data's REST price every
  5 s while the market is open (D-15.16).
- A divergence beyond 50 bp between main and backup halts the symbol until
  they agree again.

The backup is "none" at installation: using OANDA's prices for traders
needs OANDA's written consent or a paid licence (D-15.15). Until one is
set, a whole Twelve Data outage freezes every symbol.

### 2.2 Steps

1. Office, Risk, Price feeds: which symbols, which provider, since when;
   whether the router runs.
2. Logs: `dc logs --tail 200 twelvedata router`. A key or subscription
   problem shows here (authentication refused, credits used up).
3. Twelve Data's own status page and account: outage, unpaid
   subscription, credit limit.
4. Connector or router stopped: `dc up -d twelvedata router`.
5. Outage at Twelve Data with a licensed backup available: propose the
   backup in Price feeds (a second admin or owner approves, AC24).
6. Long outage: owners decide whether to put up the maintenance page and
   what to tell traders. Frozen symbols need nothing done to positions.
7. After: note the duration per symbol (Price feeds history) for the
   affected accounts (1.4) and for the feed's quality record.

## 3. Keys and secrets

Every secret below is in `.env.prod` on the server, except those entered
in the Office. Keep the new `.env.prod` in the firm's secret store
(encrypted with SOPS and age, `deploy/README.md`) after each change.
Rotate on a leak at once; otherwise once a year and when a person who
knew one leaves.

| Secret | Rotation | Effect while rotating |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | `dc exec postgres psql -U propfirm -c "ALTER ROLE propfirm PASSWORD 'NEW'"`, then the new value in `.env.prod`, then `deploy/install.sh` | Services restart with the new value: a minute of restarts |
| `KEYCLOAK_DB_PASSWORD` | `dc exec postgres psql -U propfirm -c "ALTER ROLE keycloak PASSWORD 'NEW'"`, then `.env.prod`, then `deploy/install.sh` | Sign in restarts |
| `KEYCLOAK_ADMIN_PASSWORD` | Used only at Keycloak's first start. Change it with `dc exec keycloak /opt/keycloak/bin/kcadm.sh` (`set-password` for user `admin` in realm `master`, after logging in with the old one), then put the new value in `.env.prod`: the set up job logs in with it | None |
| `STAFF_IDP_CLIENT_SECRET` | New value in `.env.prod`, then `deploy/install.sh`: its set up job gives the cut off client the new secret and the API restarts with it | Leaver cut offs fail for the minute between the two |
| `TWELVE_DATA_API_KEY` | New key in Twelve Data's account, then `.env.prod`, then `deploy/install.sh` | Prices pause while the connector restarts; symbols freeze and resume |
| `PROPFIRM_SECRETS_KEY` (encrypts the payment, withdrawal, captcha and push secrets entered in the Office) | 1. In `.env.prod`: the new key (`head -c 32 /dev/urandom \| base64`) as `PROPFIRM_SECRETS_KEY`, the previous one as `PROPFIRM_SECRETS_KEY_OLD`; `deploy/install.sh`. 2. `dc run --rm --no-deps api /opt/venv/bin/python -m propfirm.settings.rekey --by <your Office login id, as in STAFF_OWNERS> --reason "<why>"` (try `--dry-run` first): every secret is sealed again under the new key and recorded in the setting history under your login id, marked as named at the host (D-15.141). 3. Remove `PROPFIRM_SECRETS_KEY_OLD`; `deploy/install.sh`; keep the new `.env.prod` off the server (D-15.101) | None: the old key opens every secret until step 2 has sealed them all again. A secret the run reports unreadable (neither key opens it) must be entered again in the Office | <!-- pragma: allowlist secret -->
| Backblaze B2 application keys (`PGBACKREST_REPO1_S3_KEY*`, `PROPFIRM_ANCHOR_S3_KEY*`) | Make a new key in B2 with the same bucket and capabilities, put it in `.env.prod`, `deploy/install.sh` (it checks both), then delete the old key in B2. Never change `PGBACKREST_REPO1_CIPHER_PASS`: the backups already taken need it | None |
| Payment, withdrawal and captcha provider secrets | New secret at the provider, then a proposal in the Office replacing it (owner approves) | The old secret works until the provider revokes it |
| Documents key (`document_key` in the database, or `PROPFIRM_DOCUMENTS_KEY`) | Do not rotate: every certificate already issued is checked with it, and a new key makes all of them fail the public check. If it leaked, anyone can forge a verification code for an existing record id; a forged code still shows only what that record says. Rotate only on an owner's decision, accepting that old certificates stop verifying | |
| Keycloak's signing keys | Keycloak, realm `propfirm`, Realm settings, Keys: add a new RSA key with a higher priority, wait one access token lifetime, then disable the old one. The API fetches the new key on its first use (`api/auth.py`) | None |
| Owners' and staff logins | Each person changes their own password and authenticator; a leaver is cut off by the platform (`README.md`, Staff directory) | |
| Server SSH keys, DNS and registrar, GitHub, vendor accounts | At each provider, with two factor sign in on every one | |

After any rotation: `deploy/install.sh` (its four checks pass), one test
sign in to the site and the Office, and a note in the incident log or the
operations log of what was rotated and when.
