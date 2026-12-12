"""Personal API tokens for the read-only trader API (build plan section 10,
line 6; D-15.65).

A trader makes a token on the portal's profile page and sees it once; the
platform keeps only its SHA-256, a name the trader chose and the first
eight characters (`hint`), so a token it shows can be recognised but never
read back. A token lives `[trader_api] days` and the trader can revoke it at
any time; a trader holds at most `max_tokens` live ones. A revocation is a
row of its own (append-only); a token is never changed.

With a token a program reads the trader's own records under `/v1` (accounts,
objectives, closed trades, payouts) and nothing else: it cannot trade, pay,
change a setting or reach another trader. A token is refused once revoked or
expired, while the API is switched off, and whenever its trader is not
registered (blocked, or erased: `propfirm.customers.erasure`).

Each day a token is used is recorded once (its first use that day), so the
trader sees when a token was last used and can revoke one used where they
did not expect. The per-minute limit (`Throttle`) is kept in the API
process's memory: it shapes load, decides nothing, and is not a record.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import Any

import asyncpg

from propfirm.pgschema import check_schema

PREFIX = "pip_"
SHAPE = re.compile(r"^pip_[A-Za-z0-9_-]{43}$")  # PREFIX + 32 random bytes, base64url
HINT_CHARS = 8  # "pip_" and the first four random characters
DAY_MS = 86_400_000
MINUTE_MS = 60_000
NAME_MAX = 40


class TokenRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def new_secret() -> str:
    """A new token: the prefix and 32 random bytes (256 bits), base64url."""
    return PREFIX + secrets.token_urlsafe(32)


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def clean_name(name: str) -> str:
    """The token's name: printable, 1 to 40 characters after trimming."""
    text = " ".join(name.split())
    if not 1 <= len(text) <= NAME_MAX or not text.isprintable():
        raise TokenRefused("bad_name", f"name a token in 1 to {NAME_MAX} characters")
    return text


@dataclass(frozen=True, slots=True)
class TokenRecord:
    tok: str
    cif: str
    name: str
    hint: str  # the token's first eight characters
    created_at: int
    expires_at: int
    revoked_at: int | None
    revoked_by: str | None  # "trader", or the reason it was ended
    last_used_day: int | None  # ms UTC, 00:00 of the last day it was used

    def state(self, now: int) -> str:
        if self.revoked_at is not None:
            return "revoked"
        if now >= self.expires_at:
            return "expired"
        return "active"

    def view(self, now: int) -> dict[str, Any]:
        """What the trader sees: never the token, never its hash."""
        return {
            "tok": self.tok,
            "name": self.name,
            "hint": self.hint,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "revoked_at": self.revoked_at,
            "last_used_day": self.last_used_day,
            "state": self.state(now),
        }


_SELECT = (
    "SELECT t.tok, t.cif, t.name, t.hint, t.created_at, t.expires_at, "
    "r.ts AS revoked_at, r.by_whom AS revoked_by, "
    "(SELECT max(d.day) FROM {s}.api_token_days d WHERE d.tok = t.tok) AS last_used_day "
    "FROM {s}.api_tokens t LEFT JOIN {s}.api_token_revocations r ON r.tok = t.tok"
)


def _record(row: Any) -> TokenRecord:
    return TokenRecord(
        tok=row["tok"],
        cif=row["cif"],
        name=row["name"],
        hint=row["hint"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        revoked_at=row["revoked_at"],
        revoked_by=row["revoked_by"],
        last_used_day=row["last_used_day"],
    )


class ApiTokens:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)
        self._select = _SELECT.format(s=self._s)
        self._seen: set[tuple[str, int]] = set()  # (tok, day) already recorded

    async def tokens(self, cif: str) -> list[TokenRecord]:
        """The trader's tokens, newest first (revoked and expired ones too)."""
        rows = await self._pool.fetch(
            f"{self._select} WHERE t.cif = $1 ORDER BY t.created_at DESC, t.tok DESC", cif
        )
        return [_record(r) for r in rows]

    async def create(
        self, cif: str, name: str, now: int, days: int, max_tokens: int
    ) -> tuple[TokenRecord, str]:
        """A new token for `cif`, and the token itself (shown once)."""
        text = clean_name(name)
        s = self._s
        secret = new_secret()
        async with self._pool.acquire() as conn, conn.transaction():
            # one creation at a time per trader, so two at once cannot pass the count
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"{s}.api_tokens:{cif}"
            )
            live = await conn.fetchval(
                f"SELECT count(*) FROM {s}.api_tokens t WHERE t.cif = $1 AND t.expires_at > $2 "
                f"AND NOT EXISTS (SELECT 1 FROM {s}.api_token_revocations r WHERE r.tok = t.tok)",
                cif,
                now,
            )
            if live >= max_tokens:
                raise TokenRefused(
                    "too_many",
                    f"you hold {max_tokens} live tokens, the most allowed; revoke one first",
                )
            number = await conn.fetchval(f"SELECT nextval('{s}.tok_seq')")
            tok = f"TOK{number:08d}"
            await conn.execute(
                f"INSERT INTO {s}.api_tokens (tok, cif, name, hash, hint, created_at, "
                f"expires_at) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                tok,
                cif,
                text,
                digest(secret),
                secret[:HINT_CHARS],
                now,
                now + days * DAY_MS,
            )
        record = TokenRecord(
            tok, cif, text, secret[:HINT_CHARS], now, now + days * DAY_MS, None, None, None
        )
        return record, secret

    async def revoke(self, tok: str, cif: str, by_whom: str, now: int) -> tuple[TokenRecord, bool]:
        """Revoke the trader's token `tok`; the record, and whether this call
        revoked it (False: it was revoked already, the first stands)."""
        s = self._s
        async with self._pool.acquire() as conn, conn.transaction():
            owner = await conn.fetchval(f"SELECT cif FROM {s}.api_tokens WHERE tok = $1", tok)
            if owner is None or owner != cif:
                raise TokenRefused("unknown", "no such token")
            done = await conn.execute(
                f"INSERT INTO {s}.api_token_revocations (tok, by_whom, ts) VALUES ($1, $2, $3) "
                f"ON CONFLICT DO NOTHING",
                tok,
                by_whom,
                now,
            )
            row = await conn.fetchrow(f"{self._select} WHERE t.tok = $1", tok)
        return _record(row), not done.endswith(" 0")

    async def holder(self, secret: str, now: int) -> TokenRecord | None:
        """The live token `secret` is, or None (unknown, revoked, expired, or
        its trader not registered). Records the day's first use."""
        if not SHAPE.fullmatch(secret):
            return None
        s = self._s
        row = await self._pool.fetchrow(
            f"{self._select} JOIN {s}.cif c ON c.cif = t.cif "
            f"WHERE t.hash = $1 AND c.status = 'registered'",
            digest(secret),
        )
        if row is None:
            return None
        record = _record(row)
        if record.state(now) != "active":
            return None
        day = now - now % DAY_MS
        if (record.tok, day) not in self._seen:
            await self._pool.execute(
                f"INSERT INTO {s}.api_token_days (tok, day, first_at) VALUES ($1, $2, $3) "
                f"ON CONFLICT DO NOTHING",
                record.tok,
                day,
                now,
            )
            self._seen.add((record.tok, day))
        return record


class Throttle:
    """At most `per_minute` requests per token in each clock minute (UTC),
    in this process's memory. Shapes load only: it decides nothing."""

    def __init__(self) -> None:
        self._minute: dict[str, tuple[int, int]] = {}  # tok -> (minute start, requests)

    def allow(self, tok: str, now: int, per_minute: int) -> int:
        """0 when the request may go on; otherwise the seconds until it may."""
        start = now - now % MINUTE_MS
        if len(self._minute) > 10_000:  # forget finished minutes
            self._minute = {k: v for k, v in self._minute.items() if v[0] == start}
        seen_start, count = self._minute.get(tok, (start, 0))
        if seen_start != start:
            count = 0
        if count >= per_minute:
            return max(1, -(-(start + MINUTE_MS - now) // 1000))
        self._minute[tok] = (start, count + 1)
        return 0
