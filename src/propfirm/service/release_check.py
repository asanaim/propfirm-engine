"""The release gate: a new revision replays the live journal identically
before it is deployed (D-15.117; build plan step 7, "a release is deployed
only after staging replays the journal identically").

    python -m propfirm.service.release_check

Run from the CANDIDATE image (the code about to be deployed) against the
production database, with production still running. It:

1. copies the engine's journal (`PROPFIRM_SCHEMA`, default `engine`) into a
   scratch schema (`release_check`) of the same database, in one consistent
   snapshot: setup, every record, the ledger, the stored prices and their
   keys. The live schema is only read. The copy takes the candidate's own
   table layout, so a journal migration in the release runs on the copy
   first;
2. verifies the copy with the candidate's code (`propfirm.service.verify`):
   hash chain intact, and a full replay from the setup whose every decision
   equals the recorded one; after a purge of the licensed prices, a replay
   from the last purge boundary, every record after it (D-15.122);
3. drops the scratch schema, whatever the outcome (it holds licensed prices:
   CLAUDE.md, data licensing).

Prints one JSON line; exits 1 when the chain or the replay differs, or when
the replay is not possible (licensed prices purged with no purge boundary
after them): a release is then not proven and `deploy/release.sh` stops.
Environment: DATABASE_URL, PROPFIRM_SCHEMA.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from typing import Any

import asyncpg

from propfirm.journal.machine import JournalIntegrityError
from propfirm.journal.postgres import _SCHEMA, _ddl
from propfirm.service.verify import PURGED, verify

SCRATCH = "release_check"
# parents first: the copy keeps the foreign keys of the live schema
TABLES = (
    "setup",
    "journal",
    "ledger_entries",
    "ledger_postings",
    "prices",
    "price_keys",
    "snapshots",
    "boundaries",
)


_COLUMN = re.compile(r"[a-z_][a-z0-9_]*")


def _checked(*schemas: str) -> None:
    for name in schemas:
        if not _SCHEMA.fullmatch(name):
            raise ValueError(f"schema must match {_SCHEMA.pattern}, got {name!r}")


async def _columns(conn: asyncpg.Connection, schema: str, table: str) -> list[str]:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = $1 AND table_name = $2 ORDER BY ordinal_position",
        schema,
        table,
    )
    names = [str(r["column_name"]) for r in rows]
    if not all(_COLUMN.fullmatch(n) for n in names):
        raise ValueError(f"unexpected column name in {schema}.{table}")
    return names


async def stage(dsn: str, source: str = "engine", target: str = SCRATCH) -> dict[str, int]:
    """Copy the journal of `source` into a new `target`; rows per table."""
    _checked(source, target)
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(f"DROP SCHEMA IF EXISTS {target} CASCADE")
        await conn.execute(_ddl(target))
        counts: dict[str, int] = {}
        async with conn.transaction(isolation="repeatable_read"):  # one snapshot
            for table in TABLES:
                have = await _columns(conn, source, table)
                if not have:
                    continue  # a table the live journal does not have yet
                wanted = set(await _columns(conn, target, table))
                cols = ", ".join(f'"{c}"' for c in have if c in wanted)
                status = await conn.execute(
                    f"INSERT INTO {target}.{table} ({cols}) OVERRIDING SYSTEM VALUE "
                    f"SELECT {cols} FROM {source}.{table}"
                )
                counts[table] = int(status.rsplit(" ", 1)[-1])
        return counts
    finally:
        await conn.close()


async def drop(dsn: str, target: str = SCRATCH) -> bool:
    """Drop the scratch copy; True when there was one. The purge calls it
    too: a release check that was killed leaves its copy, prices and all
    (audit M11, D-15.132)."""
    _checked(target)
    conn = await asyncpg.connect(dsn)
    try:
        found = await conn.fetchval("SELECT count(*) FROM pg_namespace WHERE nspname = $1", target)
        await conn.execute(f"DROP SCHEMA IF EXISTS {target} CASCADE")
        return bool(found)
    finally:
        await conn.close()


async def check(dsn: str, source: str = "engine", target: str = SCRATCH) -> dict[str, Any]:
    """Stage, verify, drop. Raises on any difference (a broken chain, a
    replay that differs), and JournalIntegrityError when the replay is not
    possible."""
    try:
        copied = await stage(dsn, source, target)
        result = await verify(dsn, target)
        if result.get("replay") == PURGED:
            raise JournalIntegrityError("the replay is not possible (licensed prices purged)")
        return {"copied": copied, **result}
    finally:
        await drop(dsn, target)


def main() -> None:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is not set")
    source = os.environ.get("PROPFIRM_SCHEMA", "engine")
    try:
        result = asyncio.run(check(dsn, source))
    except Exception as error:  # any difference is the answer: refused, exit 1
        print(json.dumps({"release": "refused", "reason": repr(error)}))
        sys.exit(1)
    print(json.dumps({"release": "replays identically", **result}))


if __name__ == "__main__":
    main()
