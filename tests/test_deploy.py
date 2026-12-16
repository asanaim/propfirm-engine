"""The production deployment (D-15.30): compose.prod.yaml over compose.yaml and
compose.live.yaml, the edge's Caddyfile and the install, backup and restore
scripts. The merged configuration is resolved by Docker Compose itself, as
deploy/install.sh resolves it."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = ["compose.yaml", "compose.live.yaml", "compose.prod.yaml"]
SETTINGS = {
    "SITE_DOMAIN": "site.example.test",
    "OFFICE_DOMAIN": "office.example.test",
    "AUTH_DOMAIN": "auth.example.test",
    "ACME_EMAIL": "ops@example.test",
    "POSTGRES_PASSWORD": "pg-secret",  # pragma: allowlist secret (a test value)
    "KEYCLOAK_DB_PASSWORD": "kc-db-secret",  # pragma: allowlist secret (a test value)
    "KEYCLOAK_ADMIN_PASSWORD": "kc-admin-secret",  # pragma: allowlist secret (a test value)
    "STAFF_IDP_CLIENT_SECRET": "cutoff-secret",  # pragma: allowlist secret (a test value)
    "PROPFIRM_SECRETS_KEY": "secrets-key",  # pragma: allowlist secret (a test value)
    "TWELVE_DATA_API_KEY": "td-key",  # pragma: allowlist secret (a test value)
    "GRAFANA_ADMIN_PASSWORD": "grafana-secret",  # pragma: allowlist secret (a test value)
    "PGBACKREST_REPO1_CIPHER_PASS": "cipher-pass",  # pragma: allowlist secret (a test value)
}
compose_missing = shutil.which("docker") is None
needs_compose = pytest.mark.skipif(compose_missing, reason="Docker Compose is not installed")


def _config(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    command = ["docker", "compose", "--project-directory", str(ROOT)]
    for name in FILES:
        command += ["-f", str(ROOT / name)]
    command += ["--profile", "platform", "--profile", "setup", "config", "--format", "json"]
    # only the given settings: nothing from the developer's own .env
    clean = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": "/tmp", **env}
    return subprocess.run(command, capture_output=True, text=True, env=clean, check=False)


@pytest.fixture(scope="module")
def services() -> dict[str, Any]:
    if compose_missing:
        pytest.skip("Docker Compose is not installed")
    done = _config(SETTINGS)
    assert done.returncode == 0, done.stderr
    resolved: dict[str, Any] = json.loads(done.stdout)["services"]
    return resolved


@needs_compose
def test_only_the_edge_listens_on_the_network(services: dict[str, Any]) -> None:
    published = {name for name, s in services.items() if s.get("ports")}
    assert published == {"edge", "grafana"}
    ports = {(p["target"], p.get("protocol", "tcp")) for p in services["edge"]["ports"]}
    assert ports == {(80, "tcp"), (443, "tcp"), (443, "udp")}
    # Grafana: this server's own address only (D-15.96)
    assert [(p["host_ip"], p["target"]) for p in services["grafana"]["ports"]] == [
        ("127.0.0.1", 3000)
    ]


PROCESSES = ("engine", "api", "projector", "scheduler", "auditor", "twelvedata", "router")


@needs_compose
def test_every_process_serves_metrics_and_prometheus_scrapes_it(
    services: dict[str, Any],
) -> None:
    """D-15.96: each pipridge process on 9100 inside the network, each a
    Prometheus job; the monitoring services themselves run."""
    scraped = (ROOT / "deploy" / "monitoring" / "prometheus.yml").read_text("utf-8")
    for name in PROCESSES:
        assert services[name]["environment"]["PROPFIRM_METRICS_PORT"] == "9100", name
        assert f"names: [{name}], type: A, port: 9100" in scraped, name
    for name in ("prometheus", "alertmanager", "node-exporter", "grafana"):
        assert name in services
    grafana = services["grafana"]["environment"]
    assert grafana["GF_SECURITY_ADMIN_PASSWORD"] == "grafana-secret"  # pragma: allowlist secret
    assert grafana["GF_AUTH_ANONYMOUS_ENABLED"] == "false"
    assert grafana["GF_USERS_ALLOW_SIGN_UP"] == "false"
    rules = (ROOT / "deploy" / "monitoring" / "alerts.yml").read_text("utf-8")
    for alert in (
        "Watchdog",
        "EngineDown",
        "ApiDown",
        "PriceStale",
        "EngineStalled",
        "BackupMissing",
    ):
        assert f"alert: {alert}" in rules


def _alertmanager_config(tmp_path: Path, **env: str) -> str:
    out = tmp_path / "alertmanager.yml"
    clean = {"PATH": "/usr/bin:/bin", "ALERTMANAGER_CONFIG": str(out), "ALERTMANAGER_BIN": "true"}
    script = ROOT / "deploy" / "monitoring" / "alertmanager" / "start.sh"
    done = subprocess.run(
        ["sh", str(script)], env={**clean, **env}, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    return out.read_text("utf-8")


def test_alert_email_uses_the_platforms_smtp_and_quotes_every_value(tmp_path: Path) -> None:
    none = _alertmanager_config(tmp_path)
    assert "email_configs" not in none  # nothing to send with: kept, not sent
    assert "webhook_configs" not in none
    sent = _alertmanager_config(
        tmp_path,
        SMTP_HOST="smtp.example.test",
        SMTP_PORT="465",
        SMTP_TLS="tls",
        SMTP_USERNAME="user",
        SMTP_PASSWORD="it's: a secret",  # pragma: allowlist secret (a test value)
        MAIL_FROM="ops@example.test",
        ALERT_EMAILS="a@example.test, b@example.test",
        ACME_EMAIL="owner@example.test",
        HEARTBEAT_URL="https://hc-ping.com/check-id",
    )
    assert "      - to: 'a@example.test, b@example.test'" in sent
    assert "        smarthost: 'smtp.example.test:465'" in sent
    assert "        require_tls: false" in sent  # 465: TLS from the start
    assert "        auth_password: 'it''s: a secret'" in sent  # pragma: allowlist secret
    assert "      - url: 'https://hc-ping.com/check-id'" in sent


def test_alerts_reach_the_operator_when_no_list_is_set(tmp_path: Path) -> None:
    """D-15.97: ALERT_EMAILS, else NEWS_ALERT_EMAILS, else ACME_EMAIL."""
    smtp = {"SMTP_HOST": "smtp.example.test", "MAIL_FROM": "ops@example.test"}
    owner = _alertmanager_config(tmp_path, **smtp, ACME_EMAIL="owner@example.test")
    assert "      - to: 'owner@example.test'" in owner
    news = _alertmanager_config(
        tmp_path, **smtp, ACME_EMAIL="owner@example.test", NEWS_ALERT_EMAILS="desk@example.test"
    )
    assert "      - to: 'desk@example.test'" in news


@needs_compose
def test_alertmanager_gets_the_fallback_and_the_heartbeat(services: dict[str, Any]) -> None:
    env = services["alertmanager"]["environment"]
    assert env["ACME_EMAIL"] == SETTINGS["ACME_EMAIL"]
    assert {"NEWS_ALERT_EMAILS", "HEARTBEAT_URL", "ALERT_EMAILS"} <= set(env)


@needs_compose
def test_every_long_running_service_restarts_after_a_reboot(services: dict[str, Any]) -> None:
    one_shot = {"anchors-init", "keycloak-theme"}
    for name, service in services.items():
        if name not in one_shot:
            assert service.get("restart") == "unless-stopped", name


@needs_compose
def test_no_synthetic_prices_and_no_sandbox(services: dict[str, Any]) -> None:
    assert "feeder" not in services  # CLAUDE.md: synthetic prices never live
    for name in ("engine", "api", "projector", "scheduler", "twelvedata"):
        assert services[name]["environment"]["PROPFIRM_PRICE_SOURCE"] == "twelve_data"
    assert services["api"]["environment"]["PROPFIRM_SANDBOX"] == "0"


@needs_compose
def test_the_public_addresses_reach_every_part(services: dict[str, Any]) -> None:
    api = services["api"]["environment"]
    assert api["OIDC_ISSUER"] == "https://auth.example.test/realms/propfirm"
    assert api["PROPFIRM_PUBLIC_URL"] == "https://site.example.test"
    keycloak = services["keycloak"]
    assert keycloak["command"] == ["start", "--import-realm"]  # not start-dev
    assert keycloak["environment"]["KC_HOSTNAME"] == "https://auth.example.test"
    assert keycloak["environment"]["KC_DB"] == "postgres"
    for web in ("portal", "backoffice"):
        args = services[web]["build"]["args"]
        assert args["VITE_OIDC_AUTHORITY"] == "https://auth.example.test/realms/propfirm"
        assert services[web]["environment"]["OIDC_ORIGIN"] == "https://auth.example.test"
    setup = services["keycloak-theme"]["environment"]
    assert setup["PIPRIDGE_PRODUCTION"] == "1"
    assert setup["SITE_URL"] == "https://site.example.test"
    assert setup["OFFICE_URL"] == "https://office.example.test"


@needs_compose
def test_every_engine_service_uses_the_production_database_password(
    services: dict[str, Any],
) -> None:
    for name, service in services.items():
        url = (service.get("environment") or {}).get("DATABASE_URL")
        if url is not None:
            assert ":pg-secret@" in url, name
            assert "propfirm-dev" not in url, name


@needs_compose
@pytest.mark.parametrize("missing", sorted(SETTINGS))
def test_a_missing_setting_stops_the_start(missing: str) -> None:
    done = _config({k: v for k, v in SETTINGS.items() if k != missing})
    assert done.returncode != 0
    assert missing in done.stderr


def test_the_sign_in_servers_administration_is_not_public() -> None:
    caddy = (ROOT / "deploy" / "Caddyfile").read_text("utf-8")
    auth = caddy.split("{$AUTH_DOMAIN} {", 1)[1]
    assert "@admin path /admin /admin/*" in auth
    assert 'respond @admin "Not available here" 403' in auth
    office = caddy.split("{$OFFICE_DOMAIN} {", 1)[1].split("\n}\n", 1)[0]
    assert "not remote_ip {$OFFICE_ALLOW}" in office


@pytest.mark.parametrize(
    "name",
    [
        "install.sh",
        "backup.sh",
        "restore.sh",
        "owner-login.sh",
        "postgres-init.sh",
        "monitoring/alertmanager/start.sh",
        "restore-offsite.sh",
        "postgres/archive.sh",
        "release.sh",
    ],
)
def test_the_scripts_parse_and_stop_on_errors(name: str) -> None:
    script = ROOT / "deploy" / name
    assert script.stat().st_mode & 0o111, f"{name} is not executable"
    text = script.read_text("utf-8")
    assert "set -euo pipefail" in text or (text.startswith("#!/bin/sh") and "set -eu" in text)
    done = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_secrets_and_backups_stay_out_of_the_repository() -> None:
    ignored = (ROOT / ".gitignore").read_text("utf-8").splitlines()
    assert ".env.prod" in ignored
    assert "backups/" in ignored
    install = (ROOT / "deploy" / "install.sh").read_text("utf-8")
    assert "umask 077" in install  # .env.prod readable by its owner only
    assert "umask 077" in (ROOT / "deploy" / "backup.sh").read_text("utf-8")


def test_a_restore_refuses_a_server_that_holds_data() -> None:
    restore = (ROOT / "deploy" / "restore.sh").read_text("utf-8")
    check = restore.index('if [[ "$tables" != "0" ]]')
    assert check < restore.index("gunzip -c")
    assert "sha256sum -c" in restore


def test_backups_are_kept_30_days_at_most() -> None:
    # licensed prices: kept at most 30 days after the subscription ends
    backup = (ROOT / "deploy" / "backup.sh").read_text("utf-8")
    assert "-mtime +30" in backup
    assert "-name '20[0-9][0-9][01][0-9][0-3][0-9]T*Z'" in backup  # its own folders only


def test_the_owners_reach_the_api() -> None:
    prod = (ROOT / "compose.prod.yaml").read_text("utf-8")
    assert "STAFF_OWNERS: ${STAFF_OWNERS:-}" in prod
    owner = (ROOT / "deploy" / "owner-login.sh").read_text("utf-8")
    assert '"UPDATE_PASSWORD","CONFIGURE_TOTP"' in owner  # their own password and app
    assert "--temporary" in owner


@needs_compose
def test_the_development_database_ports_are_settings() -> None:
    """A Windows host may reserve 5432 or 6379: `.env` moves them without
    editing compose.yaml, so pulling the code never meets a local change."""

    def ports(env: dict[str, str]) -> dict[str, list[str]]:
        command = ["docker", "compose", "--project-directory", str(ROOT), "-f"]
        command += [str(ROOT / "compose.yaml"), "config", "--format", "json"]
        clean = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": "/tmp", **env}
        done = subprocess.run(command, capture_output=True, text=True, env=clean, check=False)
        assert done.returncode == 0, done.stderr
        services = json.loads(done.stdout)["services"]
        return {
            name: [p["published"] for p in services[name]["ports"]]
            for name in ("postgres", "valkey")
        }

    assert ports({}) == {"postgres": ["5432"], "valkey": ["6379"]}
    moved = ports({"POSTGRES_HOST_PORT": "55432", "VALKEY_HOST_PORT": "56379"})
    assert moved == {"postgres": ["55432"], "valkey": ["56379"]}


@needs_compose
def test_the_sign_in_port_moves_every_address_that_names_it() -> None:
    """Windows reserved 8080 on the owner's PC (D-15.35): KEYCLOAK_HOST_PORT
    moves the published port and every address a browser or token carries."""

    def resolved(env: dict[str, str]) -> dict[str, Any]:
        command = ["docker", "compose", "--project-directory", str(ROOT), "-f"]
        command += [str(ROOT / "compose.yaml"), "--profile", "platform", "--profile", "test"]
        command += ["config", "--format", "json"]
        clean = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": "/tmp", **env}
        done = subprocess.run(command, capture_output=True, text=True, env=clean, check=False)
        assert done.returncode == 0, done.stderr
        found: dict[str, Any] = json.loads(done.stdout)["services"]
        return found

    for port in ("8080", "18080"):
        s = resolved(
            {} if port == "8080" else {"KEYCLOAK_HOST_PORT": port, "API_HOST_PORT": "18000"}
        )
        origin = f"http://localhost:{port}"
        assert [p["published"] for p in s["keycloak"]["ports"]] == [port]
        assert s["keycloak"]["environment"]["KC_HOSTNAME"] == origin
        assert s["api"]["environment"]["OIDC_ISSUER"] == f"{origin}/realms/propfirm"
        for web in ("portal", "backoffice"):
            assert s[web]["environment"]["OIDC_ORIGIN"] == origin
            assert s[web]["build"]["args"]["VITE_OIDC_AUTHORITY"] == f"{origin}/realms/propfirm"
        issuers = [
            v["environment"]["KEYCLOAK_ISSUER"]
            for v in s.values()
            if "KEYCLOAK_ISSUER" in (v.get("environment") or {})
        ]
        assert issuers and set(issuers) == {f"{origin}/realms/propfirm"}
        api_port = "8000" if port == "8080" else "18000"
        assert [p["published"] for p in s["api"]["ports"]] == [api_port]
        # inside Docker everything still reaches Keycloak on its own port
        assert s["api"]["environment"]["OIDC_JWKS_URL"].startswith("http://keycloak:8080/")


def test_a_backup_records_its_time_for_monitoring() -> None:
    """D-15.96: node-exporter reads backups/metrics/backup.prom; the file is
    written whole and renamed, readable by the container."""
    text = (ROOT / "deploy" / "backup.sh").read_text("utf-8")
    assert "pipridge_backup_last_success_timestamp_seconds" in text
    assert 'mv "backups/metrics/.$1.tmp" "backups/metrics/$1.prom"' in text
    rules = (ROOT / "deploy" / "monitoring" / "alerts.yml").read_text("utf-8")
    assert "pipridge_backup_last_success_timestamp_seconds" in rules


@needs_compose
def test_the_database_archives_to_the_offsite_repository(services: dict[str, Any]) -> None:
    """D-15.99: WAL archived through pgBackRest (the command must name it:
    pgBackRest's own check requires that), encrypted, 21 days kept."""
    pg = services["postgres"]
    assert pg["build"]["context"].endswith("deploy/postgres")
    command = " ".join(pg["command"])
    assert "archive_mode=on" in command and "archive_timeout=60" in command
    assert "archive_command=/usr/local/bin/pgbackrest-archive %p" in command
    env = pg["environment"]
    assert env["PGBACKREST_REPO1_CIPHER_TYPE"] == "aes-256-cbc"
    assert env["PGBACKREST_REPO1_CIPHER_PASS"] == "cipher-pass"  # pragma: allowlist secret
    assert (
        env["PGBACKREST_REPO1_RETENTION_FULL_TYPE"],
        env["PGBACKREST_REPO1_RETENTION_FULL"],
    ) == (
        "time",
        "21",
    )
    assert env["PGBACKREST_REPO1_TYPE"] == ""  # off until the operator sets it
    assert env["PGBACKREST_PG1_PATH"] == "/var/lib/postgresql/18/docker"


def test_the_archive_command_does_nothing_without_a_repository(tmp_path: Path) -> None:
    """Unconfigured, a segment is let go (exit 0) and no metric is written."""
    script = ROOT / "deploy" / "postgres" / "archive.sh"
    done = subprocess.run(
        ["sh", str(script), "pg_wal/000000010000000000000001"],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0


def test_offsite_backup_scripts_are_wired() -> None:
    install = (ROOT / "deploy" / "install.sh").read_text("utf-8")
    assert "PGBACKREST_REPO1_CIPHER_PASS=$(word)$(word)" in install
    assert "pgbackrest)" in install and "stanza-create" in install
    backup = (ROOT / "deploy" / "backup.sh").read_text("utf-8")
    assert "pipridge_offsite_backup_last_success_timestamp_seconds" in backup
    assert "chmod 1777 backups/metrics" in backup
    rules = (ROOT / "deploy" / "monitoring" / "alerts.yml").read_text("utf-8")
    for alert in ("WalArchiveStale", "OffsiteBackupMissing"):
        assert f"alert: {alert}" in rules


@needs_compose
def test_the_anchor_bucket_reaches_the_engine_and_the_auditor_only(
    services: dict[str, Any],
) -> None:
    """D-15.100: the bucket's key goes where anchors are written, nowhere else."""
    for name in ("engine", "auditor"):
        assert "PROPFIRM_ANCHOR_S3_KEY_SECRET" in services[name]["environment"], name
    for name in ("projector", "scheduler", "twelvedata", "api"):
        assert "PROPFIRM_ANCHOR_S3_KEY_SECRET" not in services[name]["environment"], name
    install = (ROOT / "deploy" / "install.sh").read_text("utf-8")
    assert "-m propfirm.journal.anchor_remote --check" in install


def test_a_release_deploys_only_after_the_new_code_replays_the_journal() -> None:
    """D-15.117: the release check runs from the new revision's own image,
    before install.sh, and any refusal stops before the checkout changes."""
    text = (ROOT / "deploy" / "release.sh").read_text("utf-8")
    gate = text.index("-m propfirm.service.release_check")
    assert text.index("deploy/backup.sh") < gate < text.index("git checkout --quiet --detach")
    assert gate < text.rindex("deploy/install.sh")
    assert "docker compose -p pipridge-release" in text  # its own image name
    assert "[[ $status -eq 0 ]] || fail" in text
    assert "local changes" in text and "--check-only" in text
    assert ".release/" in (ROOT / ".gitignore").read_text("utf-8")
    readme = (ROOT / "deploy" / "README.md").read_text("utf-8")
    assert "deploy/release.sh" in readme
