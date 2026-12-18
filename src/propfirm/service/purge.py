"""Purge Twelve Data's prices (CLAUDE.md: within 30 days of cancelling).

    python -m propfirm.service.purge --boundary
    python -m propfirm.service.purge --licensed --confirm "purge licensed prices"

Two steps (D-15.122):

1. `--boundary`, with the engine running and the price router and the price
   connectors stopped: sends a PurgeBoundary input. The engine drops every
   value taken from a price (quotes, spread history, held updates, sequence
   numbers), freezes every symbol until its next price, and journals the
   result as a licence-free resume point. It refuses while any account holds
   a position or a working order (the journal records `positions_open` or
   `orders_working`); send it again once the book is flat.
2. `--licensed`, once the engine has journaled the boundary: stop the
   engine and the projector too, then purge. Refused, before anything is
   deleted, unless a purge boundary follows the last stored price: without
   one the engine could never start again. After the purge the engine
   resumes from the boundary, and each symbol trades again from its first
   price from the new source.

The purge runs with the engine, the projector, the price router and the
price connectors stopped (the journal and the projector refuse a second
writer, and their locks are taken first, so a running one stops the purge
before anything is deleted). Then, in order:

1. the input stream: only when the engine has read and acknowledged every
   input (otherwise refused: an order would be lost), then trimmed to empty;
   the providers' prices waiting for the router go with it (rule AC24);
2. the journal's licensed tables (prices, price keys, snapshots); the hash
   chain still verifies, and the journal replays from the purge boundary;
3. the projections: bars and account histories, the cursor moved to the
   journal's head;
4. the live state in Valkey (quotes, accounts, head);
5. the release check's scratch copy of the journal, if a killed check left
   one (audit M11, D-15.132).

Prints the rows and keys deleted per store. Keep the output as the record
of the purge.
"""

import argparse
import asyncio
import json
import os
from typing import Any

import valkey
import valkey.asyncio as avalkey

from propfirm.journal.inputs import PurgeBoundary
from propfirm.journal.postgres import PostgresJournal
from propfirm.journal.stream import InputStreamWriter
from propfirm.service import release_check
from propfirm.service.config import ServiceConfig
from propfirm.service.feeder import now_ms
from propfirm.service.live import LivePublisher
from propfirm.service.projector import Projector
from propfirm.service.router import candidates_key, feeds_key

CONFIRM = "purge licensed prices"


class PurgeRefused(RuntimeError):
    pass


async def stream_drained(client: avalkey.Valkey, stream: str, group: str) -> bool:
    """True when the group has read everything and nothing is pending."""
    try:
        groups: list[dict[str, Any]] = await client.xinfo_groups(stream)
    except valkey.ResponseError:  # no stream
        return True
    for g in groups:
        name = g.get("name")
        if (name.decode() if isinstance(name, bytes) else name) != group:
            continue
        return int(g.get("pending") or 0) == 0 and int(g.get("lag") or 0) == 0
    length = int(await client.xlen(stream))
    return length == 0


async def purge(config: ServiceConfig) -> dict[str, Any]:
    client = avalkey.Valkey.from_url(config.valkey_url)
    try:
        # the writers' locks first: a running engine or projector stops the
        # purge before anything is deleted
        journal = await PostgresJournal.connect(config.database_url, config.schema)
        try:
            projector = await Projector.connect(
                config.database_url, config.schema, config.read_schema
            )
            try:
                await journal.check_purgeable()
                if not await stream_drained(client, config.stream, config.group):
                    raise PurgeRefused(
                        f"{config.stream}: the engine has unread or unacknowledged inputs; "
                        "start it until they are processed, stop it, then purge"
                    )
                out: dict[str, Any] = {}
                out["stream"] = int(await client.xtrim(config.stream, maxlen=0, approximate=False))
                # rule AC24: the providers' prices waiting for the router, and
                # its state (the router stopped with the connectors)
                out["candidates"] = int(
                    await client.delete(candidates_key(config.stream), feeds_key(config.stream))
                )
                out["journal"] = await journal.purge_licensed()
                out["projections"] = await projector.purge_licensed()
                out["live"] = await LivePublisher(client, config.live_prefix).flush()
                out["release_check_copy"] = await release_check.drop(config.database_url)
                return out
            finally:
                await projector.close()
        finally:
            await journal.close()
    finally:
        await client.aclose()


async def send_boundary(config: ServiceConfig, ts: int) -> str:
    """Send a PurgeBoundary input to the engine; return its stream id."""
    client = avalkey.Valkey.from_url(config.valkey_url)
    try:
        return await InputStreamWriter(client, config.stream).publish(PurgeBoundary(ts))
    finally:
        await client.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    step = parser.add_mutually_exclusive_group(required=True)
    step.add_argument("--boundary", action="store_true", help="step 1: send a purge boundary")
    step.add_argument("--licensed", action="store_true", help="step 2: purge")
    parser.add_argument("--confirm", help=f'with --licensed: exactly "{CONFIRM}"')
    args = parser.parse_args()
    config = ServiceConfig.from_env(os.environ)
    if args.boundary:
        sent = asyncio.run(send_boundary(config, now_ms()))
        print(json.dumps({"boundary": "sent", "stream_id": sent}, sort_keys=True))
        return
    if args.confirm != CONFIRM:
        raise SystemExit(f'--confirm must be exactly "{CONFIRM}"')
    result = asyncio.run(purge(config))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
