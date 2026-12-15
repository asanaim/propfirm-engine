"""Seal every stored secret again under a new key (D-15.101; runbook,
"Secrets and keys": `PROPFIRM_SECRETS_KEY`).

The payment, withdrawal and extension secrets entered in the Office are
kept encrypted with PROPFIRM_SECRETS_KEY (rule AC14). To change that key
without entering each secret again:

1. In `.env.prod`: the new key as PROPFIRM_SECRETS_KEY, the previous one
   as PROPFIRM_SECRETS_KEY_OLD; `deploy/install.sh`. Every secret still
   opens (the old key opens, only the new one seals).
2. `dc run --rm --no-deps api /opt/venv/bin/python -m propfirm.settings.rekey
   --by "Name Surname" --reason "yearly rotation"`.
3. Remove PROPFIRM_SECRETS_KEY_OLD; `deploy/install.sh`.

Each secret not yet under the new key is opened, sealed again with a fresh
nonce and recorded as a new setting change in force at once, in the name
given, with the reason: records are append-only, the old sealed value stays
in the history (useless without the old key, which is then destroyed).
The value itself does not change, so no second approval is asked (AC02
covers changes of value); the change is in the setting history like any
other. A secret neither key opens is reported and left as it is; the run
then exits 1. `--dry-run` reports without recording.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence

import asyncpg
from cryptography.exceptions import InvalidTag

from propfirm.service.feeder import now_ms
from propfirm.settings.methods import MethodSecret, Vault, secrets_in_force
from propfirm.settings.store import SettingsStore

REASON_PREFIX = "secrets key rotation: "


async def rekey(
    store: SettingsStore, vault: Vault, by: str, reason: str, ts: int, *, dry_run: bool = False
) -> tuple[list[str], list[str], list[str]]:
    """(sealed again, already under the new key, unreadable), each as
    "owner/name"."""
    changes = sorted(await store.applied_changes(), key=lambda c: c.id)
    secrets = secrets_in_force(c.setting for c in changes)
    done: list[str] = []
    current: list[str] = []
    unreadable: list[str] = []
    for (owner, name), sealed in sorted(secrets.items()):
        label = f"{owner}/{name}"
        if vault.under_current(sealed):
            current.append(label)
            continue
        try:
            plain = vault.open(sealed)
        except InvalidTag:
            unreadable.append(label)
            continue
        fresh: MethodSecret = vault.seal(owner, name, plain, os.urandom(12))
        if not dry_run:
            await store.record(fresh, by, None, REASON_PREFIX + reason, ts, applied=True)
        done.append(label)
    return done, current, unreadable


async def _main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="propfirm.settings.rekey", description=__doc__)
    parser.add_argument("--by", required=True, help="the person running it, for the record")
    parser.add_argument("--reason", required=True, help="why (1 to 400 characters)")
    parser.add_argument("--dry-run", action="store_true", help="report, record nothing")
    opts = parser.parse_args(argv)
    by, reason = opts.by.strip(), opts.reason.strip()
    if not by or not 1 <= len(reason) <= 400:
        print("--by and --reason (1 to 400 characters) are required", file=sys.stderr)
        return 2
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    vault = Vault.from_env()
    pool = await asyncpg.create_pool(url, min_size=1, max_size=2)
    try:
        store = await SettingsStore.open(
            pool, os.environ.get("PROPFIRM_SETTINGS_SCHEMA", "settings")
        )
        done, current, unreadable = await rekey(
            store, vault, by, reason, now_ms(), dry_run=opts.dry_run
        )
    finally:
        await pool.close()
    verb = "would seal again" if opts.dry_run else "sealed again"
    print(f"{verb}: {len(done)} {done}")
    print(f"already under the new key: {len(current)}")
    if unreadable:
        print(f"UNREADABLE with either key, left as they are: {unreadable}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    return asyncio.run(_main(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
