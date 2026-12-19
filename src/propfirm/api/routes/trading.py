"""Prices, news, the calendar and trading an account."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from propfirm.api.bodies import (
    CloseBody,
    OrderBody,
    StopsBody,
    TrailingEntryBody,
    TrailingStopBody,
)
from propfirm.api.common import (
    D,
    Me,
    Trader,
    _best_day,
    _may_read,
    _office_token,
    _owns,
    _policy,
    _portal,
    _role,
    _staff_access,
    _trading_notices,
    _warnings,
)
from propfirm.api.deps import (
    ATTRIBUTION,
    TRADER_ROLES,
    Deps,
    Ident,
)
from propfirm.api.views import _answer
from propfirm.customers.best_day import best_day_meter
from propfirm.customers.daily_results import account_results
from propfirm.customers.loss_warnings import with_warnings
from propfirm.customers.replay import bars_in, bars_request, breach_replay
from propfirm.customers.request_rate import RequestRateExceeded
from propfirm.journal.inputs import (
    CancelOrder,
    ClosePosition,
    Input,
    ModifyStops,
    PlaceOrder,
    PlaceTrailingEntry,
    SetTrailingStop,
)
from propfirm.service.projector import INTERVALS
from propfirm.settings.newsdesk import DEFAULT_IMPACT
from propfirm.trading.orders import OrderRequest, OrderType, Side


async def throttle(deps: Deps, account_id: str) -> None:
    """Count an order request; 429 above the day's limit (D-14.31)."""
    if deps.request_rate is None:
        return
    try:
        await deps.request_rate.check(account_id, deps.clock())
    except RequestRateExceeded as exc:
        raise HTTPException(
            status_code=429, detail={"code": "request_rate", "message": str(exc)}
        ) from exc


async def submit(deps: Deps, build: Callable[[int], Input]) -> JSONResponse:
    try:
        item = build(deps.clock())
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _answer(await deps.gateway.submit(item, deps.wait_s))


async def no_payout_pending(deps: Deps, account_id: str) -> None:
    if deps.payouts is not None:
        paused = (await _policy(deps)).payouts.trading_during_payout == "paused"
        if paused and await deps.payouts.store.in_progress(account_id) is not None:
            raise HTTPException(
                status_code=409,
                detail={"code": "payout_pending", "message": "no new orders until paid out"},
            )


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- trading ----------------------------------------------------------------------

    @app.get("/quotes")
    async def quotes(deps: D, me: Me) -> dict[str, dict[str, Any]]:
        """The latest bid and ask of every symbol, to a signed-in user (licensed prices are not
        public).
        """
        return await deps.live.quotes()

    @app.get("/news")
    async def news(deps: D, me: Me) -> list[dict[str, Any]]:
        """Restricted events not over yet (M13): no trade opens or closes on
        their symbols from `start_ts` to `end_ts` (ms UTC); `title` from the
        calendar or the risk desk (null if neither names the event)."""
        titles = await deps.news.titles() if deps.news is not None else {}
        return [{**e, "title": titles.get(e["event_id"])} for e in await deps.live.news()]

    @app.get("/calendar")
    async def calendar(deps: D) -> list[dict[str, Any]]:
        """The restricted-events calendar, public (it is the firm's published
        rule, as other firms publish theirs): the events not over yet, as the
        engine holds them, with `release_ts` (ms UTC), the window
        [`start_ts`, `end_ts`), the symbols, a title, the currency and the
        publisher's schedule page where the firm's calendar files name them."""
        titles = await deps.news.titles() if deps.news is not None else {}
        impacts = await deps.news.impacts() if deps.news is not None else {}
        listed = {
            e.event.event_id: e
            for c in (deps.news.calendars if deps.news is not None else ())
            for e in c.events
        }
        out = []
        for e in await deps.live.news():
            item = listed.get(e["event_id"])
            out.append(
                {
                    **e,
                    "title": titles.get(e["event_id"]),
                    "release_ts": item.event.ts if item else None,
                    "currency": item.event.currency if item else None,
                    "source": item.source if item else None,
                    # marked by the risk desk; every event here is restricted
                    "impact": impacts.get(e["event_id"], DEFAULT_IMPACT),
                    "restricted": True,
                }
            )
        return sorted(out, key=lambda x: (x["start_ts"], x["event_id"]))

    @app.get("/market")
    async def market(deps: D, me: Me) -> dict[str, Any]:
        """Where prices come from (to name beside every chart and price
        table), the symbols, and the bar sizes."""
        policy = await _policy(deps)
        return {
            "source": deps.price_source,
            "attribution": ATTRIBUTION[deps.price_source],
            "symbols": [{"symbol": i.name, "digits": i.digits} for i in policy.trading.instruments],
            "intervals": list(INTERVALS),
        }

    @app.get("/bars")
    async def bars(
        deps: D,
        me: Me,
        symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{2,10}/[A-Z0-9]{2,10}$")],
        interval: Annotated[str, Query(pattern="^(" + "|".join(INTERVALS) + ")$")] = "1m",
        limit: Annotated[int, Query(ge=1, le=1_000)] = 300,
        before: Annotated[int | None, Query(ge=0)] = None,
    ) -> list[dict[str, int]]:
        """Bars of one symbol from the firm's own prices (points; `time`:
        the bar's start, ms UTC). Signed-in users only (price licence)."""
        policy = await _policy(deps)
        if symbol not in {i.name for i in policy.trading.instruments}:
            raise HTTPException(status_code=404, detail="unknown symbol")
        return await deps.history.bars(symbol, interval, limit, before)

    @app.get("/accounts/{account_id}/stream")
    async def stream(request: Request, deps: D, me: Me, account_id: Ident) -> StreamingResponse:
        """Server-sent events: `account` (the live state) and `quotes`
        whenever they change, a comment every 15 s otherwise, and `end`
        after `stream_max_s` (the client connects again with a fresh token)."""
        await _may_read(deps, me, account_id)
        if await deps.live.account(account_id) is None:
            raise HTTPException(status_code=404, detail="unknown account")
        warn = await _warnings(deps)
        slots, slot = deps.streams, deps.new_id()
        life_ms = int(deps.stream_max_s * 1000)
        if slots is not None and not await slots.take(me.subject, slot, deps.clock(), life_ms):
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "too_many_streams",
                    "message": f"at most {slots.per_subject} open streams per sign-in",
                },
            )

        async def events() -> AsyncIterator[str]:
            try:
                async for chunk in changes():
                    yield chunk
            finally:
                if slots is not None:
                    await slots.give_back(me.subject, slot)

        async def changes() -> AsyncIterator[str]:
            sent: dict[str, str] = {}
            started = last = time.monotonic()
            while time.monotonic() - started < deps.stream_max_s:
                if await request.is_disconnected():
                    return
                live = await deps.live.account(account_id)
                found = {
                    "account": None if live is None else with_warnings(live, warn),
                    "quotes": await deps.live.quotes(),
                }
                for name, value in found.items():
                    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
                    if sent.get(name) != text:
                        sent[name] = text
                        last = time.monotonic()
                        yield f"event: {name}\ndata: {text}\n\n"
                if time.monotonic() - last >= 15:
                    last = time.monotonic()
                    yield ": keep-alive\n\n"
                await asyncio.sleep(deps.stream_poll_s)
            yield "event: end\ndata: {}\n\n"

        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        return StreamingResponse(events(), media_type="text/event-stream", headers=headers)

    @app.get("/accounts/{account_id}")
    async def account(deps: D, me: Me, account_id: Ident) -> dict[str, Any]:
        """An account's live view (balance, equity, positions, orders, rules and objectives), with
        the trading notices in force, to its owner or to staff who may view it.
        """
        await _may_read(deps, me, account_id)
        found = await deps.live.account(account_id)
        if found is None:
            raise HTTPException(status_code=404, detail="unknown account")
        return with_warnings(found, await _warnings(deps))

    @app.get("/accounts/{account_id}/best-day")
    async def best_day(deps: D, me: Me, account_id: Ident) -> dict[str, Any]:
        """The best day rule meter (D-15.49): the best day's share of the
        profit the consistency rule reads, and the days and symbols that
        carry it.

        `meter` is null when the account's rule set has no consistency rule
        or the meter is off. Readable by its owner and by employees."""
        await _may_read(deps, me, account_id)
        found = await deps.live.account(account_id)
        if found is None:
            raise HTTPException(status_code=404, detail="unknown account")
        policy = await _best_day(deps)
        rules = found.get("rules")
        if not policy.on or not isinstance(rules, dict) or not rules.get("consistency_percent"):
            return {"meter": None}
        events: list[dict[str, Any]] = []
        after = 0
        while True:
            page = await deps.history.account_events(account_id, after, 1_000)
            events += page
            if len(page) < 1_000:
                break
            after = int(page[-1]["seq"])
        return {"meter": best_day_meter(found, events, policy)}

    @app.get("/accounts/{account_id}/days")
    async def days(deps: D, me: Me, account_id: Ident) -> dict[str, Any]:
        """The account's statistics and daily results (D-15.67): the
        statistics of its closed trades, and one row per trading day (17:00
        New York) with its closes, lots and the engine's daily result, for
        the summary table and the month calendar.

        Readable by its owner and by employees. No price is in the answer."""
        await _may_read(deps, me, account_id)
        found = await deps.live.account(account_id)
        if found is None:
            raise HTTPException(status_code=404, detail="unknown account")
        events: list[dict[str, Any]] = []
        after = 0
        while True:
            page = await deps.history.account_events(account_id, after, 1_000)
            events += page
            if len(page) < 1_000:
                break
            after = int(page[-1]["seq"])
        return account_results(found, events)

    @app.get("/accounts/{account_id}/replay")
    async def replay(deps: D, me: Me, account_id: Ident, response: Response) -> dict[str, Any]:
        """The breach replay (D-15.60): the one minute prices around the
        account's breach, its fills in that window and the limit figures,
        for the portal's screen only.

        `replay` is null when the account has no breach in its history (none
        happened, or the licensed prices were purged) or the replay is off.
        Readable by its owner and by employees; never cached (price
        licence: display to signed in users)."""
        await _may_read(deps, me, account_id)
        response.headers["Cache-Control"] = "no-store"
        policy = await _policy(deps)
        events: list[dict[str, Any]] = []
        found: dict[str, Any] | None = None
        if policy.replay.on:
            after = 0
            while True:
                page = await deps.history.account_events(account_id, after, 1_000)
                events += page
                if len(page) < 1_000:
                    break
                after = int(page[-1]["seq"])
            found = breach_replay(events, policy.replay)
        if found is None:
            return {"replay": None}
        digits = {i.name: i.digits for i in policy.trading.instruments}
        start, end = found["window"]["start"], found["window"]["end"]
        limit, before = bars_request(start, end)
        prices: list[dict[str, Any]] = []
        for symbol in found.pop("symbols"):
            bars = await deps.history.bars(symbol, "1m", limit, before) if symbol in digits else []
            prices.append(
                {"symbol": symbol, "digits": digits.get(symbol), "bars": bars_in(bars, start, end)}
            )
        return {"replay": {**found, "prices": prices}}

    @app.get("/accounts/{account_id}/history")
    async def history(
        deps: D,
        me: Me,
        account_id: Ident,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=1_000)] = 200,
    ) -> list[dict[str, Any]]:
        """An account's events after sequence `after`, oldest first, at most `limit`, to its owner
        or to staff who may view it.
        """
        await _may_read(deps, me, account_id)
        return await deps.history.account_events(account_id, after, limit)

    @app.get("/inputs/{entry_id}")
    async def outcome(
        deps: D, me: Me, entry_id: Annotated[str, Path(pattern=r"^[0-9]+-[0-9]+$")]
    ) -> JSONResponse:
        """The outcome of an input sent to the engine (an order placed, a position closed, ...), by
        its journal entry, to the owner of the accounts it touched or to staff.
        """
        result = await deps.gateway.outcome(entry_id, 0)
        accounts = {e.get("account_id") for e in result.events if isinstance(e, dict)}
        accounts.discard(None)
        if not (_office_token(deps, me) and (await _staff_access(deps, me)).has("staff.view")):
            await _portal(deps, me)
            _role(me, TRADER_ROLES)
            if not accounts:
                raise HTTPException(status_code=404, detail="unknown input")
            for acc in accounts:
                await _owns(deps, me, str(acc))
        return _answer(result)

    @app.post("/accounts/{account_id}/orders")
    async def place(deps: D, me: Trader, account_id: Ident, body: OrderBody) -> JSONResponse:
        """Place an order on my account: market or pending, with optional stop loss and take
        profit. Throttled per account; refused while a payout of the account is in progress.
        Answered with the engine's outcome.
        """
        await _owns(deps, me, account_id)
        await throttle(deps, account_id)
        await no_payout_pending(deps, account_id)

        def build(ts: int) -> Input:
            request = OrderRequest(
                order_id=body.order_id or deps.new_id(),
                account_id=account_id,
                symbol=body.symbol,
                side=Side(body.side),
                order_type=OrderType(body.type),
                volume=body.volume,
                level=body.level,
                stop_loss=body.stop_loss,
                take_profit=body.take_profit,
            )
            return PlaceOrder(request, ts)

        return await submit(deps, build)

    @app.post("/accounts/{account_id}/trailing-orders")
    async def place_trailing(
        deps: D, me: Trader, account_id: Ident, body: TrailingEntryBody
    ) -> JSONResponse:
        """A trailing buy (follows the ask) or trailing sell (follows the bid);
        cancelled like any order (DELETE .../orders/{order_id})."""
        await _owns(deps, me, account_id)
        await throttle(deps, account_id)
        await no_payout_pending(deps, account_id)
        order_id = body.order_id or deps.new_id()
        return await submit(
            deps,
            lambda ts: PlaceTrailingEntry(
                order_id,
                account_id,
                body.symbol,
                Side(body.side),
                body.volume,
                body.distance,
                body.step,
                ts,
            ),
        )

    @app.put("/accounts/{account_id}/positions/{position_id}/trailing-stop")
    async def trailing_stop(
        deps: D, me: Trader, account_id: Ident, position_id: Ident, body: TrailingStopBody
    ) -> JSONResponse:
        """Set the position's trailing stop, replacing any it has; removed
        with DELETE .../orders/{order_id}."""
        await _owns(deps, me, account_id)
        await throttle(deps, account_id)
        order_id = body.order_id or deps.new_id()
        return await submit(
            deps,
            lambda ts: SetTrailingStop(
                order_id, account_id, position_id, body.distance, body.step, ts
            ),
        )

    @app.delete("/accounts/{account_id}/orders/{order_id}")
    async def cancel(deps: D, me: Trader, account_id: Ident, order_id: Ident) -> JSONResponse:
        """Cancel a pending order on my account; answered with the engine's outcome."""
        await _owns(deps, me, account_id)
        await throttle(deps, account_id)
        return await submit(deps, lambda ts: CancelOrder(account_id, order_id, ts))

    @app.post("/accounts/{account_id}/positions/{position_id}/close")
    async def close(
        deps: D, me: Trader, account_id: Ident, position_id: Ident, body: CloseBody
    ) -> JSONResponse:
        """Close a position on my account, whole or the volume given; answered with the engine's
        outcome.
        """
        await _owns(deps, me, account_id)
        await throttle(deps, account_id)
        return await submit(
            deps, lambda ts: ClosePosition(account_id, position_id, ts, body.volume)
        )

    @app.put("/accounts/{account_id}/positions/{position_id}/stops")
    async def stops(
        deps: D, me: Trader, account_id: Ident, position_id: Ident, body: StopsBody
    ) -> JSONResponse:
        """Set or clear a position's stop loss and take profit; answered with the engine's
        outcome.
        """
        await _owns(deps, me, account_id)
        await throttle(deps, account_id)
        return await submit(
            deps,
            lambda ts: ModifyStops(account_id, position_id, body.stop_loss, body.take_profit, ts),
        )

    @app.get("/trading/notices")
    async def public_trading_notices(deps: D) -> list[dict[str, Any]]:
        """Every published notice of a trading condition change, the latest
        effective first (rule AC03, public)."""
        return await _trading_notices(deps)
