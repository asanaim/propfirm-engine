"""Staff reads of traders, accounts, transactions and emails sent."""

import csv
import io
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import Response

from propfirm.api.auth import Principal
from propfirm.api.common import (
    DAY_MS,
    EXPORT_LIMIT,
    MAX_SEARCH_CENTS,
    SEGMENT,
    TX_STATUS,
    TX_TYPE,
    D,
    Viewer,
    _can,
    _documents_of,
)
from propfirm.api.deps import (
    Deps,
    ReportSource,
    Traders,
)
from propfirm.api.views import account_record_view
from propfirm.customers.directory import (
    TX_REF_PATTERN,
    TxFilter,
    export_rows,
)
from propfirm.policy import SharingPolicy


def _traders(deps: Deps) -> Traders:
    if deps.traders is None:
        raise HTTPException(status_code=503, detail="trader directory not available")
    return deps.traders


ACCOUNT_SCAN = 2_000  # accounts read per request: live status is in the engine's view


def _reports(deps: Deps) -> ReportSource:
    if deps.reports is None:
        raise HTTPException(status_code=503, detail="reports not available")
    return deps.reports


TxRef = Annotated[str | None, Query(pattern=TX_REF_PATTERN)]


TxAmount = Annotated[int | None, Query(ge=0, le=MAX_SEARCH_CENTS)]


def _tx_filter(
    type: TX_TYPE | None,
    status: TX_STATUS | None,
    cif: str | None,
    remark: str | None,
    since: int | None,
    until: int | None,
    ref: str | None = None,
    amount_cents: int | None = None,
) -> TxFilter:
    return TxFilter(type, status, cif, remark, since, until, ref, amount_cents)


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/staff/traders")
    async def list_traders(
        request: Request,
        deps: D,
        me: Viewer,
        segment: SEGMENT = "all",
        q: Annotated[str | None, Query(min_length=2, max_length=80)] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """Traders by status (rule AC19), newest first, with each segment's
        count; an apprentice sees names and emails masked, and searches by
        CIF only (a name or email search would confirm what the mask hides)."""
        d = _traders(deps)
        by_cif = bool(getattr(request.state, "mask_pii", False))
        found = await d.traders(segment, q, limit, offset, cif_only=by_cif)
        return {"counts": await d.counts(), "traders": found}

    @app.get("/staff/accounts")
    async def list_accounts(
        deps: D,
        me: Viewer,
        stage: Annotated[str | None, Query(pattern=r"^(s1|s2|funded)$")] = None,
        status: Annotated[
            str | None, Query(pattern=r"^(active|passed|breached|voided|expired|pending)$")
        ] = None,
        q: Annotated[str | None, Query(pattern=r"^[A-Za-z]{2,3}[0-9]{0,8}$")] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """Every trading account with its owner and live state, newest first;
        by stage, by live status (`pending`: not open in the engine yet) and
        by an ACC, CIF or ORD reference. No names: an apprentice sees the
        same list (rule AC19 lists traders; this lists accounts)."""
        if deps.accounts is None:
            raise HTTPException(status_code=503, detail="the account list is not configured")
        found = await deps.accounts.all_accounts(stage, q, ACCOUNT_SCAN)
        rows = []
        for a in found:
            view = await deps.live.account(a.acc)
            state = "pending" if view is None else str(view["status"])
            if status is not None and state != status:
                continue
            rows.append(
                account_record_view(a)
                | {
                    "cif": a.cif,
                    "status": state,
                    "balance_cents": None if view is None else view["balance_cents"],
                    "equity_cents": None if view is None else view["equity_cents"],
                    "trading_days": None if view is None else view["trading_days"],
                }
            )
        return {
            "total": len(rows),
            "capped": len(found) == ACCOUNT_SCAN,
            "accounts": rows[offset : offset + limit],
        }

    @app.get("/staff/reports/transactions")
    async def transaction_log(
        deps: D,
        me: Viewer,
        type: TX_TYPE | None = None,
        status: TX_STATUS | None = None,
        cif: Annotated[str | None, Query(pattern=r"^CIF[0-9]{8}$")] = None,
        remark: Annotated[str | None, Query(min_length=2, max_length=80)] = None,
        since: Annotated[int | None, Query(ge=0)] = None,
        until: Annotated[int | None, Query(ge=0)] = None,
        ref: TxRef = None,
        amount_cents: TxAmount = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """The transaction log (rule AC20): purchases (money in), payouts,
        refunds, chargebacks and their processor fees (money out) and won
        chargebacks (money in), newest first, filtered by type, status,
        trader, remark, time (epoch ms, `until` excluded), reference (ORD,
        PO, RFD or CBK) and exact amount in cents (rule AC06); totals count
        money as the books' cash view does (D-15.37)."""
        f = _tx_filter(type, status, cif, remark, since, until, ref, amount_cents)
        return await _reports(deps).transactions(f, limit, offset)

    @app.get("/staff/reports/transactions/export")
    async def transaction_export(
        deps: D,
        me: Annotated[Principal, Depends(_can("staff.view"))],
        type: TX_TYPE | None = None,
        status: TX_STATUS | None = None,
        cif: Annotated[str | None, Query(pattern=r"^CIF[0-9]{8}$")] = None,
        remark: Annotated[str | None, Query(min_length=2, max_length=80)] = None,
        since: Annotated[int | None, Query(ge=0)] = None,
        until: Annotated[int | None, Query(ge=0)] = None,
        ref: TxRef = None,
        amount_cents: TxAmount = None,
    ) -> Response:
        """The filtered transaction log as CSV, at most EXPORT_LIMIT rows
        (staff with full view; an apprentice does not export)."""
        f = _tx_filter(type, status, cif, remark, since, until, ref, amount_cents)
        found = await _reports(deps).transactions(f, EXPORT_LIMIT + 1, 0)
        rows = found["rows"]
        if len(rows) > EXPORT_LIMIT:
            raise HTTPException(
                status_code=422, detail=f"over {EXPORT_LIMIT} rows: narrow the filters"
            )
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(export_rows(rows))
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="transactions.csv"'},
        )

    @app.get("/staff/reports/emails")
    async def email_log(
        deps: D,
        me: Viewer,
        delivery: Literal["sent", "failed", "waiting"] | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[dict[str, Any]]:
        """Emails sent to traders (rule AC20), newest first, with the latest
        delivery state; subjects only, never bodies."""
        return await _reports(deps).emails(delivery, limit, offset)

    @app.get("/staff/traders/{cif}")
    async def get_trader(
        deps: D, me: Viewer, cif: Annotated[str, Path(pattern=r"^CIF[0-9]{8}$")]
    ) -> dict[str, Any]:
        """One trader's file (rule AC19): accounts, purchases, identity checks,
        cases, payouts, emails sent, registration events, the documents the
        trader holds with their check codes (D-15.26), and the login history
        with the account sharing detector's window and limits (D-15.39)."""
        directory = _traders(deps)
        found = await directory.trader(cif)
        if found is None:
            raise HTTPException(status_code=404, detail="unknown trader")
        record = await deps.customers.cif(cif)
        docs = [] if record is None else await _documents_of(deps, record)
        keep = ("kind", "ref", "acc", "at", "amount_cents", "code")
        sharing = (
            (await deps.policy.current()).sharing if deps.policy is not None else SharingPolicy()
        )
        history = await directory.sign_ins(cif, deps.clock() - sharing.window_days * DAY_MS)
        window = {
            "recorded": sharing.on,
            "days": sharing.window_days,
            "since": history["since"],
            "sign_ins": history["sign_ins"],
            "devices": history["devices"],
            "max_devices": sharing.max_devices,
            "countries": history["countries"],
            "max_countries": sharing.max_countries,
        }
        return found | {
            "documents": [{k: d[k] for k in keep} for d in docs],
            "sign_ins": history["rows"],
            "sign_in_window": window,
        }
