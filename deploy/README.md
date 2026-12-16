# Production runbook (D-15.30)

One Linux server runs the whole platform with Docker Compose:
`compose.yaml`, `compose.live.yaml` (Twelve Data prices) and
`compose.prod.yaml` (production), behind one edge (Caddy) that serves three
names over HTTPS:

| Name | Serves | Who |
|---|---|---|
| `SITE_DOMAIN` (example: `pipridge.com`) | the public site and trader portal, the API under `/api` | everyone |
| `OFFICE_DOMAIN` (example: `office.pipridge.com`) | the Office | staff; addresses in `OFFICE_ALLOW` |
| `AUTH_DOMAIN` (example: `auth.pipridge.com`) | the sign in server (Keycloak) | everyone; its administration is refused |

Nothing else listens on the network. Certificates come from Let's Encrypt
and renew themselves.

## 1. Server

- Planned host: OVHcloud, Europe (outline, Project configuration).
- Linux, 64 bit, any distribution Docker supports (Ubuntu 24.04 LTS,
  Debian 13), 2 vCPU,
  4 GB memory (the platform uses about 1.1 GB idle, Keycloak 0.65 GB of
  it), 40 GB disk (images and build cache take about 4.5 GB).
- Docker Engine with the Compose plugin
  (https://docs.docker.com/engine/install/), git, curl.
- Firewall: inbound 22 (SSH, your addresses only), 80 and 443 (TCP), 443
  (UDP, HTTP/3). Port 80 must stay open: Let's Encrypt checks it.
- Clock in sync (systemd-timesyncd or chrony): sign in tokens and the
  engine's time checks depend on it.

## 2. DNS

Three A records (and AAAA if the server has IPv6) pointing at the server,
before the install: Let's Encrypt issues a certificate only for a name
that already resolves to the server.

## 3. Install

```
git clone https://github.com/asanaim/propfirm-engine.git && cd propfirm-engine
deploy/install.sh --site pipridge.com --office office.pipridge.com \
  --auth auth.pipridge.com --email ops@pipridge.com
```

It asks for the Twelve Data API key (or reads `TWELVE_DATA_API_KEY`), then:

1. checks Docker, memory and disk;
2. writes `.env.prod` with new random passwords and keys (readable by its
   owner only; never committed);
3. builds the images and starts every service, waiting until each is
   healthy;
4. sets up the sign in server for production: the real addresses, the
   development client and the demo logins removed, the staff cut off
   service account's own secret;
5. checks the site, the API, the sign in server and the Office through the
   edge, and that every service runs.

Keep a copy of `.env.prod` with the firm's other production secrets now,
encrypted with SOPS and age (decided), never in plain text off the server.
Losing `PROPFIRM_SECRETS_KEY` makes the stored payment secrets unreadable;
a restore needs the same file.

## 4. First owners

Each owner gets a login, then is named in `STAFF_OWNERS`:

```
deploy/owner-login.sh owner.a@pipridge.com "Owner A"
deploy/owner-login.sh owner.b@pipridge.com "Owner B"
```

Each prints a one time password (give it to the owner in person) and the
login's Keycloak id. Add one line to `.env.prod`:

```
STAFF_OWNERS=<id of A>=Owner A;<id of B>=Owner B
```

and run `deploy/install.sh` again. At the first sign in to the Office the
owner sets up an authenticator app and their own password; the Office then
asks for one more sign in, this time with the app's code (the set up
sign in carries no second factor). From then on the owners add staff in
the Office (two person rule).

Then, in the Office: payment providers, KYC provider, email, products and
the other settings (README, "Back office").

## 5. Update

```
git fetch && deploy/release.sh origin/main
```

A release is deployed only after the new code replays the live journal
identically (D-15.117). The script takes a backup, builds the new
revision's engine under its own name, copies the journal into a scratch
schema of the live database (the engine keeps running) and verifies it
with the new code: hash chain, then a full replay. Identical: it checks
the revision out and runs `deploy/install.sh`, which keeps `.env.prod`,
rebuilds what changed and restarts it; the database migrations run at the
API's start. Any difference, or a replay that is not possible (licensed
prices purged), stops before anything changes. Each run is logged in
`backups/releases.log`. `deploy/release.sh --check-only <revision>` runs
the check alone.

The copy needs free disk about the size of the journal for the minutes it
exists. `git pull && deploy/install.sh` still works, without the check.

## 6. Backup

```
deploy/backup.sh
```

Writes `backups/<UTC time>/`: the anchors (tamper evidence of the journal
and the audit trail), every database (pipridge's and the sign in server's)
and checksums, and deletes its folders older than 30 days (the databases
hold licensed prices, kept 30 days at most). Copy the folder off the
server, encrypted, every day, and keep those copies 30 days too (cron:
`15 2 * * * cd /srv/propfirm-engine && deploy/backup.sh`, then your copy
job). Valkey (working queues) and the certificates are not backed up: they
are rebuilt.

### Offsite, continuous (D-15.99)

The database archives every WAL segment (at least one a minute) to
Backblaze B2 through pgBackRest, encrypted on the server (AES-256) before
it leaves; `deploy/backup.sh` adds a full backup each Sunday and a
differential one the other nights. A lost server is restored to about a
minute before the loss. Kept 21 days of restore points; nothing older
than 28 days stays (licensed prices: 30).

Set up once (B2's price: 6.95 dollars per TB a month, the first 10 GB
free; the outline's figure):

1. Backblaze account; a private bucket, server-side encryption off (the
   data is encrypted before it leaves), lifecycle "Keep only the last
   version of the file" (pgBackRest deletes expired files itself; this
   makes B2 delete them too).
2. An application key for that bucket only, read and write.
3. In `.env.prod` (the bucket's endpoint shows its region, as in
   `s3.us-west-004.backblazeb2.com`):
   ```
   PGBACKREST_REPO1_TYPE=s3
   PGBACKREST_REPO1_S3_ENDPOINT=s3.us-west-004.backblazeb2.com
   PGBACKREST_REPO1_S3_REGION=us-west-004
   PGBACKREST_REPO1_S3_BUCKET=<bucket>
   PGBACKREST_REPO1_S3_KEY=<keyID>
   PGBACKREST_REPO1_S3_KEY_SECRET=<applicationKey>
   ```
4. `deploy/install.sh`: it creates the repository, checks archiving and
   takes the first full backup.
5. Keep `.env.prod` with the firm's other secrets, off this server:
   without `PGBACKREST_REPO1_CIPHER_PASS` and the B2 key no offsite backup
   can be read, and without `PROPFIRM_SECRETS_KEY` no stored payment
   secret.

`dc exec -u postgres postgres pgbackrest info` lists the backups and the
archive. Alerts: WalArchiveStale (no segment archived for 15 minutes;
PostgreSQL keeps them, so the disk fills) and OffsiteBackupMissing.
CI rehearses it on every pull request: archive, lose the server, restore
from the repository alone (`scripts/check_pitr.sh`).

The anchors are not in the database: copy each night's `backups/<time>/`
off the server too (step 5's place will do); a restore takes them back.

## 7. Restore

Onto an empty server (a new one, or this one after
`docker compose ... down -v`), with the same `.env.prod` and the code at
the backup's revision (`backups/<time>/revision`):

```
deploy/restore.sh backups/20261205T120000Z
deploy/install.sh
```

The restore checks the checksums, refuses a server whose database already
holds data, and ends by verifying the journal (`python -m
propfirm.service.verify`): the hash chain intact and a full replay
identical to the record, written to `backups/<time>/verify-after-restore.json`.
After a purge of licensed prices the replay is reported as not possible
and the chain is still checked.

### From the offsite repository (D-15.99)

The server is lost, or its database is: on an empty server (or after
`docker compose ... down -v`), with the lost server's `.env.prod` and the
code at a revision with the same migrations:

```
deploy/restore-offsite.sh backups/20261205T120000Z   # the latest copied off
deploy/install.sh
```

It restores to the end of the archive, starts a new backup history, puts
back the anchors of the folder given, and verifies the journal and the
audit trail as above. With the anchor bucket set up (section 13) the
anchors come from there as well, so no folder is needed to check the
journal against them. It refuses
a server that holds a database. It never restores to an earlier moment:
the engine refuses a journal older than its anchors.

## 8. Rollback

Code: `git checkout <previous revision> && deploy/install.sh`. A release
whose migrations already ran cannot be rolled back this way (migrations
only go forward): restore the backup taken before the update instead.

## 9. Operations

- All commands below start with
  `docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml`
  (here `dc`).
- State: `dc --profile platform ps`. Logs: `dc logs -f api` (any service).
- Keycloak administration (refused on the internet): its command line in
  the container, `dc exec keycloak /opt/keycloak/bin/kcadm.sh ...`
  (`deploy/owner-login.sh` shows the sign in); for the web console, a
  private compose file that publishes port 8080 on 127.0.0.1, reached
  through `ssh -L 8080:localhost:8080 server`, removed afterwards.
- Office from fixed addresses only: `OFFICE_ALLOW=203.0.113.0/24 198.51.100.7/32`
  in `.env.prod`, then `deploy/install.sh`.
- Licensed prices: within 30 days of cancelling Twelve Data, purge them
  (README, "Twelve Data").
- After a reboot every service starts by itself (`restart: unless-stopped`).

## 10. Rehearsal (5 Dec 2026)

`deploy/install.sh --rehearsal` (Caddy's own certificate authority, no
public DNS, a placeholder price key) on an empty Docker host, names
`site.pipridge.test`, `office.pipridge.test`, `auth.pipridge.test`
resolved to the host:

| Step | Result |
|---|---|
| Install from nothing (images built, every service healthy, sign in server set up, four checks) | 148 s |
| Second run (update path, nothing changed) | 27 s |
| Backup (anchors, both databases, checksums) | 128 KB |
| Restore onto emptied volumes, then install | 7 s, then 70 s |
| Restore with the journal check (6 Dec): 3,641 records | chain intact, replay identical; 11 s, 79 s with the install |
| Docker restarted (as a reboot) | every service back within 60 s |
| Trader login (made with kcadm): sign in at the site | profile page reached |
| Owner: one time password, authenticator set up, second sign in | Office opened as Owner |

Checked: HTTP redirects to HTTPS; HSTS sent; only ports 80 and 443 open;
the issuer is `https://AUTH_DOMAIN/realms/propfirm`; `/admin` on the sign in
server answers 403; the old development redirect address is refused; the
demo logins and the development client are gone; the built apps carry the
production sign in address.

Base images were already on the host (pulls not timed). The sandbox
needed its own proxy and certificate in the builds (a private compose file
passed with `PIPRIDGE_COMPOSE_EXTRA`); a normal server needs nothing of the
kind.

Found and fixed in the rehearsal:
- the sign in server reports ready before its first start completes; the
  set up job now retries its admin login for up to two minutes;
- the API refused the first sign in ("unknown signing key") when two
  requests fetched the sign in keys at once; one fetch now serves both;
- the install's checks went through any HTTP proxy set on the server; they
  now go straight to the edge;
- `.env.prod` was not ignored by git; it is now, with `backups/`;
- the Office lost the reason a sign in was refused when it signed out
  through Keycloak (a page reload); the reason is now kept for the tab.

## 11. Load test (acceptance test 6)

Run on the production server before launch, during the forex week (the
test uses only markets open at the time), at a quiet hour. It starts a
second engine on its own schema and stream, opens test accounts there
with two positions each, sends price updates one at a time and times each
from the stream to its decision committed in the journal; then it stops
that engine and removes everything it made. The platform's own data, its
engine and its anchors are not touched; the two engines share the CPU
while it runs.

    dc run --rm --no-deps engine /opt/venv/bin/python -m propfirm.service.loadtest \
        --accounts 5000 --symbols 30 --updates 600

It prints the median, 95th and 99th percentile and the slowest update,
and how many of its inputs the engine refused (0 expected). It passes when
the 99th percentile is 100 ms or less (D-15.97; `--bound-ms` changes it)
and exits 1 above. Record the result in `docs/data-room.md` (item 10) and
keep the printed line. The figure errs high by up to about a millisecond (the
journal is polled every 0.5 ms).

Development sandbox, 14 Dec 2026 (2 vCPU Xeon 2.1 GHz, PostgreSQL and
Valkey on the same host): 5,000 accounts, 30 symbols, 600 updates:
median 8.0 ms, 95th percentile 28.1 ms, 99th percentile 65.6 ms, slowest
117.8 ms (D-15.95).

## 12. Monitoring

Installed with the platform (D-15.96; configuration in
`deploy/monitoring/`):

- every pipridge process serves metrics on port 9100 inside the Compose
  network; Prometheus keeps them 30 days (2 GB at most) and evaluates the
  alert rules in `deploy/monitoring/alerts.yml`;
- Alertmanager emails each alert, and again when it clears, to
  `ALERT_EMAILS` (comma-separated, in `.env.prod`), else
  `NEWS_ALERT_EMAILS`, else `ACME_EMAIL` (D-15.97), through the SMTP
  settings the platform's own email uses (Amazon SES); critical alerts
  repeat every hour, warnings every 4 hours. Without SMTP nothing is
  sent: set it, then `deploy/install.sh`;
- Grafana, on this server's own address only:
  `ssh -L 3000:localhost:3000 server`, then `http://localhost:3000`, user
  `admin`, password `GRAFANA_ADMIN_PASSWORD` in `.env.prod`. The
  "pipridge operations" dashboard shows the services, the alerts firing,
  the price to decision time, the price age per open symbol, the API, the
  host and the last backup.

Alerts (critical: traders are or may be affected now):

| Alert | When | Severity |
| --- | --- | --- |
| EngineDown, ApiDown | not answering for 1 minute | critical |
| PriceConnectorDown | the Twelve Data connector not answering for 2 minutes | critical |
| EngineStalled | markets open and nothing journaled for 2 minutes | critical |
| PriceStale | no price for an open symbol for 5 minutes (age above 2 minutes, held 3) | critical |
| LifecycleStopped | the API's lifecycle loop (passes, payouts, notifications) stopped | critical |
| DiskCritical | under 5% of the disk free | critical |
| DecisionsSlow | price to decision 99th percentile above 250 ms for 10 minutes | warning |
| SymbolsFrozen | an open symbol frozen by a price guard for 5 minutes | warning |
| ServiceDown | another service not answering for 5 minutes | warning |
| ApiErrors, ApiSlow | over 2% of answers 5xx; 95th percentile above 1 s | warning |
| ErrorsLogged | over 10 errors logged by one process in 10 minutes | warning |
| BackgroundLoopStopped | another API loop idle for 10 minutes | warning |
| DiskLow, MemoryLow | under 15% of the disk, under 10% of memory | warning |
| BackupMissing | no backup in 26 hours, or none yet | warning |
| OffsiteBackupMissing | no offsite backup in 26 hours, or none set up | warning |
| WalArchiveStale | no WAL segment archived offsite for 15 minutes | warning |
| Watchdog | always; sent only to `HEARTBEAT_URL`, never by email | none |

The thresholds are the firm's defaults: change them in
`deploy/monitoring/alerts.yml` (CI checks the file and its tests,
`scripts/check_monitoring.sh`), then `dc restart prometheus`.

### Checks from outside the host (D-15.97)

Nothing on the host can report the host down or cut off. Two free
services do, set up once by the operator (about 15 minutes, no card):

1. **Heartbeat, Healthchecks.io** (free plan, 20 checks; the software is
   open source, so it can be self-hosted later). Create a check: period 5
   minutes, grace 5 minutes, email to the alert addresses. Put its ping
   URL in `.env.prod` as `HEARTBEAT_URL=https://hc-ping.com/...`, then
   `deploy/install.sh`. Alertmanager pings it every minute with the
   always-firing Watchdog alert; when the host, Prometheus or
   Alertmanager stops, the pings stop and Healthchecks emails within
   about 10 minutes.
2. **Uptime, UptimeRobot** (free plan, 50 monitors, 5-minute checks,
   commercial use allowed by its terms). Monitors, each emailing the
   alert addresses:
   - keyword monitor on `https://SITE_DOMAIN/api/health`, keyword `"ok"`;
   - HTTP monitor on `https://SITE_DOMAIN/`;
   - HTTP monitor on `https://AUTH_DOMAIN/realms/propfirm/.well-known/openid-configuration`;
   - SSL and domain expiry alerts on both names (14 days ahead).
   The Office is not monitored from outside: it answers only from the
   allowed addresses (`OFFICE_ALLOW`).
   Its 30-day and 90-day uptime figures are the evidence run's uptime
   (data room item 19). Publish its free public status page with these
   monitors and put its address in the Office (Settings, General, Status
   url): the site's footer links it as "System status", and it answers
   when this server does not (D-15.103).

Both are replaceable: Uptime Kuma on a second small host does the same
for the price of that host.

## 13. Anchors in a write-once bucket (D-15.100)

The anchors (the journal's and the audit trail's tamper evidence) are
written to a file on this server and, once set up, to a Backblaze B2
bucket with Object Lock in compliance mode: no one, the account owner
included, can change or delete them for six years. The engine and the
auditor read both, which must agree; the engine does not start on anchors
it cannot read (a B2 outage at a restart delays the start; the running
engine is not affected). The bucket gets each journal anchor when the next
one is written (every 10 minutes), so a server restored from the offsite
backup never lacks a record the bucket names.

Set up once (the bucket holds about 10 MB a year: inside B2's free 10 GB):

1. A new private bucket with **Object Lock enabled** (it can be turned on
   only when the bucket is made), no default retention.
2. An application key for that bucket only, with read, list and write,
   **not delete**.
3. In `.env.prod`:
   ```
   PROPFIRM_ANCHOR_S3_ENDPOINT=https://s3.us-west-004.backblazeb2.com
   PROPFIRM_ANCHOR_S3_REGION=us-west-004
   PROPFIRM_ANCHOR_S3_BUCKET=<bucket>
   PROPFIRM_ANCHOR_S3_KEY=<keyID>
   PROPFIRM_ANCHOR_S3_KEY_SECRET=<applicationKey>
   ```
4. `deploy/install.sh`: it writes a test object locked for a day and
   stops unless its deletion is refused, then starts the engine on both.

Alert AnchorsNotPublished: no anchor reached the store for 30 minutes
(trading goes on; the anchors wait and are sent when it answers).
The bucket cannot be emptied or removed before the last retention ends:
a buyer takes over the account, or copies it (data room item 15).
