"""A trader's documents, and the seal that lets anyone check a certificate
(D-15.26).

Documents are drawn from the records, never stored apart from them:
- a certificate for each evaluation stage passed (a progression, PRG…),
  unless the funded review denied it;
- a funded trader certificate for each funded account opened (an
  onboarding, ONB…, once provisioned), dated when it was opened;
- a payout certificate for each payout paid (PO…);
- the signed funded agreement of each onboarding signed;
- an invoice for each paid order (shown by the portal's billing page).

Each certificate carries a verification code: its record id and a tag,
`PRG00000012-K7Q2M9X4ZP3A`. The tag is an HMAC of the id under the firm's
documents key, so a code cannot be made up or altered. The key is made
once, at random, by the first API to start, and kept in the customer
database (`document_key`, never changed, in its backups); or it is given
as `PROPFIRM_DOCUMENTS_KEY` (32 bytes or more, base64), which wins. Nothing
needs setting before going live, and checking one needs no stored copy:
the public check recomputes the tag and reads the record as it is now, so
a payout later reversed or a pass later denied no longer verifies. The
check shows the holder's first name and the initial of the last (as the
leaderboard does), never more.
"""

import base64
import hashlib
import hmac
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from propfirm.pgschema import Conn, check_schema

DOMAIN = b"pipridge document seal v1:"
TAG_CHARS = 12  # base32: 60 bits
REF = re.compile(r"(PRG|ONB|PO)[0-9]{8}")
CODE = re.compile(r"((?:PRG|ONB|PO)[0-9]{8})-([A-Z2-7]{12})")
KIND_OF = {"PRG": "pass", "ONB": "funded", "PO": "payout"}
# a fixed key for tests only
SANDBOX_KEY = hashlib.sha256(b"pipridge sandbox documents key").digest()


@dataclass(frozen=True, slots=True)
class Seal:
    key: bytes

    def __post_init__(self) -> None:
        if len(self.key) < 32:
            raise ValueError("the documents key is at least 32 bytes")

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Seal | None:
        """The key given as PROPFIRM_DOCUMENTS_KEY, if any."""
        raw = env.get("PROPFIRM_DOCUMENTS_KEY", "")
        return cls(base64.b64decode(raw, validate=True)) if raw else None

    @classmethod
    async def kept(cls, conn: Conn, schema: str, now_ms: int) -> Seal:
        """The key kept in the customer database, made at random the first
        time (APIs starting at once all keep the first one's)."""
        s = check_schema(schema)
        await conn.execute(
            f"INSERT INTO {s}.document_key (id, key, created_at) VALUES (1, $1, $2) "
            "ON CONFLICT (id) DO NOTHING",
            os.urandom(32),
            now_ms,
        )
        key: bytes = await conn.fetchval(f"SELECT key FROM {s}.document_key WHERE id = 1")
        return cls(bytes(key))

    def _tag(self, ref: str) -> str:
        digest = hmac.new(self.key, DOMAIN + ref.encode(), hashlib.sha256).digest()
        return base64.b32encode(digest).decode()[:TAG_CHARS]

    def code(self, ref: str) -> str:
        """The verification code of a certificate's record."""
        if not REF.fullmatch(ref):
            raise ValueError(f"not a certificate's record: {ref!r}")
        return f"{ref}-{self._tag(ref)}"

    def ref_of(self, code: str) -> str | None:
        """The record a code names, or None when the code is not genuine."""
        found = CODE.fullmatch(code.strip().upper())
        if found is None:
            return None
        ref, tag = found.groups()
        return ref if hmac.compare_digest(tag, self._tag(ref)) else None


def kind_of(ref: str) -> str:
    """pass, funded or payout, from the record id's prefix."""
    return next(kind for prefix, kind in KIND_OF.items() if ref.startswith(prefix))


NAME_STYLES = ("full", "short", "nickname")
_NICKNAME = re.compile(r"[^\W_](?:[\w .'-]*(?:[^\W_]|\.))?")


def clean_nickname(text: str) -> str | None:
    """A nickname for certificates (D-15.86): 2 to 24 characters of letters,
    digits, spaces and . ' - _, starting with a letter or digit and ending with one or a dot,
    single spaces; None when it is not one."""
    nick = " ".join(text.split())
    if not 2 <= len(nick) <= 24 or _NICKNAME.fullmatch(nick) is None:
        return None
    return nick


def printed_name(full_name: str, style: str, nickname: str | None) -> str:
    """The name on the trader's own certificates (D-15.86): the full name
    (the default), the first name and initial, or the nickname chosen."""
    if style == "nickname" and nickname:
        return nickname
    if style == "short":
        return holder_name(full_name)
    return full_name


def public_name(full_name: str, style: str, nickname: str | None) -> str:
    """The name a public check shows (D-15.86): the nickname when chosen,
    otherwise the first name and initial; never the full name."""
    if style == "nickname" and nickname:
        return nickname
    return holder_name(full_name)


def holder_name(full_name: str) -> str:
    """The name a public check shows: the first name and the last name's
    initial ("Ada Lovelace" -> "Ada L.")."""
    parts = full_name.split()
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0].upper()}."
