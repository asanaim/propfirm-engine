"""Build plan step 7.7 (D-15.64): the API in one module per area, and the
published description at GET /v1/openapi.json without staff routes."""

import json
import pkgutil
from typing import Any

from fastapi.testclient import TestClient

from propfirm.api import app as app_module
from propfirm.api import routes
from propfirm.api.app import ROUTES, create_app
from propfirm.api.routes.published import UNPUBLISHED, public_description

ROUTES_PACKAGE = {m.name for m in pkgutil.iter_modules(routes.__path__)}


def _refs(node: Any) -> set[str]:
    if isinstance(node, dict):
        found = {str(node["$ref"])} if "$ref" in node else set()
        return found.union(*(_refs(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(_refs(v) for v in node))
    return set()


def test_every_route_module_is_added_once_and_the_description_last() -> None:
    names = [m.__name__.rsplit(".", 1)[1] for m in ROUTES]
    assert sorted(names) == sorted(ROUTES_PACKAGE) and len(set(names)) == len(names)
    assert names[-1] == "published"


def test_the_framework_pages_are_off_and_v1_serves_the_published_part() -> None:
    app = create_app()
    client = TestClient(app)
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert client.get(path).status_code == 404, path
    got = client.get("/v1/openapi.json")
    assert got.status_code == 200 and got.headers["content-type"] == "application/json"
    assert got.json() == public_description(app.openapi())
    assert client.get("/v1/openapi.json").content == got.content  # same answer each time


def test_the_published_part_holds_no_staff_route_or_staff_only_schema() -> None:
    full = create_app().openapi()
    before = json.dumps(full, sort_keys=True)
    published = public_description(full)
    assert json.dumps(full, sort_keys=True) == before  # the full description is not changed
    paths = set(published["paths"])
    assert paths == {p for p in full["paths"] if not p.startswith(UNPUBLISHED)}
    assert paths and not any(p.startswith(UNPUBLISHED) for p in paths)
    assert "/v1/openapi.json" not in full["paths"]  # the description is not an operation
    schemas = set(published["components"]["schemas"])
    refs = {r.removeprefix("#/components/schemas/") for r in _refs(published)}
    assert refs == schemas  # every reference resolves, and nothing unused is listed
    # bodies only staff send (a payment method's secret, a staff decision) are absent
    for staff_only in ("SecretBody", "MethodBody", "DecisionBody", "MemberBody", "GrantBody"):
        assert staff_only in full["components"]["schemas"] and staff_only not in schemas
    assert published["servers"] == [{"url": "/api"}]
    assert published["info"]["title"] == full["info"]["title"]
    assert published["info"]["version"] == full["info"]["version"]


def test_the_names_other_code_imports_stay_on_the_app_module() -> None:
    for name in ("Currency", "DenialGround", "Deps", "create_app", "header_country"):
        assert hasattr(app_module, name), name
