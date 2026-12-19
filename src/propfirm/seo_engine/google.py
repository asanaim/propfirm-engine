"""Google Search Console, read only (M5; D-15.150).

Signs in as a service account, with no Google library: a JWT signed with
the account's private key (RS256, pyjwt) is exchanged for an access token
at Google's token endpoint, scope `webmasters.readonly`, and kept until a
minute before it runs out. The token endpoint is always Google's own; the
key file's `token_uri` is not followed, so a changed file cannot send the
key's signature anywhere else.

`query` pages through Search Analytics (`searchAnalytics.query`) 25,000
rows at a time. `inspect` (M4) asks the URL Inspection API how Google
indexes one page (provider `gsc_url_inspection`, under its own daily quota
of 2,000 a property; the engine stops at 1,500), and `sitemaps` (M4) lists
the sitemaps Google has for the property with their errors and counts.
Every request is an outside call the job makes through
`JobContext.call` (provider `gsc`): breaker, quota and the run log apply.
HTTP 429 and 5xx are retried by the runner; 401 and 403 (a wrong key or a
property the account was not added to) are not.
"""

import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote

import httpx
import jwt

from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.errors import Fatal, ProviderError
from propfirm.seo_engine.runner import JobContext

PROVIDER: Final = "gsc"
TOKEN_URL: Final = "https://oauth2.googleapis.com/token"
API: Final = "https://searchconsole.googleapis.com/webmasters/v3/sites"
INSPECT_URL: Final = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
INSPECTION: Final = "gsc_url_inspection"
SCOPE: Final = "https://www.googleapis.com/auth/webmasters.readonly"
ROW_LIMIT: Final = 25_000
TOKEN_SKEW_MS: Final = 60_000


@dataclass(frozen=True, slots=True)
class ServiceAccount:
    email: str
    key_id: str
    private_key: Secret

    @classmethod
    def parse(cls, secret: Secret) -> ServiceAccount:
        try:
            data = json.loads(secret.reveal())
            return cls(
                str(data["client_email"]), str(data.get("private_key_id", "")),
                Secret(str(data["private_key"])),
            )  # fmt: skip
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("the Search Console key is not a service account key file") from exc


@dataclass(frozen=True, slots=True)
class Row:
    keys: tuple[str, ...]
    clicks: int
    impressions: int
    position: float


class SearchConsole:
    def __init__(self, http: httpx.AsyncClient, account: ServiceAccount) -> None:
        self._http = http
        self._account = account
        self._token: str | None = None
        self._expires_ms = 0

    async def _bearer(self, ctx: JobContext) -> str:
        now = ctx.now()
        if self._token is not None and now < self._expires_ms - TOKEN_SKEW_MS:
            return self._token
        iat = now // 1000
        assertion = jwt.encode(
            {"iss": self._account.email, "scope": SCOPE, "aud": TOKEN_URL, "iat": iat,
             "exp": iat + 3600},
            self._account.private_key.reveal(), algorithm="RS256",
            headers={"kid": self._account.key_id} if self._account.key_id else None,
        )  # fmt: skip

        async def call() -> httpx.Response:
            return await self._http.post(TOKEN_URL, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            })  # fmt: skip

        resp = await ctx.call(PROVIDER, 0, 0, _no_answer(call, "token"))
        _raise_for(resp, "token")
        body = resp.json()
        self._token = str(body["access_token"])
        self._expires_ms = now + int(body.get("expires_in", 3600)) * 1000
        return self._token

    async def query(
        self,
        ctx: JobContext,
        site: str,
        start: str,
        end: str,
        dimensions: tuple[str, ...],
    ) -> list[Row]:
        """Every row for `start`..`end` (YYYY-MM-DD, both included)."""
        url = f"{API}/{quote(site, safe='')}/searchAnalytics/query"
        rows: list[Row] = []
        start_row = 0
        while True:
            token = await self._bearer(ctx)
            body = {"startDate": start, "endDate": end, "dimensions": list(dimensions),
                    "rowLimit": ROW_LIMIT, "startRow": start_row, "type": "web"}  # fmt: skip

            async def call(token: str = token, body: dict[str, Any] = body) -> httpx.Response:
                return await self._http.post(
                    url, json=body, headers={"Authorization": f"Bearer {token}"}
                )

            resp = await ctx.call(PROVIDER, 1, 0, _no_answer(call, "searchAnalytics.query"))
            _raise_for(resp, "searchAnalytics.query")
            page = [_row(r) for r in resp.json().get("rows", [])]
            rows += page
            if len(page) < ROW_LIMIT:
                return rows
            start_row += ROW_LIMIT

    async def inspect(self, ctx: JobContext, site: str, url: str) -> dict[str, Any]:
        """The URL Inspection API's `inspectionResult` for one page."""
        token = await self._bearer(ctx)
        body = {"inspectionUrl": url, "siteUrl": site, "languageCode": "en-US"}

        async def call() -> httpx.Response:
            return await self._http.post(
                INSPECT_URL, json=body, headers={"Authorization": f"Bearer {token}"}
            )

        resp = await ctx.call(INSPECTION, 1, 0, _no_answer(call, "urlInspection.index.inspect",
                                                            INSPECTION))  # fmt: skip
        _raise_for(resp, "urlInspection.index.inspect", INSPECTION)
        result = resp.json().get("inspectionResult")
        return result if isinstance(result, dict) else {}

    async def sitemaps(self, ctx: JobContext, site: str) -> list[dict[str, Any]]:
        """The sitemaps Google has for the property (`sitemaps.list`)."""
        token = await self._bearer(ctx)
        url = f"{API}/{quote(site, safe='')}/sitemaps"

        async def call() -> httpx.Response:
            return await self._http.get(url, headers={"Authorization": f"Bearer {token}"})

        resp = await ctx.call(PROVIDER, 1, 0, _no_answer(call, "sitemaps.list"))
        _raise_for(resp, "sitemaps.list")
        found = resp.json().get("sitemap", [])
        return [m for m in found if isinstance(m, dict)] if isinstance(found, list) else []


def _no_answer(
    call: Callable[[], Awaitable[httpx.Response]], what: str, provider: str = PROVIDER
) -> Callable[[], Awaitable[httpx.Response]]:
    """A request that did not get an answer is a retryable provider error
    (status 0), named by `what` only, never by its address."""

    async def wrapped() -> httpx.Response:
        try:
            return await call()
        except httpx.TransportError:
            raise ProviderError(provider, 0, what) from None

    return wrapped


def _row(r: Mapping[str, Any]) -> Row:
    return Row(
        tuple(str(k) for k in r.get("keys", [])), int(r.get("clicks", 0)),
        int(r.get("impressions", 0)), float(r.get("position", 0.0)),
    )  # fmt: skip


def _raise_for(resp: httpx.Response, what: str, provider: str = PROVIDER) -> None:
    if resp.status_code == 200:
        return
    if resp.status_code in (401, 403):
        raise Fatal(f"{provider} {what}: HTTP {resp.status_code}: check the key and the property")
    raise ProviderError(provider, resp.status_code, what)
