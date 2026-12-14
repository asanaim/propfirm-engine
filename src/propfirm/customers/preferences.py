"""A trader's preferences (build plan section 9, part A, line 9; D-15.75):
the time zone the portal shows times in, and which notices reach them by
email and by browser push.

Every choice is a row of its own; the latest stands (append-only, like the
statement and marketing choices). A notice obeys the choice in force when
it was written, so turning a channel back on never sends old notices.

Notices about security and money always reach the trader by email: a new
payout wallet, a purchase, a breach or void, a block, a refund, a
chargeback and each payout stage (the "serious matters" email rule; FTMO
and FundedNext do not let these be switched off either). Their push copy
may be switched off, except a new payout wallet and a block, which are
security alerts. The weekly statement and marketing keep their own
switches (D-15.10, D-15.54).
"""

from dataclasses import dataclass
from typing import Any
from zoneinfo import available_timezones

import asyncpg

from propfirm.customers.documents import NAME_STYLES, clean_nickname
from propfirm.pgschema import check_schema

CHANNELS = ("email", "push")
# kind -> channels the trader may switch off (the rest of its channels are fixed on)
OPTIONAL: dict[str, frozenset[str]] = {
    "stage_passed": frozenset({"email", "push"}),
    "ticket_answered": frozenset({"email", "push"}),
    "purchase_paid": frozenset({"push"}),
    "account_breached": frozenset({"push"}),
    "account_voided": frozenset({"push"}),
    "refund_approved": frozenset({"push"}),
    "chargeback_recorded": frozenset({"push"}),
    "payout_update": frozenset({"push"}),
    "loss_warning": frozenset({"push"}),
    "wallet_changed": frozenset(),
    "customer_blocked": frozenset(),
}
# kind -> channels it is sent on at all (loss warnings are pushed only)
SENT_ON: dict[str, frozenset[str]] = {
    **{k: frozenset(CHANNELS) for k in OPTIONAL},
    "loss_warning": frozenset({"push"}),
}
ZONES = frozenset(available_timezones())
_QUOTED = {"email": "'email'", "push": "'push'"}  # each channel as a SQL literal


class PreferenceError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def wanted_sql(schema: str, channel: str) -> str:
    """A SQL condition on notice row `n`: true unless its trader had
    switched `channel` off for its kind when it was written."""
    s = check_schema(schema)
    quoted = _QUOTED.get(channel)
    if quoted is None:
        raise ValueError(f"unknown channel {channel!r}")
    return (
        f"coalesce((SELECT c.wanted FROM {s}.notice_choices c WHERE c.cif = n.cif "
        f"AND c.kind = n.kind AND c.channel = {quoted} AND c.at <= n.created_at "
        f"ORDER BY c.id DESC LIMIT 1), true)"
    )


@dataclass(frozen=True, slots=True)
class NoticeChoice:
    kind: str
    channel: str
    on: bool
    fixed: bool


class Preferences:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def time_zone(self, cif: str) -> str | None:
        """The zone chosen; None: the browser's own."""
        zone = await self._pool.fetchval(
            f"SELECT zone FROM {self._s}.time_zone_choices WHERE cif = $1 ORDER BY id DESC LIMIT 1",
            cif,
        )
        return None if zone in (None, "") else str(zone)

    async def choose_time_zone(self, cif: str, zone: str | None, now: int) -> None:
        if zone is not None and zone not in ZONES:
            raise PreferenceError("unknown_zone", f"{zone!r} is not a time zone")
        await self._pool.execute(
            f"INSERT INTO {self._s}.time_zone_choices (cif, zone, at) VALUES ($1, $2, $3)",
            cif,
            zone or "",
            now,
        )

    async def certificate_name(self, cif: str) -> tuple[str, str | None]:
        """(style, nickname) for the trader's certificates (D-15.86); the
        latest choice stands; ("full", None) before any."""
        row = await self._pool.fetchrow(
            f"SELECT style, nickname FROM {self._s}.certificate_names "
            f"WHERE cif = $1 ORDER BY id DESC LIMIT 1",
            cif,
        )
        if row is None:
            return "full", None
        return str(row["style"]), row["nickname"]

    async def choose_certificate_name(
        self, cif: str, style: str, nickname: str | None, now: int
    ) -> tuple[str, str | None]:
        if style not in NAME_STYLES:
            raise PreferenceError("unknown_style", f"{style!r} is not a name style")
        nick = None
        if style == "nickname":
            nick = clean_nickname(nickname or "")
            if nick is None:
                raise PreferenceError(
                    "bad_nickname",
                    "a nickname is 2 to 24 letters, digits, spaces, dots, dashes or apostrophes",
                )
        await self._pool.execute(
            f"INSERT INTO {self._s}.certificate_names (cif, style, nickname, at) "
            f"VALUES ($1, $2, $3, $4)",
            cif,
            style,
            nick,
            now,
        )
        return style, nick

    async def notices(self, cif: str) -> list[NoticeChoice]:
        rows = await self._pool.fetch(
            f"SELECT DISTINCT ON (kind, channel) kind, channel, wanted "
            f"FROM {self._s}.notice_choices WHERE cif = $1 "
            f"ORDER BY kind, channel, id DESC",
            cif,
        )
        chosen = {(r["kind"], r["channel"]): bool(r["wanted"]) for r in rows}
        out: list[NoticeChoice] = []
        for kind, optional in OPTIONAL.items():
            for channel in CHANNELS:
                if channel not in SENT_ON[kind]:
                    continue
                fixed = channel not in optional
                on = True if fixed else chosen.get((kind, channel), True)
                out.append(NoticeChoice(kind, channel, on, fixed))
        return out

    async def choose_notice(self, cif: str, kind: str, channel: str, on: bool, now: int) -> None:
        if kind not in OPTIONAL or channel not in SENT_ON[kind]:
            raise PreferenceError("unknown", f"no {channel} notice of kind {kind!r}")
        if channel not in OPTIONAL[kind]:
            raise PreferenceError("fixed", f"{kind} by {channel} cannot be switched off")
        await self._pool.execute(
            f"INSERT INTO {self._s}.notice_choices (cif, kind, channel, wanted, at) "
            f"VALUES ($1, $2, $3, $4, $5)",
            cif,
            kind,
            channel,
            on,
            now,
        )


def preferences_view(zone: str | None, notices: list[NoticeChoice]) -> dict[str, Any]:
    return {
        "time_zone": zone,
        "notices": [
            {"kind": n.kind, "channel": n.channel, "on": n.on, "fixed": n.fixed} for n in notices
        ],
    }
