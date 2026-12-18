"""Partner commission used (D-15.59) against PostgreSQL, Valkey and a
running engine, through the API: a challenge paid with commission (not
enough refused, no commission earned on it, a refund returns it), and a
USDT cash out (off by policy, identity and wallet first, two members of
staff, sent and confirmed, in the books)."""

import asyncio
import json
from dataclasses import replace

import asyncpg
import pytest

from propfirm.policy import Policy, load_policy
from tests.integration.test_customers import ADULT, LITE_10K, Platform, platform
from tests.integration.test_payouts import USDT  # a test wallet address

pytestmark = pytest.mark.integration

ADMIN = ("admin",)


def quick(cashout: bool = False) -> Policy:
    """Commission available at once (no holdback) and wallets usable at
    once, so a test need not wait 30 days."""
    policy = load_policy()
    return replace(
        policy,
        referrals=replace(policy.referrals, holdback_days=0, cashout=cashout),
        payouts=replace(policy.payouts, wallet_cooling_off_hours=0),
    )


async def earn(
    p: Platform, database_url: str, partner: str, buyer: str, extra_cents: int = 0
) -> None:
    """`buyer` registers with `partner`'s code and pays an order, which earns
    the shipped 10 % ($5.50); with `extra_cents`, that much more is booked
    on a second order of theirs, as a stand-in for more referred
    customers (the ledger takes new entries only)."""
    assert p.referrals is not None
    code = (await p.call("GET", "/me/referrals", partner)).json()["code"]
    made = await p.call("POST", "/me", buyer, {**ADULT, "ref": code})
    assert made.json()["referral"]["accepted"] is True
    first = (await p.call("POST", "/orders", buyer, LITE_10K)).json()
    await p.call("POST", first["pay_url"], buyer)
    assert await p.referrals.accrue(p.clock(), every_ms=0) == 1
    if not extra_cents:
        return
    second = (await p.call("POST", "/orders", buyer, LITE_10K)).json()
    await p.call("POST", second["pay_url"], buyer)
    referrer = await p.store.cif_by_subject(partner)
    referred = await p.store.cif_by_subject(buyer)
    assert referrer is not None and referred is not None
    now = p.clock()
    conn = await asyncpg.connect(database_url)
    try:
        await conn.execute(
            f"INSERT INTO {p.config.customer_schema}.referral_entries (referrer_cif, "
            f"referred_cif, ord, kind, amount_cents, available_at, ts) "
            f"VALUES ($1, $2, $3, 'accrued', $4, $5, $5)",
            referrer.cif,
            referred.cif,
            second["ord"],
            extra_cents,
            now,
        )
    finally:
        await conn.close()


async def credit_fee_refund(
    database_url: str, p: Platform, cif: str, ord_id: str, cents: int
) -> None:
    """A debited payout on `ord_id` whose eligibility credited `cents` of
    fee refund back as commission (written directly: the engine's payout
    flow is tested elsewhere)."""
    s = p.config.customer_schema
    now = p.clock()
    conn = await asyncpg.connect(database_url)
    try:
        acc = await conn.fetchval(f"SELECT acc FROM {s}.accounts WHERE ord = $1", ord_id)
        await conn.execute(
            f"INSERT INTO {s}.wallets (wal, cif, network, address, added_at, added_by, detail) "
            f"VALUES ('WAL-L5', $1, 'TRC20', $2, $3, 'test', '{{}}')",
            cif,
            USDT,
            now,
        )
        await conn.execute(
            f"INSERT INTO {s}.payouts (po, acc, cif, ord, wal, requested_at, "
            f"trader_amount_cents, debit_cents, status, debited_at) "
            f"VALUES ('PO-L5', $1, $2, $3, 'WAL-L5', $4, 100, 100, 'debited', $4)",
            acc,
            cif,
            ord_id,
            now,
        )
        await conn.execute(
            f"INSERT INTO {s}.payout_events (po, kind, ts, detail) VALUES "
            f"('PO-L5', 'requested', $1, $2::jsonb)",
            now,
            json.dumps({"eligibility": {"fee_refund_cents": 0, "commission_refund_cents": cents}}),
        )
    finally:
        await conn.close()


def test_a_partner_pays_a_challenge_with_commission(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, quick()) as p:
            assert p.referrals is not None and p.books is not None
            await p.call("POST", "/me", "top", ADULT)
            top_code = (await p.call("GET", "/me/referrals", "top")).json()["code"]
            # the partner was referred too: what they pay with commission
            # earns their own referrer nothing
            await p.call("POST", "/me", "ref", {**ADULT, "ref": top_code})
            await earn(p, database_url, "ref", "new")
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["spend"], mine["cashout"], mine["cashout_min_cents"]) == (
                True,
                False,
                5_000,
            )
            assert (mine["available_cents"], mine["usable_cents"], mine["spent_cents"]) == (
                550,
                550,
                0,
            )

            paid_with = {**LITE_10K, "commission": True}
            short = await p.call("POST", "/orders", "ref", paid_with)
            assert (short.status_code, short.json()["detail"]["code"]) == (
                409,
                "not_enough_commission",
            ), short.text
            both = await p.call("POST", "/orders", "ref", {**paid_with, "method": "usdt"})
            assert both.status_code == 422  # commission or a payment method, not both
            # cash out is off in the shipped policy until USDT payouts are set up
            off = await p.call("POST", "/me/commission/cashouts", "ref", {"amount_cents": 5_000})
            assert (off.status_code, off.json()["detail"]["code"]) == (409, "cashout_off")

            # more referred customers' commission: now it covers the price
            await earn(p, database_url, "ref", "new2", 4_450)
            placed = await p.call("POST", "/orders", "ref", paid_with)
            assert placed.status_code == 201, placed.text
            order = placed.json()
            assert (order["paid_with"], order["pay_url"], order["status"]) == (
                "commission",
                "",
                "provisioned",
            )
            price = int(order["price_cents"])
            assert price == 5_500
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["available_cents"], mine["spent_cents"], mine["usable_cents"]) == (
                5_550,
                5_500,
                50,
            )
            (spend,) = mine["spends"]
            assert (spend["ord"], spend["amount_cents"], spend["returned_cents"]) == (
                order["ord"],
                5_500,
                0,
            )
            # a fee refund paid with a payout of this order comes back as
            # commission, never as USDT (audit L5): stand-in payout, debited
            ref_cif = await p.store.cif_by_subject("ref")
            assert ref_cif is not None
            await credit_fee_refund(database_url, p, ref_cif.cif, order["ord"], 700)
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["spent_cents"], mine["usable_cents"]) == (4_800, 750)
            assert mine["spends"][0]["returned_cents"] == 700

            # no commission on an order paid with commission (top earns nothing)
            assert await p.referrals.accrue(p.clock(), every_ms=0) == 0
            assert (await p.call("GET", "/me/referrals", "top")).json()["referred"] == 1
            assert (await p.call("GET", "/me/referrals", "top")).json()["earned_cents"] == 0

            # no card or processor paid it: a chargeback is refused (audit L23)
            charged = await p.call(
                "POST",
                f"/staff/orders/{order['ord']}/chargebacks",
                "admin-1",
                {
                    "amount_cents": 1_000,
                    "fee_cents": 0,
                    "provider_case": "case-1",
                    "reason": "not mine",
                    "received_at": p.clock(),
                },
                ADMIN,
            )
            assert (charged.status_code, charged.json()["detail"]["code"]) == (
                409,
                "commission_paid",
            ), charged.text

            # a refund of it comes back as commission, not cash
            url = f"/staff/orders/{order['ord']}/refunds"
            asked = await p.call(
                "POST", url, "admin-1", {"amount_cents": 1_000, "reason": "goodwill"}, ADMIN
            )
            assert asked.status_code == 201, asked.text
            decided = await p.call(
                "POST",
                f"/staff/refunds/{asked.json()['rfd']}/decision",
                "admin-2",
                {"approve": True, "reason": "ok"},
                ADMIN,
            )
            assert decided.json()["status"] == "approved", decided.text
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            # 1,000 refunded and the 700 fee refund credited above
            assert (mine["spent_cents"], mine["usable_cents"]) == (3_800, 1_750)
            assert mine["spends"][0]["returned_cents"] == 1_700

            # the books: the order settles commissions payable, not cash
            await p.books.sync(p.clock(), every_ms=0)
            entries = {e["entry_id"]: e for e in await p.books.entries()}
            paid = {
                x["account"]: x["amount_cents"]
                for x in entries[f"order:{order['ord']}"]["postings"]
            }
            assert paid["liability:commissions_payable"] == 5_500 and "asset:cash" not in paid
            refunded = {
                x["account"]: x["amount_cents"]
                for x in entries[f"refund:{asked.json()['rfd']}"]["postings"]
            }
            assert refunded["liability:commissions_payable"] == -1_000
            assert "asset:cash" not in refunded
            credited = {
                x["account"]: x["amount_cents"] for x in entries["payout-debited:PO-L5"]["postings"]
            }
            assert credited["liability:commissions_payable"] == -700

    asyncio.run(scenario())


class Verified:
    """An identity check approved for everyone (the funded onboarding's
    check is tested on its own)."""

    async def approved_case(self, cif: str) -> object | None:
        return {"cif": cif}


def test_a_partner_cashes_out_commission_after_two_members_of_staff(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def with_cashout() -> None:
        async with platform(
            database_url,
            valkey_url,
            pg_schema,
            quick(cashout=True),
            commission_identity=Verified(),
        ) as p:
            assert p.commission is not None and p.books is not None
            await p.call("POST", "/me", "ref", ADULT)
            await earn(p, database_url, "ref", "new", 10_450)  # $110.00 in all
            ask = "/me/commission/cashouts"
            low = await p.call("POST", ask, "ref", {"amount_cents": 4_999})
            assert (low.status_code, low.json()["detail"]["code"]) == (422, "below_minimum")
            no_mfa = await p.call("POST", ask, "ref", {"amount_cents": 6_000}, mfa=False)
            assert (no_mfa.status_code, no_mfa.json()["detail"]["code"]) == (401, "mfa_required")
            no_wallet = await p.call("POST", ask, "ref", {"amount_cents": 6_000})
            assert no_wallet.json()["detail"]["code"] == "no_wallet"
            await p.call("POST", "/me/wallet", "ref", {"address": USDT})
            too_much = await p.call("POST", ask, "ref", {"amount_cents": 11_001})
            assert too_much.json()["detail"]["code"] == "not_enough"

            made = await p.call("POST", ask, "ref", {"amount_cents": 6_000})
            assert made.status_code == 201, made.text
            cco = made.json()["cco"]
            assert (cco, made.json()["status"]) == ("CCO00000001", "requested")
            again = await p.call("POST", ask, "ref", {"amount_cents": 5_000})
            assert again.json()["detail"]["code"] == "pending"  # one at a time
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["cashed_cents"], mine["usable_cents"]) == (6_000, 5_000)

            # two members of staff: the first proposes, a second carries it out
            decide = f"/staff/commission/cashouts/{cco}/decision"
            yes = {"approve": True, "reason": "identity and wallet checked"}
            trader = await p.call("POST", decide, "ref", yes)
            assert trader.status_code == 403
            first = await p.call("POST", decide, "admin-1", yes, ADMIN)
            assert first.status_code == 200, first.text
            assert first.json()["status"] == "requested"
            same = await p.call("POST", decide, "admin-1", yes, ADMIN)
            assert (same.status_code, same.json()["detail"]["code"]) == (403, "same_person")
            done = await p.call("POST", decide, "admin-2", yes, ADMIN)
            assert done.json()["status"] == "approved", done.text
            late = await p.call("POST", f"/me/commission/cashouts/{cco}/cancel", "ref")
            assert late.status_code == 409  # decided: too late to cancel
            listed = (
                await p.call(
                    "GET", "/staff/commission/cashouts?status=approved", "admin-1", None, ADMIN
                )
            ).json()
            assert [c["cco"] for c in listed] == [cco]

            # sent, then confirmed by the payout provider (sandbox)
            await p.commission.advance(p.clock())
            await p.commission.advance(p.clock())
            (view,) = (await p.call("GET", "/me/referrals", "ref")).json()["cashouts"]
            assert view["status"] == "paid"
            assert [h["kind"] for h in view["history"]] == [
                "requested",
                "proposed",
                "approved",
                "sent",
                "paid",
            ]
            await p.books.sync(p.clock(), every_ms=0)
            entries = {e["entry_id"]: e for e in await p.books.entries()}
            cashed = {
                x["account"]: x["amount_cents"]
                for x in entries[f"commission-paid:{cco}"]["postings"]
            }
            assert cashed == {"liability:commissions_payable": 6_000, "asset:cash": -6_000}

            # a second request, cancelled by the partner, uses nothing
            asked = await p.call("POST", ask, "ref", {"amount_cents": 5_000})
            assert asked.status_code == 201, asked.text
            second = asked.json()
            gone = await p.call("POST", f"/me/commission/cashouts/{second['cco']}/cancel", "ref")
            assert gone.json()["status"] == "cancelled", gone.text
            mine = (await p.call("GET", "/me/referrals", "ref")).json()
            assert (mine["cashed_cents"], mine["usable_cents"]) == (6_000, 5_000)

    asyncio.run(with_cashout())


def test_a_stopped_partner_cannot_cash_out(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    """D-15.62: while a partner's commission is stopped, no cash out is
    requested, approved or sent; resuming takes two people."""

    async def scenario() -> None:
        async with platform(
            database_url,
            valkey_url,
            pg_schema,
            quick(cashout=True),
            commission_identity=Verified(),
        ) as p:
            assert p.commission is not None
            await p.call("POST", "/me", "ref", ADULT)
            await earn(p, database_url, "ref", "new", 10_450)
            await p.call("POST", "/me/wallet", "ref", {"address": USDT})
            partner = await p.store.cif_by_subject("ref")
            assert partner is not None
            why = {"reason": "under review"}

            async def stop() -> None:
                url = f"/staff/partners/{partner.cif}/stop"
                done = await p.call("POST", url, "admin-1", why, ADMIN)
                assert done.json()["stopped"] is True, done.text

            async def resume() -> None:
                url = f"/staff/partners/{partner.cif}/resume"
                await p.call("POST", url, "admin-2", why, ADMIN)
                done = await p.call("POST", url, "admin-3", why, ADMIN)
                assert done.json()["stopped"] is False, done.text

            ask = "/me/commission/cashouts"
            await stop()
            refused = await p.call("POST", ask, "ref", {"amount_cents": 6_000})
            assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "stopped")
            await resume()
            made = await p.call("POST", ask, "ref", {"amount_cents": 6_000})
            assert made.status_code == 201, made.text
            cco = made.json()["cco"]

            decide = f"/staff/commission/cashouts/{cco}/decision"
            yes = {"approve": True, "reason": "checked"}
            await stop()
            held = await p.call("POST", decide, "admin-4", yes, ADMIN)
            assert (held.status_code, held.json()["detail"]["code"]) == (409, "stopped")
            await resume()
            await p.call("POST", decide, "admin-4", yes, ADMIN)
            done = await p.call("POST", decide, "admin-5", yes, ADMIN)
            assert done.json()["status"] == "approved", done.text

            # approved before the stop: not sent until it is resumed
            await stop()
            await p.commission.advance(p.clock())
            (view,) = (await p.call("GET", "/me/referrals", "ref")).json()["cashouts"]
            assert view["status"] == "approved"
            await resume()
            await p.commission.advance(p.clock())
            (view,) = (await p.call("GET", "/me/referrals", "ref")).json()["cashouts"]
            assert view["status"] == "sent"

    asyncio.run(scenario())
