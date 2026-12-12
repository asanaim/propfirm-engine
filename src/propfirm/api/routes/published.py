"""The published API description (build plan step 7.7, D-15.64).

`GET /v1/openapi.json` (behind the edge: `/api/v1/openapi.json`) serves an
OpenAPI description of what outsiders may call: the public operations and a
signed in trader's own. Staff, admin, sandbox (`/dev`) and provider webhook
operations are left out, with every schema only they use, so the published
file names no Office route, setting or secret. The full description, staff
routes included, stays in the repository (`docs/api/openapi.json`) and is no
longer served: the framework's own `/openapi.json`, `/docs` and `/redoc` are
off (`propfirm.api.app.create_app`).
"""

import copy
import json
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

PATH = "/v1/openapi.json"
# operations under these are not for outsiders: the Office (staff, admin),
# sandbox shortcuts and the payment and identity providers' notices
UNPUBLISHED = ("/staff/", "/admin/", "/dev/", "/webhooks/")
SERVER = "/api"  # the edge serves the API under /api on the site's address
DESCRIPTION = (
    "The public and trader operations of the platform API, version 1. Paths are "
    "relative to /api on the site's address. Money is in integer cents, prices "
    "in integer points with a number of digits per symbol, volumes in "
    "hundredths of a lot, times in UTC milliseconds; floats are refused. The "
    "read-only trader API under /v1 takes a personal token the trader makes on "
    "the portal's profile page (Authorization: Bearer pip_...); the portal's "
    "own operations need a bearer token from the sign in server. Staff "
    "operations are not listed."
)


def published(path: str) -> bool:
    return not path.startswith(UNPUBLISHED)


def _refs(node: Any, out: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            out.add(ref.removeprefix("#/components/schemas/"))
        for value in node.values():
            _refs(value, out)
    elif isinstance(node, list):
        for value in node:
            _refs(value, out)


def public_description(full: dict[str, Any]) -> dict[str, Any]:
    """`full` (the application's whole description) cut to the published
    operations and the schemas they reach; `full` is not changed."""
    paths = {p: copy.deepcopy(item) for p, item in full["paths"].items() if published(p)}
    schemas: dict[str, Any] = full.get("components", {}).get("schemas", {})
    wanted: set[str] = set()
    _refs(paths, wanted)
    seen: set[str] = set()
    while wanted - seen:  # schemas that reach other schemas
        name = min(wanted - seen)
        seen.add(name)
        _refs(schemas[name], wanted)
    out: dict[str, Any] = {
        "openapi": full["openapi"],
        "info": {**full["info"], "description": DESCRIPTION},
        "servers": [{"url": SERVER}],
        "paths": paths,
    }
    if seen:
        out["components"] = {"schemas": {n: copy.deepcopy(schemas[n]) for n in sorted(seen)}}
    return out


def register(app: FastAPI) -> None:
    """Add `GET /v1/openapi.json` to `app`; added last, so it sees every route."""
    cache: list[bytes] = []  # made on the first request, once every route is in

    @app.get(PATH, include_in_schema=False)
    async def published_description() -> Response:
        """The published description (D-15.64): public and trader operations."""
        if not cache:
            text = json.dumps(public_description(app.openapi()), sort_keys=True)
            cache.append(text.encode())
        return Response(cache[0], media_type="application/json")
