"""Audit M1 (D-15.123): the staff and admin API is not passed on by the
public site's web server, only by the Office's.

Before, `handle_path /api/*` sent every API path to the API from the public
site too, so `https://SITE_DOMAIN/api/staff/*` and `/api/admin/*` reached the
API from any address, outside the Office's address list."""

import re

from tests.test_audit_pass4 import service, text


def _block(caddy: str, opening: str) -> str:
    start = caddy.index(opening)
    return caddy[start : caddy.index("\n\t}", start) + 3]


def test_the_public_site_answers_404_for_the_staff_and_admin_api() -> None:
    caddy = text("web/Caddyfile")
    matcher = _block(caddy, "@staffapi {")
    paths = re.search(r"path (.+)", matcher)
    assert paths is not None
    assert set(paths.group(1).split()) == {
        "/api/staff",
        "/api/staff/*",
        "/api/admin",
        "/api/admin/*",
    }
    assert 'expression `"{$CSP_PROFILE:portal}" == "portal"`' in matcher
    assert "respond 404" in _block(caddy, "handle @staffapi {")
    # in the same group as the API's handle_path, and written before it
    assert caddy.index("handle @staffapi {") < caddy.index("handle_path /api/* {")


def test_only_the_office_s_web_server_runs_the_office_profile() -> None:
    assert "CSP_PROFILE: office" in service("compose.yaml", "backoffice")
    assert "CSP_PROFILE" not in service("compose.yaml", "portal")
    assert "CSP_PROFILE" not in service("compose.prod.yaml", "portal")
