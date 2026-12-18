"""Anonymous refusals summarised in the audit trail (D-15.136, audit M17).

Every 401 and 403 is audited (`propfirm.audit.http`), and each audit record
is appended under the chain's one head row lock. A client without a valid
token could therefore append records without limit and make every audited
request wait behind them.

Now a refusal with no signed-in login is recorded in full only the first
time in a minute for the same address, request (method and route) and
status; the others in that minute are counted, and one summary record
gives their number when that minute has passed (written with the next
audited request). Refusals of a signed-in login stay one record each.
Counts live in the API process: with several processes each writes its
own summary, still a bounded number a minute. At most `MAX_KEYS` keys are
kept for a minute; beyond that, refusals from new addresses are counted
under the address "*".
"""

from __future__ import annotations

from dataclasses import dataclass

MINUTE_MS = 60_000
MAX_KEYS = 10_000
SUMMARY = "audit.anonymous_refusals"


@dataclass(frozen=True, slots=True)
class Summary:
    minute_start: int  # ms UTC
    ip: str
    action: str  # "GET /staff/members"
    status: int
    count: int  # refusals in that minute not recorded one by one

    @property
    def target(self) -> str:
        return f"action={self.action}&count={self.count}&minute_start={self.minute_start}"


class AnonymousRefusals:
    def __init__(self, max_keys: int = MAX_KEYS) -> None:
        self._max_keys = max_keys
        self._minute = -1
        self._seen: dict[tuple[str, str, int], int] = {}  # key -> refusals not recorded
        self._ready: list[Summary] = []

    def _roll(self, now: int) -> None:
        minute = now // MINUTE_MS
        if minute == self._minute:
            return
        self._ready.extend(
            Summary(self._minute * MINUTE_MS, ip, action, status, count)
            for (ip, action, status), count in sorted(self._seen.items())
            if count > 0
        )
        self._minute, self._seen = minute, {}

    def due(self, now: int) -> list[Summary]:
        """Summaries of the minutes that have passed, once each."""
        self._roll(now)
        out, self._ready = self._ready, []
        return out

    def record_in_full(self, ip: str, action: str, status: int, now: int) -> bool:
        """True: write this refusal as its own record (the first of its kind
        this minute); False: counted for the minute's summary."""
        self._roll(now)
        key = (ip, action, status)
        if key not in self._seen and len(self._seen) >= self._max_keys:
            key = ("*", action, status)
            if key not in self._seen:
                self._seen[key] = 1
                return False
        if key in self._seen:
            self._seen[key] += 1
            return False
        self._seen[key] = 0
        return True
