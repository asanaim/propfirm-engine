"""A signed in trader's own settings, statements, analysis and messages."""

from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query

from propfirm.analysis import analyse, trades_from
from propfirm.api.bodies import (
    PushOffBody,
    PushOnBody,
    StatementChoiceBody,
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
from propfirm.customers.pricing import price
from propfirm.customers.push import PushRefused
from propfirm.policy import percent_text


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- customer ---------------------------------------------------------------------

    @app.get("/me")
    async def me(deps: D, me: Trader) -> dict[str, Any]:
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

    @app.get("/me/statements")
    async def my_statements(deps: D, me: Trader) -> dict[str, Any]:
        """Whether the weekly account statement is emailed (D-15.10)."""
        cif = await _cif(deps, me)
        wanted = True if deps.statements is None else await deps.statements.wanted(cif.cif)
        return {"wanted": wanted}

    @app.put("/me/statements")
    async def set_my_statements(deps: D, me: Trader, body: StatementChoiceBody) -> dict[str, Any]:
        cif = await _cif(deps, me)
        if deps.statements is None:
            raise HTTPException(status_code=503, detail="statements are not configured")
        await deps.statements.choose(cif.cif, body.wanted, deps.clock())
        return {"wanted": body.wanted}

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
    ) -> dict[str, Any]:
        """Trader's analysis: figures from the trader's own closed trades,
        over all their accounts or one, in [since, until) (ms UTC)."""
        cif = await _cif(deps, me)
        owned = (
            [a.acc for a in await deps.customers.accounts_for(cif.cif)] if deps.customers else []
        )
        if account is not None:
            if account not in owned:
                raise HTTPException(status_code=404, detail="unknown account")
            owned = [account]
        events: list[dict[str, Any]] = []
        for acc in owned:
            after = 0
            while True:
                page = await deps.history.account_events(acc, after, 1_000)
                events += page
                if len(page) < 1_000:
                    break
                after = int(page[-1]["seq"])
        return {"accounts": owned, **analyse(trades_from(events), since, until)}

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
