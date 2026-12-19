"""The auditor service and the audit check as run from the command line
(`python -m propfirm.audit.service [--verify]`): configuration, the check's
verdict and exit code, and the service shipping records to its sinks until
stopped [P2 step 7b]."""

import asyncio
import json
from pathlib import Path

import asyncpg
import pytest

from propfirm.audit import service
from propfirm.audit.chain import AuditEvent
from propfirm.audit.store import AuditStore, migrate
from propfirm.service.config import ConfigError
from propfirm.service.metrics import sample

pytestmark = pytest.mark.integration


def ev(i: int) -> AuditEvent:
    return AuditEvent(1_794_000_000_000 + i, "kc-x", "POST /staff/members", "", 201, "", f"r{i}")


async def seed(database_url: str, schema: str, n: int) -> None:
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2)
    try:
        async with pool.acquire() as conn:
            await migrate(conn, schema)
        store = AuditStore(pool, schema)
        for i in range(n):
            await store.append(ev(i))
    finally:
        await pool.close()


async def tamper(database_url: str, schema: str, seq: int) -> None:
    """An edit made with the triggers off, as a database superuser could."""
    conn = await asyncpg.connect(database_url)
    try:
        async with conn.transaction():
            await conn.execute(f"ALTER TABLE {schema}.audit_log DISABLE TRIGGER USER")
            await conn.execute(f"UPDATE {schema}.audit_log SET actor = 'kc-0' WHERE seq = {seq}")
            await conn.execute(f"ALTER TABLE {schema}.audit_log ENABLE TRIGGER USER")
    finally:
        await conn.close()


async def remove(database_url: str, schema: str, seq: int) -> None:
    """A rollback made with the triggers off, as a database superuser could."""
    conn = await asyncpg.connect(database_url)
    try:
        async with conn.transaction():
            await conn.execute(f"ALTER TABLE {schema}.audit_log DISABLE TRIGGER USER")
            await conn.execute(f"DELETE FROM {schema}.audit_log WHERE seq >= {seq}")
            await conn.execute(f"ALTER TABLE {schema}.audit_log ENABLE TRIGGER USER")
    finally:
        await conn.close()


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, database_url: str, pg_schema: str) -> pytest.MonkeyPatch:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("PROPFIRM_AUDIT_SCHEMA", pg_schema)
    monkeypatch.delenv("PROPFIRM_AUDIT_ANCHOR_PATH", raising=False)
    return monkeypatch


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        asyncio.run(service._main(verify=True))


def test_check_passes_then_names_the_broken_record(
    env: pytest.MonkeyPatch,
    database_url: str,
    pg_schema: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # an empty trail, migrated by the check itself, without anchors
    assert asyncio.run(service._main(verify=True)) == 0
    assert "ok: 0 records" in capsys.readouterr().out
    asyncio.run(seed(database_url, pg_schema, 3))
    assert asyncio.run(service._main(verify=True)) == 0
    out = capsys.readouterr().out
    assert out.startswith("ok: 3 records") and "internal consistency only" in out
    # with anchors: the first check anchors, and the note goes
    env.setenv("PROPFIRM_AUDIT_ANCHOR_PATH", str(tmp_path / "anchors.jsonl"))
    assert asyncio.run(service._main(verify=True)) == 0
    out = capsys.readouterr().out
    assert out.startswith("ok: 3 records, anchored to 3") and "internal" not in out
    asyncio.run(tamper(database_url, pg_schema, 2))
    assert asyncio.run(service._main(verify=True)) == 1
    assert capsys.readouterr().out.startswith("BROKEN at record 2:")


def test_service_ships_to_its_sinks_until_stopped(
    env: pytest.MonkeyPatch, database_url: str, pg_schema: str, tmp_path: Path
) -> None:
    sink = tmp_path / "siem.jsonl"
    env.setenv("PROPFIRM_SIEM_SINKS", f"file:{sink}")
    env.setenv("PROPFIRM_AUDIT_PASS_MS", "20")
    env.setenv("PROPFIRM_AUDIT_ANCHOR_PATH", str(tmp_path / "anchors.jsonl"))
    asyncio.run(seed(database_url, pg_schema, 4))

    async def scenario() -> int:
        stop = asyncio.Event()
        running = asyncio.create_task(service._main(verify=False, stop=stop))
        for _ in range(250):  # up to 5 s for the first pass
            if sink.exists() and len(sink.read_text().splitlines()) >= 4:
                break
            await asyncio.sleep(0.02)
        await seed(database_url, pg_schema, 2)  # later records ship on a later pass
        for _ in range(250):
            if len(sink.read_text().splitlines()) >= 6:
                break
            await asyncio.sleep(0.02)
        stop.set()
        return await asyncio.wait_for(running, 5)

    assert asyncio.run(scenario()) == 0
    shipped = [json.loads(line)["event"]["sequence"] for line in sink.read_text().splitlines()]
    assert shipped == [1, 2, 3, 4, 5, 6]


def test_service_gauges_the_chain_each_pass(
    env: pytest.MonkeyPatch, database_url: str, pg_schema: str, tmp_path: Path
) -> None:
    """Audit L8 (D-15.143): 1 while the trail is intact, 0 once it is broken."""
    env.setenv("PROPFIRM_SIEM_SINKS", f"file:{tmp_path / 'siem.jsonl'}")
    env.setenv("PROPFIRM_AUDIT_PASS_MS", "20")
    asyncio.run(seed(database_url, pg_schema, 3))

    async def until(name: str, value: float) -> None:
        for _ in range(250):  # up to 5 s
            if sample(name) == value:
                return
            await asyncio.sleep(0.02)
        raise AssertionError(f"{name} never reached {value}: {sample(name)}")

    async def scenario() -> int:
        stop = asyncio.Event()
        running = asyncio.create_task(service._main(verify=False, stop=stop))
        await until("propfirm_audit_verified_seq", 3)
        assert sample("propfirm_audit_chain_ok") == 1
        # each pass re-reads the head it checked last: removed, it is a break
        await remove(database_url, pg_schema, 3)
        await until("propfirm_audit_chain_ok", 0)
        stop.set()
        return await asyncio.wait_for(running, 5)

    assert asyncio.run(scenario()) == 0


def test_bad_cadence_is_refused(env: pytest.MonkeyPatch) -> None:
    env.setenv("PROPFIRM_AUDIT_PASS_MS", "0")
    with pytest.raises(ConfigError, match="PROPFIRM_AUDIT_PASS_MS"):
        asyncio.run(service._main(verify=False, stop=asyncio.Event()))
