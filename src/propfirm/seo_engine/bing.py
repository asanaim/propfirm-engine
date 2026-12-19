"""Bing Webmaster Tools, read only (M5; D-15.150).

Query and page statistics from the Webmaster API's JSON endpoint, signed
in with the site's API key (Bing's own scheme: the key is a query
parameter). The key is never put in an error, a log line or the run log:
a failure names only the method.

The answer's shape, `{"d": [{"Date": "/Date(ms-0800)/", "Query": ...,
"Clicks": ..., "Impressions": ..., "AvgClickPosition": ...,
"AvgImpressionPosition": ...}]}`, is Bing's documented one; for page
statistics `Query` holds the page's address. Confirm it against a live
answer once the key exists (docs/modules/M5.md). Each row's date is the
day in the time zone the answer gives.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx

from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.errors import Fatal, ProviderError
from propfirm.seo_engine.runner import JobContext

PROVIDER: Final = "bing"
API: Final = "https://ssl.bing.com/webmaster/api.svc/json"
METHODS: Final = {"query": "GetQueryStats", "page": "GetPageStats"}

_DATE = re.compile(r"/Date\((-?\d+)([+-]\d{4})?\)/")


def bing_date(raw: str) -> str:
    """`/Date(1702540800000-0800)/` -> `2026-...` (the day where Bing counted it)."""
    m = _DATE.fullmatch(raw.strip())
    if m is None:
        raise ValueError(f"not a Bing date: {raw!r}")
    at = datetime.fromtimestamp(int(m.group(1)) // 1000, tz=UTC)
    if m.group(2):
        sign = -1 if m.group(2)[0] == "-" else 1
        at += sign * timedelta(hours=int(m.group(2)[1:3]), minutes=int(m.group(2)[3:]))
    return at.strftime("%Y-%m-%d")


@dataclass(frozen=True, slots=True)
class Stat:
    date: str
    key: str
    clicks: int
    impressions: int
    click_position: float
    impression_position: float


def _stat(r: Mapping[str, Any]) -> Stat:
    return Stat(
        bing_date(str(r["Date"])), str(r.get("Query", "")), int(r.get("Clicks", 0)),
        int(r.get("Impressions", 0)), float(r.get("AvgClickPosition", 0) or 0),
        float(r.get("AvgImpressionPosition", 0) or 0),
    )  # fmt: skip


class BingWebmaster:
    def __init__(self, http: httpx.AsyncClient, key: Secret) -> None:
        self._http = http
        self._key = key

    async def stats(self, ctx: JobContext, site: str, kind: str) -> list[Stat]:
        method = METHODS[kind]

        async def call() -> httpx.Response:
            try:
                return await self._http.get(
                    f"{API}/{method}", params={"siteUrl": site, "apikey": self._key.reveal()}
                )
            except httpx.TransportError:
                # no address in the error: it carries the key
                raise ProviderError(PROVIDER, 0, method) from None

        resp = await ctx.call(PROVIDER, 1, 0, call)
        if resp.status_code in (401, 403):
            raise Fatal(f"{PROVIDER} {method}: HTTP {resp.status_code}: check the API key")
        if resp.status_code != 200:
            raise ProviderError(PROVIDER, resp.status_code, method)
        return [_stat(r) for r in resp.json().get("d", []) or []]
