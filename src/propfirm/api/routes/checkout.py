"""Registration, buying, the free trial and payment notices."""

import logging
from contextlib import nullcontext
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Path, Request

from propfirm.api.bodies import (
    PurchaseBody,
    QuoteBody,
    RegisterBody,
    TrialBody,
    _landing,
)
from propfirm.api.common import (
    D,
    Trader,
    _checkout,
    _cif,
    _closed,
    _mode,
    _policy,
    _refused,
    _settings,
)
from propfirm.api.deps import (
    Deps,
    Ident,
    header_country,
)
from propfirm.api.views import (
    cif_view,
    order_view,
)
from propfirm.customers.checkout import CheckoutError, Registration
from propfirm.customers.disputes import DisputeRefused
from propfirm.customers.rails import RailRejected, RailUnavailable
from propfirm.customers.referrals import ReferralRefused
from propfirm.customers.reserve import (
    instant_cap,
    limits,
)
from propfirm.customers.sources import OrderConsent
from propfirm.customers.store import AlreadyRegisteredError
from propfirm.customers.unpaid import UnpaidRefused
from propfirm.policy import (
    instant_funding,
    percent_text,
    rule_set_view,
)
from propfirm.settings.methods import method_json

log = logging.getLogger("propfirm.api.app")  # one logger name for the whole API


async def _reserve_allows(deps: Deps, product_id: str, code: str | None) -> None:
    """The purchase limits of the reserve state (D-14.23)."""
    assert deps.reserve is not None
    held = limits(await deps.reserve.state())
    if code and held.codes_paused:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "promotions_paused",
                "message": "discount codes are paused for now; buy at the list price",
            },
        )
    if held.instant == "open":
        return
    if deps.policy is None:
        return
    try:
        product = (await deps.policy.current()).product(product_id)
    except KeyError:
        return  # refused later as unknown
    if not instant_funding(product):
        return
    now = deps.clock()
    hold = (await deps.policy.current()).catalogue.unpaid_hold_hours * 3_600_000
    sold_today, sold_before = await deps.reserve.instant_sold(product_id, now, now - hold)
    if held.instant == "stopped" or sold_today >= instant_cap(sold_before):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "sold_out_today",
                "message": "this product is not on sale right now; try again tomorrow",
            },
        )


async def _no_instant_when_watched(deps: Deps, product_id: str) -> None:
    """D-14.28: a customer in class C or D does not buy Instant."""
    if deps.policy is None:
        return
    try:
        product = (await deps.policy.current()).product(product_id)
    except KeyError:
        return
    if instant_funding(product):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "instant_not_offered",
                "message": "instant funding is not offered on this profile; an evaluation is",
            },
        )


async def _tell_finance(deps: Deps, kind: str, ref: str, title: str, body: str, now: int) -> None:
    if deps.desk is not None:
        await deps.desk.notify("settings.change", kind, ref, title, body, now, urgent=True)


# --- the owners' stand-in approver (rule AC00, decided 8 Nov 2026) -----------------

# --- payment and withdrawal methods (rules AC02, AC13, AC14) ------------------------


async def check_method(deps: Deps, body: PurchaseBody) -> None:
    """Rule AC13: once payment methods are attached, a purchase names an
    enabled one, its provider is this checkout's, and the list price is
    within its limits. With none attached the checkout's provider is used."""
    if deps.settings is None:
        return
    methods = {
        m.method_id: m
        for m in (await deps.settings.methods()).values()
        if m.kind == "payment" and m.enabled
    }
    if not methods:
        return
    method = methods.get(body.method or "")
    wrong = (
        deps.rails is None  # with rails, each method brings its own (D-14.24)
        and deps.checkout is not None
        and method is not None
        and (method.adapter != deps.checkout.adapter)
    )
    if method is None or wrong:
        raise HTTPException(
            status_code=422,
            detail={"code": "method", "message": f"choose one of {sorted(methods)}"},
        )
    try:
        prices = dict((await _policy(deps)).product(body.product_id).prices_cents)
    except KeyError:
        return  # the checkout refuses an unknown product
    price = prices.get(body.size_cents)
    if price is not None and not method.allows(price):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "method_limits",
                "message": f"{method.name} does not take this amount",
            },
        )


async def _with_instructions(deps: Deps, order: dict[str, Any]) -> dict[str, Any] | None:
    """An unpaid order with how to pay it: unchanged with a provider's page;
    for a method paid by hand (no link), its instructions and the reference
    to quote (D-14.24); None when no way to pay it is known."""
    if order["pay_url"] != "":
        return order
    instructions = None
    if deps.rails is not None:
        try:
            instructions = (await deps.rails.method(order["provider"])).instructions
        except RailUnavailable:
            instructions = None
    if instructions is None:
        return None
    return {**order, "pay_instructions": instructions, "pay_reference": order["ord"]}


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.post("/me", status_code=201)
    async def register(deps: D, me: Trader, body: RegisterBody, request: Request) -> dict[str, Any]:
        """Register as a trader: full name, date of birth and country of residence. Refused while
        the site is in maintenance or registration is closed, for an age or country not
        accepted, and (409) when already registered.
        """
        try:
            dob = date.fromisoformat(body.date_of_birth)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="date_of_birth is not a date") from exc
        ip_country = header_country(request.headers, deps.country_header)  # None: no signal
        mode = await _mode(deps)
        if mode.maintenance:
            raise _closed("maintenance", "the site is under maintenance; try again later")
        if not mode.registering:
            raise _closed("registration_closed", "registration is closed for now")
        form = Registration(body.full_name, dob, body.residence_country)
        try:
            cif = await _checkout(deps).register(
                me.subject, me.email, form, deps.today(), deps.clock(), ip_country
            )
        except AlreadyRegisteredError as exc:
            raise HTTPException(status_code=409, detail="already registered") from exc
        except CheckoutError as exc:
            raise _refused(exc) from exc
        view = cif_view(cif)
        if body.ref is not None and deps.referrals is not None:
            try:
                await deps.referrals.attribute(cif.cif, body.ref, deps.clock())
                view["referral"] = {"accepted": True, "code": None}
            except ReferralRefused as exc:
                view["referral"] = {"accepted": False, "code": exc.code}
        return view

    @app.post("/me/quote")
    async def quote(deps: D, me: Trader, body: QuoteBody) -> dict[str, Any]:
        """What an order of this product, size, code and add-ons would cost
        me now, without placing it (D-15.77): a code that is not valid, or
        not allowed on this product or account, is refused as at checkout."""
        cif = await _cif(deps, me)
        try:
            q = await _checkout(deps).quote(
                cif, body.product_id, body.size_cents, body.code, deps.clock(), tuple(body.addons)
            )
        except CheckoutError as exc:
            raise _refused(exc) from exc
        return {
            "list_price_cents": q.list_price_cents,
            "discount_kind": q.discount_kind.value,
            "discount_percent": percent_text(q.discount),
            "discount_cents": q.discount_cents,
            "addon_cents": q.addon_cents,
            "price_cents": q.price_cents,
        }

    @app.post("/orders", status_code=201)
    async def purchase(deps: D, me: Trader, body: PurchaseBody) -> dict[str, Any]:
        """Buy a challenge: product, size, add-ons, an optional code and a payment method, or
        commission (D-15.59). Refused off sale, until updated policies are accepted (AC10), over
        a limit and for a code not valid; keeps what the buyer agreed to (D-15.80). Returns the
        order and where to pay.
        """
        cif = await _cif(deps, me)
        if not (await _mode(deps)).selling:  # rule AC17
            raise _closed("maintenance", "challenges are not on sale during maintenance")
        if deps.settings is not None and await deps.settings.pending_pages(me.subject):
            raise HTTPException(  # rule AC10: accept the policies in force first
                status_code=409,
                detail={"code": "policies_pending", "message": "accept the updated policies"},
            )
        if body.commission:  # D-15.59: paid with commission, no method or invoice
            if body.method is not None:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "method", "message": "pay with commission or a method"},
                )
            if deps.commission is None:
                raise HTTPException(status_code=503, detail="commission is not configured")
        else:
            await check_method(deps, body)
        # one order at a time per product from the cap check to the insert
        cap = (
            deps.reserve.instant_lock(body.product_id)
            if deps.reserve is not None
            else nullcontext()
        )
        async with cap:
            if deps.reserve is not None:
                await _reserve_allows(deps, body.product_id, body.code)
            if deps.daily_classes is not None and await deps.daily_classes.watched(cif.cif):
                await _no_instant_when_watched(deps, body.product_id)
            if deps.disputes is not None and await deps.disputes.blocks_purchase(cif.cif):
                raise HTTPException(  # D-14.22: a chargeback open or lost
                    status_code=403,
                    detail={
                        "code": "purchases_held",
                        "message": "purchases are held on this account; contact support",
                    },
                )
            rail = None
            instructions = None
            if deps.rails is not None and body.method is not None:
                try:  # D-14.24: the method's own rail
                    rail = await deps.rails.for_method(body.method)
                    if rail.adapter == "manual":
                        instructions = (await deps.rails.method(body.method)).instructions
                except RailUnavailable as exc:
                    raise HTTPException(
                        status_code=503,
                        detail={
                            "code": "payment_unavailable",
                            "message": "payment is not available",
                        },
                    ) from exc
            pages = [] if deps.settings is None else await deps.settings.latest_pages()
            consent = OrderConsent(tuple((p.slug, p.version) for p in pages), body.consent)
            try:
                order, pay_url = await _checkout(deps).place_order(
                    cif,
                    body.product_id,
                    body.size_cents,
                    body.code,
                    deps.clock(),
                    tuple(body.addons),
                    rail=rail,
                    landing=_landing(body.landing),
                    commission=deps.commission if body.commission else None,
                    consent=consent,
                )
            except CheckoutError as exc:
                raise _refused(exc) from exc
        placed = {**order_view(order), "pay_url": pay_url}
        if body.commission:
            placed["paid_with"] = "commission"
        if instructions is not None:  # a manual method: pay by hand, quoting the order
            placed["pay_instructions"] = instructions
            placed["pay_reference"] = order.ord
        return placed

    @app.post("/webhooks/payments/{method_id}")
    async def payment_webhook(
        deps: D,
        request: Request,
        method_id: Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")],
    ) -> dict[str, Any]:
        """A payment provider's signed notice (D-14.24). Paid: the order is
        paid and its account opens, once however often it is sent; the
        amount must be the order's price. Disputed: recorded as a
        chargeback at once (D-14.22). Refunded: staff are told to record
        it. Anything else is acknowledged and ignored."""
        if deps.rails is None:
            raise HTTPException(status_code=404, detail="not found")
        try:
            rail = await deps.rails.for_method(method_id)
            event = rail.parse(request.headers, await request.body())
        except (RailUnavailable, RailRejected) as exc:
            log.warning("payment notice for %s refused: %s", method_id, exc)
            raise HTTPException(status_code=401, detail="not accepted") from exc
        if event.kind == "nothing":
            return {"ok": True, "done": "nothing"}
        order = await _checkout(deps).order_for_payment(rail.name, event.provider_ref)
        if order is None:
            log.warning("payment notice for unknown invoice %s/%s", method_id, event.provider_ref)
            return {"ok": True, "done": "unknown_invoice"}
        now = deps.clock()
        if event.kind == "paid":
            if event.amount_cents != order.price_cents:
                log.error(
                    "payment notice %s: %s cents, order %s",
                    order.ord,
                    event.amount_cents,
                    order.price_cents,
                )
                await _tell_finance(
                    deps,
                    "payment_mismatch",
                    order.ord,
                    f"Payment amount differs on {order.ord}",
                    f"{method_id} reports {event.amount_cents} cents; "
                    f"the order is {order.price_cents}. Not opened.",
                    now,
                )
                return {"ok": True, "done": "amount_differs"}
            try:
                await _checkout(deps).payment_received(rail.name, event.provider_ref, now)
            except CheckoutError as exc:
                raise _refused(exc) from exc
            return {"ok": True, "done": "paid"}
        if event.kind == "disputed" and deps.disputes is not None:
            try:
                await deps.disputes.record_chargeback(
                    order.ord,
                    event.amount_cents or order.price_cents,
                    0,
                    str(event.detail.get("payment_id", event.provider_ref)),
                    "reported by the payment provider",
                    now,
                    f"rail:{method_id}",
                    now,
                )
            except DisputeRefused as exc:
                log.warning("dispute on %s not recorded: %s", order.ord, exc)
            return {"ok": True, "done": "disputed"}
        if event.kind == "refunded":
            await _tell_finance(
                deps,
                "refund_reported",
                order.ord,
                f"Refund reported on {order.ord}",
                f"{method_id} reports a refund. Record it under Refunds and chargebacks.",
                now,
            )
            return {"ok": True, "done": "refunded"}
        return {"ok": True, "done": "nothing"}

    @app.get("/trial")
    async def trial_offer(deps: D) -> dict[str, Any]:
        """The free trial on offer (D-13.17); public."""
        policy = await _policy(deps)
        t = policy.trial
        return {
            "on": t.on,
            "product_id": t.product_id,
            "size_cents": t.size_cents,
            "days": t.days,
            "stage": rule_set_view(policy.trial_rule_set()) if t.on else None,
        }

    @app.post("/me/trial", status_code=201)
    async def start_trial(deps: D, me: Trader, body: TrialBody | None = None) -> dict[str, Any]:
        """Open the trader's free trial: no payment, one per customer.
        `landing` (optional): the visit that led to it (D-15.52)."""
        cif = await _cif(deps, me)
        if not (await _mode(deps)).selling:  # rule AC17
            raise _closed("maintenance", "trials do not start during maintenance")
        if deps.settings is not None and await deps.settings.pending_pages(me.subject):
            raise HTTPException(  # rule AC10: accept the policies in force first
                status_code=409,
                detail={"code": "policies_pending", "message": "accept the updated policies"},
            )
        try:
            landing_seen = None if body is None else _landing(body.landing)
            order = await _checkout(deps).start_trial(cif, deps.clock(), landing_seen)
        except CheckoutError as exc:
            raise _refused(exc) from exc
        return order_view(order)

    @app.get("/orders/{ord_id}")
    async def get_order(deps: D, me: Trader, ord_id: Ident) -> dict[str, Any]:
        """One of my orders, with what I agreed to when buying (D-15.80). 404 when not mine."""
        cif = await _cif(deps, me)
        order = await deps.customers.order(ord_id)
        if order is None or order.cif != cif.cif:
            raise HTTPException(status_code=404, detail="unknown order")
        agreed = await deps.customers.consent_of(ord_id)  # D-15.80
        consent = (
            None
            if agreed is None
            else {
                "pages": [{"slug": slug, "version": version} for slug, version in agreed.pages],
                "ticked": agreed.ticked,
            }
        )
        return {**order_view(order), "consent": consent}

    @app.post("/dev/payments/{ord_id}/complete")
    async def sandbox_pay(deps: D, me: Trader, ord_id: Ident) -> dict[str, Any]:
        """Sandbox only: pretend the customer paid the order."""
        if not deps.sandbox:
            raise HTTPException(status_code=404, detail="not found")
        cif = await _cif(deps, me)
        order = await deps.customers.order(ord_id)
        if order is None or order.cif != cif.cif:
            raise HTTPException(status_code=404, detail="unknown order")
        try:
            paid = await _checkout(deps).payment_received(
                order.provider, order.provider_ref, deps.clock()
            )
        except CheckoutError as exc:
            raise _refused(exc) from exc
        return order_view(paid)

    @app.get("/payment-methods")
    async def payment_methods(
        deps: D, kind: Literal["payment", "withdrawal"] = "payment"
    ) -> list[dict[str, Any]]:
        """The enabled methods of one kind, with limits and charges (public)."""
        return [
            {k: v for k, v in method_json(m).items() if k != "adapter"}
            for m in sorted((await _settings(deps).methods()).values(), key=lambda m: m.method_id)
            if m.kind == kind and m.enabled
        ]

    @app.get("/me/unpaid-order")
    async def my_unpaid_order(deps: D, me: Trader) -> dict[str, Any]:
        """The unpaid order reminder the portal shows me now (D-15.61): my
        latest order still waiting for payment, placed within the policy's
        `remind_days`, with where to pay it (`pay_url`; empty for a method
        paid by hand, with its instructions and the reference to quote), or
        `order` null. Null once I paid or bought since, set it aside, while
        challenges are not on sale, purchases are held, or the order could
        not be placed today (not on sale, over a limit)."""
        cif = await _cif(deps, me)
        if deps.unpaid is None or deps.checkout is None or not (await _mode(deps)).selling:
            return {"order": None}
        if deps.disputes is not None and await deps.disputes.blocks_purchase(cif.cif):
            return {"order": None}
        shown = await deps.unpaid.shown(cif.cif, deps.clock(), deps.checkout.placeable)
        if shown is not None:
            shown = await _with_instructions(deps, shown)
        return {"order": shown}

    @app.get("/me/orders/{ord_id}/payment")
    async def my_order_payment(deps: D, me: Trader, ord_id: Ident) -> dict[str, Any]:
        """Where to pay one of my unpaid orders (D-15.87), for the billing
        page's pay button: the provider's page, or a method paid by hand
        with its instructions and the reference to quote. Refused while
        challenges are not on sale or my purchases are held (409), for an
        order not mine (404), not waiting for payment (409), with no way to
        pay kept (409) or that could not be placed today (409)."""
        cif = await _cif(deps, me)
        if deps.unpaid is None or deps.checkout is None:
            raise HTTPException(status_code=503, detail="checkout is not configured")
        closed = {"code": "not_selling", "message": "challenges are not on sale now"}
        if not (await _mode(deps)).selling:
            raise HTTPException(status_code=409, detail=closed)
        if deps.disputes is not None and await deps.disputes.blocks_purchase(cif.cif):
            held = {"code": "held", "message": "your purchases are held"}
            raise HTTPException(status_code=409, detail=held)
        try:
            found = await deps.unpaid.payment(
                cif.cif, ord_id, deps.clock(), deps.checkout.placeable
            )
        except UnpaidRefused as exc:
            status = 404 if exc.code == "unknown" else 409
            detail = {"code": exc.code, "message": str(exc)}
            raise HTTPException(status_code=status, detail=detail) from exc
        payable = await _with_instructions(deps, found)
        if payable is None:
            gone = {"code": "no_link", "message": "no way to pay this order is known"}
            raise HTTPException(status_code=409, detail=gone)
        return payable

    @app.post("/me/unpaid-order/{ord_id}/not-now")
    async def set_unpaid_order_aside(deps: D, me: Trader, ord_id: Ident) -> dict[str, Any]:
        """Set the reminder for this unpaid order of mine aside: it is not
        shown again. The order itself stays as it is."""
        cif = await _cif(deps, me)
        if deps.unpaid is None:
            raise HTTPException(status_code=503, detail="unpaid order reminders are not configured")
        try:
            written = await deps.unpaid.set_aside(cif.cif, ord_id, deps.clock())
        except UnpaidRefused as exc:
            status = {"unknown": 404, "not_pending": 409}.get(exc.code, 422)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"ord": ord_id, "recorded": written}
