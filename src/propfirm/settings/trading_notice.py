"""Advance notice of a change of trading conditions (rule AC03).

Leverage, lot caps, spreads, commissions and the weekly trading sessions
come from the policy file and bind every account, new and existing. A
version that changes them takes effect only after its notice was published:
an admin or owner proposes it, a second approves (rule AC00; publication is
the approval), and it dates the change at least `[trading] notice_days`
later. The engine holds the whole version until then, running on the old
one.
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
    summary: str  # what changes, in words, as traders read it

    def __post_init__(self) -> None:
        version = self.config_version
        if not isinstance(version, str) or not version or version != version.strip():
            raise PolicyError("a notice names a trading config version")
        if len(version) > 60:
            raise PolicyError("the config version is at most 60 characters")
        at = self.effective_at
        if not isinstance(at, int) or isinstance(at, bool) or at <= 0:
            raise PolicyError("effective_at must be milliseconds")
        text = self.summary
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_SUMMARY_CHARS:
            raise PolicyError(f"the summary is 1 to {MAX_SUMMARY_CHARS} characters")


def trading_notice_json(n: TradingNotice) -> dict[str, Any]:
    return {
        "config_version": n.config_version,
        "effective_at": n.effective_at,
        "summary": n.summary,
    }


def short_notice(n: TradingNotice, published: int, notice_days: int) -> bool:
    """Whether publishing at `published` would give less than the notice due."""
    return n.effective_at - published < notice_days * DAY_MS
