"""Partner quality report and the switch that stops a partner's commission
(build plan section 11, line 6; D-15.62).

The report, one line per partner (a trader who referred at least one
customer), all time, from records already kept:
- referred customers, those who bought, their paid orders and sales (free
  trials and orders paid with commission left out: no new money);
- refunds approved and chargebacks recorded on those orders, and the
  chargebacks lost;
- detector hits: alerts the behaviour detectors raised on referred
  customers (source `detector`);
- payouts paid to referred customers, and the payout ratio: payouts over
  net sales (sales less refunds and chargebacks lost), in basis points,
  rounded down (`payout_ratio_bp`);
- commission earned and taken back, an open cohort alarm (D-14.33), and
  whether commission is stopped.

The switch (`partner_commission_events`, append-only):
- one member of staff stops a partner's commission, with a reason
  ("stopped"). It protects the firm, so one person is enough;
- resuming moves money again, so two people do it: one asks
  ("resume_asked"), a different person confirms ("resumed");
- while stopped: no commission accrues, spending and cash out are
  refused, and an approved cash out is not sent. A referred customer whose
  first paid order was paid while the partner was stopped never earns
  commission (`stopped_at`). Commission already earned stays on the
  statement; taking it back is still a clawback per order (two people).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import asyncpg

from propfirm.pgschema import Conn

KINDS = ("stopped", "resume_asked", "resumed")
_LOCK_CLASS = 0x70617274  # "part": one partner's switch, one change at a time
BASIS_POINTS = 10_000


class PartnerRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class StopEvent:
    kind: str
    by: str
    reason: str
    ts: int


@dataclass(frozen=True, slots=True)
class StopState:
    """Where a partner's switch stands after its events."""

    stopped: bool
    since: int | None = None  # when the current stop began
    stopped_by: str | None = None
    reason: str | None = None
    asked_by: str | None = None  # a resume asked and not yet confirmed
    ask_reason: str | None = None


def stop_state(events: Iterable[StopEvent]) -> StopState:
    """The state the events (in order) lead to; ValueError for a history
    no valid switch has."""
    state = StopState(False)
    for e in events:
        if e.kind == "stopped":
            if state.stopped:
                raise ValueError("stopped twice")
            state = StopState(True, e.ts, e.by, e.reason)
        elif e.kind == "resume_asked":
            if not state.stopped or state.asked_by is not None:
                raise ValueError("resume asked when it cannot be")
            state = StopState(True, state.since, state.stopped_by, state.reason, e.by, e.reason)
        elif e.kind == "resumed":
            if state.asked_by is None:
                raise ValueError("resumed without an ask")
            if state.asked_by == e.by:
                raise ValueError("resumed by who asked")
            state = StopState(False)
        else:
            raise ValueError(f"unknown event {e.kind!r}")
    return state


def stopped_at(events: Iterable[StopEvent], ts: int) -> bool:
    """Whether the partner was stopped at `ts`: from a "stopped" event (at
    or after it) until the "resumed" event (before it)."""
    since: int | None = None
    for e in events:
        if e.kind == "stopped":
            since = e.ts
        elif e.kind == "resumed" and since is not None:
            if since <= ts < e.ts:
                return True
            since = None
    return since is not None and since <= ts


def payout_ratio_bp(payouts_cents: int, net_sales_cents: int) -> int | None:
    """Payouts over net sales in basis points (10,000 = 100 %), rounded
    down to the basis point; None when there are no net sales to divide by."""
    if net_sales_cents <= 0:
        return None
    return payouts_cents * BASIS_POINTS // net_sales_cents


@dataclass(frozen=True, slots=True)
class QualityLine:
    cif: str
    name: str
    code: str | None
    referred: int
    buyers: int
    orders: int
    sales_cents: int
    refunds: int
    refunded_cents: int
    chargebacks: int
    chargeback_cents: int
    chargebacks_lost: int
    lost_cents: int
    detector_hits: int
    payouts: int
    payouts_cents: int
    net_sales_cents: int
    payout_ratio_bp: int | None
    earned_cents: int
    taken_back_cents: int
    cohort_alarm: bool
    stop: StopState


def sorted_quality(lines: Sequence[QualityLine]) -> list[QualityLine]:
    """Costliest first: the highest payout ratio, partners with no net
    sales after those with one; then most sales, then by CIF, so the report
    reads the same on every request."""
    return sorted(
        lines,
        key=lambda x: (
            x.payout_ratio_bp is None,
            -(x.payout_ratio_bp or 0),
            -x.sales_cents,
            x.cif,
        ),
    )


def _events(rows: Iterable[asyncpg.Record]) -> list[StopEvent]:
    return [
        StopEvent(str(r["kind"]), str(r["by_login"]), str(r["reason"]), int(r["ts"])) for r in rows
    ]


async def events_of(conn: Conn | asyncpg.Pool, s: str, cif: str) -> list[StopEvent]:
    """One partner's switch events, in order."""
    rows = await conn.fetch(
        f"SELECT kind, by_login, reason, ts FROM {s}.partner_commission_events "
        f"WHERE cif = $1 ORDER BY id",
        cif,
    )
    return _events(rows)


async def events_by_partner(
    conn: Conn | asyncpg.Pool, s: str, cifs: Iterable[str]
) -> dict[str, list[StopEvent]]:
    """The switch events of each partner in `cifs` that has any, in order."""
    rows = await conn.fetch(
        f"SELECT cif, kind, by_login, reason, ts FROM {s}.partner_commission_events "
        f"WHERE cif = ANY($1::text[]) ORDER BY id",
        sorted(set(cifs)),
    )
    out: dict[str, list[StopEvent]] = {}
    for r in rows:
        out.setdefault(str(r["cif"]), []).extend(_events([r]))
    return out


async def is_stopped(conn: Conn | asyncpg.Pool, s: str, cif: str) -> bool:
    """Whether `cif`'s commission is stopped now."""
    return stop_state(await events_of(conn, s, cif)).stopped


class Partners:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = schema

    # --- the switch ---------------------------------------------------------------------

    async def stop(self, cif: str, by: str, reason: str, now: int) -> StopState:
        """Stop `cif`'s commission. PartnerRefused: "unknown" (not a partner),
        "own" (staff never act on their own customer record), "stopped"
        (already stopped)."""
        async with self._pool.acquire() as conn, conn.transaction():
            events = await self._locked(conn, cif, by)
            if stop_state(events).stopped:
                raise PartnerRefused("stopped", "this partner's commission is stopped already")
            await self._append(conn, cif, "stopped", by, reason, now)
            return stop_state(await events_of(conn, self._s, cif))

    async def resume(self, cif: str, by: str, reason: str, now: int) -> StopState:
        """Ask to resume, or confirm another person's ask: once confirmed the
        commission runs again. PartnerRefused: "unknown", "own", "not_stopped",
        "same_person" (who asked cannot confirm)."""
        async with self._pool.acquire() as conn, conn.transaction():
            events = await self._locked(conn, cif, by)
            state = stop_state(events)
            if not state.stopped:
                raise PartnerRefused("not_stopped", "this partner's commission is not stopped")
            if state.asked_by is None:
                await self._append(conn, cif, "resume_asked", by, reason, now)
            elif state.asked_by == by:
                raise PartnerRefused("same_person", "a second person confirms the resume")
            else:
                await self._append(conn, cif, "resumed", by, reason, now)
            return stop_state(await events_of(conn, self._s, cif))

    async def state(self, cif: str) -> StopState:
        return stop_state(await events_of(self._pool, self._s, cif))

    async def _locked(self, conn: Conn, cif: str, by: str) -> list[StopEvent]:
        s = self._s
        await conn.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", _LOCK_CLASS, cif)
        if not await conn.fetchval(f"SELECT 1 FROM {s}.referrals WHERE referrer_cif = $1", cif):
            raise PartnerRefused("unknown", "no partner by that customer number")
        own = await conn.fetchval(f"SELECT cif FROM {s}.cif WHERE subject = $1", by)
        if own == cif:
            raise PartnerRefused("own", "nobody changes their own commission")
        return await events_of(conn, s, cif)

    async def _append(
        self, conn: Conn, cif: str, kind: str, by: str, reason: str, now: int
    ) -> None:
        await conn.execute(
            f"INSERT INTO {self._s}.partner_commission_events (cif, kind, by_login, reason, ts) "
            f"VALUES ($1, $2, $3, $4, $5)",
            cif,
            kind,
            by,
            reason,
            now,
        )

    # --- the report ---------------------------------------------------------------------

    async def quality(self) -> list[QualityLine]:
        """The partner quality report, all time, costliest first."""
        s = self._s
        rows = await self._pool.fetch(
            # orders that brought new money: paid, not a free trial, not paid
            # with commission (D-15.59)
            f"WITH sold AS (SELECT r.referrer_cif, o.ord, o.cif, o.price_cents "
            f"  FROM {s}.referrals r JOIN {s}.orders o ON o.cif = r.cif "
            f"  WHERE o.paid_at IS NOT NULL AND o.rsv_id NOT LIKE '%-trial' "
            f"  AND o.provider <> 'commission') "
            f"SELECT p.referrer_cif AS cif, c.full_name, k.code, "
            f"(SELECT count(*) FROM {s}.referrals x WHERE x.referrer_cif = p.referrer_cif) "
            f"  AS referred, "
            f"(SELECT count(DISTINCT x.cif) FROM sold x WHERE x.referrer_cif = p.referrer_cif) "
            f"  AS buyers, "
            f"(SELECT count(*) FROM sold x WHERE x.referrer_cif = p.referrer_cif) AS orders, "
            f"(SELECT coalesce(sum(x.price_cents), 0) FROM sold x "
            f"  WHERE x.referrer_cif = p.referrer_cif) AS sales_cents, "
            f"(SELECT count(*) FROM sold x JOIN {s}.refunds f ON f.ord = x.ord "
            f"  WHERE x.referrer_cif = p.referrer_cif AND f.status = 'approved') AS refunds, "
            f"(SELECT coalesce(sum(f.amount_cents), 0) FROM sold x JOIN {s}.refunds f "
            f"  ON f.ord = x.ord WHERE x.referrer_cif = p.referrer_cif "
            f"  AND f.status = 'approved') AS refunded_cents, "
            f"(SELECT count(*) FROM sold x JOIN {s}.chargebacks b ON b.ord = x.ord "
            f"  WHERE x.referrer_cif = p.referrer_cif) AS chargebacks, "
            f"(SELECT coalesce(sum(b.amount_cents), 0) FROM sold x JOIN {s}.chargebacks b "
            f"  ON b.ord = x.ord WHERE x.referrer_cif = p.referrer_cif) AS chargeback_cents, "
            f"(SELECT count(*) FROM sold x JOIN {s}.chargebacks b ON b.ord = x.ord "
            f"  WHERE x.referrer_cif = p.referrer_cif AND b.status = 'lost') AS chargebacks_lost, "
            f"(SELECT coalesce(sum(b.amount_cents), 0) FROM sold x JOIN {s}.chargebacks b "
            f"  ON b.ord = x.ord WHERE x.referrer_cif = p.referrer_cif AND b.status = 'lost') "
            f"  AS lost_cents, "
            f"(SELECT count(*) FROM {s}.referrals x JOIN {s}.alerts a ON a.cif = x.cif "
            f"  WHERE x.referrer_cif = p.referrer_cif AND a.source = 'detector') "
            f"  AS detector_hits, "
            f"(SELECT count(*) FROM {s}.referrals x JOIN {s}.payouts y ON y.cif = x.cif "
            f"  WHERE x.referrer_cif = p.referrer_cif AND y.status = 'paid') AS payouts, "
            f"(SELECT coalesce(sum(y.trader_amount_cents), 0) FROM {s}.referrals x "
            f"  JOIN {s}.payouts y ON y.cif = x.cif "
            f"  WHERE x.referrer_cif = p.referrer_cif AND y.status = 'paid') AS payouts_cents, "
            f"(SELECT coalesce(sum(e.amount_cents), 0) FROM {s}.referral_entries e "
            f"  WHERE e.referrer_cif = p.referrer_cif AND e.kind = 'accrued') AS earned_cents, "
            f"(SELECT coalesce(-sum(e.amount_cents), 0) FROM {s}.referral_entries e "
            f"  WHERE e.referrer_cif = p.referrer_cif AND e.kind = 'clawback') "
            f"  AS taken_back_cents, "
            # an affiliate's cohort alarm not yet cleared (D-14.33)
            f"EXISTS (SELECT 1 FROM {s}.cohort_alarms al WHERE al.kind = 'affiliate' "
            f"  AND al.key LIKE p.referrer_cif || ':%' AND NOT EXISTS "
            f"  (SELECT 1 FROM {s}.cohort_clears cl WHERE cl.alarm = al.id)) AS cohort_alarm "
            f"FROM (SELECT DISTINCT referrer_cif FROM {s}.referrals) p "
            f"JOIN {s}.cif c ON c.cif = p.referrer_cif "
            f"LEFT JOIN {s}.referral_codes k ON k.cif = p.referrer_cif"
        )
        switches = await events_by_partner(self._pool, s, [str(r["cif"]) for r in rows])
        lines = []
        for r in rows:
            sales = int(r["sales_cents"])
            net = sales - int(r["refunded_cents"]) - int(r["lost_cents"])
            paid_out = int(r["payouts_cents"])
            lines.append(
                QualityLine(
                    cif=str(r["cif"]),
                    name=str(r["full_name"]),
                    code=r["code"],
                    referred=int(r["referred"]),
                    buyers=int(r["buyers"]),
                    orders=int(r["orders"]),
                    sales_cents=sales,
                    refunds=int(r["refunds"]),
                    refunded_cents=int(r["refunded_cents"]),
                    chargebacks=int(r["chargebacks"]),
                    chargeback_cents=int(r["chargeback_cents"]),
                    chargebacks_lost=int(r["chargebacks_lost"]),
                    lost_cents=int(r["lost_cents"]),
                    detector_hits=int(r["detector_hits"]),
                    payouts=int(r["payouts"]),
                    payouts_cents=paid_out,
                    net_sales_cents=net,
                    payout_ratio_bp=payout_ratio_bp(paid_out, net),
                    earned_cents=int(r["earned_cents"]),
                    taken_back_cents=int(r["taken_back_cents"]),
                    cohort_alarm=bool(r["cohort_alarm"]),
                    stop=stop_state(switches.get(str(r["cif"]), [])),
                )
            )
        return sorted_quality(lines)
