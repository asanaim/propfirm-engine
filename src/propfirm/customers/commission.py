"""Partner commission used: spent on a challenge or cashed out in USDT
(D-15.59; owner, 12 Dec 2026: commission held in dollars with no expiry, as
FTMO, cashed out in USDT or spent on a challenge).

What a partner may use (`usable_of`) is the commission available on their
statement (past its holdback and not taken back, D-15.53) less what they
used already:

- spent: the whole price of each order paid with commission, less any
  refund approved on that order, which comes back as commission;
- cashed out: each cash out not denied or cancelled.

A clawback after a use can leave the usable amount below zero; nothing more
can be used until new commission covers it. The firm owes what is usable
(liability: commissions payable), so nothing here creates money.

Spend (`spend`, policy `[referrals] spend`): the partner pays the whole
price of one order with commission. The order is placed with the provider
`commission`, needs no invoice and is paid at once; a part payment at the
crypto checkout is not offered. Orders paid with commission earn no
referral commission for anyone (no new money came in).

Cash out (CCO00000001, policy `[referrals] cashout`, off until the USDT
payout provider is set up), from request to money sent:
1. requested by the partner: at least `cashout_min_cents` and at most what
   is usable; an approved identity check on record (Tier 2, as for funded
   traders); a clear sanctions screening (screened once now if none is on
   record; a hit blocks the customer, as at a first purchase); the payout
   wallet past its cooling-off period. One cash out in progress at a time;
2. decided by two members of staff (rule AC00): the first proposes, a
   second who agrees carries it out (approved or denied), one who
   disagrees rejects the proposal; never on the employee's own customer
   record. The partner may cancel it until it is decided;
3. approved: the payout provider sends USDT to the wallet (idempotent on
   the CCO id) while cash out is on; its confirmation marks it paid.

Every step is an append-only event; the status is read from the events.

While a partner's commission is stopped (D-15.62, `customers.partners`)
nothing is spent or cashed out: a spend and a cash out request are refused,
a cash out is not approved (it may still be denied or cancelled) and an
approved one is not sent until the commission is resumed.

The same holds while the partner has a case not closed (D-15.113), as an
open case holds payouts: a self-referral alert, or any other, keeps the
commission where it is until staff close the case.
"""

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg

from propfirm.customers import four_eyes
from propfirm.customers.four_eyes import Proposal, SameProposer, open_proposal
from propfirm.customers.notifications import usd
from propfirm.customers.partners import is_stopped
from propfirm.customers.providers import PayoutOrder, PayoutProvider, Screener
from propfirm.customers.referrals import proposed_sql, statement_of
from propfirm.pgschema import Conn
from propfirm.policy import PolicySource

log = logging.getLogger(__name__)

PROVIDER = "commission"  # the provider of an order paid with commission
CURRENCY = "USDT"
SEND_RETRY_MS = 60_000  # a failed send is tried again after this
_LOCK_CLASS = 0x636F6D6D  # "comm": one partner's uses, one at a time

CASHOUT_KINDS = (
    "requested",
    "proposed",
    "proposal_rejected",
    "approved",
    "denied",
    "cancelled",
    "sent",
    "send_failed",
    "paid",
)
ENDED = ("denied", "cancelled")  # a cash out that uses nothing
IN_PROGRESS = ("requested", "approved", "sent")


async def under_review(conn: Conn | asyncpg.Pool, s: str, cif: str) -> bool:
    """Whether the customer has a case not closed (D-15.113)."""
    found = await conn.fetchval(
        f"SELECT 1 FROM {s}.cases WHERE cif = $1 AND status <> 'closed' LIMIT 1", cif
    )
    return found is not None


class CommissionRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class CashoutEvent:
    cco: str
    kind: str
    ts: int
    detail: dict[str, Any]


def cashout_status(kinds: Iterable[str]) -> str:
    """The status a cash out's events lead to; ValueError for a history
    no valid cash out has."""
    status: str | None = None
    for kind in kinds:
        if kind == "requested":
            if status is not None:
                raise ValueError("requested twice")
            status = kind
        elif kind in ("proposed", "proposal_rejected", "approved", "denied", "cancelled"):
            if status != "requested":
                raise ValueError(f"{kind} after {status}")
            if kind in ("approved", "denied", "cancelled"):
                status = kind
        elif kind == "send_failed":
            if status != "approved":
                raise ValueError(f"send_failed after {status}")
        elif kind == "sent":
            if status != "approved":
                raise ValueError(f"sent after {status}")
            status = kind
        elif kind == "paid":
            if status != "sent":
                raise ValueError(f"paid after {status}")
            status = kind
        else:
            raise ValueError(f"unknown event {kind!r}")
    if status is None:
        raise ValueError("no request")
    return status


def usable_of(available_cents: int, spent_cents: int, cashed_cents: int) -> int:
    """What a partner may use now: available less spent less cashed out
    (below zero after a clawback that came after a use)."""
    return available_cents - spent_cents - cashed_cents


@dataclass(frozen=True, slots=True)
class Usable:
    available_cents: int  # on the statement: past the holdback, not taken back
    spent_cents: int  # paid for challenges, less refunds returned as commission
    cashed_cents: int  # cash outs not denied or cancelled
    usable_cents: int
    stopped: bool = False  # the partner's commission is stopped (D-15.62)
    held: bool = False  # the partner has a case not closed (D-15.113)


class Identity(Protocol):
    async def approved_case(self, cif: str) -> object | None: ...


class Wallets(Protocol):
    async def wallet(self, cif: str) -> Any: ...

    async def wallet_by_id(self, wal: str) -> Any: ...


class Customers(Protocol):
    async def cif(self, cif: str) -> Any: ...

    async def screened_clear(self, cif: str) -> bool: ...

    async def record_screening(
        self, cif: str, provider: str, result: str, ts: int, detail: dict[str, Any]
    ) -> None: ...

    async def block(self, cif: str, subject: str, ts: int, detail: dict[str, Any]) -> None: ...


def _returned_sql(s: str) -> str:
    """What came back to the commission of spend `p`: approved refunds of the
    order, and fee refunds credited with a debited payout (audit L5)."""
    return (
        f"coalesce((SELECT sum(r.amount_cents) FROM {s}.refunds r "
        f"WHERE r.ord = p.ord AND r.status = 'approved'), 0) + "
        f"coalesce((SELECT sum((e.detail -> 'eligibility' ->> 'commission_refund_cents')::bigint) "
        f"FROM {s}.payouts q JOIN {s}.payout_events e ON e.po = q.po AND e.kind = 'requested' "
        f"WHERE q.ord = p.ord AND q.debited_at IS NOT NULL), 0)"
    )


class Commission:
    def __init__(
        self,
        pool: asyncpg.Pool,
        schema: str,
        policy: PolicySource,
        customers: Customers,
        wallets: Wallets,
        provider: PayoutProvider,
        screener: Screener | None,
        identity: Identity | None = None,
    ) -> None:
        """`identity`: approved identity checks (Tier 2); None: no cash out
        is ever allowed (no check can be on record). `screener`: None when
        no screening provider is set up; a partner not yet screened clear
        then cannot cash out."""
        self._pool = pool
        self._s = schema
        self._policy = policy
        self._customers = customers
        self._wallets = wallets
        self._provider = provider
        self._screener = screener
        self._identity = identity

    # --- what may be used ---------------------------------------------------------------

    async def _lock(self, conn: Conn, cif: str) -> None:
        await conn.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", _LOCK_CLASS, cif)

    async def _usable(self, conn: Conn, cif: str, now: int) -> Usable:
        s = self._s
        entries = await conn.fetch(
            f"SELECT ord, kind, amount_cents, available_at, ts, {proposed_sql(s)} "
            f"FROM {s}.referral_entries e WHERE referrer_cif = $1",
            cif,
        )
        available = statement_of([dict(e) for e in entries], now).available_cents
        spent = int(
            await conn.fetchval(
                f"SELECT coalesce(sum(p.amount_cents - ({_returned_sql(s)})), 0) "
                f"FROM {s}.commission_spends p WHERE p.cif = $1",
                cif,
            )
        )
        cashed = int(
            await conn.fetchval(
                f"SELECT coalesce(sum(c.amount_cents), 0) FROM {s}.commission_cashouts c "
                f"WHERE c.cif = $1 AND NOT EXISTS (SELECT 1 FROM {s}.commission_cashout_events e "
                f"WHERE e.cco = c.cco AND e.kind = ANY($2::text[]))",
                cif,
                list(ENDED),
            )
        )
        stopped = await is_stopped(conn, s, cif)
        held = await under_review(conn, s, cif)
        return Usable(available, spent, cashed, usable_of(available, spent, cashed), stopped, held)

    async def _not_stopped(
        self, conn: Conn, cif: str, message: str = "your commission is stopped; contact support"
    ) -> None:
        if await is_stopped(conn, self._s, cif):
            raise CommissionRefused("stopped", message)
        if await under_review(conn, self._s, cif):
            raise CommissionRefused(
                "held", "the commission is held while a case is open; contact support"
            )

    async def usable(self, cif: str, now: int) -> Usable:
        async with self._pool.acquire() as conn:
            return await self._usable(conn, cif, now)

    # --- spend on a challenge -----------------------------------------------------------

    async def spend(self, cif: str, ord_id: str, amount_cents: int, now: int) -> None:
        """Pay the whole of `amount_cents` of order `ord_id` with `cif`'s
        commission; CommissionRefused when spending is off or not enough is
        usable. Once per order."""
        policy = (await self._policy.current()).referrals
        if not (policy.on and policy.spend):
            raise CommissionRefused("spend_off", "commission cannot be spent on a challenge")
        if amount_cents <= 0:
            raise CommissionRefused("nothing_to_pay", "this order has nothing to pay")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await self._lock(conn, cif)
            await self._not_stopped(conn, cif)
            got = await self._usable(conn, cif, now)
            if got.usable_cents < amount_cents:
                raise CommissionRefused(
                    "not_enough",
                    f"your usable commission ({usd(got.usable_cents)}) does not cover this price",
                )
            await conn.execute(
                f"INSERT INTO {s}.commission_spends (ord, cif, amount_cents, ts) "
                f"VALUES ($1, $2, $3, $4)",
                ord_id,
                cif,
                amount_cents,
                now,
            )

    async def spends(self, cif: str) -> list[dict[str, Any]]:
        """The partner's orders paid with commission, newest first, each with
        what an approved refund returned."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT p.ord, p.amount_cents, p.ts, ({_returned_sql(s)})::bigint "
            f"AS returned_cents FROM {s}.commission_spends p WHERE p.cif = $1 "
            f"ORDER BY p.ts DESC, p.ord DESC",
            cif,
        )
        return [dict(r) for r in rows]

    # --- cash out -----------------------------------------------------------------------

    async def request_cashout(
        self, cif: str, subject: str, amount_cents: int, now: int
    ) -> dict[str, Any]:
        """Ask for `amount_cents` of usable commission in USDT (see the module
        text for what is checked)."""
        policy = await self._policy.current()
        referrals = policy.referrals
        if not (referrals.on and referrals.cashout):
            raise CommissionRefused("cashout_off", "commission cash out is not open yet")
        if amount_cents < referrals.cashout_min_cents:
            raise CommissionRefused(
                "below_minimum",
                f"the least you can cash out is {usd(referrals.cashout_min_cents)}",
            )
        customer = await self._customers.cif(cif)
        if customer is None or customer.status != "registered":
            raise CommissionRefused("blocked", "this customer cannot cash out")
        if self._identity is None or await self._identity.approved_case(cif) is None:
            raise CommissionRefused(
                "identity_required", "verify your identity before your first cash out"
            )
        if not await self._customers.screened_clear(cif):
            if self._screener is None:
                raise CommissionRefused(
                    "screening_unavailable", "commission cash out is not open yet"
                )
            screening = await self._screener.screen(
                customer.full_name, customer.date_of_birth.isoformat(), customer.residence_country
            )
            await self._customers.record_screening(
                cif, screening.provider, screening.result, now, screening.detail
            )
            if screening.result != "clear":
                await self._customers.block(
                    cif, customer.subject, now, {"reason": "screening_hit", "at": "cashout"}
                )
                raise CommissionRefused("screening", "this customer cannot cash out")
        wallet = await self._wallets.wallet(cif)
        if wallet is None:
            raise CommissionRefused("no_wallet", "add a payout wallet first")
        usable_at = wallet.added_at + policy.payouts.wallet_cooling_off_hours * 3_600_000
        if now < usable_at:
            raise CommissionRefused(
                "wallet_cooling_off",
                f"a new payout wallet is used {policy.payouts.wallet_cooling_off_hours} hours "
                f"after it was added",
            )
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await self._lock(conn, cif)
            if await conn.fetchval(
                f"SELECT 1 FROM {s}.commission_cashouts c WHERE c.cif = $1 AND NOT EXISTS "
                f"(SELECT 1 FROM {s}.commission_cashout_events e WHERE e.cco = c.cco "
                f"AND e.kind IN ('denied', 'cancelled', 'paid'))",
                cif,
            ):
                raise CommissionRefused("pending", "a cash out is already in progress")
            await self._not_stopped(conn, cif)
            got = await self._usable(conn, cif, now)
            if amount_cents > got.usable_cents:
                raise CommissionRefused(
                    "not_enough",
                    f"you can cash out at most {usd(max(got.usable_cents, 0))}",
                )
            number = await conn.fetchval(f"SELECT nextval('{s}.cco_seq')")
            cco = f"CCO{number:08d}"
            await conn.execute(
                f"INSERT INTO {s}.commission_cashouts (cco, cif, wal, amount_cents, "
                f"requested_at) VALUES ($1, $2, $3, $4, $5)",
                cco,
                cif,
                wallet.wal,
                amount_cents,
                now,
            )
            await self._append(conn, cco, "requested", now, {"by": subject})
            return await self._view(conn, cco)

    async def cancel(self, cco: str, cif: str, subject: str, now: int) -> dict[str, Any]:
        """The partner withdraws their request before it is decided."""
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, cco)
            if row["cif"] != cif:
                raise CommissionRefused("unknown", f"no cash out {cco}")
            await self._step(conn, cco, "cancelled", now, {"by": subject})
            return await self._view(conn, cco)

    async def decide(
        self, cco: str, approve: bool, staff: str, email: str | None, reason: str, now: int
    ) -> dict[str, Any]:
        """One member of staff proposes, a second who agrees carries it out
        (rule AC00); never on the employee's own customer record."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._locked(conn, cco)
            own = await conn.fetchval(f"SELECT cif FROM {s}.cif WHERE subject = $1", staff)
            if own == row["cif"]:
                raise CommissionRefused("own_cashout", "nobody decides their own cash out")
            events = await self._events(conn, cco)
            if cashout_status(e.kind for e in events) != "requested":
                raise CommissionRefused("not_allowed", f"{cco} is decided already")
            if approve:
                await self._not_stopped(conn, row["cif"], "this partner's commission is stopped")
            try:
                kind, detail = four_eyes.next_event(
                    open_proposal(events), approve, staff, email, reason
                )
            except SameProposer as exc:
                raise CommissionRefused("same_person", str(exc)) from exc
            await self._step(conn, cco, kind, now, detail)
            return await self._view(conn, cco)

    # --- sending ------------------------------------------------------------------------

    async def advance(self, now: int) -> None:
        """Send approved cash outs and confirm sent ones, while cash out is on
        (each failure is logged and tried again next round)."""
        referrals = (await self._policy.current()).referrals
        if not (referrals.on and referrals.cashout):
            return
        for found in await self.cashouts(statuses=("approved", "sent")):
            try:
                if found["status"] == "approved":
                    if await is_stopped(self._pool, self._s, found["cif"]):
                        continue  # sent once the commission is resumed (D-15.62)
                    if await under_review(self._pool, self._s, found["cif"]):
                        continue  # sent once the case is closed (D-15.113)
                    await self._send(found, now)
                else:
                    await self._confirm(found, now)
            except Exception:
                log.exception("commission cash out %s failed to advance", found["cco"])

    async def _send(self, cashout: dict[str, Any], now: int) -> None:
        last = next((e for e in reversed(cashout["history"]) if e["kind"] == "send_failed"), None)
        if last is not None and now < last["ts"] + SEND_RETRY_MS:
            return
        wallet = await self._wallets.wallet_by_id(cashout["wal"])
        order = PayoutOrder(
            cashout["cco"],
            None,
            {"network": wallet.network, "address": wallet.address},
            cashout["amount_cents"],
            CURRENCY,
        )
        try:
            ref = await self._provider.send(order)
        except Exception as exc:
            log.warning("commission cash out %s: sending failed: %s", cashout["cco"], exc)
            await self.append(cashout["cco"], "send_failed", now, {"error": type(exc).__name__})
            return
        detail = {"ref": ref, "provider": self._provider.name, "amount_cents": order.amount_cents}
        await self.append(cashout["cco"], "sent", now, detail)

    async def _confirm(self, cashout: dict[str, Any], now: int) -> None:
        sent = next(e for e in reversed(cashout["history"]) if e["kind"] == "sent")
        found = await self._provider.status(str(sent["detail"]["ref"]))
        if found.status == "paid":
            await self.append(cashout["cco"], "paid", now, found.detail)

    # --- records ------------------------------------------------------------------------

    async def append(self, cco: str, kind: str, now: int, detail: dict[str, Any]) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await self._locked(conn, cco)
            await self._step(conn, cco, kind, now, detail)

    async def _step(
        self, conn: Conn, cco: str, kind: str, now: int, detail: dict[str, Any]
    ) -> None:
        """Record `kind` when the history allows it, else CommissionRefused."""
        events = await self._events(conn, cco)
        try:
            cashout_status([*(e.kind for e in events), kind])
        except ValueError as exc:
            raise CommissionRefused("not_allowed", f"{cco}: {exc}") from exc
        await self._append(conn, cco, kind, now, detail)

    async def _append(
        self, conn: Conn, cco: str, kind: str, now: int, detail: dict[str, Any]
    ) -> None:
        assert kind in CASHOUT_KINDS
        await conn.execute(
            f"INSERT INTO {self._s}.commission_cashout_events (cco, kind, ts, detail) "
            f"VALUES ($1, $2, $3, $4::jsonb)",
            cco,
            kind,
            now,
            json.dumps(detail, sort_keys=True),
        )

    async def _locked(self, conn: Conn, cco: str) -> asyncpg.Record:
        row = await conn.fetchrow(
            f"SELECT * FROM {self._s}.commission_cashouts WHERE cco = $1 FOR UPDATE", cco
        )
        if row is None:
            raise CommissionRefused("unknown", f"no cash out {cco}")
        return row

    async def _events(self, conn: Conn, cco: str) -> list[CashoutEvent]:
        rows = await conn.fetch(
            f"SELECT kind, ts, detail::text AS detail FROM {self._s}.commission_cashout_events "
            f"WHERE cco = $1 ORDER BY id",
            cco,
        )
        return [CashoutEvent(cco, r["kind"], r["ts"], json.loads(r["detail"])) for r in rows]

    async def _view(self, conn: Conn, cco: str) -> dict[str, Any]:
        row = await conn.fetchrow(
            f"SELECT * FROM {self._s}.commission_cashouts WHERE cco = $1", cco
        )
        assert row is not None
        return _view(dict(row), await self._events(conn, cco))

    async def cashouts(
        self,
        cif: str | None = None,
        statuses: tuple[str, ...] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Cash outs, newest first: one partner's, or everyone's; with
        `statuses`, only those."""
        s = self._s
        # only open cash outs asked for: those with no final event are read
        only_open = statuses is not None and not set(statuses) & {*ENDED, "paid"}
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM {s}.commission_cashouts c WHERE ($1::text IS NULL OR cif = $1) "
                f"AND (NOT $2::boolean OR NOT EXISTS (SELECT 1 FROM "
                f"{s}.commission_cashout_events e WHERE e.cco = c.cco "
                f"AND e.kind IN ('denied', 'cancelled', 'paid'))) "
                f"ORDER BY requested_at DESC, cco DESC",
                cif,
                only_open,
            )
            out = []
            for row in rows:
                view = _view(dict(row), await self._events(conn, row["cco"]))
                if statuses is None or view["status"] in statuses:
                    out.append(view)
                if len(out) >= limit:
                    break
            return out


def _view(row: dict[str, Any], events: list[CashoutEvent]) -> dict[str, Any]:
    proposal: Proposal | None = open_proposal(events)
    return {
        "cco": row["cco"],
        "cif": row["cif"],
        "wal": row["wal"],
        "amount_cents": row["amount_cents"],
        "requested_at": row["requested_at"],
        "status": cashout_status(e.kind for e in events),
        "proposal": four_eyes.proposal_json(proposal),
        "history": [{"kind": e.kind, "ts": e.ts, "detail": e.detail} for e in events],
    }
