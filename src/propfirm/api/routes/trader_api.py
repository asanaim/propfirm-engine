"""The read-only trader API (build plan section 10, line 6; D-15.65).

A trader makes personal tokens on the portal (`/me/api-tokens`, signed in
as usual) and a program reads, with one, the trader's own records under
`/v1`: the accounts, each account's objectives, its closed trades and its
payouts. Every `/v1` operation is a read; none places an order, asks for a
payout or changes a setting, and none gives a price (the price licence
covers display to signed in users, not a feed to a program), so no fill,
quote or position price is in any answer.

The token goes in `Authorization: Bearer pip_...`. A Keycloak access token
is not accepted here, and a personal token is not accepted anywhere else.
"""

from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, Response

from propfirm.analysis import Trade, trades_from
from propfirm.api.auth import AuthError, bearer_token
from propfirm.api.bodies import ApiTokenBody
from propfirm.api.common import D, Trader, _cif, _policy
from propfirm.api.deps import Deps
from propfirm.customers.api_tokens import ApiTokens, TokenRecord, TokenRefused
from propfirm.customers.payout_store import PayoutRecord
from propfirm.customers.store import AccountRecord
from propfirm.policy import TraderApiPolicy

TokId = Annotated[str, Path(pattern=r"^TOK[0-9]{8}$")]
AccId = Annotated[str, Path(pattern=r"^ACC[0-9]{8}$")]
PAGE = 1_000  # history events read per call
MAX_TRADES = 1_000  # trades in one answer
CHALLENGE = 'Bearer realm="pipridge trader API"'
REFUSALS = {"too_many": 409, "bad_name": 422, "unknown": 404}


# --- what a program reads ---------------------------------------------------------------


def account_view(a: AccountRecord, live: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "acc": a.acc,
        "product_id": a.product_id,
        "size_cents": a.size_cents,
        "stage": a.stage,
        "rsv_id": a.rsv_id,
        "created_at": a.created_at,
        "status": None if live is None else live.get("status"),
    }


def objectives_view(acc: str, live: dict[str, Any]) -> dict[str, Any]:
    """The account's objectives and limits now, from the engine's live view,
    without positions, orders or prices. `room_cents`: equity above the
    floor; `left_cents`: what the profit target still needs (0 once met),
    on the measure the rule set names (closed balance or equity)."""
    rules = live.get("rules") or {}
    balance, equity = int(live["balance_cents"]), int(live["equity_cents"])
    target = live.get("target_balance_cents")
    reached_on = equity if rules.get("target_basis") == "equity" else balance
    return {
        "acc": acc,
        "status": live["status"],
        "rsv_id": live["rsv_id"],
        "stage": rules.get("stage"),
        "balance_cents": balance,
        "equity_cents": equity,
        "initial_balance_cents": live["initial_balance_cents"],
        "profit_target": None
        if target is None
        else {
            "target_balance_cents": int(target),
            "basis": rules.get("target_basis"),
            "left_cents": max(0, int(target) - reached_on),
        },
        "daily_loss": {
            "limit_cents": live["daily_loss_limit_cents"],
            "floor_cents": live["daily_floor_cents"],
            "room_cents": equity - int(live["daily_floor_cents"]),
            "next_reset_ts": live.get("next_reset_ts"),
            "next_floor_cents": live.get("next_daily_floor_cents"),
        },
        "max_loss": {
            "kind": rules.get("max_loss_kind"),
            "limit_cents": live["max_loss_limit_cents"],
            "floor_cents": live["max_floor_cents"],
            "room_cents": equity - int(live["max_floor_cents"]),
        },
        "trading_days": {
            "done": live.get("trading_days", 0),
            "required": rules.get("min_trading_days"),
        },
        "consistency": {
            "percent": rules.get("consistency_percent"),
            "ok": live.get("consistency_ok", True),
        },
        "as_of": live.get("engine_ts"),
    }


def trade_view(t: Trade) -> dict[str, Any]:
    """A closed trade (or part of one): no price, as the module says."""
    return {
        "position_id": t.position_id,
        "symbol": t.symbol,
        "opened_at": t.opened,
        "closed_at": t.closed,
        "volume": t.volume,  # hundredths of a lot
        "result_cents": t.result_cents,  # realized profit less its share of commission
        "reason": t.reason,
    }


def payout_view(p: PayoutRecord) -> dict[str, Any]:
    """A payout as its trader sees it: no wallet id, approver or provider
    reference."""
    return {
        "po": p.po,
        "acc": p.acc,
        "status": p.status,
        "requested_at": p.requested_at,
        "trader_amount_cents": p.trader_amount_cents,
        "charge_cents": p.charge_cents,
        "net_cents": p.net_cents,
        "currency": p.currency,
        "paid_at": p.paid_at,
    }


def page_of(trades: list[Trade], since: int, until: int | None, offset: int, limit: int) -> Any:
    """Trades closed in [since, until), in closing order; the slice
    [offset, offset + limit) and the offset of the next page (None: none)."""
    found = [t for t in trades if t.closed >= since and (until is None or t.closed < until)]
    part = found[offset : offset + limit]
    more = offset + limit < len(found)
    return part, (offset + limit if more else None)


# --- who calls --------------------------------------------------------------------------


def _tokens(deps: Deps) -> ApiTokens:
    if deps.api_tokens is None:
        raise HTTPException(status_code=503, detail="the trader API is not available")
    return deps.api_tokens


async def _api_policy(deps: Deps) -> TraderApiPolicy:
    return (await _policy(deps)).trader_api


def _refused(exc: TokenRefused) -> HTTPException:
    return HTTPException(
        status_code=REFUSALS.get(exc.code, 422), detail={"code": exc.code, "message": str(exc)}
    )


async def _holder(
    request: Request, deps: D, authorization: Annotated[str | None, Header()] = None
) -> TokenRecord:
    """The live personal token the request carries, inside its minute's limit."""
    tokens = _tokens(deps)
    policy = await _api_policy(deps)
    if not policy.on:
        raise HTTPException(
            status_code=403,
            detail={"code": "api_off", "message": "the trader API is switched off"},
        )
    try:
        secret = bearer_token(authorization)
    except AuthError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "no_token", "message": str(exc)},
            headers={"WWW-Authenticate": CHALLENGE},
        ) from exc
    now = deps.clock()
    holder = await tokens.holder(secret, now)
    if holder is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "bad_token", "message": "the token is unknown, revoked or expired"},
            headers={"WWW-Authenticate": f'{CHALLENGE}, error="invalid_token"'},
        )
    request.state.subject = f"api-token:{holder.tok}"  # for the audit trail
    wait = deps.api_throttle.allow(holder.tok, now, policy.per_minute)
    if wait:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "too_many_requests",
                "message": f"at most {policy.per_minute} requests a minute per token",
            },
            headers={"Retry-After": str(wait)},
        )
    return holder


TokenHolder = Annotated[TokenRecord, Depends(_holder)]


async def _owned(deps: Deps, holder: TokenRecord, acc: str) -> AccountRecord:
    if await deps.customers.account_owner(acc) != holder.cif:
        raise HTTPException(status_code=404, detail="unknown account")
    found = await deps.customers.account(acc)
    if found is None:
        raise HTTPException(status_code=404, detail="unknown account")
    return found


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- the trader's tokens, from the portal -------------------------------------------

    @app.get("/me/api-tokens")
    async def my_api_tokens(deps: D, me: Trader) -> dict[str, Any]:
        """The trader's personal tokens, newest first (never a token itself),
        and the limits they are made under (D-15.65)."""
        cif = await _cif(deps, me)
        policy = await _api_policy(deps)
        now = deps.clock()
        found = [] if deps.api_tokens is None else await deps.api_tokens.tokens(cif.cif)
        return {
            "on": policy.on and deps.api_tokens is not None,
            "max_tokens": policy.max_tokens,
            "days": policy.days,
            "per_minute": policy.per_minute,
            "tokens": [t.view(now) for t in found],
        }

    @app.post("/me/api-tokens", status_code=201)
    async def make_api_token(deps: D, me: Trader, body: ApiTokenBody) -> dict[str, Any]:
        """A new personal token. `token` is in this answer only: the
        platform keeps its hash, so it cannot be shown again."""
        cif = await _cif(deps, me)
        tokens = _tokens(deps)
        policy = await _api_policy(deps)
        if not policy.on:
            raise HTTPException(
                status_code=409,
                detail={"code": "api_off", "message": "the trader API is switched off"},
            )
        now = deps.clock()
        try:
            record, secret = await tokens.create(
                cif.cif, body.name, now, policy.days, policy.max_tokens
            )
        except TokenRefused as exc:
            raise _refused(exc) from exc
        return {**record.view(now), "token": secret}

    @app.post("/me/api-tokens/{tok}/revoke")
    async def revoke_api_token(deps: D, me: Trader, tok: TokId) -> dict[str, Any]:
        """Revoke one of the trader's tokens; at once and for good."""
        cif = await _cif(deps, me)
        now = deps.clock()
        try:
            record, revoked = await _tokens(deps).revoke(tok, cif.cif, "trader", now)
        except TokenRefused as exc:
            raise _refused(exc) from exc
        return {**record.view(now), "revoked": revoked}

    # --- what a program reads with a token ----------------------------------------------

    @app.get("/v1/accounts")
    async def api_accounts(
        deps: D, holder: TokenHolder, response: Response
    ) -> dict[str, list[dict[str, Any]]]:
        """The token's trader's accounts, with each one's status now."""
        response.headers["Cache-Control"] = "no-store"
        out = []
        for a in await deps.customers.accounts_for(holder.cif):
            out.append(account_view(a, await deps.live.account(a.acc)))
        return {"accounts": out}

    @app.get("/v1/accounts/{acc}")
    async def api_objectives(
        deps: D, holder: TokenHolder, acc: AccId, response: Response
    ) -> dict[str, Any]:
        """One account's objectives and limits now: profit target, daily and
        maximum loss floors with the room left, trading days, consistency.
        `objectives` is null while the engine holds no live state for it."""
        response.headers["Cache-Control"] = "no-store"
        record = await _owned(deps, holder, acc)
        live = await deps.live.account(acc)
        return {
            "account": account_view(record, live),
            "objectives": None if live is None else objectives_view(acc, live),
        }

    @app.get("/v1/accounts/{acc}/trades")
    async def api_trades(
        deps: D,
        holder: TokenHolder,
        acc: AccId,
        response: Response,
        since: Annotated[int, Query(ge=0)] = 0,
        until: Annotated[int | None, Query(ge=0)] = None,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_TRADES)] = 200,
    ) -> dict[str, Any]:
        """The account's closed trades in [since, until) (ms UTC), in closing
        order, `limit` from `offset`; `next_offset` reads the next page (null:
        no more). A position closed in parts is one line per part."""
        response.headers["Cache-Control"] = "no-store"
        await _owned(deps, holder, acc)
        events: list[dict[str, Any]] = []
        after = 0
        while True:
            page = await deps.history.account_events(acc, after, PAGE)
            events += page
            if len(page) < PAGE:
                break
            after = int(page[-1]["seq"])
        part, next_offset = page_of(trades_from(events), since, until, offset, limit)
        return {"trades": [trade_view(t) for t in part], "next_offset": next_offset}

    @app.get("/v1/accounts/{acc}/payouts")
    async def api_payouts(
        deps: D, holder: TokenHolder, acc: AccId, response: Response
    ) -> dict[str, list[dict[str, Any]]]:
        """The account's payouts, as the portal lists them."""
        response.headers["Cache-Control"] = "no-store"
        await _owned(deps, holder, acc)
        if deps.payouts is None:
            return {"payouts": []}
        return {"payouts": [payout_view(p) for p in await deps.payouts.store.payouts(acc=acc)]}
