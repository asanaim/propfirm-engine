"""Payouts sent by hand (build plan step 4, line 4; D-14.25).

The `manual` payout rail sends nothing itself: after the engine has
debited the account, a member of staff sends the money from the firm's
own wallet or exchange account and records the transaction id; a second
person checks it and confirms (audit pass 3, D03: two people for money
that leaves, as for money received by hand). The payout is paid once the
transfer is confirmed. Both acts are kept append-only with who did them.
"""

from collections.abc import Mapping
from typing import Any, Protocol

import asyncpg

from propfirm.customers.providers import (
    PayoutOrder,
    PayoutProvider,
    PayoutStatus,
    SandboxPayouts,
)


class TransferRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ManualPayouts:
    """The payout rail of a `manual` withdrawal method."""

    adapter = "manual"

    def __init__(self, pool: asyncpg.Pool, schema: str, name: str) -> None:
        self._pool = pool
        self._s = schema
        self.name = name

    async def send(self, order: PayoutOrder) -> str:
        return f"{self.name}-{order.payout}"  # the same every time: idempotent

    async def status(self, ref: str) -> PayoutStatus:
        po = ref.removeprefix(f"{self.name}-")
        row = await self._pool.fetchrow(
            f"SELECT t.tx_ref, t.recorded_by, c.confirmed_by FROM {self._s}.payout_transfers t "
            f"JOIN {self._s}.payout_transfer_checks c ON c.po = t.po WHERE t.po = $1",
            po,
        )
        if row is None:  # not recorded, or not yet confirmed by a second person
            return PayoutStatus("pending", {})
        return PayoutStatus(
            "paid",
            {
                "tx": row["tx_ref"],
                "recorded_by": row["recorded_by"],
                "confirmed_by": row["confirmed_by"],
            },
        )


class Transfers:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = schema

    async def waiting(self, limit: int = 200) -> list[dict[str, Any]]:
        """Payouts sent through a manual method with no confirmed transfer:
        to send and record (`tx_ref` None), or recorded and waiting for a
        second person to confirm."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT p.po, p.acc, p.cif, p.method_id, p.trader_amount_cents, p.charge_cents, "
            f"p.currency, p.provider_ref, w.network, w.address, t.tx_ref, t.recorded_by, "
            f"t.recorded_at FROM {s}.payouts p JOIN {s}.wallets w ON w.wal = p.wal "
            f"LEFT JOIN {s}.payout_transfers t ON t.po = p.po WHERE p.status = 'sent' "
            f"AND p.provider_ref = p.method_id || '-' || p.po AND NOT EXISTS "
            f"(SELECT 1 FROM {s}.payout_transfer_checks c WHERE c.po = p.po) "
            f"ORDER BY p.po LIMIT $1",
            limit,
        )
        return [
            {**dict(r), "net_cents": int(r["trader_amount_cents"]) - int(r["charge_cents"])}
            for r in rows
        ]

    async def record(self, po: str, tx_ref: str, by: str, now: int) -> dict[str, Any]:
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"SELECT po, cif, status, method_id, provider_ref FROM {s}.payouts "
                f"WHERE po = $1 FOR UPDATE",
                po,
            )
            if row is None:
                raise TransferRefused("unknown", f"no payout {po}")
            await _not_own(conn, s, row["cif"], by)
            manual = row["method_id"] is not None and row["provider_ref"] == (
                f"{row['method_id']}-{po}"
            )
            if row["status"] != "sent" or not manual:
                raise TransferRefused(
                    "not_waiting", "this payout is not waiting to be sent by hand"
                )
            if await conn.fetchval(f"SELECT 1 FROM {s}.payout_transfers WHERE po = $1", po):
                raise TransferRefused("recorded", "a transfer is recorded already")
            # L4 (D-15.138): one transaction proves one payout
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"tx:{tx_ref}")
            if await conn.fetchval(
                f"SELECT po FROM {s}.payout_transfers WHERE lower(btrim(tx_ref)) = "
                f"lower(btrim($1))",
                tx_ref,
            ):
                raise TransferRefused(
                    "tx_ref_used", "this transaction is recorded for another payout"
                )
            await conn.execute(
                f"INSERT INTO {s}.payout_transfers (po, tx_ref, recorded_by, recorded_at) "
                f"VALUES ($1, $2, $3, $4)",
                po,
                tx_ref,
                by,
                now,
            )
        return {"po": po, "tx_ref": tx_ref, "recorded_by": by, "recorded_at": now}

    async def confirm(self, po: str, by: str, now: int) -> dict[str, Any]:
        """A second person confirms the recorded transfer (checked against
        the wallet or exchange): the payout is paid at the next round."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"SELECT t.tx_ref, t.recorded_by, t.recorded_at, p.cif "
                f"FROM {s}.payout_transfers t "
                f"JOIN {s}.payouts p ON p.po = t.po WHERE t.po = $1 FOR UPDATE OF p",
                po,
            )
            if row is None:
                raise TransferRefused("unknown", f"no transfer recorded for {po}")
            await _not_own(conn, s, row["cif"], by)
            if row["recorded_by"] == by:
                raise TransferRefused(
                    "same_person", "a second person confirms the transfer, not who recorded it"
                )
            if await conn.fetchval(f"SELECT 1 FROM {s}.payout_transfer_checks WHERE po = $1", po):
                raise TransferRefused("confirmed", "this transfer is confirmed already")
            await conn.execute(
                f"INSERT INTO {s}.payout_transfer_checks (po, confirmed_by, confirmed_at) "
                f"VALUES ($1, $2, $3)",
                po,
                by,
                now,
            )
        return {
            "po": po,
            "tx_ref": row["tx_ref"],
            "recorded_by": row["recorded_by"],
            "recorded_at": row["recorded_at"],
            "confirmed_by": by,
            "confirmed_at": now,
        }


async def _not_own(conn: Any, s: str, cif: str, by: str) -> None:
    """L4 (D-15.138): nobody records or confirms a transfer of their own payout."""
    if await conn.fetchval(f"SELECT cif FROM {s}.cif WHERE subject = $1", by) == cif:
        raise TransferRefused("own_payout", "nobody records or confirms their own payout")


class NoPayoutRail:
    """Production with no withdrawal method on: nothing sends, so a payout
    request is refused until an owner attaches one (D-14.25)."""

    name = "none"

    async def send(self, order: PayoutOrder) -> str:
        raise WithdrawalUnavailable("no withdrawal method is on")

    async def status(self, ref: str) -> PayoutStatus:
        return PayoutStatus("pending", {})


class WithdrawalUnavailable(Exception):
    """No rail can send through this method now."""


class MethodSource(Protocol):
    async def methods(self) -> Mapping[str, Any]: ...


class WithdrawalRails:
    """The payout rail of each withdrawal method (D-14.25): `manual` (sent
    by hand, recorded with its transaction) and `sandbox` (development).
    Automatic NOWPayments payouts are not offered: their payout API needs a
    second-factor code for every batch, which is a person's act, so at
    launch staff send by hand from the NOWPayments dashboard or a wallet."""

    def __init__(
        self, methods: MethodSource, pool: asyncpg.Pool, schema: str, *, sandbox: bool
    ) -> None:
        self._methods = methods
        self._pool = pool
        self._s = schema
        self._sandbox = sandbox

    async def enabled(self) -> list[Any]:
        """Withdrawal methods traders may choose now."""
        return [
            m
            for m in (await self._methods.methods()).values()
            if m.kind == "withdrawal" and m.enabled
        ]

    async def method(self, method_id: str) -> Any:
        method = (await self._methods.methods()).get(method_id)
        if method is None or method.kind != "withdrawal":
            raise WithdrawalUnavailable(f"no withdrawal method {method_id}")
        return method

    async def for_method(self, method_id: str) -> PayoutProvider:
        method = await self.method(method_id)
        if method.adapter == "manual":
            return ManualPayouts(self._pool, self._s, method_id)
        if method.adapter == "sandbox" and self._sandbox:
            return SandboxPayouts()
        raise WithdrawalUnavailable(f"{method_id}: no payout rail for {method.adapter}")
