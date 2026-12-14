"""Subscribers, newsletters, marketing messages, reviews and testimonials."""

import csv
import io
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import Response

from propfirm.api.bodies import (
    CampaignBody,
    CampaignDecisionBody,
    MarketingBody,
    MarketingChoiceBody,
    ReviewAnswerBody,
    ReviewChoiceBody,
    SubscribeBody,
    TestimonialBody,
    TokenBody,
)
from propfirm.api.common import (
    D,
    SettingsChanger,
    SettingsReader,
    Trader,
    _cif,
    _policy,
)
from propfirm.api.deps import (
    Deps,
    header_country,
)
from propfirm.audit.http import client_ip
from propfirm.customers import drafts
from propfirm.customers.claims import CONSENT, CONSENT_VERSION, Claims, TestimonialRefused
from propfirm.customers.directory import safe_cell
from propfirm.customers.marketing import LINKS as MARKETING_LINKS
from propfirm.customers.marketing import WORDING as MARKETING_WORDING
from propfirm.customers.marketing import WORDING_VERSION as MARKETING_VERSION
from propfirm.customers.marketing import Marketing, MarketingRefused
from propfirm.customers.newsletter import CampaignRefused, Newsletter
from propfirm.customers.reviews import ReviewRefused
from propfirm.customers.subscribers import SubscribeRefused, Subscribers
from propfirm.settings.extensions import secret_owner

# --- subscribers (rule AC25) -----------------------------------------------------


def _subscribers(deps: Deps) -> Subscribers:
    if deps.subscribers is None:
        raise HTTPException(status_code=503, detail="the newsletter is not configured")
    return deps.subscribers


async def _captcha(deps: Deps, request: Request, token: str | None) -> None:
    """When the captcha is on, a public form needs a good token (AC22)."""
    if deps.settings is None:
        return
    ext = (await deps.settings.extensions()).get("captcha")
    if ext is None or not ext.enabled:
        return
    sealed = (await deps.settings.secrets()).get((secret_owner("captcha"), "secret_key"))
    if sealed is None:
        # cannot happen through the API (the captcha is switched on only
        # with its secret in force); if it does, refuse rather than pass
        raise HTTPException(
            status_code=503,
            detail={"code": "captcha_unset", "message": "this form is closed; try again later"},
        )
    ip = client_ip(
        request.headers.get(deps.client_ip_header) if deps.client_ip_header else None,
        request.client.host if request.client else None,
    )
    if not token or not await deps.captcha(deps.vault.open(sealed), token, ip or None):
        raise HTTPException(
            status_code=400,
            detail={"code": "captcha", "message": "confirm you are not a robot and try again"},
        )


def _newsletter(deps: Deps) -> Newsletter:
    if deps.newsletter is None:
        raise HTTPException(status_code=503, detail="the newsletter is not configured")
    return deps.newsletter


def _marketing(deps: Deps) -> Marketing:
    if deps.marketing is None:
        raise HTTPException(status_code=503, detail="marketing messages are not configured")
    return deps.marketing


def _marketing_refused(exc: MarketingRefused) -> HTTPException:
    status = {"unknown": 404, "not_maker": 403, "same_person": 409, "decided": 409}.get(
        exc.code, 422
    )
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


# --- testimonials (rule AC09, D-15.6) ----------------------------------------------


def _claims(deps: Deps) -> Claims:
    if deps.claims is None:
        raise HTTPException(status_code=503, detail="testimonials are not configured")
    return deps.claims


def _testimonial_refused(exc: TestimonialRefused) -> HTTPException:
    status = {"unknown": 404, "one": 409, "customer": 403}.get(exc.code, 422)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/subscribe")
    async def subscribe_wording(deps: D) -> dict[str, Any]:
        """The wording shown beside the newsletter button and its version
        (public): a subscription names the version the visitor saw."""
        return await _subscribers(deps).wording()

    @app.post("/subscribers", status_code=202)
    async def subscribe(deps: D, request: Request, body: SubscribeBody) -> dict[str, Any]:
        """Ask for the newsletter (public): a confirmation email follows.
        The answer is the same whether or not the address is known."""
        await _captcha(deps, request, body.captcha)
        country = header_country(request.headers, deps.country_header)
        try:
            await _subscribers(deps).subscribe(
                body.email, body.source, body.version, country, deps.clock()
            )
        except SubscribeRefused as exc:
            status = {"closed": 409, "no_mail": 503, "busy": 429}.get(exc.code, 400)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"status": "check_email"}

    @app.post("/subscribers/confirm")
    async def subscribe_confirm(deps: D, body: TokenBody) -> dict[str, Any]:
        """Follow the emailed link: the address joins the list (public)."""
        return {"confirmed": await _subscribers(deps).confirm(body.token, deps.clock())}

    @app.post("/subscribers/unsubscribe")
    async def subscribe_leave(deps: D, body: TokenBody) -> dict[str, Any]:
        """Leave the list by the emailed link (public)."""
        return {"unsubscribed": await _subscribers(deps).unsubscribe(body.token, deps.clock())}

    @app.get("/staff/subscribers")
    async def subscriber_list(
        deps: D, me: SettingsReader, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Each address with its consent record (time, source, wording
        shown, country) and its state; `status` filters."""
        if status not in (None, "pending", "confirmed", "unsubscribed"):
            raise HTTPException(
                status_code=400, detail="status: pending, confirmed or unsubscribed"
            )
        return [asdict(c) for c in await _subscribers(deps).consents(status)]

    @app.get("/staff/subscribers.csv")
    async def subscriber_export(deps: D, me: SettingsReader) -> Response:
        """The confirmed list with consent records, for a mailing tool."""
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(
            ["email", "subscribed_at", "confirmed_at", "source", "wording_version", "country"]
        )
        for c in await _subscribers(deps).consents("confirmed"):
            w.writerow(
                [
                    safe_cell(c.email),  # an address may start with = + - @
                    c.subscribed_at,
                    c.confirmed_at,
                    safe_cell(c.source),
                    safe_cell(c.wording_version),
                    safe_cell(c.country or ""),  # from a proxy header
                ]
            )
        return Response(
            out.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="subscribers.csv"'},
        )

    @app.get("/staff/campaigns")
    async def campaign_list(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Newsletter campaigns, their decision and progress (D-15.2)."""
        return [asdict(c) for c in await _newsletter(deps).campaigns()]

    @app.post("/staff/campaigns", status_code=201)
    async def campaign_propose(deps: D, me: SettingsChanger, body: CampaignBody) -> dict[str, Any]:
        """Propose a campaign; a second person approves it before it is sent."""
        try:
            cid = await _newsletter(deps).propose(body.subject, body.body, me.subject, deps.clock())
        except CampaignRefused as exc:
            raise HTTPException(
                status_code=422, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"id": cid, "state": "proposed"}

    @app.get("/staff/campaigns/drafts/{kind}")
    async def campaign_draft(
        deps: D,
        me: SettingsChanger,
        kind: Annotated[str, Path(pattern=r"^(news|market)$")],
        week: Annotated[str | None, Query(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")] = None,
    ) -> dict[str, Any]:
        """Text for the campaign form from the records (D-15.9): `news`, the
        restricted releases of a week (default: next week); `market`, a
        summary of a past week to finish (default: last week). Never sent
        as it is: it is proposed and approved like any campaign."""
        if deps.news is None:
            raise HTTPException(status_code=503, detail="the news calendar is not configured")
        today = datetime.fromtimestamp(deps.clock() / 1000, tz=UTC).date()
        if week is not None:
            try:
                day = date.fromisoformat(week)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="week: a real date") from exc
        else:
            day = today + timedelta(days=7 if kind == "news" else -7)
        policy = await _policy(deps)
        symbols = [i.symbol for i in policy.trading.instruments]
        titles = await deps.news.titles()
        make = drafts.news_week if kind == "news" else drafts.market_week
        draft = make(deps.news.calendars, titles, symbols, drafts.week_start(day))
        return {"subject": draft.subject, "body": draft.body}

    @app.post("/staff/campaigns/{cid}/decision")
    async def campaign_decide(
        deps: D, me: SettingsChanger, cid: int, body: CampaignDecisionBody
    ) -> dict[str, Any]:
        """Approve (a second person: the confirmed list is fixed and sending
        starts), reject (a second person) or cancel (its maker)."""
        kind = {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[body.decision]
        try:
            audience = await _newsletter(deps).decide(
                cid, kind, me.subject, body.reason, deps.clock()
            )
        except CampaignRefused as exc:
            status = {"unknown": 404, "same_person": 409, "not_maker": 403}.get(exc.code, 409)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"id": cid, "state": kind, "audience": audience}

    @app.get("/staff/marketing")
    async def marketing_list(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Marketing messages, their decision and how many browsers and
        emails each went to (D-15.54), with the pages a message may open."""
        policy = (await _policy(deps)).marketing
        return {
            "on": policy.on,
            "email": policy.email,
            "links": list(MARKETING_LINKS),
            "messages": [asdict(m) for m in await _marketing(deps).messages()],
        }

    @app.post("/staff/marketing", status_code=201)
    async def marketing_propose(
        deps: D, me: SettingsChanger, body: MarketingBody
    ) -> dict[str, Any]:
        """Propose a marketing message; a second person approves it before
        it is shown or pushed."""
        try:
            mid = await _marketing(deps).propose(
                body.title, body.body, body.link, me.subject, deps.clock()
            )
        except MarketingRefused as exc:
            raise _marketing_refused(exc) from exc
        return {"id": mid, "state": "proposed"}

    @app.post("/staff/marketing/{mid}/decision")
    async def marketing_decide(
        deps: D, me: SettingsChanger, mid: int, body: CampaignDecisionBody
    ) -> dict[str, Any]:
        """Approve (a second person: shown in the portal and pushed at
        once), reject (a second person) or cancel (its maker)."""
        kind = {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[body.decision]
        try:
            pushed, emailed = await _marketing(deps).decide(
                mid, kind, me.subject, body.reason, deps.clock()
            )
        except MarketingRefused as exc:
            raise _marketing_refused(exc) from exc
        return {"id": mid, "state": kind, "pushed": pushed, "emailed": emailed}

    @app.get("/me/marketing")
    async def my_marketing(deps: D, me: Trader) -> dict[str, Any]:
        """My marketing choices per channel, with the wording each stands
        on (D-15.54); `email_offered` is false while the firm sends none."""
        cif = await _cif(deps, me)
        policy = (await _policy(deps)).marketing
        return {
            "on": policy.on,
            "email_offered": policy.email,
            "choices": await _marketing(deps).choices(cif.cif),
            "wording": MARKETING_WORDING,
            "version": MARKETING_VERSION,
        }

    @app.put("/me/marketing")
    async def set_my_marketing(deps: D, me: Trader, body: MarketingChoiceBody) -> dict[str, Any]:
        """Turn one channel on or off; kept with the wording version I saw."""
        cif = await _cif(deps, me)
        try:
            await _marketing(deps).choose(
                cif.cif, body.channel, body.on, body.version, deps.clock()
            )
        except MarketingRefused as exc:
            raise _marketing_refused(exc) from exc
        return {"choices": await _marketing(deps).choices(cif.cif)}

    @app.get("/me/messages")
    async def my_messages(deps: D, me: Trader) -> list[dict[str, Any]]:
        """The marketing messages the portal shows me now, newest first;
        none while my portal notice choice is off."""
        cif = await _cif(deps, me)
        if deps.marketing is None:
            return []
        return await deps.marketing.shown(cif.cif, deps.clock())

    @app.get("/me/review-request")
    async def my_review_request(deps: D, me: Trader) -> dict[str, Any]:
        """The review request the portal shows me now (D-15.56, D-15.57):
        my latest paid payout or account that ended in a breach, and the
        firm's review page, or `request` null. Null while the firm has set
        no review page, while I turned requests off, once I answered for
        that payout or account, and for a while after any answer."""
        cif = await _cif(deps, me)
        if deps.reviews is None:
            return {"request": None}
        return {"request": await deps.reviews.shown(cif.cif, deps.clock())}

    @app.post("/me/review-request/{ref}")
    async def answer_review_request(
        deps: D,
        me: Trader,
        ref: Annotated[str, Path(pattern=r"^(PO|ACC)[0-9]{8}$")],
        body: ReviewAnswerBody,
    ) -> dict[str, Any]:
        """Record that I opened the review page or dismissed the request
        for this paid payout or ended account of mine; the first answer
        stands."""
        cif = await _cif(deps, me)
        if deps.reviews is None:
            raise HTTPException(status_code=503, detail="review requests are not configured")
        try:
            written = await deps.reviews.answer(cif.cif, ref, body.answer, deps.clock())
        except ReviewRefused as exc:
            status = {"unknown": 404, "not_paid": 409, "not_ended": 409}.get(exc.code, 422)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        return {"ref": ref, "answer": body.answer, "recorded": written}

    @app.get("/me/review-choice")
    async def my_review_choice(deps: D, me: Trader) -> dict[str, Any]:
        """Whether I am asked for reviews (D-15.57); `offered` is false
        while the firm asks nobody."""
        cif = await _cif(deps, me)
        if deps.reviews is None:
            return {"offered": False, "wanted": False}
        offered = (await _policy(deps)).reviews.on
        return {"offered": offered, "wanted": await deps.reviews.wanted(cif.cif)}

    @app.put("/me/review-choice")
    async def set_my_review_choice(deps: D, me: Trader, body: ReviewChoiceBody) -> dict[str, Any]:
        """Turn review requests on or off for me; kept as a record."""
        cif = await _cif(deps, me)
        if deps.reviews is None:
            raise HTTPException(status_code=503, detail="review requests are not configured")
        await deps.reviews.choose(cif.cif, body.wanted, deps.clock())
        return {"wanted": await deps.reviews.wanted(cif.cif)}

    @app.get("/testimonials/consent")
    async def testimonial_consent() -> dict[str, str]:
        """The consent a trader ticks to have a testimonial shown (public)."""
        return {"wording": CONSENT, "version": CONSENT_VERSION}

    @app.get("/me/testimonials")
    async def my_testimonials(deps: D, me: Trader) -> list[dict[str, Any]]:
        """Testimonials I have given, newest first, and their state."""
        cif = await _cif(deps, me)
        return [t.view() for t in await _claims(deps).testimonials(cif.cif)]

    @app.post("/me/testimonials", status_code=201)
    async def write_testimonial(deps: D, me: Trader, body: TestimonialBody) -> dict[str, Any]:
        """Write a testimonial with consent; the editors choose which are
        shown, and the site shows them only while consent stands."""
        cif = await _cif(deps, me)
        try:
            tid = await _claims(deps).write(cif.cif, body.quote, body.consent, deps.clock())
        except TestimonialRefused as exc:
            raise _testimonial_refused(exc) from exc
        return {"id": tid}

    @app.post("/me/testimonials/{tid}/withdraw")
    async def withdraw_testimonial(deps: D, me: Trader, tid: int) -> dict[str, Any]:
        """Withdraw consent: the testimonial leaves the site at once."""
        cif = await _cif(deps, me)
        try:
            await _claims(deps).withdraw(cif.cif, tid, deps.clock())
        except TestimonialRefused as exc:
            raise _testimonial_refused(exc) from exc
        return {"id": tid, "withdrawn": True}

    @app.get("/admin/testimonials")
    async def admin_testimonials(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Every testimonial, with its writer's customer number, for the
        editors to choose from (withdrawn ones marked)."""
        return [t.view() | {"cif": t.cif} for t in await _claims(deps).testimonials()]
