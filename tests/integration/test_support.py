"""Support tickets, disputes and appeals through the API (rule AC21; D-15.7)."""

import asyncio
import base64
from typing import Any

import pytest

from propfirm.service.feeder import now_ms
from tests.integration.test_cases import funded_instant
from tests.integration.test_customers import ADULT, LITE_10K, eventually, platform
from tests.integration.test_payouts import DAY, USDT, _payable, instant_without_consistency
from tests.integration.test_progression import STAFF, Market
from tests.integration.test_settings import ADMIN

pytestmark = pytest.mark.integration

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


async def breach(p: Any) -> str:
    """A Lite 10K of CIF00000001, breached by a loss past the daily limit."""
    market = Market(p)
    await market.price(110_000)
    order = (await p.call("POST", "/orders", body=LITE_10K)).json()
    acc: str = (await p.call("POST", order["pay_url"])).json()["acc"]
    await eventually(lambda: p.live.account(acc))
    assert (await p.call("GET", "/me/tickets/disputable")).json() == []
    trade = {"symbol": "EUR/USD", "side": "buy", "type": "market", "volume": 200}
    opened = await p.call("POST", f"/accounts/{acc}/orders", body=trade)
    assert opened.json()["status"] == "done", opened.text
    await market.price(109_700)  # 30 pips on 2 lots: $600, past the 3 % daily

    async def breached() -> dict[str, Any] | None:
        view = await p.live.account(acc)
        return view if view is not None and view["status"] == "breached" else None

    await eventually(breached)
    return acc


def test_tickets_and_a_breach_dispute(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert (await p.call("POST", "/me", body=ADULT)).status_code == 201

            # a ticket with a screenshot; a file is judged by its bytes
            shot = {"name": "../screen shot.PNG", "data": b64(PNG)}
            ask = {
                "category": "technical",
                "subject": "Chart does not load",
                "body": "The chart stays empty.",
                "files": [shot],
            }
            fake = ask | {"files": [{"name": "x.png", "data": b64(b"MZ\x90\x00")}]}
            refused = await p.call("POST", "/me/tickets", body=fake)
            assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "file")
            made = await p.call("POST", "/me/tickets", body=ask)
            assert made.json() == {"tkt": "TKT00000001"}, made.text
            url = "/me/tickets/TKT00000001"
            mine = (await p.call("GET", url)).json()
            assert (mine["status"], mine["dispute"]) == ("pending", None)
            (first,) = mine["messages"]
            (attached,) = first["files"]
            assert (attached["name"], attached["mime"]) == ("screen shot.png", "image/png")
            got = (await p.call("GET", f"{url}/files/{attached['id']}")).json()
            assert base64.b64decode(got["data"]) == PNG
            assert (await p.call("GET", url, "u2")).status_code == 404  # not registered
            assert (await p.call("POST", "/me", "u2", ADULT)).status_code == 201
            assert (await p.call("GET", url, "u2")).status_code == 404  # not theirs

            # staff: the queue, take, reply; the trader is emailed, sees the firm
            queue = await p.call("GET", "/staff/tickets?status=pending", "staff-1", None, STAFF)
            assert [t["tkt"] for t in queue.json()] == ["TKT00000001"]
            assert (await p.call("GET", "/staff/tickets", "u1")).status_code == 403

            # the Ctrl+K search (rule AC06): subject words in any case, or a reference
            async def found(q: str) -> list[str]:
                got = await p.call("GET", f"/staff/tickets?q={q}&limit=5", "staff-1", None, STAFF)
                assert got.status_code == 200, got.text
                return [t["tkt"] for t in got.json()]

            assert await found("CHART%20does") == ["TKT00000001"]
            assert await found("tkt00000001") == ["TKT00000001"]
            assert await found("cif00000001") == ["TKT00000001"]
            assert await found("chart%25") == []  # % matches only itself
            assert await found("no%20such") == []
            too_short = await p.call("GET", "/staff/tickets?q=c", "staff-1", None, STAFF)
            assert too_short.status_code == 422
            staff = "/staff/tickets/TKT00000001"
            assert (
                await p.call("POST", f"{staff}/take", "staff-1", None, STAFF)
            ).status_code == 200
            answer = {"body": "Clear the cache, please."}
            sent = await p.call("POST", f"{staff}/messages", "staff-1", answer, STAFF)
            assert sent.status_code == 201, sent.text
            seen = (await p.call("GET", url)).json()
            assert seen["status"] == "answered"
            assert [m["author"] for m in seen["messages"]] == ["you", "pipridge support"]
            assert "assignee" not in seen
            inside = (await p.call("GET", staff, "staff-1", None, STAFF)).json()
            assert inside["assignee"] == "staff-1" and inside["cif"] == "CIF00000001"
            assert p.notifications is not None
            (queued,) = await p.notifications.store.for_customer("CIF00000001")
            assert queued["subject"] == "A new reply on your ticket TKT00000001"

            # the trader replies, then closes; a closed ticket takes no reply
            more = await p.call("POST", f"{url}/messages", body={"body": "Fixed, thanks."})
            assert more.status_code == 201
            assert (await p.call("GET", url)).json()["status"] == "pending"
            assert (await p.call("POST", f"{url}/close")).status_code == 200
            late = await p.call("POST", f"{url}/messages", body={"body": "One more."})
            assert (late.status_code, late.json()["detail"]["code"]) == (409, "closed")
            back = await p.call("POST", f"{staff}/reopen", "staff-1", None, STAFF)
            assert back.status_code == 200
            assert (await p.call("GET", url)).json()["status"] == "pending"

            # a breach, emailed once, disputed once within the window
            acc = await breach(p)
            await p.lifecycle.poll(now_ms())
            mail = await p.notifications.store.for_customer("CIF00000001")
            (ended,) = [n for n in mail if n["kind"] == "account_breached"]
            assert ended["subject"] == f"Account {acc} has ended"
            assert "the daily loss limit" in ended["body"]
            (target,) = (await p.call("GET", "/me/tickets/disputable")).json()
            assert (target["category"], target["acc"]) == ("breach_dispute", acc)
            dispute = {
                "category": "breach_dispute",
                "subject": "The breach came from a price spike",
                "body": "The price jumped for one second.",
                "acc": acc,
            }
            other = await p.call("POST", "/me/tickets", "u2", dispute)
            assert other.status_code == 404  # not their account
            opened = await p.call("POST", "/me/tickets", body=dispute)
            assert opened.json() == {"tkt": "TKT00000002"}, opened.text
            twice = await p.call("POST", "/me/tickets", body=dispute)
            assert twice.json()["detail"]["code"] == "disputed"
            assert (await p.call("GET", "/me/tickets/disputable")).json() == []

            # a specialist decides; the trader appeals; a team lead decides, finally
            d = "/staff/tickets/TKT00000002"
            early = await p.call("POST", "/me/tickets/TKT00000002/appeal", body={"reason": "x"})
            assert early.json()["detail"]["code"] == "not_appealable"
            upheld = {"outcome": "upheld", "rationale": "The price was the platform price."}
            decided = await p.call("POST", f"{d}/decision", "staff-1", upheld, STAFF)
            assert decided.json()["dispute"] == "decided", decided.text
            again = await p.call("POST", f"{d}/decision", "staff-2", upheld, STAFF)
            assert again.json()["detail"]["code"] == "decided"
            view = (await p.call("GET", "/me/tickets/TKT00000002")).json()
            assert view["dispute"] == "decided" and view["appealable"]
            assert view["messages"][-1]["body"].startswith("Decision: upheld.")
            reason = {"reason": "The feed shows a one-tick spike."}
            appealed = await p.call("POST", "/me/tickets/TKT00000002/appeal", body=reason)
            assert appealed.status_code == 200, appealed.text
            once = await p.call("POST", "/me/tickets/TKT00000002/appeal", body=reason)
            assert once.json()["detail"]["code"] == "not_appealable"
            reversed_ = {"outcome": "reversed", "rationale": "The spike was a bad tick."}
            below = await p.call("POST", f"{d}/decision", "staff-2", reversed_, STAFF)
            assert below.json()["detail"]["permission"] == "appeal.breach"
            final = await p.call("POST", f"{d}/decision", "admin-1", reversed_, ADMIN)
            assert final.json()["dispute"] == "final", final.text
            closed = (await p.call("GET", "/me/tickets/TKT00000002")).json()
            assert (closed["status"], closed["dispute"]) == ("closed", "final")
            assert [s["kind"] for s in closed["steps"]] == [
                "decided",
                "appealed",
                "appeal_decided",
                "closed",
            ]
            assert closed["steps"][2]["outcome"] == "reversed"
            stuck = await p.call("POST", f"{d}/reopen", "admin-1", None, ADMIN)
            assert stuck.json()["detail"]["code"] == "final"
            plain = "/staff/tickets/TKT00000001/decision"
            not_one = await p.call("POST", plain, "admin-1", upheld, ADMIN)
            assert not_one.json()["detail"]["code"] == "not_dispute"

    asyncio.run(scenario())


def test_the_appeal_needs_a_second_reviewer(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert (await p.call("POST", "/me", body=ADULT)).status_code == 201
            acc = await breach(p)
            dispute = {
                "category": "breach_dispute",
                "subject": "Breach dispute",
                "body": "Please check.",
                "acc": acc,
            }
            assert (await p.call("POST", "/me/tickets", body=dispute)).status_code == 201
            d = "/staff/tickets/TKT00000001"
            upheld = {"outcome": "upheld", "rationale": "Checked."}
            assert (
                await p.call("POST", f"{d}/decision", "admin-1", upheld, ADMIN)
            ).status_code == 200
            appeal = {"reason": "Please look again."}
            assert (
                await p.call("POST", "/me/tickets/TKT00000001/appeal", body=appeal)
            ).status_code == 200
            same = await p.call("POST", f"{d}/decision", "admin-1", upheld, ADMIN)
            assert same.json()["detail"]["code"] == "same_person"
            other = await p.call("POST", f"{d}/decision", "admin-2", upheld, ADMIN)
            assert other.json()["dispute"] == "final"

    asyncio.run(scenario())


def test_a_denied_payout_is_disputed_within_the_window(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    offset = {"ms": 0}

    def clock() -> int:
        return now_ms() + offset["ms"]

    async def scenario() -> None:
        async with platform(
            database_url,
            valkey_url,
            pg_schema,
            instant_without_consistency(),
            funded=True,
            clock=clock,
        ) as p:
            acc = await funded_instant(p)
            await eventually(lambda: _payable(p, acc))
            await p.call("POST", "/me/wallet", body={"address": USDT})
            offset["ms"] = 15 * DAY
            po = (await p.call("POST", f"/accounts/{acc}/payouts")).json()["po"]
            no = {"reason": "a rule was broken", "ground": "trading_rules"}
            denied = await p.call("POST", f"/staff/payouts/{po}/deny", "staff-1", no, STAFF)
            assert denied.json()["status"] == "denied", denied.text
            assert p.notifications is not None
            mail = await p.notifications.store.for_customer("CIF00000001")
            assert [n["subject"] for n in mail if n["kind"] == "payout_update"] == [
                f"Payout {po}: denied"
            ]

            (target,) = (await p.call("GET", "/me/tickets/disputable")).json()
            assert (target["category"], target["po"], target["acc"]) == ("payout_dispute", po, acc)
            dispute = {
                "category": "payout_dispute",
                "subject": "My payout was denied",
                "body": "I followed every rule.",
                "po": po,
            }
            offset["ms"] += 31 * DAY  # past the 30 days
            late = await p.call("POST", "/me/tickets", body=dispute)
            assert late.json()["detail"]["code"] == "late"
            assert (await p.call("GET", "/me/tickets/disputable")).json() == []
            offset["ms"] -= 2 * DAY
            made = await p.call("POST", "/me/tickets", body=dispute)
            assert made.status_code == 201, made.text
            (ticket,) = (await p.call("GET", "/me/tickets")).json()
            assert (ticket["acc"], ticket["po"], ticket["dispute"]) == (acc, po, "open")
            goodwill = {"outcome": "goodwill", "rationale": "A free retake is offered."}
            url = f"/staff/tickets/{ticket['tkt']}/decision"
            decided = await p.call("POST", url, "staff-1", goodwill, STAFF)
            assert decided.json()["dispute"] == "decided", decided.text
            offset["ms"] += 15 * DAY  # past the 14 days to appeal
            appeal = {"reason": "A retake is not enough."}
            shown = (await p.call("GET", f"/me/tickets/{ticket['tkt']}")).json()
            assert shown["appeal_until"] is not None and not shown["appealable"]
            gone = await p.call("POST", f"/me/tickets/{ticket['tkt']}/appeal", body=appeal)
            assert gone.json()["detail"]["code"] == "late"

    asyncio.run(scenario())
