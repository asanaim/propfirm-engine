"""Verify the engine's journal: the last step of a restore (D-15.31; the
restore drill of gate G1 ends in an identical replay).

    python -m propfirm.service.verify

Run with the engine stopped (the journal takes its writer lock, so a
running engine stops the check before it starts). Two checks, in order:

1. the hash chain: numbering, links, hashes and stored prices, without
   replaying (works after a licensed-price purge);
2. a full replay from the setup, every record: the engine's decisions are
   computed again and must equal the recorded ones; any difference stops
   with an error. After a purge of licensed prices the records before the
   last purge boundary can no longer be replayed: the replay then runs from
   that boundary, every record after it (D-15.122), and says so. With no
   boundary it is not possible, which is reported as such, not as a
   failure.

Prints one JSON line (records, head hash, replay result); exits 1 on any
discrepancy. Environment: DATABASE_URL; PROPFIRM_SCHEMA (default `engine`).
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from propfirm.journal.anchor import FileAnchorStore
from propfirm.journal.anchor_remote import anchor_store, bucket_from_env
from propfirm.journal.codec import digest
from propfirm.journal.machine import JournalIntegrityError, PricesUnavailableError
from propfirm.journal.postgres import PostgresJournal
from propfirm.journal.runner import check_anchors, rebuild, verify_chain

PURGED = "not possible: licensed prices purged"
FROM_BOUNDARY = "identical from purge boundary"


async def verify(database_url: str, schema: str, anchor_path: Path | None = None) -> dict[str, Any]:
    """The checks' result; raises on a broken chain, a record that differs
    from its external anchor (or an anchored one missing: rolled back), or a
    replay that differs. A restore runs it with the restored anchors (audit
    pass 4, D10)."""
    store = await PostgresJournal.connect(database_url, schema)
    try:
        records, head = await verify_chain(store)
        anchored = "not checked (no anchor file)"
        if anchor_path is not None:
            text = await store.setup()
            if text is None:
                raise JournalIntegrityError("no setup: an empty journal cannot match anchors")
            anchors = anchor_store(os.environ, FileAnchorStore(anchor_path), "journal")
            if anchors is None:  # never: a file is given
                raise JournalIntegrityError("no anchor store")
            await check_anchors(store, digest(text), records, anchors)
            anchored = "match"
            if bucket_from_env(os.environ) is not None:
                anchored = "match (file and bucket)"
        try:
            await rebuild(store, full=True)
            replay = "identical"
        except PricesUnavailableError:
            boundary = await store.latest_boundary()
            if boundary is None:
                replay = PURGED
            else:
                await rebuild(store, from_boundary=True)
                replay = f"{FROM_BOUNDARY} {boundary.seq}"
        return {
            "records": records,
            "head": head,
            "chain": "intact",
            "anchors": anchored,
            "replay": replay,
        }
    finally:
        await store.close()


def main() -> int:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    schema = os.environ.get("PROPFIRM_SCHEMA", "engine")
    anchors = os.environ.get("PROPFIRM_ANCHOR_PATH") or None
    try:
        result = asyncio.run(verify(database_url, schema, Path(anchors) if anchors else None))
    except Exception as error:  # the error is the result: reported, exit 1
        print(json.dumps({"chain_or_replay": "FAILED", "error": repr(error)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
