"""The API process as production starts it (`propfirm.api.main`): from its
environment alone, the start-up builds every service against PostgreSQL and
Valkey, starts its background rounds, and shuts them down cleanly. The
other API tests build the app with a test rig; this one runs the real
start-up path [P2]."""

import asyncio
import uuid
from collections.abc import Iterator

import asyncpg
import httpx
import pytest
from fastapi import FastAPI

from propfirm.api import main
from propfirm.service.config import ConfigError

pytestmark = pytest.mark.integration


@pytest.fixture
def schemas(database_url: str) -> Iterator[str]:
    prefix = f"t_{uuid.uuid4().hex[:12]}"
    yield prefix

    async def drop() -> None:
        conn = await asyncpg.connect(database_url)
        try:
            names = await conn.fetch(
                "SELECT nspname FROM pg_namespace WHERE nspname LIKE $1", f"{prefix}%"
            )
            for row in names:
                await conn.execute(f"DROP SCHEMA IF EXISTS {row['nspname']} CASCADE")
        finally:
            await conn.close()

    asyncio.run(drop())


@pytest.fixture
def env(
    monkeypatch: pytest.MonkeyPatch, database_url: str, valkey_url: str, schemas: str
) -> pytest.MonkeyPatch:
    values = {
        "DATABASE_URL": database_url,
        "VALKEY_URL": valkey_url,
        "OIDC_ISSUER": "http://idp.invalid/realms/propfirm",
        "OIDC_JWKS_URL": "http://idp.invalid/realms/propfirm/protocol/openid-connect/certs",
        "PROPFIRM_SANDBOX": "1",
        "PROPFIRM_SCHEMA": schemas,
        "PROPFIRM_READ_SCHEMA": f"{schemas}_r",
        "PROPFIRM_CUSTOMER_SCHEMA": f"{schemas}_c",
        "PROPFIRM_SETTINGS_SCHEMA": f"{schemas}_s",
        "PROPFIRM_STAFF_SCHEMA": f"{schemas}_st",
        "PROPFIRM_AUDIT_SCHEMA": f"{schemas}_au",
        "STAFF_OWNERS": "kc-owner-a=Owner A;kc-owner-b=Owner B",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    for name in ("STAFF_IDP_URL", "DIDIT_API_KEY", "SMTP_HOST"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_identity_provider_is_required(env: pytest.MonkeyPatch) -> None:
    env.delenv("OIDC_JWKS_URL")

    async def scenario() -> None:
        async with main.lifespan(FastAPI()):
            pass

    with pytest.raises(ConfigError, match="OIDC_ISSUER and OIDC_JWKS_URL"):
        asyncio.run(scenario())


def test_production_start_up_serves_and_stops(env: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        app = main.app
        async with main.lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://api") as api:
                health = await api.get("/health")
                assert health.status_code == 200, health.text
                # a staff route needs a token from the identity provider
                assert (await api.get("/staff/audit")).status_code == 401
            running = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            assert running, "the background rounds were started"
        await asyncio.sleep(0)
        left = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert all(t.done() or t.cancelling() for t in left)

    asyncio.run(scenario())


def test_background_rounds_run_without_error(
    env: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Every round (settings and provisioning, oversight, leavers, stage
    progression and the rest) runs against a fresh database and logs no
    failure; each is retried on its next round when one does."""
    for name in ("RECONCILE_S", "CUTOFF_S", "LIFECYCLE_S"):
        env.setattr(main, name, 0.01)

    async def scenario() -> None:
        async with main.lifespan(main.app):
            await asyncio.sleep(0.5)

    with caplog.at_level("ERROR", logger="propfirm.api.main"):
        asyncio.run(scenario())
    assert [r.getMessage() for r in caplog.records if r.levelname == "ERROR"] == []


def test_read_model_creation_is_idempotent_and_serialised(database_url: str, schemas: str) -> None:
    """The API and the projector may create the read tables at the same
    moment on a new database; neither fails."""
    from propfirm.service.projector import ensure_read_model

    async def scenario() -> list[str]:
        pool = await asyncpg.create_pool(database_url, min_size=4, max_size=4)
        try:

            async def once() -> None:
                async with pool.acquire() as conn:
                    await ensure_read_model(conn, f"{schemas}_r")

            await asyncio.gather(*(once() for _ in range(4)))
            await once()
            rows = await pool.fetch(
                "SELECT tablename FROM pg_tables WHERE schemaname = $1 ORDER BY 1", f"{schemas}_r"
            )
            return [r["tablename"] for r in rows]
        finally:
            await pool.close()

    assert asyncio.run(scenario()) == ["account_events", "bars", "cursor"]
