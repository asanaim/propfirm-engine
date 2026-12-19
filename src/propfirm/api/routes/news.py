"""The risk desk's restricted news events (M13)."""

from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path

from propfirm.api.bodies import (
    ImpactBody,
    ManualNewsBody,
    NewsReasonBody,
    PublishedNewsBody,
)
from propfirm.api.common import (
    D,
    NewsCanceller,
    NewsDesker,
    Viewer,
)
from propfirm.api.deps import Deps
from propfirm.api.views import calendar_view
from propfirm.newsfeed.alerts import alert_view
from propfirm.rules.news import EventScope
from propfirm.settings.newsdesk import Author, NewsDesk, NewsRefused, action_view

# --- the risk desk: restricted news events (M13) ----------------------------------


def news_desk(deps: Deps) -> NewsDesk:
    if deps.news is None:
        raise HTTPException(status_code=503, detail="the news calendar is not available")
    return deps.news


def news_refused(exc: NewsRefused) -> HTTPException:
    status = 404 if exc.code == "unknown_calendar" else 422
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/staff/news")
    async def staff_news(deps: D, me: Viewer) -> dict[str, Any]:
        """The calendar files (which events are in the engine now), the
        events with no fixed time, and the desk's latest actions."""
        desk = news_desk(deps)
        windows = await deps.live.news()
        live = {e["event_id"] for e in windows}
        titles, now = await desk.titles(), deps.clock()
        return {
            "calendars": [calendar_view(c, live) for c in desk.calendars],
            # every window in the engine not over yet, whoever sent it (files,
            # collector, desk): an admin cancels one before it starts (G10)
            "windows": sorted(
                (
                    {
                        "event_id": w["event_id"],
                        "title": titles.get(w["event_id"]),
                        "start_ts": w["start_ts"],
                        "end_ts": w["end_ts"],
                        "symbols": w["symbols"],
                        "started": w["start_ts"] <= now,
                    }
                    for w in windows
                ),
                key=lambda w: (w["start_ts"], w["event_id"]),
            ),
            "impacts": await desk.impacts(),  # marked ones; any other is high
            "actions": [action_view(a) for a in await desk.history(100)],
            # sources the collector cannot read: add their events by hand
            "source_alerts": [
                alert_view(a)
                for a in (await deps.source_alerts.open_alerts() if deps.source_alerts else [])
            ],
        }

    @app.post("/staff/news/events/{event_id}/impact")
    async def mark_impact(
        deps: D,
        me: NewsDesker,
        event_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_.:-]{1,120}$")],
        body: ImpactBody,
    ) -> dict[str, Any]:
        """The risk desk marks a release high, medium or low impact for the
        calendar. One person, as adding a news window (decided 8 Nov 2026);
        the restriction does not change."""
        who = Author(me.subject, me.email, body.reason)
        try:
            await news_desk(deps).mark_impact(event_id, body.impact, who, deps.clock())
        except NewsRefused as exc:
            raise news_refused(exc) from exc
        return {"event_id": event_id, "impact": body.impact}

    @app.post("/staff/news/calendars/{month}/publish")
    async def publish_news(
        deps: D,
        me: NewsDesker,
        month: Annotated[str, Path(pattern=r"^\d{4}-\d{2}$")],
        body: NewsReasonBody,
    ) -> list[dict[str, Any]]:
        """Send the month's events whose windows have not started; repeats
        are refused by the engine (already scheduled) and change nothing."""
        try:
            done = await news_desk(deps).publish(
                month, Author(me.subject, me.email, body.reason), deps.clock()
            )
        except NewsRefused as exc:
            raise news_refused(exc) from exc
        return [action_view(a) for a in done]

    @app.post("/staff/news/events", status_code=201)
    async def manual_news(deps: D, me: NewsDesker, body: ManualNewsBody) -> dict[str, Any]:
        """A window for an event that is not in the calendar."""
        scope = EventScope(body.scope)
        try:
            done = await news_desk(deps).manual(
                body.event_id,
                body.title,
                scope,
                body.currency,
                body.ts,
                Author(me.subject, me.email, body.reason),
                deps.clock(),
            )
        except NewsRefused as exc:
            raise news_refused(exc) from exc
        return action_view(done)

    @app.post("/staff/news/published", status_code=201)
    async def news_published(deps: D, me: NewsDesker, body: PublishedNewsBody) -> dict[str, Any]:
        """An event with no fixed time was just published: no trades on its
        currency's symbols for the next 2 minutes."""
        try:
            done = await news_desk(deps).published(
                body.event_id,
                body.title,
                body.currency,
                Author(me.subject, me.email, body.reason),
                deps.clock(),
            )
        except NewsRefused as exc:
            raise news_refused(exc) from exc
        return action_view(done)

    @app.post("/admin/news/events/{event_id}/cancel")
    async def cancel_news(
        deps: D,
        me: NewsCanceller,
        event_id: Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")],
        body: NewsReasonBody,
    ) -> dict[str, Any]:
        """Remove a window that has not started (the engine refuses later)."""
        done = await news_desk(deps).cancel(
            event_id, Author(me.subject, me.email, body.reason), deps.clock()
        )
        return action_view(done)
