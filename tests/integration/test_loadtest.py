"""Acceptance test 6's tool (D-15.95): a second engine on its own schema and
stream, timed end to end, then removed; the platform's data untouched."""

import asyncio
import os

import asyncpg
import pytest
import valkey

from propfirm.service.loadtest import Result, run

pytestmark = pytest.mark.integration


def test_a_small_run_times_every_update_and_leaves_nothing_behind(
    database_url: str, valkey_url: str, pg_schema: str, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {
        **os.environ,
        "DATABASE_URL": database_url,
        "VALKEY_URL": valkey_url,
        "PROPFIRM_SETTINGS_SCHEMA": f"{pg_schema}_settings",
    }
    env.pop("PROPFIRM_ANCHOR_PATH", None)
    args = ["--accounts", "20", "--symbols", "3", "--updates", "20", "--bound-ms", "5000"]
    status = asyncio.run(run(args, env))
    out = capsys.readouterr().out
    assert status == 0, out
    assert "accounts 20, symbols 3, updates 20, inputs refused 0" in out
    assert "is within the bound" in out

    async def leftovers() -> list[str]:
        conn = await asyncpg.connect(database_url)
        try:
            rows = await conn.fetch(
                "SELECT nspname FROM pg_namespace WHERE nspname LIKE 'loadtest\\_%'"
            )
            return [r["nspname"] for r in rows]
        finally:
            await conn.close()

    assert asyncio.run(leftovers()) == []
    client = valkey.Valkey.from_url(valkey_url)
    assert list(client.scan_iter(match="loadtest:*")) == []
    assert list(client.scan_iter(match="live:loadtest_*")) == []


def test_percentiles_are_nearest_rank() -> None:
    r = Result(1, ("EUR/USD",), 100, 0, tuple(float(i) for i in range(1, 101)))
    assert (r.percentile(0.5), r.percentile(0.95), r.percentile(0.99)) == (50.0, 95.0, 99.0)
    assert Result(1, ("X",), 3, 0, (1.0, 2.0, 3.0)).percentile(0.99) == 3.0


def test_the_pass_bound_is_the_owners_100_ms() -> None:
    """D-15.97: without --bound-ms the run fails above a 100 ms p99."""
    from propfirm.service import loadtest

    assert loadtest.BOUND_MS == 100.0
