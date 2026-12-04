"""Advance notice of a change of trading conditions (rule AC03).

Leverage, lot caps, spreads, commissions and the weekly trading sessions
come from the policy file and bind every account, new and existing. A
version that changes them takes effect only after its notice was published:
an admin or owner proposes it, a second approves (rule AC00; publication is
the approval), and it dates the change at least `[trading] notice_days`
later. The engine holds the whole version until then, running on the old
one. The notice carries a digest of the conditions announced and the
computed list of changes: a policy file edited afterwards needs a new
notice.
"""

from dataclasses import dataclass
from typing import Any

from propfirm.policy import PolicyError

TRADING_NOTICE = "trading_notice"
MAX_SUMMARY_CHARS = 4_000
DAY_MS = 86_400_000


@dataclass(frozen=True, slots=True)
class TradingNotice:
    config_version: str  # the `[trading] config_version` it announces
    effective_at: int  # ms UTC: not applied before this
    # an optional note in the trader's words, beside the computed changes;
    # figures are refused in it (they come from `changes`, rule AC08)
    summary: str
    # the exact conditions announced (`conditions_digest`): the engine applies
    # no other under this notice
    conditions: str = ""
    changes: tuple[str, ...] = ()  # what differs from those in force, computed

    def __post_init__(self) -> None:
        version = self.config_version
        if not isinstance(version, str) or not version or version != version.strip():
            raise PolicyError("a notice names a trading config version")
        if len(version) > 60:
            raise PolicyError("the config version is at most 60 characters")
        at = self.effective_at
        if not isinstance(at, int) or isinstance(at, bool) or at <= 0:
            raise PolicyError("effective_at must be milliseconds")
        if not isinstance(self.conditions, str):
            raise PolicyError("conditions must be text")
        if not isinstance(self.changes, tuple) or not all(isinstance(c, str) for c in self.changes):
            raise PolicyError("changes must be lines of text")
        text = self.summary
        if not isinstance(text, str) or len(text) > MAX_SUMMARY_CHARS:
            raise PolicyError(f"the note is at most {MAX_SUMMARY_CHARS} characters")
        if text != text.strip():
            raise PolicyError("the note has no leading or trailing spaces")
        if not text and not self.changes:
            raise PolicyError("a notice lists its changes or says what changes")

    @property
    def bound(self) -> bool:
        """Whether it names the exact conditions it announces. A notice
        approved before notices were bound (4 Dec 2026) names none: it never
        releases a version and is not shown to traders."""
        return self.conditions != ""


def trading_notice_json(n: TradingNotice) -> dict[str, Any]:
    return {
        "config_version": n.config_version,
        "effective_at": n.effective_at,
        "summary": n.summary,
        "conditions": n.conditions,
        "changes": list(n.changes),
    }


def short_notice(n: TradingNotice, published: int, notice_days: int) -> bool:
    """Whether publishing at `published` would give less than the notice due."""
    return n.effective_at - published < notice_days * DAY_MS
