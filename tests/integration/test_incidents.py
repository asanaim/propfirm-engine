"""Incident records through the API (outline M30, D-15.102): any staff
member opens one and builds the timeline; it moves forward only; it closes
after its review and every corrective action, by a team lead or above;
nothing is ever changed or deleted."""

import asyncio

import asyncpg
import httpx
import pytest

from tests.integration.test_customers import platform

pytestmark = pytest.mark.integration

T0 = 1_797_000_000_000
STAFF, ADMIN = ("staff",), ("admin",)


def test_an_incident_from_opening_to_closing(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    now = [T0]

    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, clock=lambda: now[0], start_engine=False
        ) as p:
            opened = {
                "class": "price",
                "severity": "sev1",
                "title": "Gold prices frozen",
                "started_at": T0 - 600_000,
                "text": "XAU/USD frozen since 10:00; orders refused.",
            }
            trader = await p.call("POST", "/staff/incidents", "u1", opened)
            assert trader.status_code == 403
            made = await p.call("POST", "/staff/incidents", "staff-1", opened, STAFF)
            assert made.status_code == 201, made.text
            inc = made.json()
            ref = inc["ref"]
            assert ref == "INC00000001" and inc["status"] == "open"
            assert inc["commander"] == "staff-1@example.com"

            url = f"/staff/incidents/{ref}/events"

            async def event(
                kind: str, value: dict[str, object], roles: tuple[str, ...] = STAFF
            ) -> httpx.Response:
                now[0] += 60_000
                return await p.call("POST", url, "staff-1", {"kind": kind, "value": value}, roles)

            assert (await event("account", {"account": "ACC00000007"})).status_code == 200
            assert (await event("account", {"account": "ACC00000007"})).status_code == 409
            assert (
                await event("status", {"status": "contained", "text": "symbol frozen"})
            ).status_code == 200
            back = await event("status", {"status": "open", "text": "back"})
            assert back.status_code == 409  # forward only
            act = await event("action", {"text": "Alert on a frozen symbol", "owner": "ops"})
            assert act.json()["open_actions"] == 1
            early = await event("review", {"root_cause": "x" * 20, "impact": "y" * 20})
            assert early.json()["detail"]["code"] == "order"  # the review follows the resolution
            await event("status", {"status": "resolved", "text": "feed back at 10:40"})
            no_review = await event("status", {"status": "closed", "text": "done"}, ADMIN)
            assert no_review.json()["detail"]["code"] == "review"
            await event(
                "review",
                {
                    "root_cause": "The provider stopped sending gold quotes.",
                    "impact": "No gold orders for 40 minutes; no breach.",
                },
            )
            open_action = await event("status", {"status": "closed", "text": "done"}, ADMIN)
            assert open_action.json()["detail"]["code"] == "actions"
            await event("action_done", {"no": 1, "note": "PriceStale alert added (D-15.96)"})
            staff_close = await event("status", {"status": "closed", "text": "reviewed"})
            assert staff_close.status_code == 403  # a team lead or above closes
            closed = await event("status", {"status": "closed", "text": "reviewed"}, ADMIN)
            assert closed.status_code == 200, closed.text
            assert closed.json()["status"] == "closed"
            after = await event("note", {"text": "late note"})
            assert after.status_code == 409

            full = (await p.call("GET", f"/staff/incidents/{ref}", "staff-1", None, STAFF)).json()
            assert [e["kind"] for e in full["timeline"]][:3] == ["note", "commander", "account"]
            assert full["accounts"] == ["ACC00000007"]
            assert full["review"]["root_cause"].startswith("The provider")
            listed = await p.call("GET", "/staff/incidents?open=true", "staff-1", None, STAFF)
            assert listed.json() == []
            assert (
                len((await p.call("GET", "/staff/incidents", "staff-1", None, STAFF)).json()) == 1
            )

            conn = await asyncpg.connect(database_url)
            try:
                for table, column in (("incidents", "title"), ("incident_events", "author")):
                    with pytest.raises(asyncpg.RaiseError):
                        await conn.execute(f"UPDATE {pg_schema}_c.{table} SET {column} = 'x'")
                    with pytest.raises(asyncpg.RaiseError):
                        await conn.execute(f"DELETE FROM {pg_schema}_c.{table}")
            finally:
                await conn.close()

    asyncio.run(scenario())
