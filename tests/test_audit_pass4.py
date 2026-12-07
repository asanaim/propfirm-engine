"""Regressions from the fourth external audit pass (Dec 2026): deployment
and configuration. Database and Valkey paths are in
tests/integration/test_audit_pass4.py."""

import asyncio
import json
import re
import subprocess
import sys
from datetime import date
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.policy import PolicyError, check_catalogue, load_policy
from propfirm.settings.offering import Offering
from propfirm.settings.overlay import SettingChange, apply_changes
from propfirm.settings.service import Settings
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_app_binding import CLIENTS
from tests.test_settings import BASE, T0, Engine, MemoryAcceptances, MemoryRecords

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import history_secrets  # noqa: E402
import licences  # noqa: E402
import security_gate  # noqa: E402


def text(path: str) -> str:
    return (ROOT / path).read_text("utf-8")


def service(path: str, name: str) -> str:
    """A service's block of a compose file, as text (no YAML parser in the
    development tools; tests/test_deploy.py renders the whole when Docker
    Compose is installed)."""
    lines = text(path).splitlines()
    start = lines.index(f"  {name}:")
    end = next(
        (i for i in range(start + 1, len(lines)) if re.match(r"  [a-z]", lines[i])), len(lines)
    )
    return "\n".join(lines[start:end])


# --- D02: nothing public before the realm is hardened -----------------------------------


def test_the_edge_starts_only_after_the_sign_in_server_is_hardened() -> None:
    install = text("deploy/install.sh")
    first_up = install.index("up -d --build --wait --wait-timeout 600 $inside")
    hardening = install.index("run --rm keycloak-theme")
    edge_up = install.index("up -d --build --wait --wait-timeout 600 edge")
    assert first_up < hardening < edge_up
    assert "grep -vx edge" in install  # the first start leaves the edge out


def test_production_takes_tokens_from_the_two_web_apps_only() -> None:
    api = service("compose.prod.yaml", "api")
    assert "      OIDC_PORTAL_CLIENTS: portal\n" in api + "\n"
    assert "      OIDC_OFFICE_CLIENTS: backoffice\n" in api + "\n"


# --- D03: production passes mail and the identity check to the API -----------------------


def test_production_passes_mail_and_didit_to_the_api() -> None:
    api = service("compose.prod.yaml", "api")
    for name in ("SMTP_HOST", "SMTP_PORT", "SMTP_TLS", "SMTP_USERNAME", "SMTP_PASSWORD",
                 "MAIL_FROM", "NEWS_ALERT_EMAILS", "DIDIT_API_KEY", "DIDIT_WORKFLOW_ID",
                 "DIDIT_WEBHOOK_SECRET"):  # fmt: skip
        default = {"SMTP_PORT": "587", "SMTP_TLS": "starttls"}.get(name, "")
        assert f"      {name}: ${{{name}:-{default}}}" in api


def test_install_lists_the_mail_and_didit_settings_to_fill_in() -> None:
    install = text("deploy/install.sh")
    for name in (
        "SMTP_HOST",
        "MAIL_FROM",
        "DIDIT_API_KEY",
        "DIDIT_WORKFLOW_ID",
        "DIDIT_WEBHOOK_SECRET",
    ):
        assert f'echo "# {name}=' in install


# --- D04: sign-up only with a verified email ----------------------------------------------


def test_production_verifies_email_or_closes_sign_up() -> None:
    setup = text("config/keycloak/setup.sh")
    production = setup[setup.index('if [[ "${PIPRIDGE_PRODUCTION:-0}" == "1" ]]') :]
    assert "-s verifyEmail=true -s registrationAllowed=true" in production
    assert "-s verifyEmail=true -s registrationAllowed=false" in production
    theme = service("compose.prod.yaml", "keycloak-theme")
    for name in ("SMTP_HOST", "MAIL_FROM", "SMTP_USERNAME", "SMTP_PASSWORD"):
        assert f"      {name}: ${{{name}:-}}" in theme


# --- D05: the visitor's address reaches the API --------------------------------------------


def test_the_web_server_passes_the_visitors_address() -> None:
    caddy = text("web/Caddyfile")
    assert "trusted_proxies static private_ranges" in caddy
    assert "client_ip_headers X-Forwarded-For" in caddy
    api = caddy[caddy.index("handle_path /api/*") :]
    assert "header_up X-Forwarded-For {client_ip}" in api[: api.index("\n\t}")]
    # only the edge reaches the web servers in production
    for name in ("portal", "backoffice"):
        assert "    ports: !reset []" in service("compose.prod.yaml", name)


# --- D06: the Office takes a pipridge sign-in only -----------------------------------------


def office_get(idp: str | None) -> httpx.Response:
    settings = Settings(BASE, MemoryRecords(), Engine(), acceptances=MemoryAcceptances())
    deps = Deps(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        Engine(),
        verifier(),
        FakeCustomers(),
        policy=settings,
        settings=settings,
        clock=lambda: T0,
        app_clients=CLIENTS,
    )

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(deps), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await client.get(
                "/accounts/ACC00000001", headers=bearer("s1", ("staff",), azp="backoffice", idp=idp)
            )

    return asyncio.run(go())


def code(response: httpx.Response) -> str | None:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return None
    return detail.get("code") if isinstance(detail, dict) else None


def test_an_office_login_through_google_is_refused() -> None:
    refused = office_get("google")
    assert (refused.status_code, code(refused)) == (403, "pipridge_login_only")
    assert code(office_get(None)) != "pipridge_login_only"


def test_office_tokens_name_the_outside_sign_in() -> None:
    realm = json.loads(text("config/keycloak/propfirm-realm.json"))
    office = next(c for c in realm["clients"] if c["clientId"] == "backoffice")
    (mapper,) = [m for m in office["protocolMappers"] if m["name"] == "idp"]
    assert mapper["config"]["user.session.note"] == "identity_provider"
    assert "oidc-usersessionmodel-note-mapper" in text("config/keycloak/setup.sh")


# --- D07: the npm gate fails closed; no expired waiver --------------------------------------


def test_the_npm_gate_fails_closed() -> None:
    today = date(2026, 12, 7)
    assert security_gate.npm_gate({"error": {"code": "EAI_AGAIN"}}, "portal", [], today)
    assert security_gate.npm_gate({}, "portal", [], today)
    url = "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"
    upper = {"vulnerabilities": {"p": {"via": [{"url": url, "name": "p", "severity": "HIGH"}]}}}
    assert security_gate.npm_gate(upper, "portal", [], today) == [
        "portal: GHSA-aaaa-bbbb-cccc (p, high) is not accepted"
    ]
    odd = json.loads(json.dumps(upper).replace("HIGH", "severe"))
    assert "does not know" in security_gate.npm_gate(odd, "portal", [], today)[0]
    assert security_gate.npm_gate({"vulnerabilities": {}}, "portal", [], today) == []


# --- D08: CI runs for what the tests check; history keeps only reviewed findings -----------


def test_ci_runs_for_packages_deploy_compose_and_the_web_server() -> None:
    triggers = text(".github/workflows/ci.yml").split("  schedule:")[0]
    for path in ("packages/**", "deploy/**", "compose*.yaml", "web/Caddyfile"):
        assert f'      - "{path}"' in triggers


def test_the_history_check_allows_reviewed_non_secrets_only(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    kind = "Secret Keyword"
    findings = [  # test values, not secrets
        {"type": kind, "hashed_secret": "leak", "is_secret": True},  # pragma: allowlist secret
        {"type": kind, "hashed_secret": "unreviewed"},  # pragma: allowlist secret
        {"type": kind, "hashed_secret": "fine", "is_secret": False},  # pragma: allowlist secret
    ]
    baseline.write_text(json.dumps({"results": {"a.py": findings}}))
    allowed, _ = history_secrets.accepted(baseline, tmp_path / "none.json")
    assert allowed == {("Secret Keyword", "fine")}


# --- D09: an unknown licence classifier is never dropped ------------------------------------


def classified(*names: str) -> str:
    meta = Message()
    for name in names:
        meta["Classifier"] = name
    with patch("importlib.metadata.metadata", return_value=meta):
        return licences.licence_of("x")[0]


def test_an_unknown_licence_classifier_fails_the_check() -> None:
    mixed = classified(
        "License :: OSI Approved :: MIT License",
        "License :: OSI Approved :: GNU Affero General Public License v3 (AGPLv3)",
    )
    assert not licences.acceptable(mixed)
    assert classified("License :: OSI Approved", "License :: OSI Approved :: MIT License") == "MIT"
    assert licences.acceptable("MIT")


# --- D10: the restore keeps table data ------------------------------------------------------


def restore_filter(dump: str) -> str:
    script = text("deploy/restore.sh")
    program = re.search(r"awk -v u=\"\$user\" '(.*?)' \\", script, re.S)
    assert program is not None
    done = subprocess.run(["awk", "-v", "u=propfirm", program.group(1)], input=dump,
                          capture_output=True, text=True, check=True)  # fmt: skip
    return done.stdout


def test_the_restore_drops_the_two_statements_and_no_data() -> None:
    dump = (
        "CREATE ROLE propfirm;\n"
        "ALTER ROLE propfirm WITH SUPERUSER;\n"
        "CREATE DATABASE propfirm WITH TEMPLATE = template0;\n"
        "COPY customers.notes (body, id) FROM stdin;\n"
        "CREATE ROLE propfirm;\t1\n"
        "CREATE DATABASE propfirm WITH x\t2\n"
        "\\.\n"
        "CREATE ROLE propfirmer;\n"
    )
    assert restore_filter(dump) == (
        "ALTER ROLE propfirm WITH SUPERUSER;\n"
        "COPY customers.notes (body, id) FROM stdin;\n"
        "CREATE ROLE propfirm;\t1\n"
        "CREATE DATABASE propfirm WITH x\t2\n"
        "\\.\n"
        "CREATE ROLE propfirmer;\n"
    )


def test_the_restore_checks_the_anchors_and_the_audit_trail() -> None:
    restore = text("deploy/restore.sh")
    assert "-m propfirm.audit.service --verify" in restore
    assert "-m propfirm.service.verify" in restore
    assert "PROPFIRM_ANCHOR_PATH: /var/lib/propfirm/anchors.jsonl" in service(
        "compose.yaml", "engine"
    )


def test_the_backup_archives_whole_lines_of_a_copy() -> None:
    backup = text("deploy/backup.sh")
    assert 'data[: data.rfind(b"\\n") + 1]' in backup
    assert "tar -czf - -C /var/lib/propfirm" not in backup


@pytest.mark.parametrize("name", ["backup.sh", "restore.sh"])
def test_the_database_login_comes_from_env_prod(name: str) -> None:
    assert "s/^POSTGRES_USER=//p" in text(f"deploy/{name}")


# --- D11: no product on sale without a reserve sweep share ----------------------------------


def test_a_product_without_a_sweep_share_cannot_go_on_sale() -> None:
    base = load_policy()
    assert "classic" in base.catalogue.products_off and "classic" not in base.reserve.sweep
    with pytest.raises(PolicyError, match="sweep_percent"):
        check_catalogue(base, frozenset(), frozenset())
    check_catalogue(base, base.catalogue.products_off, base.catalogue.sizes_off)  # as shipped
    # an approved change from before the check: classic stays off
    updated = apply_changes(
        base, [SettingChange(1, Offering(frozenset(), frozenset()), "a", None, "r", 1)]
    )
    on_sale = {p.id for p in updated.products if updated.catalogue.on_sale(p)}
    assert "classic" not in on_sale and on_sale <= set(updated.reserve.sweep)


# --- D12 ----------------------------------------------------------------------------------


def test_certifi_reads_a_utf8_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import certifi

    bundle = tmp_path / "ca.crt"
    bundle.write_text(
        "# NetLock Arany (Class Gold) Főtanúsítvány\n-----BEGIN CERTIFICATE-----\n", "utf-8"
    )
    monkeypatch.setattr(certifi, "where", lambda: str(bundle))
    assert "Főtanúsítvány" in certifi.contents()


def test_owner_login_keeps_secrets_off_command_lines_and_removes_the_token() -> None:
    script = text("deploy/owner-login.sh")
    assert "exec -T -e ADMIN -e EMAIL -e FIRST -e LAST -e ONCE keycloak" in script
    assert '-e ADMIN="' not in script and '-e ONCE="' not in script
    assert "trap 'rm -f /tmp/owner-login.config' EXIT" in script


def test_the_install_check_accepts_an_office_closed_to_this_server() -> None:
    install = text("deploy/install.sh")
    assert '403) echo "ok    Office (answering; this server is outside OFFICE_ALLOW)"' in install


def test_the_office_runs_no_third_party_script() -> None:
    caddy = text("web/Caddyfile")
    office = caddy[caddy.index("(csp_office)") :]
    office = office[: office.index("}")]
    for host in ("crisp", "cloudflare"):
        assert host not in office
    assert "import csp_{$CSP_PROFILE:portal}" in caddy
    assert "      CSP_PROFILE: office" in service("compose.yaml", "backoffice")
    assert "CSP_PROFILE" not in service("compose.yaml", "portal")
