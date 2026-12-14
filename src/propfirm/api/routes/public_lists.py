"""Public lists: the leaderboard and the proof page (D-15.45, D-15.46)."""

from typing import Any

from fastapi import FastAPI, HTTPException

from propfirm.api.bodies import LeaderboardBody
from propfirm.api.common import (
    DAY_MS,
    D,
    Trader,
    _cif,
    _coverage,
    _policy,
)
from propfirm.api.deps import Deps
from propfirm.customers.leaderboard import TTL_MS as LEADERBOARD_TTL_MS
from propfirm.customers.leaderboard import Leaderboard
from propfirm.customers.proof import TTL_MS as PROOF_TTL_MS
from propfirm.customers.proof import payout_list, payout_times, rule_versions
from propfirm.customers.reserve import (
    k_text,
    limits,
)
from propfirm.customers.transparency import (
    monthly_reports,
    report_months,
    report_span,
)


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    boards: dict[int, Leaderboard] = {}

    # the proof page (D-15.45), as last read: (read at, page), kept a minute;
    # here because hiding from public lists drops it (D-15.46)
    proof_page: list[tuple[int, dict[str, Any]]] = []

    def _board(deps: Deps) -> Leaderboard:
        store = deps.leaderboard
        if store is None:
            raise HTTPException(status_code=404, detail="no leaderboard")
        board = boards.get(id(deps))
        if board is None:
            board = boards[id(deps)] = Leaderboard(store.leaderboard_entrants, deps.live.account)
        return board

    @app.get("/leaderboard")
    async def leaderboard(deps: D) -> dict[str, Any]:
        """The public leaderboard: active funded accounts by gain on the
        starting balance (first name and initial, country); refreshed at
        most once a minute. Traders who opted out are left off."""
        rows, sizes = await _board(deps).boards(deps.clock())
        return {
            "rows": [r.view() for r in rows],
            # one board per account size, each ranked on its own (D-15.85)
            "sizes": [
                {"size_cents": size, "rows": [r.view() for r in board]} for size, board in sizes
            ],
            "refresh_ms": LEADERBOARD_TTL_MS,
        }

    @app.get("/me/leaderboard")
    async def my_leaderboard(deps: D, me: Trader) -> dict[str, Any]:
        """Whether I appear on the public leaderboard (I can hide myself in my profile)."""
        cif = await _cif(deps, me)
        store = deps.leaderboard
        visible = True if store is None else await store.leaderboard_visible(cif.cif)
        return {"visible": visible}

    @app.put("/me/leaderboard")
    async def set_my_leaderboard(deps: D, me: Trader, body: LeaderboardBody) -> dict[str, Any]:
        """Show or hide me on the public lists: my funded accounts on the
        leaderboard and my paid payouts on the proof page (D-15.46)."""
        cif = await _cif(deps, me)
        store = deps.leaderboard
        if store is None:
            raise HTTPException(status_code=404, detail="no leaderboard")
        await store.set_leaderboard_visible(cif.cif, body.visible, deps.clock())
        if not body.visible:
            proof_page.clear()  # the payout list is read again without me
        return {"visible": body.visible}

    @app.get("/site/proof")
    async def proof(deps: D) -> dict[str, Any]:
        """The public proof page (build plan step 6, D-15.45): how long paid
        payouts took, reserve coverage and the rule versions in force, read
        from the records at most once a minute; and the last payouts paid,
        with their transaction hashes (plan section 10, D-15.46); and the
        monthly transparency report of the last completed months (D-15.47)."""
        now = deps.clock()
        if proof_page and now - proof_page[0][0] < PROOF_TTL_MS:
            return proof_page[0][1]
        policy = await _policy(deps)
        rules = policy.proof
        if not rules.on:
            return {"on": False}
        times = None
        paid_list: list[dict[str, Any]] | None = None
        if deps.proof is not None:
            since = now - rules.window_days * DAY_MS
            found = payout_times(await deps.proof.durations(since), rules.min_payouts)
            if rules.list_size > 0:  # D-15.46: the public payout list
                paid_list = payout_list(await deps.proof.latest(since, rules.list_size))
            if found is not None:
                times = {
                    "count": found.count,
                    "median_hours": found.median_hours,
                    "slowest_hours": found.slowest_hours,
                }
        reports: list[dict[str, Any]] | None = None
        if deps.transparency is not None and rules.report_months > 0:
            # D-15.47: read the last months, then keep those from the first
            # payout request on
            candidates = report_months(now, 0, rules.report_months)
            reports = []
            if candidates:
                records = await deps.transparency.read(*report_span(candidates))
                months = report_months(now, records.first_request, rules.report_months)
                reports = monthly_reports(records, months, rules.min_payouts)
        reserve = None
        if rules.show_reserve and deps.liabilities is not None:
            found_k = await _coverage(deps, await deps.liabilities.desk(now))
            if found_k is not None:
                reserve = {"k": k_text(found_k[0].k), "state": found_k[0].state}
        delayed, since_delay = False, None
        if deps.reserve is not None:
            delayed = limits(await deps.reserve.state()).payouts_delayed
            since_delay = await deps.reserve.since() if delayed else None
        page = {
            "on": True,
            "as_of": now,
            "window_days": rules.window_days,
            "min_payouts": rules.min_payouts,
            # None: fewer than min_payouts were paid in the window
            "payout_times": times,
            # D-14.23: a delay is published, never silent
            "payouts_delayed": delayed,
            "payouts_delayed_since": since_delay,
            # None: not published, or coverage is off; K None: nothing owed
            "reserve": reserve,
            "rule_versions": rule_versions(policy),
            # D-15.46: None when no list is published; first name and last
            # initial only, tx None when the reference is not a chain hash
            "payouts": paid_list,
            # D-15.47: None when no report is published; newest month first,
            # completed UTC months from the first payout request on
            "monthly_reports": reports,
        }
        proof_page[:] = [(now, page)]
        return page
