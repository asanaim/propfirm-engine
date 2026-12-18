"""The books: receipts, refunds, chargebacks, reserve, reconciliation, expenses."""

from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.responses import Response

from propfirm.api.bodies import (
    ChargebackBody,
    ChargebackDecision,
    ExpenseBody,
    ExpenseDecision,
    ReceiptBody,
    ReceiptDecision,
    RefundBody,
    RefundDecision,
    ReserveMoveBody,
    ReserveMoveDecision,
    StatementBody,
)
from propfirm.api.common import (
    D,
    SettingsChanger,
    SettingsReader,
)
from propfirm.api.deps import Deps
from propfirm.customers.books import Books, ExpenseRefused, statement_csv
from propfirm.customers.disputes import DisputeRefused, Disputes
from propfirm.customers.receipts import ReceiptRefused, Receipts
from propfirm.customers.reconciliation import Reconciliations, StatementRefused
from propfirm.customers.reserve import (
    MoveRefused,
    Reserve,
)
from propfirm.customers.sources import CHANNELS as SOURCE_CHANNELS
from propfirm.customers.sources import month_span


def _books(deps: Deps) -> Books:
    if deps.books is None:
        raise HTTPException(status_code=503, detail="the books are not configured")
    return deps.books


async def _statement(deps: Deps, view: str, first: str, last: str) -> list[dict[str, Any]]:
    if last < first:
        raise HTTPException(status_code=422, detail="to is before from")
    try:
        return await _books(deps).statement(view, first, last)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _recon(deps: Deps) -> Reconciliations:
    if deps.reconciliations is None:
        raise HTTPException(status_code=503, detail="reconciliation is not configured")
    return deps.reconciliations


def _statement_refused(exc: StatementRefused) -> HTTPException:
    status = {"unknown": 404, "duplicate": 409}.get(exc.code, 422)
    message = str(exc) + (": " + "; ".join(exc.problems) if exc.problems else "")
    detail = {"code": exc.code, "message": message, "problems": list(exc.problems)}
    return HTTPException(status_code=status, detail=detail)


def _receipts(deps: Deps) -> Receipts:
    if deps.receipts is None:
        raise HTTPException(status_code=503, detail="manual payments are not configured")
    return deps.receipts


def _receipt_refused(exc: ReceiptRefused) -> HTTPException:
    status = {"unknown": 404, "same_person": 403, "own_order": 403}.get(exc.code, 409)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _reserve(deps: Deps) -> Reserve:
    if deps.reserve is None:
        raise HTTPException(status_code=503, detail="the reserve is not configured")
    return deps.reserve


def _move_refused(exc: MoveRefused) -> HTTPException:
    status = {"unknown": 404, "same_person": 403, "invalid": 422}.get(exc.code, 409)
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def _disputes(deps: Deps) -> Disputes:
    if deps.disputes is None:
        raise HTTPException(status_code=503, detail="refunds are not configured")
    return deps.disputes


def _dispute_refused(exc: DisputeRefused) -> HTTPException:
    status = {"unknown": 404, "same_person": 403}.get(exc.code, 409)
    if exc.code == "invalid":
        status = 422
    return HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


OrdPath = Annotated[str, Path(pattern=r"^ORD[0-9]{8}$")]


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/staff/books/trial-balance")
    async def trial_balance(
        deps: D, me: SettingsReader, until: Annotated[int | None, Query(ge=0)] = None
    ) -> dict[str, Any]:
        """Every account's balance (debit positive) up to `until` (ms); the
        balances sum to zero."""
        lines = await _books(deps).trial_balance(until)
        return {
            "until": until,
            "lines": [
                {
                    "account": x.account,
                    "type": x.type,
                    "name": x.name,
                    "balance_cents": x.balance_cents,
                }
                for x in lines
            ],
            "total_cents": sum(x.balance_cents for x in lines),
        }

    @app.get("/staff/books/income-statement")
    async def income_statement(
        deps: D,
        me: SettingsReader,
        first: Annotated[str, Query(alias="from", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
        last: Annotated[str, Query(alias="to", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
        view: Literal["accrual", "cash"] = "accrual",
    ) -> dict[str, Any]:
        """Income statement by UTC month and product (D-14.17), cents;
        income and costs positive. Product `all` is every product together;
        `none` holds costs of no product."""
        rows = await _statement(deps, view, first, last)
        return {"view": view, "from": first, "to": last, "rows": rows}

    @app.get("/staff/books/income-statement.csv")
    async def income_statement_csv(
        deps: D,
        me: SettingsReader,
        first: Annotated[str, Query(alias="from", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
        last: Annotated[str, Query(alias="to", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
        view: Literal["accrual", "cash"] = "accrual",
    ) -> Response:
        """The income statement for the months `from` to `to` (YYYY-MM), on an accrual or a cash
        basis, as a CSV file.
        """
        rows = await _statement(deps, view, first, last)
        return Response(
            statement_csv(rows, view),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="income-{view}-{first}-{last}.csv"'
            },
        )

    @app.get("/staff/books/sales-by-source")
    async def sales_by_source(
        deps: D,
        me: SettingsReader,
        first: Annotated[str, Query(alias="from", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
        last: Annotated[str, Query(alias="to", pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
    ) -> dict[str, Any]:
        """Orders placed in the UTC months `from` to `to`, by where they came
        from (D-15.52): channel, partner, source and campaign; free trials
        left out, older orders as `unrecorded`. Most paid first."""
        try:
            start, end = month_span(first, last)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if deps.sales_sources is None:
            raise HTTPException(status_code=503, detail="sales by source is not configured")
        lines = await deps.sales_sources.sales_by_source(start, end)
        return {
            "from": first,
            "to": last,
            "channels": list(SOURCE_CHANNELS),
            "rows": [asdict(line) for line in lines],
        }

    @app.get("/staff/books/entries")
    async def book_entries(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """The firm's book entries (the general ledger) with their postings, newest first."""
        return await _books(deps).entries()

    @app.get("/staff/books/expenses")
    async def book_expenses(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Expenses entered in the books, newest first, with their approval state."""
        return await _books(deps).expenses()

    @app.get("/staff/receipts")
    async def receipt_list(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Receipts recorded, and pending orders of manual methods awaiting one."""
        r = _receipts(deps)
        return {"receipts": await r.receipts(), "awaiting": await r.awaiting()}

    @app.post("/staff/orders/{ord_id}/receipts", status_code=201)
    async def record_receipt(
        deps: D,
        me: SettingsChanger,
        ord_id: Annotated[str, Path(pattern=r"^ORD[0-9]{8}$")],
        body: ReceiptBody,
    ) -> dict[str, Any]:
        """Record money seen for an order paid by hand; someone else confirms it."""
        try:
            return await _receipts(deps).record(
                ord_id,
                body.amount_cents,
                body.reference,
                body.received_at,
                me.subject,
                deps.clock(),
            )
        except ReceiptRefused as exc:
            raise _receipt_refused(exc) from exc

    @app.post("/staff/receipts/{rcp}/decision")
    async def decide_receipt(
        deps: D,
        me: SettingsChanger,
        rcp: Annotated[str, Path(pattern=r"^RCP[0-9]{8}$")],
        body: ReceiptDecision,
    ) -> dict[str, Any]:
        """Confirm (the order is paid, its account opens) or reject."""
        try:
            return await _receipts(deps).decide(
                rcp, body.confirm, body.reason, me.subject, deps.clock()
            )
        except ReceiptRefused as exc:
            raise _receipt_refused(exc) from exc

    @app.get("/staff/reserve/moves")
    async def reserve_moves(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Moves of money into and out of the payout reserve, newest first, with their approval
        state.
        """
        return await _reserve(deps).moves()

    @app.post("/staff/reserve/moves", status_code=201)
    async def propose_reserve_move(
        deps: D, me: SettingsChanger, body: ReserveMoveBody
    ) -> dict[str, Any]:
        """Propose a top-up or a release; someone else decides. A release is
        bounded by what lies above the release line, checked again at the
        decision."""
        try:
            return await _reserve(deps).propose(
                body.kind, body.amount_cents, body.reason, me.subject, deps.clock()
            )
        except MoveRefused as exc:
            raise _move_refused(exc) from exc

    @app.post("/staff/reserve/moves/{rsm}/decision")
    async def decide_reserve_move(
        deps: D,
        me: SettingsChanger,
        rsm: Annotated[str, Path(pattern=r"^RSM[0-9]{8}$")],
        body: ReserveMoveDecision,
    ) -> dict[str, Any]:
        """Approve or refuse a proposed reserve move, with a reason; a second person decides."""
        try:
            return await _reserve(deps).decide(
                rsm, body.approve, body.reason, me.subject, deps.clock()
            )
        except MoveRefused as exc:
            raise _move_refused(exc) from exc

    @app.get("/staff/refunds")
    async def refund_list(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Refunds proposed on orders, newest first, with their state."""
        return await _disputes(deps).refunds()

    @app.post("/staff/orders/{ord_id}/refunds", status_code=201)
    async def propose_refund(
        deps: D, me: SettingsChanger, ord_id: OrdPath, body: RefundBody
    ) -> dict[str, Any]:
        """Propose a refund; a different member of staff decides it."""
        try:
            return await _disputes(deps).propose_refund(
                ord_id, body.amount_cents, body.reason, me.subject, deps.clock()
            )
        except DisputeRefused as exc:
            raise _dispute_refused(exc) from exc

    @app.post("/staff/refunds/{rfd}/decision")
    async def decide_refund(
        deps: D,
        me: SettingsChanger,
        rfd: Annotated[str, Path(pattern=r"^RFD[0-9]{8}$")],
        body: RefundDecision,
    ) -> dict[str, Any]:
        """Approve or refuse a refund, with a reason; a second person decides."""
        try:
            return await _disputes(deps).decide_refund(
                rfd, body.approve, body.reason, me.subject, deps.clock()
            )
        except DisputeRefused as exc:
            raise _dispute_refused(exc) from exc

    @app.get("/staff/chargebacks")
    async def chargeback_list(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Chargebacks recorded on orders, newest first, with their state."""
        return await _disputes(deps).chargebacks()

    @app.post("/staff/orders/{ord_id}/chargebacks", status_code=201)
    async def record_chargeback(
        deps: D, me: SettingsChanger, ord_id: OrdPath, body: ChargebackBody
    ) -> dict[str, Any]:
        """Record a chargeback: the account ends, payouts are held by a case
        and the customer cannot buy, at once. Any referral commission on the
        order is held and its clawback proposed; a second person decides it
        (D-15.121)."""
        try:
            return await _disputes(deps).record_chargeback(
                ord_id,
                body.amount_cents,
                body.fee_cents,
                body.provider_case,
                body.reason,
                body.received_at,
                me.subject,
                deps.clock(),
            )
        except DisputeRefused as exc:
            raise _dispute_refused(exc) from exc

    @app.post("/staff/chargebacks/{cbk}/decision")
    async def decide_chargeback(
        deps: D,
        me: SettingsChanger,
        cbk: Annotated[str, Path(pattern=r"^CBK[0-9]{8}$")],
        body: ChargebackDecision,
    ) -> dict[str, Any]:
        """Record the outcome of a chargeback (won or lost), with a reason."""
        try:
            return await _disputes(deps).decide_chargeback(
                cbk, body.outcome, body.reason, me.subject, deps.clock()
            )
        except DisputeRefused as exc:
            raise _dispute_refused(exc) from exc

    @app.post("/staff/reconciliations", status_code=201)
    async def upload_statement(deps: D, me: SettingsChanger, body: StatementBody) -> dict[str, Any]:
        """Match a processor statement to orders and payouts (D-14.21);
        refused whole if any line is bad."""
        try:
            return await _recon(deps).upload(
                body.provider,
                body.covers,
                body.period_from,
                body.period_to,
                body.filename,
                body.csv,
                me.subject,
                deps.clock(),
            )
        except StatementRefused as exc:
            raise _statement_refused(exc) from exc

    @app.get("/staff/reconciliations")
    async def statement_runs(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Runs that matched a provider's statement against the books, newest first."""
        return await _recon(deps).runs()

    @app.get("/staff/reconciliations/{run}")
    async def statement_run(
        deps: D,
        me: SettingsReader,
        run: Annotated[str, Path(pattern=r"^REC[0-9]{8}$")],
    ) -> dict[str, Any]:
        """One reconciliation run: the statement's lines with what each matched, and the records the
        statement is missing.
        """
        try:
            return await _recon(deps).detail(run)
        except StatementRefused as exc:
            raise _statement_refused(exc) from exc

    @app.post("/staff/books/expenses", status_code=201)
    async def propose_expense(deps: D, me: SettingsChanger, body: ExpenseBody) -> dict[str, Any]:
        """Propose an operating expense; it is posted when a second member
        of staff approves it."""
        return await _books(deps).propose_expense(
            body.category,
            body.amount_cents,
            body.memo,
            body.paid,
            body.incurred_at,
            me.subject,
            deps.clock(),
        )

    @app.post("/staff/books/expenses/{exp}/decision")
    async def decide_expense(
        deps: D,
        me: SettingsChanger,
        exp: Annotated[str, Path(pattern=r"^EXP[0-9]{8}$")],
        body: ExpenseDecision,
    ) -> dict[str, Any]:
        """Approve or refuse an expense, with a reason. Refused (403) to the person who entered it,
        404 for an unknown one.
        """
        try:
            return await _books(deps).decide_expense(
                exp, body.approve, me.subject, body.reason, deps.clock()
            )
        except ExpenseRefused as exc:
            status = {"unknown": 404, "same_person": 403}.get(exc.code, 409)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc
