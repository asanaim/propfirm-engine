"""Referral ledger (D-14.15).

- Each trader has one code (8 letters and digits), made on first request.
- A new customer may enter a code once, at registration; the attribution
  never changes. Refused: an unknown code, the customer's own, a referrer
  not in good standing, and anyone resident in a refused country (C8).
- Commission: `commission` of the price the referred customer paid for
  their first paid account (not a free trial; repeat accounts earn none,
  CONFIRMED), rounded down to the cent, accrued once per referred customer
  and available after the holdback. The ledger is append-only: a
  clawback is a new negative entry linked to the same order, made when a
  second person approves the proposal (audit pass 3, D03: one proposes,
  another decides).
- Using commission (cash out in USDT, or paying for a challenge) is in
  `customers.commission` (D-15.59). An order paid with commission earns
  no commission for anyone.
- The partner area (D-15.53) reads `statement_of`: each entry with its
  state, and the totals the trader is shown.
- A partner whose commission is stopped (D-15.62, `customers.partners`)
  accrues nothing; a referred customer whose first paid order was paid
  while the partner was stopped never earns.
"""

import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import asyncpg

from propfirm.customers.partners import events_by_partner, stop_state, stopped_at
from propfirm.pgschema import Conn
from propfirm.policy import PolicySource

DAY_MS = 86_400_000
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I  # pragma: allowlist secret


class ReferralRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Balance:
    accrued_cents: int  # earned less taken back
    available_cents: int  # earned, past the holdback and not taken back
    referred: int  # customers attributed


@dataclass(frozen=True, slots=True)
class Statement:
    """A referrer's commission statement (D-15.53), every amount in cents.

    `earned` is every accrual; `taken_back` every clawback, as a positive
    amount; `held` and `available` split what is earned and not taken back
    by whether its holdback has ended. So earned = taken_back + held +
    available, and `net` = earned - taken_back.
    """

    bought: int  # referred customers whose first paid account earned
    earned_cents: int
    taken_back_cents: int
    held_cents: int
    available_cents: int
    lines: tuple[dict[str, Any], ...]  # the entries, newest first, each with `status`

    @property
    def net_cents(self) -> int:
        return self.earned_cents - self.taken_back_cents


def statement_of(entries: Iterable[Mapping[str, Any]], now: int) -> Statement:
    """The statement of one referrer's ledger entries (any order) at `now`.

    An accrual is `taken_back` once a clawback on its order exists, else
    `held` while a clawback of it is proposed and not decided (`proposed`,
    audit M18, D-15.121) or until its `available_at`, then `available`. A clawback is always
    `taken_back`. A clawback takes back the whole accrual, whether or not
    its holdback had ended, so nothing taken back is ever counted as
    available (the earlier balance did, while the accrual was held)."""
    rows = sorted(entries, key=lambda e: (e["ts"], e["kind"] == "clawback"), reverse=True)
    clawed = {e["ord"] for e in rows if e["kind"] == "clawback"}
    earned = taken = held = available = bought = 0
    lines: list[dict[str, Any]] = []
    for e in rows:
        amount = int(e["amount_cents"])
        if e["kind"] == "clawback":
            taken -= amount  # stored negative
            status = "taken_back"
        else:
            earned += amount
            bought += 1
            if e["ord"] in clawed:
                status = "taken_back"
            elif e.get("proposed") or e["available_at"] > now:
                held += amount
                status = "held"
            else:
                available += amount
                status = "available"
        lines.append(
            {
                "ord": e["ord"],
                "kind": e["kind"],
                "amount_cents": amount,
                "available_at": e["available_at"],
                "ts": e["ts"],
                "status": status,
            }
        )
    return Statement(bought, earned, taken, held, available, tuple(lines))


def proposed_sql(schema: str) -> str:
    """The `proposed` column of `statement_of`: a referral_entries row `e`
    whose clawback is proposed and not decided (held meanwhile, D-15.121)."""
    return (
        f"EXISTS (SELECT 1 FROM {schema}.referral_clawbacks c WHERE c.ord = e.ord "
        f"AND NOT EXISTS (SELECT 1 FROM {schema}.referral_clawback_decisions d "
        f"WHERE d.id = c.id)) AS proposed"
    )


class Referrals:
    def __init__(self, pool: asyncpg.Pool, schema: str, policy: PolicySource) -> None:
        self._pool = pool
        self._s = schema
        self._policy = policy
        self._last = -1

    # --- codes and attribution -------------------------------------------------------------

    async def code_for(self, cif: str, now: int) -> str:
        """The trader's referral code, made on first request."""
        s = self._s
        found = await self._pool.fetchval(
            f"SELECT code FROM {s}.referral_codes WHERE cif = $1", cif
        )
        if found is not None:
            return str(found)
        for _ in range(5):  # a clash among 32**8 codes is rare; retry
            code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
            made = await self._pool.fetchval(
                f"INSERT INTO {s}.referral_codes (cif, code, created_at) VALUES ($1, $2, $3) "
                f"ON CONFLICT DO NOTHING RETURNING code",
                cif,
                code,
                now,
            )
            if made is not None:
                return str(made)
            again = await self._pool.fetchval(
                f"SELECT code FROM {s}.referral_codes WHERE cif = $1", cif
            )
            if again is not None:  # made by a concurrent request
                return str(again)
        raise RuntimeError("no free referral code")

    async def attribute(self, cif: str, code: str, now: int) -> str:
        """Record that `code`'s owner referred `cif` (once); return the
        referrer's CIF. ReferralRefused otherwise."""
        policy = (await self._policy.current()).referrals
        if not policy.on:
            raise ReferralRefused("off", "referrals are off")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            referrer = await conn.fetchrow(
                f"SELECT c.cif, c.status, c.residence_country FROM {s}.referral_codes r "
                f"JOIN {s}.cif c ON c.cif = r.cif WHERE r.code = $1",
                code.upper(),
            )
            if referrer is None:
                raise ReferralRefused("unknown_code", "this referral code is not valid")
            if referrer["cif"] == cif:
                raise ReferralRefused("own_code", "a trader cannot refer themselves")
            if referrer["status"] != "registered":
                raise ReferralRefused("unknown_code", "this referral code is not valid")
            referred = await conn.fetchrow(
                f"SELECT residence_country FROM {s}.cif WHERE cif = $1", cif
            )
            countries = policy.refused_countries
            if (
                referred is None
                or {
                    referrer["residence_country"],
                    referred["residence_country"],
                }
                & countries
            ):
                raise ReferralRefused("country", "referrals are not offered in this country")
            done = await conn.fetchval(
                f"INSERT INTO {s}.referrals (cif, referrer_cif, code, created_at) "
                f"VALUES ($1, $2, $3, $4) ON CONFLICT (cif) DO NOTHING RETURNING referrer_cif",
                cif,
                referrer["cif"],
                code.upper(),
                now,
            )
            if done is None:
                raise ReferralRefused("already_referred", "this customer was referred already")
            return str(done)

    # --- the ledger ------------------------------------------------------------------------

    async def accrue(self, now: int, every_ms: int = 60_000) -> int:
        """Accrue commission on each referred customer's first paid account
        (provisioned, not a free trial) not yet in the ledger; return how
        many entries were made. Idempotent: one accrual per order. Runs at
        most once per `every_ms` (the lifecycle loop ticks every second)."""
        if self._last >= 0 and now - self._last < every_ms:
            return 0
        self._last = now
        policy = (await self._policy.current()).referrals
        if not policy.on:
            return 0
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT DISTINCT ON (o.cif) o.ord, o.cif, o.price_cents, o.paid_at, r.referrer_cif, "
            f"(EXISTS (SELECT 1 FROM {s}.chargebacks c WHERE c.ord = o.ord) OR EXISTS "
            f"(SELECT 1 FROM {s}.refunds f WHERE f.ord = o.ord AND f.status = 'approved')) "
            f"AS disputed "
            f"FROM {s}.orders o JOIN {s}.referrals r ON r.cif = o.cif "
            f"WHERE o.status IN ('paid', 'provisioned') AND o.rsv_id NOT LIKE '%-trial' "
            # an order paid with commission brought no new money (D-15.59)
            f"AND o.provider <> 'commission' "
            f"AND NOT EXISTS (SELECT 1 FROM {s}.referral_entries e "
            f"WHERE e.referred_cif = o.cif AND e.kind = 'accrued') "
            # an affiliate whose cohort is alarmed accrues nothing until it is
            # cleared; the orders left out accrue then (D-14.33)
            f"AND NOT EXISTS (SELECT 1 FROM {s}.cohort_alarms al WHERE al.kind = 'affiliate' "
            f"AND al.key LIKE r.referrer_cif || ':%' AND NOT EXISTS "
            f"(SELECT 1 FROM {s}.cohort_clears c WHERE c.alarm = al.id)) "
            f"ORDER BY o.cif, o.created_at, o.ord"
        )
        made = 0
        share = policy.commission
        # a partner whose commission is stopped accrues nothing; an order paid
        # while they were stopped never earns (D-15.62)
        switches = await events_by_partner(self._pool, s, [r["referrer_cif"] for r in rows])
        for row in rows:
            if row["disputed"]:
                continue  # refunded or charged back before it accrued (D-14.22)
            amount = row["price_cents"] * share.numerator // share.denominator
            if amount <= 0:
                continue  # nothing paid: no commission
            paid_at = row["paid_at"] if row["paid_at"] is not None else now
            switch = switches.get(row["referrer_cif"], [])
            if stop_state(switch).stopped or stopped_at(switch, paid_at):
                continue
            done = await self._pool.fetchval(
                f"INSERT INTO {s}.referral_entries (referrer_cif, referred_cif, ord, kind, "
                f"amount_cents, available_at, ts) VALUES ($1, $2, $3, 'accrued', $4, $5, $6) "
                f"ON CONFLICT (ord, kind) DO NOTHING RETURNING id",
                row["referrer_cif"],
                row["cif"],
                row["ord"],
                amount,
                paid_at + policy.holdback_days * DAY_MS,
                now,
            )
            made += done is not None
        return made

    async def claw_back(self, ord_id: str, by: str, reason: str, now: int) -> dict[str, Any]:
        """Take back the commission on `ord_id` at once: only as the effect of
        an approved full refund (two people). A recorded chargeback, or a
        clawback a member of staff asks for, is proposed instead
        (`propose_clawback`, audit M18, D-15.121). ReferralRefused if there
        is none or it was taken; an open proposal is then decided as taken."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            accrued = await conn.fetchrow(
                f"SELECT * FROM {s}.referral_entries WHERE ord = $1 AND kind = 'accrued' "
                f"FOR UPDATE",
                ord_id,
            )
            if accrued is None:
                raise ReferralRefused("unknown", "no commission on this order")
            row = await conn.fetchrow(
                f"INSERT INTO {s}.referral_entries (referrer_cif, referred_cif, ord, kind, "
                f"amount_cents, available_at, by_login, reason, ts) "
                f"VALUES ($1, $2, $3, 'clawback', $4, $5, $6, $7, $8) "
                f"ON CONFLICT (ord, kind) DO NOTHING RETURNING *",
                accrued["referrer_cif"],
                accrued["referred_cif"],
                ord_id,
                -accrued["amount_cents"],
                now,
                by,
                reason,
                now,
            )
            if row is None:
                raise ReferralRefused("taken", "the commission was taken back already")
            return dict(row)

    async def propose_clawback(self, ord_id: str, by: str, reason: str, now: int) -> dict[str, Any]:
        """Propose taking back the commission on `ord_id` (a chargeback, fraud,
        a staff finding); the commission is held meanwhile, and nothing is
        taken until a second person approves (`decide`, audit pass 3, D03).
        ReferralRefused if there is none, it was taken, or a proposal is
        open."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await self._clawable(conn, ord_id)
            row = await conn.fetchrow(
                f"INSERT INTO {s}.referral_clawbacks (ord, proposed_by, reason, proposed_at) "
                f"VALUES ($1, $2, $3, $4) RETURNING *",
                ord_id,
                by,
                reason,
                now,
            )
            assert row is not None
            return {**dict(row), "status": "proposed"}

    async def _clawable(self, conn: Conn, ord_id: str) -> asyncpg.Record:
        """The accrued entry (locked); refused if taken or a proposal is open."""
        s = self._s
        accrued = await conn.fetchrow(
            f"SELECT * FROM {s}.referral_entries WHERE ord = $1 AND kind = 'accrued' FOR UPDATE",
            ord_id,
        )
        if accrued is None:
            raise ReferralRefused("unknown", "no commission on this order")
        if await conn.fetchval(
            f"SELECT 1 FROM {s}.referral_entries WHERE ord = $1 AND kind = 'clawback'", ord_id
        ):
            raise ReferralRefused("taken", "the commission was taken back already")
        if await conn.fetchval(
            f"SELECT 1 FROM {s}.referral_clawbacks c WHERE c.ord = $1 AND NOT EXISTS "
            f"(SELECT 1 FROM {s}.referral_clawback_decisions d WHERE d.id = c.id)",
            ord_id,
        ):
            raise ReferralRefused("proposed", "a clawback of this commission awaits a decision")
        return accrued

    async def decide(
        self, ord_id: str, approve: bool, by: str, reason: str, now: int
    ) -> dict[str, Any]:
        """A second person decides the open proposal on `ord_id`: approved,
        the negative entry is made (by the approver, with the proposal's
        reason); rejected, nothing is taken."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            accrued = await conn.fetchrow(
                f"SELECT * FROM {s}.referral_entries WHERE ord = $1 AND kind = 'accrued' "
                f"FOR UPDATE",
                ord_id,
            )
            proposal = await conn.fetchrow(
                f"SELECT c.* FROM {s}.referral_clawbacks c WHERE c.ord = $1 AND NOT EXISTS "
                f"(SELECT 1 FROM {s}.referral_clawback_decisions d WHERE d.id = c.id)",
                ord_id,
            )
            if accrued is None or proposal is None:
                raise ReferralRefused("unknown", "no clawback proposed on this order")
            if proposal["proposed_by"] == by:
                raise ReferralRefused(
                    "same_person", "a second person decides, not who proposed the clawback"
                )
            await conn.execute(
                f"INSERT INTO {s}.referral_clawback_decisions (id, approved, decided_by, "
                f"reason, decided_at) VALUES ($1, $2, $3, $4, $5)",
                proposal["id"],
                approve,
                by,
                reason,
                now,
            )
            decided: dict[str, Any] = {
                "id": proposal["id"],
                "ord": ord_id,
                "proposed_by": proposal["proposed_by"],
                "status": "approved" if approve else "rejected",
                "decided_by": by,
            }
            if not approve:
                return decided
            row = await conn.fetchrow(
                f"INSERT INTO {s}.referral_entries (referrer_cif, referred_cif, ord, kind, "
                f"amount_cents, available_at, by_login, reason, ts) "
                f"VALUES ($1, $2, $3, 'clawback', $4, $5, $6, $7, $8) "
                f"ON CONFLICT (ord, kind) DO NOTHING RETURNING *",
                accrued["referrer_cif"],
                accrued["referred_cif"],
                ord_id,
                -accrued["amount_cents"],
                now,
                by,
                proposal["reason"],
                now,
            )
            if row is None:
                raise ReferralRefused("taken", "the commission was taken back already")
            return {**decided, "entry": dict(row)}

    async def proposals(self) -> list[dict[str, Any]]:
        """Clawbacks proposed, not yet decided and not taken since (an approved full
        refund takes at once), oldest first."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT c.*, e.amount_cents, e.referrer_cif FROM {s}.referral_clawbacks c "
            f"JOIN {s}.referral_entries e ON e.ord = c.ord AND e.kind = 'accrued' "
            f"WHERE NOT EXISTS (SELECT 1 FROM {s}.referral_clawback_decisions d "
            f"WHERE d.id = c.id) AND NOT EXISTS (SELECT 1 FROM {s}.referral_entries t "
            f"WHERE t.ord = c.ord AND t.kind = 'clawback') ORDER BY c.id"
        )
        return [dict(r) for r in rows]

    async def balance(self, cif: str, now: int) -> Balance:
        """What `cif` has earned less what was taken back, and what of it is
        past its holdback (read through `statement`, D-15.53)."""
        got = statement_of(await self._all_entries(cif), now)
        return Balance(got.net_cents, got.available_cents, await self.referred(cif))

    async def referred(self, cif: str) -> int:
        """How many customers `cif` referred (attributed at registration)."""
        s = self._s
        return int(
            await self._pool.fetchval(
                f"SELECT count(*) FROM {s}.referrals WHERE referrer_cif = $1", cif
            )
        )

    async def referred_traders(self, cif: str, limit: int) -> list[dict[str, Any]]:
        """The customers `cif` referred, newest first, for the partner area
        (D-15.82). No name, email or country: each is numbered by sign-up
        order. Per customer: when they signed up and, from the ledger (at
        most one accrual and one clawback each), when commission was earned
        on their first paid account, how much, and whether it was taken
        back."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT * FROM ("
            f"  SELECT row_number() OVER (ORDER BY r.created_at, r.cif) AS n,"
            f"         r.created_at AS signed_up_at, a.ts AS earned_at,"
            f"         a.amount_cents, c.ts AS taken_back_at"
            f"  FROM {s}.referrals r"
            f"  LEFT JOIN {s}.referral_entries a ON a.referred_cif = r.cif"
            f"    AND a.referrer_cif = r.referrer_cif AND a.kind = 'accrued'"
            f"  LEFT JOIN {s}.referral_entries c ON c.referred_cif = r.cif"
            f"    AND c.referrer_cif = r.referrer_cif AND c.kind = 'clawback'"
            f"  WHERE r.referrer_cif = $1"
            f") t ORDER BY n DESC LIMIT $2",
            cif,
            limit,
        )
        return [
            {
                "n": int(row["n"]),
                "signed_up_at": row["signed_up_at"],
                "earned_at": row["earned_at"],
                "commission_cents": row["amount_cents"],
                "taken_back_at": row["taken_back_at"],
            }
            for row in rows
        ]

    async def statement(self, cif: str, now: int) -> Statement:
        """The partner area's statement of `cif`'s ledger (D-15.53)."""
        return statement_of(await self._all_entries(cif), now)

    async def _all_entries(self, cif: str) -> list[dict[str, Any]]:
        """Every ledger entry of one referrer. At most one accrual and one
        clawback per referred customer, so the list stays short."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT ord, kind, amount_cents, available_at, ts, {proposed_sql(s)} "
            f"FROM {s}.referral_entries e WHERE referrer_cif = $1",
            cif,
        )
        return [dict(r) for r in rows]

    async def entries(self, cif: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        """Ledger entries, newest first; of one referrer with `cif`."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT id, referrer_cif, referred_cif, ord, kind, amount_cents, available_at, "
            f"by_login, reason, ts FROM {s}.referral_entries "
            f"WHERE $1::text IS NULL OR referrer_cif = $1 ORDER BY id DESC LIMIT $2",
            cif,
            limit,
        )
        return [dict(r) for r in rows]
