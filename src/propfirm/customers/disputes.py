"""Refunds and chargebacks (build plan step 3, line 7; D-14.22).

Refund: money the firm returns on a paid order. One member of staff with
the settings change right proposes it (an amount and a reason), a
different one approves or rejects it. On approval the books post it
(`refund:<RFD>`), and when the order is refunded in full every account
of it still active ends (the engine closes its positions and locks it,
`ExpireAccount`: not a breach; a stage 2 or funded account too, D-15.120)
and any referral commission on the order is taken back; no later account
of the order opens (customers.returned). A part refund (goodwill, an add-on) leaves the account
alone.

Chargeback: the customer's bank took a payment back through the
processor. Staff record it until the payment adapters report disputes
(step 4). Recording it, at once and without a second person, because a
restriction never waits:
- raises a high-severity fraud alert on the customer's case, which holds
  every payout, funded review and contract while the case is open;
- ends every active account of the order (positions closed, locked), and
  no later account of it opens while the chargeback is open or lost;
- proposes taking back any referral commission on the order: the
  commission is held until a second person approves or rejects the
  clawback (audit M18, D-15.121);
- refuses new purchases by the customer while it is open or lost.
A different member of staff records the outcome: won (the money came
back; purchases allowed again) or lost. The case is decided on its own
four-eyes path; lifting a case is never automatic.

The effects (ending the accounts, the commission clawback or its proposal,
the fraud alert, then the trader's email) run after the record is
committed, so they can fail on their own: an engine timeout, a database
error. The record therefore carries `effects_pending`, set in the same
transaction; the effects are finished, and the flag cleared, right after,
and any left pending are finished again by the API's background round
(`finish_pending`) until they are done. Each effect is safe to repeat
(audit M2, D-15.124).

What may be returned is bounded: approved and proposed refunds plus open
and lost chargebacks never exceed the price paid. A refund is refused
while a chargeback on the order is open (the money is with the bank).
"""

import logging
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.customers.commission import PROVIDER as COMMISSION
from propfirm.customers.notifications import (
    Notice,
    NoticeSource,
    chargeback_notice,
    customer_contact,
    insert_notice,
    refund_notice,
    wording,
)
from propfirm.customers.returned import order_returned
from propfirm.journal.inputs import ExpireAccount
from propfirm.pgschema import Conn
from propfirm.service.gateway import Outcome

log = logging.getLogger(__name__)

PAID = ("paid", "provisioned")


class DisputeRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Gateway(Protocol):
    async def publish(self, item: ExpireAccount) -> str: ...

    async def outcome(self, entry_id: str, wait_s: float) -> Outcome: ...


class LiveAccounts(Protocol):
    async def account(self, account_id: str) -> dict[str, Any] | None: ...


class Alerts(Protocol):
    async def alert(
        self,
        cif: str,
        acc: str | None,
        source: str,
        kind: str,
        severity: str,
        detail: dict[str, Any],
        ts: int,
    ) -> tuple[str, str]: ...


class Clawbacks(Protocol):
    async def claw_back(self, ord_id: str, by: str, reason: str, now: int) -> dict[str, Any]: ...

    async def propose_clawback(
        self, ord_id: str, by: str, reason: str, now: int
    ) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class Room:
    price_cents: int
    refunded_cents: int  # approved
    proposed_cents: int  # proposed, not decided
    charged_back_cents: int  # open or lost
    fee_refunded_cents: int = 0  # the fee refunded with a payout (audit M3, D-15.125)

    @property
    def left_cents(self) -> int:
        """What may still be returned on the order."""
        return (
            self.price_cents
            - self.refunded_cents
            - self.proposed_cents
            - self.charged_back_cents
            - self.fee_refunded_cents
        )


class Disputes:
    def __init__(
        self,
        pool: asyncpg.Pool,
        schema: str,
        gateway: Gateway | None = None,
        live: LiveAccounts | None = None,
        alerts: Alerts | None = None,
        clawbacks: Clawbacks | None = None,
        wait_s: float = 5.0,
        notices: NoticeSource | None = None,
    ) -> None:
        self._pool = pool
        self._s = schema
        self._gateway = gateway
        self._live = live
        self._alerts = alerts
        self._clawbacks = clawbacks
        self._wait_s = wait_s
        self._notices = notices

    async def _email(self, cif: str, make: Any, detail: dict[str, Any], now: int) -> None:
        """The trader's email (D-14.1), written once the effects are done, so
        it can say whether the account ended."""
        async with self._pool.acquire() as conn, conn.transaction():
            contact = await customer_contact(conn, self._s, cif)
            if contact is None:
                return
            notice: Notice = make(*contact, await wording(self._notices))
            await insert_notice(conn, self._s, cif, notice, now, detail)

    # --- reading ---------------------------------------------------------------------

    async def _paid_order(self, conn: Conn, ord_id: str) -> asyncpg.Record:
        s = self._s
        order = await conn.fetchrow(
            "SELECT ord, cif, acc, product_id, price_cents, status, provider, paid_at "
            f"FROM {s}.orders WHERE ord = $1 FOR UPDATE",
            ord_id,
        )
        if order is None:
            raise DisputeRefused("unknown", f"no order {ord_id}")
        paid = order["status"] in PAID or (
            order["status"] == "failed" and order["paid_at"] is not None  # audit M4
        )
        if not paid or order["price_cents"] <= 0:
            raise DisputeRefused("not_paid", "only a paid order can be refunded or charged back")
        return order

    async def room(self, conn: Conn, ord_id: str, price_cents: int) -> Room:
        s = self._s
        row = await conn.fetchrow(
            f"SELECT "
            f"(SELECT coalesce(sum(amount_cents), 0) FROM {s}.refunds "
            f"WHERE ord = $1 AND status = 'approved') AS refunded, "
            f"(SELECT coalesce(sum(amount_cents), 0) FROM {s}.refunds "
            f"WHERE ord = $1 AND status = 'proposed') AS proposed, "
            f"(SELECT coalesce(sum(amount_cents), 0) FROM {s}.chargebacks "
            f"WHERE ord = $1 AND status IN ('open', 'lost')) AS charged, "
            # a payout that refunds the fee, from its request on (a payout
            # denied, cancelled or failed refunds nothing): audit M3
            f"(SELECT coalesce(sum((e.detail -> 'eligibility' ->> 'fee_refund_cents')::bigint), 0) "
            f"FROM {s}.payout_events e JOIN {s}.payouts p USING (po) WHERE p.ord = $1 "
            f"AND p.status NOT IN ('denied', 'cancelled', 'failed') AND e.kind = 'requested') "
            f"AS fee_refunded",
            ord_id,
        )
        assert row is not None
        return Room(
            price_cents,
            int(row["refunded"]),
            int(row["proposed"]),
            int(row["charged"]),
            int(row["fee_refunded"]),
        )

    async def blocks_purchase(self, cif: str) -> bool:
        """Whether the customer has a chargeback open or lost."""
        found = await self._pool.fetchval(
            f"SELECT 1 FROM {self._s}.chargebacks WHERE cif = $1 "
            f"AND status IN ('open', 'lost') LIMIT 1",
            cif,
        )
        return found is not None

    async def refunds(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = await self._pool.fetch(
            f"SELECT r.*, o.cif, o.product_id, o.price_cents FROM {self._s}.refunds r "
            f"JOIN {self._s}.orders o ON o.ord = r.ord ORDER BY r.proposed_at DESC, r.rfd DESC "
            f"LIMIT $1",
            limit,
        )
        return [dict(r) for r in rows]

    async def chargebacks(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = await self._pool.fetch(
            f"SELECT c.*, o.product_id, o.price_cents FROM {self._s}.chargebacks c "
            f"JOIN {self._s}.orders o ON o.ord = c.ord ORDER BY c.recorded_at DESC, c.cbk DESC "
            f"LIMIT $1",
            limit,
        )
        return [dict(r) for r in rows]

    # --- refunds, two people ---------------------------------------------------------

    async def propose_refund(
        self, ord_id: str, amount_cents: int, reason: str, by: str, now: int
    ) -> dict[str, Any]:
        if amount_cents <= 0:
            raise DisputeRefused("invalid", "a refund is more than 0")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            order = await self._paid_order(conn, ord_id)
            if await conn.fetchval(
                f"SELECT 1 FROM {s}.chargebacks WHERE ord = $1 AND status = 'open'", ord_id
            ):
                raise DisputeRefused("disputed", "a chargeback on this order is open")
            room = await self.room(conn, ord_id, int(order["price_cents"]))
            if amount_cents > room.left_cents:
                raise DisputeRefused(
                    "too_much", f"at most {room.left_cents} cents may still be returned"
                )
            number = await conn.fetchval(f"SELECT nextval('{s}.rfd_seq')")
            row = await conn.fetchrow(
                f"INSERT INTO {s}.refunds (rfd, ord, amount_cents, reason, proposed_by, "
                f"proposed_at, status) VALUES ($1, $2, $3, $4, $5, $6, 'proposed') RETURNING *",
                f"RFD{int(number):08d}",
                ord_id,
                amount_cents,
                reason,
                by,
                now,
            )
        assert row is not None
        return dict(row)

    async def decide_refund(
        self, rfd: str, approve: bool, reason: str, by: str, now: int
    ) -> dict[str, Any]:
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(f"SELECT * FROM {s}.refunds WHERE rfd = $1 FOR UPDATE", rfd)
            if row is None:
                raise DisputeRefused("unknown", f"no refund {rfd}")
            if row["status"] != "proposed":
                raise DisputeRefused("decided", "this refund was decided already")
            if row["proposed_by"] == by:
                raise DisputeRefused("same_person", "a refund is decided by someone else")
            order = await self._paid_order(conn, row["ord"])  # locks the order
            if approve:
                # a chargeback may have been recorded since the proposal
                # (a chargeback is not ours to refuse): check again
                if await conn.fetchval(
                    f"SELECT 1 FROM {s}.chargebacks WHERE ord = $1 AND status = 'open'",
                    row["ord"],
                ):
                    raise DisputeRefused("disputed", "a chargeback on this order is open")
                room = await self.room(conn, row["ord"], int(order["price_cents"]))
                if room.left_cents < 0:  # this proposal is among the proposed
                    raise DisputeRefused(
                        "too_much", "approving it would return more than the price paid"
                    )
            status = "approved" if approve else "rejected"
            await conn.execute(
                f"UPDATE {s}.refunds SET status = $2, decided_by = $3, decided_at = $4, "
                f"decision_reason = $5 WHERE rfd = $1",
                rfd,
                status,
                by,
                now,
                reason,
            )
            room = await self.room(conn, row["ord"], int(order["price_cents"]))
            full = approve and room.refunded_cents >= room.price_cents
            if full:  # the effects, recorded with the decision (audit M2)
                await conn.execute(
                    f"UPDATE {s}.refunds SET effects_pending = true WHERE rfd = $1", rfd
                )
        if full:
            await self._finish_now(self.finish_refund(rfd, now), rfd)
        elif approve:
            amount = int(row["amount_cents"])
            await self._email(
                str(order["cif"]),
                lambda email, name, n: refund_notice(email, name, row["ord"], amount, None, n),
                {"rfd": rfd, "ord": row["ord"]},
                now,
            )
        found = await self._pool.fetchrow(f"SELECT * FROM {s}.refunds WHERE rfd = $1", rfd)
        assert found is not None
        return dict(found)

    # --- chargebacks -----------------------------------------------------------------

    async def record_chargeback(
        self,
        ord_id: str,
        amount_cents: int,
        fee_cents: int,
        provider_case: str,
        reason: str,
        received_at: int,
        by: str,
        now: int,
    ) -> dict[str, Any]:
        if amount_cents <= 0 or fee_cents < 0:
            raise DisputeRefused("invalid", "a chargeback is more than 0; its fee 0 or more")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            order = await self._paid_order(conn, ord_id)
            if order["provider"] == COMMISSION:
                # no card or processor paid it, so nothing can be charged
                # back; the books would take cash that never came in (L23)
                raise DisputeRefused(
                    "commission_paid", "this order was paid with commission: no chargeback"
                )
            room = await self.room(conn, ord_id, int(order["price_cents"]))
            # a chargeback is not ours to refuse: only what is left after
            # approved refunds and other chargebacks bounds it
            if amount_cents > room.price_cents - room.refunded_cents - room.charged_back_cents:
                raise DisputeRefused("too_much", "more than the order has left to take back")
            number = await conn.fetchval(f"SELECT nextval('{s}.cbk_seq')")
            cbk = f"CBK{int(number):08d}"
            await conn.execute(
                f"INSERT INTO {s}.chargebacks (cbk, ord, cif, amount_cents, fee_cents, "
                f"provider_case, reason, received_at, recorded_by, recorded_at, status, "
                f"effects_pending) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'open', true)",
                cbk,
                ord_id,
                order["cif"],
                amount_cents,
                fee_cents,
                provider_case,
                reason,
                received_at,
                by,
                now,
            )
        await self._finish_now(self.finish_chargeback(cbk, now), cbk)
        found = await self._pool.fetchrow(f"SELECT * FROM {s}.chargebacks WHERE cbk = $1", cbk)
        assert found is not None
        return dict(found)

    async def decide_chargeback(
        self, cbk: str, outcome: str, reason: str, by: str, now: int
    ) -> dict[str, Any]:
        if outcome not in ("won", "lost"):
            raise DisputeRefused("invalid", "the outcome is won or lost")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"SELECT * FROM {s}.chargebacks WHERE cbk = $1 FOR UPDATE", cbk
            )
            if row is None:
                raise DisputeRefused("unknown", f"no chargeback {cbk}")
            if row["status"] != "open":
                raise DisputeRefused("decided", "this chargeback was decided already")
            if row["recorded_by"] == by:
                raise DisputeRefused("same_person", "the outcome is recorded by someone else")
            found = await conn.fetchrow(
                f"UPDATE {s}.chargebacks SET status = $2, decided_by = $3, decided_at = $4, "
                f"decision_reason = $5 WHERE cbk = $1 RETURNING *",
                cbk,
                outcome,
                by,
                now,
                reason,
            )
        assert found is not None
        return dict(found)

    # --- effects ---------------------------------------------------------------------

    async def _finish_now(self, effects: Awaitable[bool], ref: str) -> None:
        """The effects straight after the record. A failure leaves them
        pending for the background round: the record stands."""
        try:
            await effects
        except Exception:
            log.exception("disputes: effects of %s left pending; retried", ref)

    async def finish_pending(self, now: int) -> list[str]:
        """Finish the effects of every refund and chargeback left pending
        (the API's background round). The ids finished; one that fails stays
        pending for the next round and does not stop the others."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT 'refund' AS kind, rfd AS ref FROM {s}.refunds WHERE effects_pending "
            f"UNION ALL SELECT 'chargeback', cbk FROM {s}.chargebacks WHERE effects_pending "
            f"ORDER BY ref"
        )
        done: list[str] = []
        for row in rows:
            ref = str(row["ref"])
            finish = self.finish_refund if row["kind"] == "refund" else self.finish_chargeback
            try:
                if await finish(ref, now):
                    done.append(ref)
            except Exception:
                log.exception("disputes: effects of %s still pending", ref)
        return done

    async def finish_refund(self, rfd: str, now: int) -> bool:
        """A full refund's effects: every active account of the order ended,
        the commission taken back, then the trader's email. Safe to repeat;
        True when this call finished them."""
        s = self._s
        row = await self._pool.fetchrow(
            f"SELECT r.*, o.acc, o.cif FROM {s}.refunds r JOIN {s}.orders o ON o.ord = r.ord "
            f"WHERE r.rfd = $1",
            rfd,
        )
        if row is None or not row["effects_pending"]:
            return False
        ended = await self._end_order(row["ord"], row["acc"], now)
        if ended is not None:  # kept at once: a later failure must not lose it
            await self._pool.execute(
                f"UPDATE {s}.refunds SET ended_acc = $2 WHERE rfd = $1",
                rfd,
                _joined(row["ended_acc"], ended),
            )
        await self._claw_back(row["ord"], str(row["decided_by"]), f"refunded ({rfd})", now)
        done = await self._pool.fetchrow(
            f"UPDATE {s}.refunds SET effects_pending = false "
            f"WHERE rfd = $1 AND effects_pending RETURNING ended_acc, amount_cents",
            rfd,
        )
        if done is None:  # another round finished it meanwhile
            return False
        amount, ord_id = int(done["amount_cents"]), str(row["ord"])
        ended_acc = done["ended_acc"]
        await self._email(
            str(row["cif"]),
            lambda email, name, n: refund_notice(email, name, ord_id, amount, ended_acc, n),
            {"rfd": rfd, "ord": ord_id},
            now,
        )
        return True

    async def finish_chargeback(self, cbk: str, now: int) -> bool:
        """A chargeback's effects: the fraud alert (once: its case is kept on
        the record), every active account of the order ended, the clawback
        proposed, then the trader's email. Safe to repeat; True when this
        call finished them."""
        s = self._s
        row = await self._pool.fetchrow(
            f"SELECT c.*, o.acc FROM {s}.chargebacks c JOIN {s}.orders o ON o.ord = c.ord "
            f"WHERE c.cbk = $1",
            cbk,
        )
        if row is None or not row["effects_pending"]:
            return False
        ord_id, amount = str(row["ord"]), int(row["amount_cents"])
        if row["cas"] is None and self._alerts is not None:
            cas, _ = await self._alerts.alert(
                row["cif"],
                row["acc"],
                "chargeback",
                "fraud",
                "high",
                {"key": cbk, "cbk": cbk, "ord": ord_id, "amount_cents": amount},
                now,
            )
            await self._pool.execute(
                f"UPDATE {s}.chargebacks SET cas = $2 WHERE cbk = $1", cbk, cas
            )
        ended = await self._end_order(ord_id, row["acc"], now)
        if ended is not None:  # kept at once: a later failure must not lose it
            await self._pool.execute(
                f"UPDATE {s}.chargebacks SET ended_acc = $2 WHERE cbk = $1",
                cbk,
                _joined(row["ended_acc"], ended),
            )
        # the commission is not taken back by the one admin who recorded the
        # chargeback: it is proposed, held, and a second person decides
        # (audit M18, D-15.121)
        await self._propose_claw_back(ord_id, str(row["recorded_by"]), f"charged back ({cbk})", now)
        done = await self._pool.fetchval(
            f"UPDATE {s}.chargebacks SET effects_pending = false "
            f"WHERE cbk = $1 AND effects_pending RETURNING cbk",
            cbk,
        )
        if done is None:
            return False
        await self._email(
            str(row["cif"]),
            lambda email, name, n: chargeback_notice(email, name, ord_id, amount, n),
            {"cbk": cbk, "ord": ord_id},
            now,
        )
        return True

    async def _end_order(self, ord_id: str, first: str | None, now: int) -> str | None:
        """End every active account of the order: the first, and any stage 2
        or funded account opened on it since (audit H3). The ids ended,
        oldest first and comma separated, or None."""
        rows = await self._pool.fetch(
            f"SELECT acc FROM {self._s}.accounts WHERE ord = $1 ORDER BY created_at, acc", ord_id
        )
        accounts = [str(r["acc"]) for r in rows]
        if first is not None and first not in accounts:
            accounts.insert(0, first)
        ended = [acc for acc in accounts if await self._end(acc, now) is not None]
        return ", ".join(ended) or None

    async def returned(self, ord_id: str) -> str | None:
        """Whether the order is refunded in full or charged back
        (customers.returned)."""
        return await order_returned(self._pool, self._s, ord_id)

    async def _end(self, acc: str | None, now: int) -> str | None:
        """End the account if it is active; its id when the engine did."""
        if acc is None or self._gateway is None or self._live is None:
            return None
        view = await self._live.account(acc)
        if view is None or view.get("status") != "active":
            return None
        entry = await self._gateway.publish(ExpireAccount(acc, now))
        outcome = await self._gateway.outcome(entry, self._wait_s)
        if any(e.get("type") == "AccountExpired" for e in outcome.events):
            return acc
        log.warning("disputes: %s not ended: %s", acc, outcome.events)
        return None

    async def _claw_back(self, ord_id: str, by: str, reason: str, now: int) -> None:
        if self._clawbacks is None:
            return
        try:
            await self._clawbacks.claw_back(ord_id, by, reason, now)
        except Exception as exc:  # none accrued, or taken already: nothing to do
            if getattr(exc, "code", None) not in ("unknown", "taken"):
                raise

    async def _propose_claw_back(self, ord_id: str, by: str, reason: str, now: int) -> None:
        if self._clawbacks is None:
            return
        try:
            await self._clawbacks.propose_clawback(ord_id, by, reason, now)
        except Exception as exc:  # none accrued, taken, or a proposal is open already
            if getattr(exc, "code", None) not in ("unknown", "taken", "proposed"):
                raise


def _joined(before: str | None, now_ended: str | None) -> str | None:
    """The accounts ended so far: an earlier, partly failed round's and
    this one's, without repeats."""
    ids = [a for part in (before, now_ended) if part for a in part.split(", ")]
    return ", ".join(dict.fromkeys(ids)) or None
