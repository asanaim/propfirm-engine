"""Payout wallets, payout requests, staff approvals and transfers."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query

from propfirm.api.bodies import (
    DecisionBody,
    PayoutDenialBody,
    PayoutRequestBody,
    TransferBody,
    WalletBody,
)
from propfirm.api.common import (
    PAYOUT_STATUS,
    D,
    Me,
    PayoutDenier,
    PoId,
    SettingsChanger,
    SettingsReader,
    Trader,
    Viewer,
    _cif,
    _forbidden,
    _may_read,
    _need,
    _owns,
    _payouts,
    _policy,
    _staff_access,
)
from propfirm.api.deps import (
    Deps,
    Ident,
)
from propfirm.api.views import (
    _payout_refused,
    eligibility_view,
    payout_view,
    wallet_view,
)
from propfirm.customers.networks import NETWORKS
from propfirm.customers.payout_store import PayoutRecord, PayoutRefused, Wallet
from propfirm.customers.transfers import TransferRefused, Transfers


def _transfers(deps: Deps) -> Transfers:
    if deps.transfers is None:
        raise HTTPException(status_code=503, detail="manual payouts are not configured")
    return deps.transfers


async def payout_step(step: Callable[[], Awaitable[PayoutRecord]]) -> dict[str, Any]:
    try:
        return payout_view(await step())
    except PayoutRefused as exc:
        raise _payout_refused(exc) from exc


async def _wallet_out(deps: Any, wallet: Wallet) -> dict[str, Any]:
    """The wallet and when payouts may first go to it: after the policy's
    cooling-off period, none by default (D-15.76)."""
    hours = (await _policy(deps)).payouts.wallet_cooling_off_hours
    return {**wallet_view(wallet), "usable_at": wallet.added_at + hours * 3_600_000}


MY_PAYOUTS = 1000  # a trader's payouts listed at once (D-15.88)
STILL_GOING = ("requested", "approved", "debited", "sent")  # not paid, not ended


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- payout wallet and payouts ------------------------------------------------

    @app.post("/me/wallet", status_code=201)
    async def add_wallet(deps: D, me: Trader, body: WalletBody) -> dict[str, Any]:
        """A new payout wallet (USDT, on an open network, D-14.26): used after
        the cooling-off period; replaces the one in use (MFA login, by
        policy)."""
        cif = await _cif(deps, me)
        try:
            wallet = await _payouts(deps).add_wallet(
                cif,
                me.subject,
                me.mfa,
                body.address,
                deps.clock(),
                me.auth_time,
                network=body.network,
            )
        except PayoutRefused as exc:
            raise _payout_refused(exc) from exc
        return await _wallet_out(deps, wallet)

    @app.get("/staff/transfers")
    async def transfers_waiting(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """Payouts debited and waiting to be sent by hand (D-14.25)."""
        return await _transfers(deps).waiting()

    @app.post("/staff/payouts/{po}/transfer")
    async def record_transfer(
        deps: D,
        me: SettingsChanger,
        po: Annotated[str, Path(pattern=r"^PO[0-9]{8}$")],
        body: TransferBody,
    ) -> dict[str, Any]:
        """Record the transaction that sent a payout by hand; it is paid
        once a second person confirms it (`/transfer/confirm`)."""
        try:
            return await _transfers(deps).record(po, body.tx_ref, me.subject, deps.clock())
        except TransferRefused as exc:
            status = {"unknown": 404, "own_payout": 403}.get(exc.code, 409)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc

    @app.post("/staff/payouts/{po}/transfer/confirm")
    async def confirm_transfer(
        deps: D,
        me: SettingsChanger,
        po: Annotated[str, Path(pattern=r"^PO[0-9]{8}$")],
    ) -> dict[str, Any]:
        """A second person confirms the recorded transfer (audit pass 3,
        D03); it is paid at the next round. Never who recorded it."""
        try:
            return await _transfers(deps).confirm(po, me.subject, deps.clock())
        except TransferRefused as exc:
            status = {"unknown": 404, "same_person": 403, "own_payout": 403}.get(exc.code, 409)
            raise HTTPException(
                status_code=status, detail={"code": exc.code, "message": str(exc)}
            ) from exc

    @app.get("/payout-networks")
    async def payout_networks(deps: D) -> list[dict[str, str]]:
        """The networks a payout wallet may be added on now (D-14.26)."""
        if deps.policy is None:
            return []
        open_ = (await deps.policy.current()).payouts.networks
        return [
            {"code": n.code, "name": n.name, "currency": n.currency, "hint": n.hint}
            for code in open_
            if (n := NETWORKS.get(code)) is not None
        ]

    @app.get("/me/wallet")
    async def my_wallet(deps: D, me: Trader) -> dict[str, Any]:
        """My payout wallet: network, address and the date from which it may be used (D-15.76). 404
        before one is saved.
        """
        cif = await _cif(deps, me)
        wallet = await _payouts(deps).store.wallet(cif.cif)
        if wallet is None:
            raise HTTPException(status_code=404, detail="no payout wallet")
        return await _wallet_out(deps, wallet)

    @app.post("/me/payouts/{po}/cancel")
    async def cancel_payout(deps: D, me: Trader, po: PoId) -> dict[str, Any]:
        """Cancel one of my payout requests while it awaits approval; the amount was never taken
        from the account. 409 once approved or ended.
        """
        cif = await _cif(deps, me)
        try:
            return payout_view(await _payouts(deps).cancel(po, cif, me.subject, deps.clock()))
        except PayoutRefused as exc:
            raise _payout_refused(exc) from exc

    @app.get("/accounts/{account_id}/payout")
    async def payout(deps: D, me: Me, account_id: Ident) -> dict[str, Any]:
        """The account's payable profit and every payout eligibility check,
        now. Readable by its owner and by employees."""
        await _may_read(deps, me, account_id)
        try:
            found = await _payouts(deps).eligibility(account_id, deps.clock())
        except PayoutRefused as exc:
            raise _payout_refused(exc) from exc
        return eligibility_view(found)

    @app.post("/accounts/{account_id}/payouts", status_code=201)
    async def request_payout(
        deps: D, me: Trader, account_id: Ident, body: PayoutRequestBody | None = None
    ) -> dict[str, Any]:
        """Ask for the payout the eligibility shows now (MFA login, by policy),
        through a withdrawal method when any is offered (D-14.25): its limits
        are checked and its charge taken now."""
        await _owns(deps, me, account_id)
        cif = await _cif(deps, me)
        try:
            record = await _payouts(deps).request(
                account_id,
                cif,
                me.subject,
                me.mfa,
                deps.clock(),
                me.auth_time,
                method=None if body is None else body.method,
            )
        except PayoutRefused as exc:
            raise _payout_refused(exc) from exc
        return payout_view(record)

    @app.get("/me/payouts")
    async def my_payouts(deps: D, me: Trader) -> dict[str, Any]:
        """All my payouts, every account, newest first (D-15.88), with the
        lifetime totals: what reached me (the net of paid payouts), how many,
        what is still in progress, and the first and last paid dates."""
        cif = await _cif(deps, me)
        found = await _payouts(deps).store.payouts(cif=cif.cif, limit=MY_PAYOUTS)
        mine = sorted(found, key=lambda p: p.po, reverse=True)
        paid = [p for p in mine if p.status == "paid"]
        going = [p for p in mine if p.status in STILL_GOING]
        paid_at = [p.paid_at for p in paid if p.paid_at is not None]
        return {
            "payouts": [payout_view(p) for p in mine],
            "totals": {
                "paid_cents": sum(p.net_cents for p in paid),
                "paid_count": len(paid),
                "in_progress_cents": sum(p.net_cents for p in going),
                "first_paid_at": min(paid_at, default=None),
                "last_paid_at": max(paid_at, default=None),
            },
        }

    @app.get("/accounts/{account_id}/payouts")
    async def account_payouts(deps: D, me: Me, account_id: Ident) -> list[dict[str, Any]]:
        """The payouts of one account, oldest first, to its owner or to staff who may view it."""
        await _may_read(deps, me, account_id)
        return [payout_view(p) for p in await _payouts(deps).store.payouts(acc=account_id)]

    # --- admin: settings --------------------------------------------------------------

    # --- employees: payouts --------------------------------------------------------

    @app.get("/staff/payouts")
    async def list_payouts(
        deps: D,
        me: Viewer,
        status: PAYOUT_STATUS | None = None,
        limit: Annotated[int, Query(ge=1, le=1_000)] = 200,
    ) -> list[dict[str, Any]]:
        """Payouts for staff, by status (all when none is given), oldest first, at most `limit`."""
        found = await _payouts(deps).store.payouts(status=status, limit=limit)
        return [payout_view(p) for p in found]

    @app.get("/staff/payouts/{po}")
    async def get_payout(deps: D, me: Viewer, po: PoId) -> dict[str, Any]:
        """One payout for staff: its record, the wallet paid to, its history, the short-hold
        measure and the account's risk class where these can be read.
        """
        store = _payouts(deps).store
        record = await store.payout(po)
        if record is None:
            raise HTTPException(status_code=404, detail="unknown payout")
        wallet = await store.wallet_by_id(record.wal)
        assert wallet is not None
        history = [
            {"kind": e.kind, "ts": e.ts, "detail": e.detail} for e in await store.history(po)
        ]
        try:
            measure = await _payouts(deps).short_hold(record.acc)
        except Exception:  # the history projection is not readable
            measure = None
        found = None if deps.classes is None else await deps.classes.account_class(record.acc)
        return {
            **payout_view(record),
            "wallet": wallet_view(wallet),
            "history": history,
            "short_hold": None if measure is None else measure.view(),
            "risk_class": None
            if found is None
            else {"class": found[0], "reason": found[1], "since": found[2]},
        }

    @app.post("/staff/payouts/{po}/approve")
    async def approve_payout(deps: D, me: Me, po: PoId, body: DecisionBody) -> dict[str, Any]:
        """The step due [decided 31 Oct 2026]: a pass (T2 or above, payouts
        role), then an authorisation (an admin, another person). Payouts
        requested under the count rule take any employee who may pass."""
        # L15 (D-15.138): who may approve at all is checked before the
        # record is read, so others cannot learn which payout ids exist
        first = await _staff_access(deps, me)
        if not (first.has("payout.pass") or first.has("payout.authorise")):
            raise _forbidden("payout.pass")
        payouts = _payouts(deps)
        try:
            step = await payouts.next_step(po)
        except PayoutRefused as exc:
            raise _payout_refused(exc) from exc
        access = await _need(deps, me, f"payout.{step or 'pass'}")
        tier = None if access.tier is None else int(access.tier)
        return await payout_step(
            lambda: payouts.approve(po, me.subject, body.reason, deps.clock(), step, tier)
        )

    @app.post("/staff/payouts/{po}/deny")
    async def deny_payout(
        deps: D, me: PayoutDenier, po: PoId, body: PayoutDenialBody
    ) -> dict[str, Any]:
        """Deny a payout awaiting approval. The written reason goes to the trader; the ground is
        counted in the monthly transparency report (D-15.47).
        """
        # the written reason goes to the trader; the ground is counted in the
        # monthly transparency report (D-15.47)
        payouts = _payouts(deps)
        return await payout_step(
            lambda: payouts.deny(po, me.subject, body.reason, body.ground, deps.clock())
        )
