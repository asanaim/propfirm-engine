"""Sign in with Google and Apple in the Keycloak setup job (rule AC26, D-15.44).

`config/keycloak/setup.sh` is run against a stand-in for Keycloak's admin
command line that records each call, so what the job asks Keycloak to do
is checked without a Keycloak.
"""

import json
import os
import shutil
import subprocess
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "config" / "keycloak" / "setup.sh"
REALM = ROOT / "config" / "keycloak" / "propfirm-realm.json"

# a stand-in .p8: the header and footer only, no key
P8 = (
    "-----BEGIN PRIVATE KEY-----"  # pragma: allowlist secret
    "\\nnot-a-key\\n-----END PRIVATE KEY-----"
)
APPLE = {
    "APPLE_SERVICES_ID": "com.example.signin",
    "APPLE_TEAM_ID": "TEAM000000",
    "APPLE_KEY_ID": "KEY0000000",
    "APPLE_PRIVATE_KEY": P8,
}

FAKE = textwrap.dedent(
    """
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps(args) + "\\n")
    if args[:1] != ["get"]:
        sys.exit(0)
    what = args[1]
    if what == "clients":
        q = [a for a in args if a.startswith("clientId=")]
        print("id-" + q[0].split("=", 1)[1] if q else "")
    elif what == "identity-provider/instances":
        print("\\n".join(os.environ.get("FAKE_IDPS", "").split()))
    elif what == "serverinfo":
        ids = ["google"] + (["apple"] if os.environ.get("FAKE_APPLE_EXT") else [])
        print(json.dumps({"socialProviders": [{"id": i} for i in ids]}, indent=2,
                         separators=(",", " : ")))
    elif what.endswith("/executions"):
        print("ex-1" if "--fields" in args else "[]")
    else:
        print("")
    """
)


Run = Callable[..., tuple[subprocess.CompletedProcess[str], list[list[str]]]]


@pytest.fixture
def run(tmp_path: Path) -> Run:
    if shutil.which("bash") is None:
        pytest.skip("needs bash")
    fake = tmp_path / "kcadm"
    fake.write_text(f"#!{sys.executable}\n{FAKE}")
    fake.chmod(0o755)

    def go(**env: str) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
        log = tmp_path / "calls.jsonl"
        log.write_text("")
        full = {
            "PATH": os.environ.get("PATH", ""),
            "KCADM": str(fake),
            "FAKE_LOG": str(log),
            "ADMIN_PASSWORD": "admin-dev",  # pragma: allowlist secret
            **env,
        }
        done = subprocess.run(
            ["bash", str(SETUP)], env=full, capture_output=True, text=True, timeout=60
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        return done, calls

    return go


def creates(calls: list[list[str]], what: str) -> list[list[str]]:
    return [c for c in calls if c[:2] == ["create", what]]


def setting(call: list[str], name: str) -> str | None:
    for i, a in enumerate(call):
        if a == "-s" and call[i + 1].startswith(name + "="):
            return call[i + 1].split("=", 1)[1]
    return None


def test_without_keys_neither_button_is_set_up_and_both_apps_name_the_sign_in(run: Run) -> None:
    done, calls = run()
    assert done.returncode == 0, done.stderr
    assert "Google sign-in not set up (no keys set)" in done.stdout
    assert "Apple sign-in not set up (no keys set)" in done.stdout
    assert creates(calls, "identity-provider/instances") == []
    mappers = [
        c[1] for c in calls if c[0] == "create" and c[1].endswith("/protocol-mappers/models")
    ]
    assert mappers == [
        "clients/id-backoffice/protocol-mappers/models",
        "clients/id-portal/protocol-mappers/models",
    ]


def test_a_button_whose_keys_are_removed_is_switched_off_not_deleted(run: Run) -> None:
    done, calls = run(FAKE_IDPS="google apple")
    assert done.returncode == 0, done.stderr
    off = [c for c in calls if c[0] == "update" and c[1].startswith("identity-provider/instances/")]
    assert [(c[1], setting(c, "enabled")) for c in off] == [
        ("identity-provider/instances/google", "false"),
        ("identity-provider/instances/apple", "false"),
    ]
    assert not any(c[0] == "delete" for c in calls)


def test_apple_stays_off_while_any_of_its_four_values_is_missing(run: Run) -> None:
    for missing in APPLE:
        env = {k: v for k, v in APPLE.items() if k != missing}
        done, calls = run(FAKE_APPLE_EXT="1", **env)
        assert done.returncode == 0, done.stderr
        assert "Apple sign-in not set up (no keys set)" in done.stdout, missing
        assert creates(calls, "identity-provider/instances") == []


def test_apple_stays_off_without_the_keycloak_extension(run: Run) -> None:
    done, calls = run(**APPLE)
    assert done.returncode == 0
    assert "Apple sign-in not set up (the Keycloak extension is not installed)" in done.stdout
    assert "needs the Keycloak extension" in done.stderr
    assert creates(calls, "identity-provider/instances") == []


def test_apple_refuses_a_key_that_is_not_a_p8_file(run: Run) -> None:
    done, calls = run(FAKE_APPLE_EXT="1", **(APPLE | {"APPLE_PRIVATE_KEY": "not a key"}))
    assert done.returncode == 0
    assert "not the text of a .p8 key file" in done.stderr
    assert creates(calls, "identity-provider/instances") == []


def test_apple_with_its_keys_and_the_extension_asks_for_the_authenticator_code(run: Run) -> None:
    done, calls = run(FAKE_APPLE_EXT="1", **APPLE)
    assert done.returncode == 0, done.stderr
    assert "Apple sign-in on" in done.stdout
    (made,) = creates(calls, "identity-provider/instances")
    assert setting(made, "alias") == "apple"
    assert setting(made, "providerId") == "apple"
    assert setting(made, "config.clientId") == "com.example.signin"
    assert setting(made, "config.teamId") == "TEAM000000"
    assert setting(made, "config.keyId") == "KEY0000000"
    # the one-line form of the key is given to Keycloak with its line breaks
    assert setting(made, "config.clientSecret") == P8.replace("\\n", "\n")
    assert setting(made, "postBrokerLoginFlowAlias") == "otp-after-social-sign-in"
    assert setting(made, "trustEmail") == "true"
    assert creates(calls, "authentication/flows")  # the OTP step after it
    # the key is never printed
    assert "not-a-key" not in done.stdout + done.stderr


def test_an_existing_apple_button_is_updated_not_made_twice(run: Run) -> None:
    done, calls = run(FAKE_APPLE_EXT="1", FAKE_IDPS="apple", **APPLE)
    assert done.returncode == 0, done.stderr
    assert creates(calls, "identity-provider/instances") == []
    assert any(c[:2] == ["update", "identity-provider/instances/apple"] for c in calls)


def test_google_and_apple_are_switched_independently(run: Run) -> None:
    secret = "gsecret"  # pragma: allowlist secret
    done, calls = run(GOOGLE_CLIENT_ID="gid", GOOGLE_CLIENT_SECRET=secret)
    assert done.returncode == 0, done.stderr
    assert "Google sign-in on" in done.stdout
    assert "Apple sign-in not set up (no keys set)" in done.stdout
    (made,) = creates(calls, "identity-provider/instances")
    assert setting(made, "providerId") == "google"


def test_portal_tokens_name_the_outside_sign_in() -> None:
    realm = json.loads(REALM.read_text())
    for app in ("portal", "backoffice"):
        client = next(c for c in realm["clients"] if c["clientId"] == app)
        (mapper,) = [m for m in client["protocolMappers"] if m["name"] == "idp"]
        assert mapper["config"]["user.session.note"] == "identity_provider"
        assert mapper["config"]["access.token.claim"] == "true"


def test_no_apple_key_is_kept_in_the_repository() -> None:
    for path in (ROOT / "config").rglob("*"):
        if path.is_file() and path.suffix in {".p8", ".pem", ".key"}:
            raise AssertionError(f"a key file is committed: {path}")
