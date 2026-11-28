"""Claims the public site makes, each backed by records (rule AC09; D-15.6).

Live figures: the statistics strip may show a count straight from the
records instead of a typed figure (customers, funded traders, payouts
paid, amount paid, countries), rounded down, read at most once a minute.

Testimonials: a trader writes one in the portal and ticks a consent whose
exact wording is kept with it. Only a real customer (one with at least one
account) may write one, and it may not type money or percentages: an
earnings claim needs evidence the firm cannot check from a sentence. The
editors choose which testimonials the site shows (a site proposal a second
person approves); the words, the name ("Ada L.") and the verified label
come from the records when the page is read. A trader withdraws consent at
any time and the testimonial leaves the site at once. Every step is an
append-only record; an erasure (D-15.5) overwrites the words and name.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import asyncpg

from propfirm.customers.leaderboard import display_name
from propfirm.pgschema import check_schema
from propfirm.settings.site import TYPED_FIGURE, round_down_figure, round_down_money

LIVE_TTL_MS = 60_000
QUOTE_MIN, QUOTE_MAX = 20, 500
CONSENT = (
    "I agree that pipridge may show these words on its website with my first name, "
    "the initial of my last name, my country and whether I trade a funded account. "
    "I can withdraw this at any time, and they are then taken off the site."
)
CONSENT_VERSION = hashlib.sha256(CONSENT.encode()).hexdigest()[:12]


class TestimonialRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Testimonial:
    id: int
    cif: str
    quote: str
    name: str
    country: str
    created_at: int
    withdrawn_at: int | None

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "quote": self.quote,
            "name": self.name,
            "country": self.country,
            "created_at": self.created_at,
            "withdrawn_at": self.withdrawn_at,
        }


class Claims:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)
        self._live: tuple[int, dict[str, str]] | None = None

    # --- live figures ------------------------------------------------------------------

    async def live(self, now: int) -> dict[str, str]:
        """Each live figure as the site shows it (empty: nothing yet)."""
        if self._live is not None and now - self._live[0] < LIVE_TTL_MS:
            return self._live[1]
        s = self._s
        row = await self._pool.fetchrow(
            f"SELECT (SELECT count(*) FROM {s}.cif) AS traders, "
            f"(SELECT count(DISTINCT cif) FROM {s}.accounts WHERE stage = 'funded') AS funded, "
            f"(SELECT count(*) FROM {s}.payouts WHERE status = 'paid') AS paid, "
            f"(SELECT coalesce(sum(trader_amount_cents), 0) FROM {s}.payouts "
            f"WHERE status = 'paid') AS paid_cents, "
            f"(SELECT count(DISTINCT residence_country) FROM {s}.cif) AS countries"
        )
        assert row is not None
        values = {
            "traders": round_down_figure(row["traders"]),
            "funded_traders": round_down_figure(row["funded"]),
            "payouts_paid": round_down_figure(row["paid"]),
            "paid_out": round_down_money(row["paid_cents"]),
            "countries": round_down_figure(row["countries"]),
        }
        self._live = (now, values)
        return values

    # --- testimonials ------------------------------------------------------------------

    async def write(self, cif: str, quote: str, consent: str, now: int) -> int:
        """A trader's testimonial, with the consent they ticked."""
        text = " ".join(quote.split())
        if not QUOTE_MIN <= len(text) <= QUOTE_MAX:
            raise TestimonialRefused(
                "length", f"between {QUOTE_MIN} and {QUOTE_MAX} characters, please"
            )
        if TYPED_FIGURE.search(text):
            raise TestimonialRefused(
                "figures",
                "please describe your experience without amounts or percentages",
            )
        if consent != CONSENT_VERSION:
            raise TestimonialRefused("consent", "tick the consent as it is shown now")
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"testimonial:{cif}")
            person = await conn.fetchrow(
                f"SELECT full_name, residence_country, status FROM {s}.cif WHERE cif = $1", cif
            )
            if person is None or person["status"] != "registered":
                raise TestimonialRefused("customer", "only a registered trader writes one")
            if not await conn.fetchval(f"SELECT 1 FROM {s}.accounts WHERE cif = $1", cif):
                raise TestimonialRefused("customer", "write one once you have an account")
            if await conn.fetchval(
                f"SELECT 1 FROM {s}.testimonials t WHERE t.cif = $1 AND NOT EXISTS "
                f"(SELECT 1 FROM {s}.testimonial_withdrawals w WHERE w.testimonial = t.id)",
                cif,
            ):
                raise TestimonialRefused("one", "withdraw your current one to write another")
            tid: int = await conn.fetchval(
                f"INSERT INTO {s}.testimonials (cif, quote, name, country, consent, "
                f"consent_version, created_at) VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id",
                cif,
                text,
                display_name(person["full_name"]),
                person["residence_country"],
                CONSENT,
                CONSENT_VERSION,
                now,
            )
            return tid

    async def withdraw(self, cif: str, tid: int, now: int) -> None:
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            owner = await conn.fetchval(f"SELECT cif FROM {s}.testimonials WHERE id = $1", tid)
            if owner != cif:
                raise TestimonialRefused("unknown", "no testimonial of yours by that number")
            await conn.execute(
                f"INSERT INTO {s}.testimonial_withdrawals (testimonial, at) VALUES ($1, $2) "
                f"ON CONFLICT (testimonial) DO NOTHING",
                tid,
                now,
            )

    async def testimonials(self, cif: str | None = None) -> list[Testimonial]:
        """Newest first; one trader's, or all (staff)."""
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT t.id, t.cif, t.quote, t.name, t.country, t.created_at, w.at AS withdrawn "
            f"FROM {s}.testimonials t LEFT JOIN {s}.testimonial_withdrawals w "
            f"ON w.testimonial = t.id WHERE $1::text IS NULL OR t.cif = $1 ORDER BY t.id DESC",
            cif,
        )
        return [
            Testimonial(
                r["id"],
                r["cif"],
                r["quote"],
                r["name"],
                r["country"],
                r["created_at"],
                r["withdrawn"],
            )
            for r in rows
        ]

    async def shown(self, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
        """The testimonials the site may show now, by number: consent in
        force, with the trader's verified label from the records."""
        if not ids:
            return {}
        s = self._s
        rows = await self._pool.fetch(
            f"SELECT t.id, t.quote, t.name, t.country, "
            f"EXISTS (SELECT 1 FROM {s}.accounts a WHERE a.cif = t.cif AND a.stage = 'funded') "
            f"AS funded, "
            f"(SELECT count(*) FROM {s}.payouts p WHERE p.cif = t.cif AND p.status = 'paid') "
            f"AS paid "
            f"FROM {s}.testimonials t WHERE t.id = ANY($1::bigint[]) AND NOT EXISTS "
            f"(SELECT 1 FROM {s}.testimonial_withdrawals w WHERE w.testimonial = t.id)",
            list(ids),
        )
        return {
            r["id"]: {
                "quote": r["quote"],
                "name": r["name"],
                "country": r["country"],
                "verified": verified_label(r["funded"], r["paid"]),
            }
            for r in rows
        }

    async def missing(self, ids: Sequence[int]) -> list[int]:
        """Of `ids`, those the site may not show (unknown or withdrawn)."""
        found = await self.shown(ids)
        return [i for i in ids if i not in found]


def verified_label(funded: bool, paid: int) -> str:
    """What the records confirm about the writer: a trader with paid payouts,
    a funded trader, or a trader on a challenge."""
    if paid > 0:
        return "Verified: paid out" if paid == 1 else f"Verified: paid out {paid} times"
    return "Verified: funded trader" if funded else "Verified: on a challenge"
