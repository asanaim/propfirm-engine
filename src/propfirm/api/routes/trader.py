"""A signed in trader's own settings, statements, analysis and messages."""

from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, HTTPException, Query

from propfirm.analysis import account_result, analyse, trades_from
from propfirm.api.bodies import (
    NoticeChoiceBody,
    PushOffBody,
    PushOnBody,
    StatementChoiceBody,
    TimeZoneBody,
)
from propfirm.api.common import (
    D,
    Trader,
    _checkout,
    _cif,
    _policy,
)
from propfirm.api.views import (
    account_record_view,
    cif_view,
    onboarding_view,
    order_view,
    progression_view,
)
from propfirm.customers import webpush
from propfirm.customers.preferences import PreferenceError, Preferences, preferences_view
from propfirm.customers.pricing import price
from propfirm.customers.push import PushRefused
from propfirm.policy import percent_text

# An IANA time zone name as a browser gives it: no dots, so never a path.
ZONE_NAME = r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*$"


def _preferences(deps: Any) -> Preferences:
    if deps.preferences is None:
        raise HTTPException(status_code=503, detail="preferences are not configured")
    found: Preferences = deps.preferences
    return found


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- customer ---------------------------------------------------------------------

    @app.get("/me")
    async def me(deps: D, me: Trader) -> dict[str, Any]:
        """My profile: client details, accounts, orders, stage passes awaiting approval and funded
        onboardings. 404 until I have registered (`POST /me`).
        """
        cif = await _cif(deps, me)
        accounts = await deps.customers.accounts_for(cif.cif)
        orders = await deps.customers.orders_for(cif.cif)
        progressions = (
            await deps.lifecycle.store.progressions_for(cif.cif) if deps.lifecycle else []
        )
        onboardings = (
            await deps.onboarding.store.onboardings_for(cif.cif) if deps.onboarding else []
        )
        return {
            **cif_view(cif),
            "accounts": [account_record_view(a) for a in accounts],
            "orders": [order_view(o) for o in orders],
            "progressions": [progression_view(p) for p in progressions],
            "onboardings": [onboarding_view(o) for o in onboardings],
        }

    @app.get("/me/accounts/states")
    async def my_account_states(deps: D, me: Trader) -> list[dict[str, Any]]:
        """Each of my accounts' live state in one call, for the accounts
        list's tabs (D-15.73): status, balance, equity and starting balance,
        or null figures while the engine holds no state for it yet."""
        cif = await _cif(deps, me)
        out: list[dict[str, Any]] = []
        for record in await deps.customers.accounts_for(cif.cif):
            live = await deps.live.account(record.acc)
            keys = ("status", "balance_cents", "equity_cents", "initial_balance_cents")
            out.append(
                {"acc": record.acc, **{k: None if live is None else live.get(k) for k in keys}}
            )
        return out

    @app.get("/me/statements")
    async def my_statements(deps: D, me: Trader) -> dict[str, Any]:
        """Whether the weekly account statement is emailed (D-15.10)."""
        cif = await _cif(deps, me)
        wanted = True if deps.statements is None else await deps.statements.wanted(cif.cif)
        return {"wanted": wanted}

    @app.put("/me/statements")
    async def set_my_statements(deps: D, me: Trader, body: StatementChoiceBody) -> dict[str, Any]:
        """Choose whether I receive account statements by email (rule AC13). 503 where statements
        are not configured.
        """
        cif = await _cif(deps, me)
        if deps.statements is None:
            raise HTTPException(status_code=503, detail="statements are not configured")
        await deps.statements.choose(cif.cif, body.wanted, deps.clock())
        return {"wanted": body.wanted}

    @app.get("/me/notices")
    async def my_notices(deps: D, me: Trader) -> dict[str, Any]:
        """The notification bell (D-15.89): the latest notices written for
        me (a stage passed, a payout's progress, a ticket answered, ...),
        newest first, each marked new if written after I last opened the
        bell, and how many are new."""
        cif = await _cif(deps, me)
        if deps.inbox is None:
            return {"notices": [], "unread": 0, "seen_at": 0}
        found: dict[str, Any] = await deps.inbox.notices(cif.cif, deps.clock())
        return found

    @app.post("/me/notices/seen")
    async def my_notices_seen(deps: D, me: Trader) -> dict[str, int]:
        """I opened the bell: what was new is no longer counted."""
        cif = await _cif(deps, me)
        if deps.inbox is None:
            raise HTTPException(status_code=503, detail="the bell is not configured")
        return {"seen_at": await deps.inbox.mark_seen(cif.cif, deps.clock())}

    @app.get("/me/preferences")
    async def my_preferences(deps: D, me: Trader) -> dict[str, Any]:
        """My time zone (null: the browser's own) and, for each notice kind
        and channel, whether it reaches me and whether I may switch it off
        (D-15.75). Security and money notices are always emailed."""
        cif = await _cif(deps, me)
        prefs = _preferences(deps)
        return preferences_view(await prefs.time_zone(cif.cif), await prefs.notices(cif.cif))

    @app.put("/me/preferences/time-zone")
    async def set_my_time_zone(deps: D, me: Trader, body: TimeZoneBody) -> dict[str, Any]:
        """Set the time zone the portal shows times in (an IANA name), or null to follow the
        browser (D-15.75). 422 for an unknown zone.
        """
        cif = await _cif(deps, me)
        try:
            await _preferences(deps).choose_time_zone(cif.cif, body.zone, deps.clock())
        except PreferenceError as exc:
            raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
        return {"time_zone": body.zone}

    @app.put("/me/preferences/notices")
    async def set_my_notice(deps: D, me: Trader, body: NoticeChoiceBody) -> dict[str, Any]:
        """Switch one notice kind on or off for one channel; refused for a
        notice that always reaches the trader."""
        cif = await _cif(deps, me)
        prefs = _preferences(deps)
        try:
            await prefs.choose_notice(cif.cif, body.kind, body.channel, body.on, deps.clock())
        except PreferenceError as exc:
            code = 409 if exc.code == "fixed" else 422
            raise HTTPException(code, {"code": exc.code, "message": str(exc)}) from exc
        return preferences_view(await prefs.time_zone(cif.cif), await prefs.notices(cif.cif))

    @app.get("/me/push")
    async def my_push(deps: D, me: Trader) -> dict[str, Any]:
        """The key a browser turns notifications on with (null while push
        is off), and in how many of my browsers they are on (AC12, D-15.42)."""
        cif = await _cif(deps, me)
        if deps.push is None:
            return {"key": None, "browsers": 0}
        return {
            "key": await deps.push.public_key(),
            "browsers": await deps.push.store.count(cif.cif),
        }

    @app.post("/me/push", status_code=201)
    async def push_on(deps: D, me: Trader, body: PushOnBody) -> dict[str, Any]:
        """Turn notifications on in this browser: its push address and keys,
        as the browser gave them."""
        cif = await _cif(deps, me)
        if deps.push is None or await deps.push.public_key() is None:
            raise HTTPException(
                status_code=409,
                detail={"code": "push_off", "message": "browser notifications are not on yet"},
            )
        try:
            await deps.push.store.subscribe(
                cif.cif, webpush.Subscription(body.endpoint, body.p256dh, body.auth), deps.clock()
            )
        except webpush.PushError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "bad_subscription", "message": str(exc)}
            ) from exc
        except PushRefused as exc:
            raise HTTPException(
                status_code=409, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"on": True, "browsers": await deps.push.store.count(cif.cif)}

    @app.post("/me/push/off")
    async def push_off(deps: D, me: Trader, body: PushOffBody) -> dict[str, Any]:
        """Turn notifications off in one browser (no error if they were off)."""
        cif = await _cif(deps, me)
        if deps.push is None:
            return {"on": False, "browsers": 0}
        await deps.push.store.end(cif.cif, body.endpoint, deps.clock())
        return {"on": False, "browsers": await deps.push.store.count(cif.cif)}

    @app.get("/me/analysis")
    async def my_analysis(
        deps: D,
        me: Trader,
        account: Annotated[str | None, Query(pattern=r"^ACC[0-9]{8}$")] = None,
        since: Annotated[int, Query(ge=0)] = 0,
        until: Annotated[int | None, Query(ge=0)] = None,
        product: Annotated[str | None, Query(pattern=r"^[a-z0-9-]{1,32}$")] = None,
        stage: Literal["s1", "s2", "funded"] | None = None,
        result: Literal["ongoing", "passed", "failed"] | None = None,
        exclude: Annotated[list[str] | None, Query()] = None,
        tz: Annotated[str, Query(pattern=ZONE_NAME, max_length=64)] = "UTC",
    ) -> dict[str, Any]:
        """Trader's analysis: figures from the trader's own closed trades in
        [since, until) (ms UTC), over all their accounts or one, narrowed by
        product, stage and outcome (ongoing, passed, failed), less the
        accounts in `exclude` (D-15.68). `choices` lists every account the
        trader owns with its product, stage and outcome; `accounts` the ones
        counted. `reports` groups the trades by the weekday and hour of their
        open in `tz` (an IANA time zone, UTC by default), by side, holding
        time and lot size (D-15.70); a well formed zone this server does not
        know is read as UTC, and `reports.zone` names the zone used."""
        try:
            ZoneInfo(tz)
        except ValueError, ZoneInfoNotFoundError:
            tz = "UTC"  # a browser's zone newer than our tzdata: say so, not fail
        cif = await _cif(deps, me)
        records = await deps.customers.accounts_for(cif.cif) if deps.customers else []
        owned = {a.acc for a in records}
        left_out = set(exclude or [])
        if (account is not None and account not in owned) or not left_out <= owned:
            raise HTTPException(status_code=404, detail="unknown account")
        choices: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []
        counted: list[str] = []
        for a in records:
            mine: list[dict[str, Any]] = []
            after = 0
            while True:
                page = await deps.history.account_events(a.acc, after, 1_000)
                mine += page
                if len(page) < 1_000:
                    break
                after = int(page[-1]["seq"])
            outcome = account_result(mine)
            choices.append(
                {"acc": a.acc, "product_id": a.product_id, "stage": a.stage, "result": outcome}
            )
            if (
                (account is None or a.acc == account)
                and (product is None or a.product_id == product)
                and (stage is None or a.stage == stage)
                and (result is None or outcome == result)
                and a.acc not in left_out
            ):
                counted.append(a.acc)
                events += mine
        return {
            "accounts": counted,
            "choices": choices,
            **analyse(trades_from(events), since, until, tz),
        }

    @app.get("/me/retakes")
    async def my_retakes(deps: D, me: Trader) -> list[dict[str, Any]]:
        """Breached accounts the trader may retake at the retake price (D-13.6)."""
        cif = await _cif(deps, me)
        policy = await _policy(deps)
        out = []
        for order in await _checkout(deps).retake_offers(cif.cif, deps.clock()):
            product = policy.product(order.product_id)
            on_sale = dict(policy.catalogue.sizes(product))
            if product.id in policy.catalogue.products_off or order.size_cents not in on_sale:
                continue  # not on sale now
            quote = price(product, order.size_cents, 1, retake=True)
            out.append(
                {
                    "of_ord": order.ord,
                    "product_id": product.id,
                    "size_cents": order.size_cents,
                    "list_price_cents": quote.list_price_cents,
                    "discount_percent": percent_text(quote.discount),
                    "price_cents": quote.price_cents,
                }
            )
        return out
