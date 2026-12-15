"""Acceptance test 6, end to end (data room item 10; D-15.95): on the host
under test, the time from a price update entering the engine's input stream
to the engine's decision on it (every open account revalued and checked
against its loss limits) committed to the journal in PostgreSQL.

    docker compose run --rm --no-deps engine \\
        /opt/venv/bin/python -m propfirm.service.loadtest \\
        --accounts 5000 --symbols 30 --updates 600

It never touches the platform's own data. It starts a second engine process
on a schema and a stream of its own (`loadtest_<n>`, `loadtest:<n>:inputs`),
with the policy in force, opens the test accounts there with two positions
each, then sends price updates one at a time and times each from the moment
it is written to the stream to the moment its journal row can be read. At
the end it stops that engine and drops its schema, stream and live keys
(`--keep` leaves them for inspection).

The pass bound is a 99th percentile of 100 ms (D-15.97): exit 1 above it.

Only symbols whose market is open now are used, so run it during the forex
week to cover 30 symbols. The figure includes one database read after the
commit (polled every 0.5 ms): it errs high, never low.
Exit status: 0 within the bound (or no bound given), 1 above it, 2 when the
run could not be made.
"""

import argparse
import asyncio
import contextlib
import math
import os
import random
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass

import asyncpg
import valkey.asyncio as avalkey

from propfirm.journal.inputs import Input, OpenAccount, PlaceOrder
from propfirm.journal.stream import InputStreamWriter
from propfirm.market.types import PriceUpdate
from propfirm.policy import Policy, load_policy
from propfirm.service.config import ServiceConfig
from propfirm.service.feeder import now_ms
from propfirm.settings.store import policy_in_force
from propfirm.trading.hours import ALWAYS
from propfirm.trading.orders import OrderRequest, OrderType, Side

POLL_S = 0.0005  # journal poll while waiting for one input
WAIT_S = 30.0  # longest wait for one input before the run is called failed
BALANCE_CENTS = 10_000_000  # $100,000 per account
START_UNITS = 2  # first price: 2.0 in the quote currency, so positions stay small
BOUND_MS = 100.0  # the pass bound for the 99th percentile (D-15.97)
CHUNK = 600  # inputs sent between fresh prices while the accounts are set up


class LoadTestError(RuntimeError):
    """The run could not be made (exit status 2)."""


@dataclass(frozen=True, slots=True)
class Result:
    accounts: int
    symbols: tuple[str, ...]
    updates: int
    rejected: int  # inputs of the run the engine refused (an input or an order)
    times_ms: tuple[float, ...]  # sorted

    def percentile(self, share: float) -> float:
        """Nearest rank: the smallest time with at least `share` of all at or
        below it."""
        if not self.times_ms:
            raise LoadTestError("no update was timed")
        rank = math.ceil(share * len(self.times_ms))
        return self.times_ms[max(rank, 1) - 1]

    def report(self) -> str:
        return (
            f"accounts {self.accounts}, symbols {len(self.symbols)}, updates {self.updates}, "
            f"inputs refused {self.rejected}: "
            f"median {statistics.median(self.times_ms):.2f} ms, "
            f"p95 {self.percentile(0.95):.2f} ms, p99 {self.percentile(0.99):.2f} ms, "
            f"max {self.times_ms[-1]:.2f} ms"
        )


def open_symbols(policy: Policy, now: int, wanted: int) -> tuple[str, ...]:
    """The first `wanted` configured symbols whose market is open at `now`."""
    found = [
        spec.symbol.name
        for spec in policy.trading.instruments
        if (spec.hours or ALWAYS).is_open(now)
    ]
    return tuple(found[:wanted])


def rule_set_id(policy: Policy) -> str:
    """A first stage's rule set: the one most accounts trade on."""
    for rs in policy.published_rule_sets():
        if rs.stage.value == "s1" and BALANCE_CENTS in rs.sizes_cents:
            return rs.rsv_id
    for rs in policy.published_rule_sets():
        if BALANCE_CENTS in rs.sizes_cents:
            return rs.rsv_id
    raise LoadTestError("no rule set offers a $100,000 account")


class Journal:
    """Reads the test engine's journal by stream entry id."""

    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._schema = schema

    async def ready(self) -> bool:
        return bool(
            await self._pool.fetchval(
                "SELECT to_regclass($1) IS NOT NULL", f"{self._schema}.journal"
            )
        )

    async def wait(self, entry_id: str) -> None:
        deadline = time.monotonic() + WAIT_S
        query = f"SELECT 1 FROM {self._schema}.journal WHERE source_id = $1"
        while await self._pool.fetchval(query, entry_id) is None:
            if time.monotonic() > deadline:
                raise LoadTestError(f"the engine did not record input {entry_id} in {WAIT_S} s")
            await asyncio.sleep(POLL_S)

    async def refused(self, entry_ids: Sequence[str]) -> int:
        return int(
            await self._pool.fetchval(
                f"SELECT count(*) FROM {self._schema}.journal "
                f"WHERE source_id = ANY($1::text[]) AND events LIKE '%Rejected%'",
                list(entry_ids),
            )
        )


async def drive(
    writer: InputStreamWriter,
    journal: Journal,
    symbols: Sequence[str],
    digits: dict[str, int],
    rsv_id: str,
    accounts: int,
    updates: int,
    seed: int = 6,
) -> Result:
    """Prices, accounts, two positions each, then timed updates."""
    rng = random.Random(seed)  # nosec B311
    price = {s: START_UNITS * 10 ** digits[s] for s in symbols}
    seq = dict.fromkeys(symbols, 0)
    sent: list[str] = []

    def update(symbol: str) -> PriceUpdate:
        seq[symbol] += 1
        ts = now_ms()
        return PriceUpdate(symbol, seq[symbol], ts, ts, price[symbol])

    # in chunks, each after a fresh price on every symbol, so no order meets
    # a quote older than the engine's quote age limit
    plan: list[OrderRequest | str] = []  # an account id opens it; a request places it
    for i in range(accounts):
        acc = f"LOAD{i:07d}"
        plan.append(acc)
        for k in range(2):
            symbol = rng.choice(symbols)
            side = rng.choice((Side.BUY, Side.SELL))
            plan.append(OrderRequest(f"{acc}-{k}", acc, symbol, side, OrderType.MARKET, 1))
    for start in range(0, len(plan), CHUNK):
        ts = now_ms()
        chunk: list[Input] = [update(s) for s in symbols]
        for step in plan[start : start + CHUNK]:
            if isinstance(step, str):
                chunk.append(OpenAccount(step, rsv_id, BALANCE_CENTS, ts))
            else:
                chunk.append(PlaceOrder(step, ts))
        sent += await writer.publish_many(chunk)
        await journal.wait(sent[-1])  # this chunk's accounts open, positions placed

    times: list[float] = []
    for n in range(updates):
        symbol = symbols[n % len(symbols)]
        price[symbol] += rng.choice((-2, -1, 1, 2))
        item = update(symbol)
        began = time.perf_counter()
        entry_id = await writer.publish(item)
        await journal.wait(entry_id)
        times.append((time.perf_counter() - began) * 1000)
        sent.append(entry_id)
    return Result(
        accounts, tuple(symbols), updates, await journal.refused(sent), tuple(sorted(times))
    )


async def run(argv: Sequence[str], env: dict[str, str]) -> int:
    args = argparse.ArgumentParser(prog="propfirm.service.loadtest", description=__doc__)
    args.add_argument("--accounts", type=int, default=5000)
    args.add_argument("--symbols", type=int, default=30)
    args.add_argument("--updates", type=int, default=600)
    args.add_argument(
        "--bound-ms", type=float, default=BOUND_MS, help="p99 bound; above it, exit 1"
    )
    args.add_argument("--keep", action="store_true", help="leave the test schema and stream")
    opts = args.parse_args(argv)
    config = ServiceConfig.from_env(env)
    if not config.database_url or not config.valkey_url:
        raise LoadTestError("DATABASE_URL and VALKEY_URL are needed")
    policy = await policy_in_force(
        config.database_url, config.settings_schema, load_policy(config.policy_path)
    )
    tag = str(now_ms())
    test_schema, stream = f"loadtest_{tag}", f"loadtest:{tag}:inputs"
    schema = test_schema
    symbols = open_symbols(policy, now_ms(), opts.symbols)
    if not symbols:
        raise LoadTestError("no configured market is open now")
    digits = {
        i.symbol.name: i.symbol.digits
        for i in policy.trading.instruments
        if i.symbol.name in symbols
    }
    rsv_id = rule_set_id(policy)

    child_env = {
        **env,
        "PROPFIRM_SCHEMA": schema,
        "PROPFIRM_STREAM": stream,
        "PROPFIRM_CONSUMER": "loadtest",
        "PROPFIRM_NEWS_COLLECTOR": "0",
    }
    child_env.pop("PROPFIRM_ANCHOR_PATH", None)  # the platform's anchors stay the platform's
    engine = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "propfirm.service.engine", env=child_env
    )
    pool = await asyncpg.create_pool(config.database_url, min_size=1, max_size=2)
    client = avalkey.Valkey.from_url(config.valkey_url)
    try:
        journal = Journal(pool, schema)
        deadline = time.monotonic() + WAIT_S
        while not await journal.ready():
            if engine.returncode is not None or time.monotonic() > deadline:
                raise LoadTestError("the test engine did not start")
            await asyncio.sleep(0.1)
        result = await drive(
            InputStreamWriter(client, stream),
            journal,
            symbols,
            digits,
            rsv_id,
            opts.accounts,
            opts.updates,
        )
    finally:
        if engine.returncode is None:
            engine.terminate()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(engine.wait(), 20)
            if engine.returncode is None:
                engine.kill()
        if not opts.keep:
            await pool.execute(f"DROP SCHEMA IF EXISTS {test_schema} CASCADE")
            await client.delete(stream)
            async for key in client.scan_iter(match=f"live:{schema}*"):
                await client.delete(key)
        await pool.close()
        await client.aclose()
    print(result.report())
    p99 = result.percentile(0.99)
    verdict = "within" if p99 <= opts.bound_ms else "above"
    print(f"p99 {p99:.2f} ms is {verdict} the bound of {opts.bound_ms:.2f} ms")
    return 0 if p99 <= opts.bound_ms else 1


def main() -> int:
    try:
        return asyncio.run(run(sys.argv[1:], dict(os.environ)))
    except LoadTestError as exc:
        print(f"load test not made: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
