"""Employees' own to-do notes in the back office [7 Nov 2026]."""

import asyncio

import pytest

from propfirm.service.feeder import now_ms
from propfirm.staff.directory import Owner
from tests.integration.test_customers import platform

pytestmark = pytest.mark.integration

OWNERS = (Owner("kc-owner-a", "Owner A"), Owner("kc-owner-b", "Owner B"))
NONE: tuple[str, ...] = ()


def test_employees_keep_their_own_notes(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        rig = platform(database_url, valkey_url, pg_schema, start_engine=False, owners=OWNERS)
        async with rig as p:
            due = now_ms() + 86_400_000
            note = {"text": "Call the auditor", "due_at": due}
            added = await p.call("POST", "/staff/me/notes", "kc-owner-a", note, NONE)
            assert added.status_code == 201, added.text
            note_id = added.json()["id"]
            todo = (await p.call("GET", "/staff/me", "kc-owner-a", None, NONE)).json()["todo"]
            mine = [t for t in todo if t["kind"] == "note"]
            assert [(t["ref"], t["title"], t["due_at"]) for t in mine] == [
                (str(note_id), "Call the auditor", due)
            ]
            # another employee neither sees nor ticks it
            theirs = (await p.call("GET", "/staff/me", "kc-owner-b", None, NONE)).json()["todo"]
            assert all(t["kind"] != "note" for t in theirs)
            assert (
                await p.call("POST", f"/staff/me/notes/{note_id}/done", "kc-owner-b", None, NONE)
            ).status_code == 404
            done = await p.call("POST", f"/staff/me/notes/{note_id}/done", "kc-owner-a", None, NONE)
            assert done.status_code == 200
            assert (
                await p.call("POST", f"/staff/me/notes/{note_id}/done", "kc-owner-a", None, NONE)
            ).status_code == 404
            todo = (await p.call("GET", "/staff/me", "kc-owner-a", None, NONE)).json()["todo"]
            assert all(t["kind"] != "note" for t in todo)
            past = await p.call(
                "POST", "/staff/me/notes", "kc-owner-a", {"text": "x", "due_at": 1}, NONE
            )
            assert past.status_code == 422
            assert (
                await p.call("POST", "/staff/me/notes", "kc-owner-a", {"text": "  "}, NONE)
            ).status_code == 422
            assert (
                await p.call("POST", "/staff/me/notes", body={"text": "trader"})
            ).status_code == 403

    asyncio.run(scenario())
