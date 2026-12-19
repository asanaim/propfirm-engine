"""DataForSEO, the engine's one paid data source (M6 onward; D-15.158).

Signs in with the account's API login and password (HTTP Basic, the
vendor's scheme), read from the secrets `SEO_DATAFORSEO_LOGIN` and
`SEO_DATAFORSEO_PASSWORD`; neither ever reaches an error, a log line or
the run log. The operator opens the account and pays the deposit (blueprint
P0); until both secrets are set no DataForSEO call is made.

Every call goes through `JobContext.call` under provider `dataforseo`:
before the call the job reserves the vendor's list price for it, so the
monthly cap (M0, default $20, `SEO_CAP_DATAFORSEO_CENTS`) is checked first
and a call that would pass it is not made; after the call the reservation
is settled with the `cost` DataForSEO reports, rounded up to the micro
dollar (`units.usd_to_micro_up`).

The vendor answers HTTP 200 with its own status codes in the body:
20000 is ok; 40100 to 40199 (sign in) and 40200 to 40299 (money, except
40202) cannot be fixed by trying again; 40202 (too many requests) and
5xxxx are retried; any other code is a request the job must not repeat.
These codes are from the vendor's documentation and are confirmed on the
first live call (docs/modules/M6.md).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import httpx

from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.errors import Fatal, ProviderError
from propfirm.seo_engine.runner import JobContext, Spent
from propfirm.seo_engine.units import cents_to_micro, usd_to_micro_up

PROVIDER: Final = "dataforseo"
API: Final = "https://api.dataforseo.com/v3"
IDEAS_PATH: Final = "/dataforseo_labs/google/keyword_ideas/live"
VOLUME_PATH: Final = "/keywords_data/google_ads/search_volume/live"
IDEAS_LIMIT: Final = 700
VOLUME_BATCH: Final = 1_000
# list prices reserved before a call (blueprint section 12, 17 Dec 2026):
# ideas $0.012 a task + $0.00012 an item; volume $0.075 a live task
IDEAS_RESERVE_MICRO: Final = 12_000 + IDEAS_LIMIT * 120
VOLUME_RESERVE_MICRO: Final = cents_to_micro(8)
OK: Final = 20000


@dataclass(frozen=True, slots=True)
class Idea:
    keyword: str
    volume: int | None


def _volume(raw: object) -> int | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < 0:
        return None
    return int(raw)


def check_status(code: object, what: str) -> None:
    """Raise for a DataForSEO status code that is not ok."""
    if code == OK:
        return
    if not isinstance(code, int) or isinstance(code, bool):
        raise ProviderError(PROVIDER, 502, f"{what}: no status")
    if code == 40202:
        raise ProviderError(PROVIDER, 429, what)
    if 40100 <= code < 40300:
        raise Fatal(f"{PROVIDER} {what}: status {code}: check the account, its login and balance")
    if code >= 50000:
        raise ProviderError(PROVIDER, 500, f"{what}: status {code}")
    raise ProviderError(PROVIDER, 400, f"{what}: status {code}")


def _task(body: object, what: str) -> Mapping[str, Any]:
    if not isinstance(body, dict):
        raise ProviderError(PROVIDER, 502, f"{what}: not JSON")
    check_status(body.get("status_code"), what)
    tasks = body.get("tasks")
    if not isinstance(tasks, list) or not tasks or not isinstance(tasks[0], dict):
        raise ProviderError(PROVIDER, 502, f"{what}: no task")
    task: Mapping[str, Any] = tasks[0]
    check_status(task.get("status_code"), what)
    return task


def cost_of(body: object, reserved_micro: int) -> Spent:
    """What a call cost: the vendor's `cost`, else what was reserved."""
    cost = body.get("cost") if isinstance(body, dict) else None
    if isinstance(cost, (int, float, str)):
        try:
            return Spent(1, usd_to_micro_up(cost))
        except ValueError:
            pass
    return Spent(1, reserved_micro)


def parse_ideas(body: object) -> list[Idea]:
    task = _task(body, "keyword_ideas")
    out: list[Idea] = []
    for result in task.get("result") or []:
        for item in (result or {}).get("items") or []:
            if isinstance(item, dict) and isinstance(item.get("keyword"), str):
                info = item.get("keyword_info") or {}
                out.append(Idea(item["keyword"], _volume(info.get("search_volume"))))
    return out


def parse_volumes(body: object) -> dict[str, int | None]:
    task = _task(body, "search_volume")
    out: dict[str, int | None] = {}
    for item in task.get("result") or []:
        if isinstance(item, dict) and isinstance(item.get("keyword"), str):
            out[item["keyword"]] = _volume(item.get("search_volume"))
    return out


class DataForSeo:
    def __init__(
        self, http: httpx.AsyncClient, login: Secret, password: Secret, location_code: int,
        language_code: str,
    ) -> None:  # fmt: skip
        self._http = http
        self._auth = (login, password)
        self._location = location_code
        self._language = language_code

    async def _post(
        self, ctx: JobContext, path: str, task: dict[str, Any], reserve: int, what: str
    ) -> Any:
        task = {**task, "location_code": self._location, "language_code": self._language}

        async def call() -> Any:
            try:
                resp = await self._http.post(
                    API + path, json=[task],
                    auth=(self._auth[0].reveal(), self._auth[1].reveal()), timeout=60.0,
                )  # fmt: skip
            except httpx.TransportError:
                raise ProviderError(PROVIDER, 0, what) from None
            if resp.status_code in (401, 403):
                raise Fatal(f"{PROVIDER} {what}: HTTP {resp.status_code}: check the login")
            if resp.status_code != 200:
                raise ProviderError(PROVIDER, resp.status_code, what)
            try:
                return resp.json()
            except ValueError:
                raise ProviderError(PROVIDER, 502, f"{what}: not JSON") from None

        return await ctx.call(PROVIDER, 1, reserve, call,
                              spent=lambda body: cost_of(body, reserve))  # fmt: skip

    async def ideas(self, ctx: JobContext, seed: str) -> list[Idea]:
        """Keyword ideas for one seed, with their monthly search volume."""
        body = await self._post(ctx, IDEAS_PATH, {"keywords": [seed], "limit": IDEAS_LIMIT},
                                IDEAS_RESERVE_MICRO, "keyword_ideas")  # fmt: skip
        return parse_ideas(body)

    async def volumes(self, ctx: JobContext, keywords: Sequence[str]) -> dict[str, int | None]:
        """Google Ads monthly search volume for up to 1,000 keywords."""
        if not 1 <= len(keywords) <= VOLUME_BATCH:
            raise ValueError(f"1 to {VOLUME_BATCH} keywords a call")
        body = await self._post(ctx, VOLUME_PATH, {"keywords": list(keywords)},
                                VOLUME_RESERVE_MICRO, "search_volume")  # fmt: skip
        return parse_volumes(body)
