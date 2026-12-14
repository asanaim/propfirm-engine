"""Referral ledger (D-14.15): a code entered at registration earns 10 % of
the referred customer's first paid account, once, after a 30-day holdback;
a clawback is a new entry; refused codes do not stop registration."""

import asyncio

import pytest

from tests.integration.test_customers import ADULT, LITE_10K, platform

pytestmark = pytest.mark.integration

DAY = 86_400_000


def test_a_referral_earns_once_on_the_first_paid_account(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert p.referrals is not None
            await p.call("POST", "/me", "ref", ADULT)
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            code = mine["code"]
            assert (mine["on"], mine["commission_percent"], mine["holdback_days"]) == (
                True,
                "10",
                30,
            )
            assert (
                len(code) == 8
                and (await p.call("GET", "/me/referrals", "ref")).json()["code"] == code
            )

            # refused codes: registration still succeeds
            bad = await p.call("POST", "/me", "u2", {**ADULT, "ref": "ZZZZZZZZ"})
            assert bad.status_code == 201 and bad.json()["referral"] == {
                "accepted": False,
                "code": "unknown_code",
            }
            india = await p.call(
                "POST", "/me", "u3", {**ADULT, "residence_country": "IN", "ref": code}
            )
            if india.status_code == 201:  # registration may be open to India by setting
                assert india.json()["referral"]["code"] == "country"
                # a refused country: no partner area in the menu (D-15.82)
                assert (await p.call("GET", "/me/referrals/open", "u3")).json() == {"on": False}

            good = await p.call(
                "POST", "/me", "new", {**ADULT, "full_name": "New Trader", "ref": code}
            )
            assert good.json()["referral"] == {"accepted": True, "code": None}

            # a free trial earns nothing; the first paid account does, once
            await p.call("POST", "/me/trial", "new")
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 0
            first = (await p.call("POST", "/orders", "new", LITE_10K)).json()
            await p.call("POST", first["pay_url"], "new")
            second = (await p.call("POST", "/orders", "new", LITE_10K)).json()
            await p.call("POST", second["pay_url"], "new")
            assert await p.referrals.accrue(p.clock()) == 0  # within the minute: not run
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 1
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 0  # once; repeats earn none

            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["referred"], mine["accrued_cents"], mine["available_cents"]) == (1, 550, 0)
            # the traders referred, numbered, with no name or email (D-15.82)
            (trader,) = mine["traders"]
            assert set(trader) == {
                "n",
                "signed_up_at",
                "earned_at",
                "commission_cents",
                "taken_back_at",
            }
            assert (trader["n"], trader["commission_cents"], trader["taken_back_at"]) == (
                1,
                550,
                None,
            )
            assert trader["earned_at"] is not None and trader["signed_up_at"] <= trader["earned_at"]
            assert (await p.call("GET", "/me/referrals/open", "ref")).json() == {"on": True}
            # the partner area's statement (D-15.53): held for the holdback
            assert (mine["bought"], mine["earned_cents"], mine["held_cents"]) == (1, 550, 550)
            assert mine["taken_back_cents"] == 0
            (entry,) = mine["entries"]
            assert (entry["ord"], entry["kind"], entry["amount_cents"], entry["status"]) == (
                first["ord"],
                "accrued",
                550,
                "held",
            )
            referrer = await p.store.cif_by_subject("ref")
            assert referrer is not None
            later = await p.referrals.balance(referrer.cif, entry["available_at"])
            assert later.available_cents == 550  # after the holdback
            assert 29 * DAY < entry["available_at"] - entry["ts"] <= 30 * DAY

            # clawback: one proposes, another decides (audit pass 3, D03); a new
            # negative entry, once
            url = f"/staff/referrals/{first['ord']}/clawback"
            back = await p.call("POST", url, "staff-1", {"reason": "refunded"}, ("admin",))
            assert (back.status_code, back.json()["status"]) == (201, "proposed"), back.text
            assert (await p.call("GET", "/me/referrals", "ref")).json()["accrued_cents"] == 550
            twice = await p.call("POST", url, "staff-2", {"reason": "again"}, ("admin",))
            assert (twice.status_code, twice.json()["detail"]["code"]) == (409, "proposed")
            (open_one,) = (
                await p.call("GET", "/staff/referrals/clawbacks", "staff-2", None, ("admin",))
            ).json()
            assert (open_one["ord"], open_one["proposed_by"]) == (first["ord"], "staff-1")
            decide = f"{url}/decision"
            ok = {"approve": True, "reason": "refund confirmed"}
            own = await p.call("POST", decide, "staff-1", ok, ("admin",))
            assert (own.status_code, own.json()["detail"]["code"]) == (403, "same_person")
            done = await p.call("POST", decide, "staff-2", ok, ("admin",))
            assert done.status_code == 200, done.text
            assert (done.json()["status"], done.json()["entry"]["amount_cents"]) == (
                "approved",
                -550,
            )
            assert done.json()["entry"]["by_login"] == "staff-2"
            again = await p.call("POST", url, "staff-1", {"reason": "again"}, ("admin",))
            assert (again.status_code, again.json()["detail"]["code"]) == (409, "taken")
            after = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (after["accrued_cents"], after["earned_cents"]) == (0, 550)
            # taken back while held: nothing is held or available, never a
            # negative available amount (D-15.53)
            assert (after["taken_back_cents"], after["held_cents"], after["available_cents"]) == (
                550,
                0,
                0,
            )
            assert after["traders"][0]["taken_back_at"] is not None
            assert [(e["kind"], e["status"]) for e in after["entries"]] == [
                ("clawback", "taken_back"),
                ("accrued", "taken_back"),
            ]
            ledger = (await p.call("GET", "/staff/referrals", "staff-1", None, ("admin",))).json()
            assert [e["kind"] for e in ledger] == ["clawback", "accrued"]

    asyncio.run(scenario())
