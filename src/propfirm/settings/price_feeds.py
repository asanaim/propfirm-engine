"""Which price providers feed the engine (rule AC24, D-15.15).

The main provider prices every symbol; the backup takes over a symbol the
main falls silent on, and both are compared while both run
(`propfirm.market.router`). Changing them is a proposal a second admin or
owner approves (rule AC00); the policy file's `[feeds]` holds the starting
pair.
"""

from dataclasses import dataclass
from typing import Any

from propfirm.market.router import NONE, PROVIDERS
from propfirm.policy import PolicyError

PRICE_FEEDS = "price_feeds"


@dataclass(frozen=True, slots=True)
class PriceFeeds:
    main: str
    backup: str  # a provider or "none"

    def __post_init__(self) -> None:
        if self.main not in PROVIDERS:
            raise PolicyError(f"the main provider is one of {', '.join(PROVIDERS)}")
        if self.backup != NONE and self.backup not in PROVIDERS:
            raise PolicyError(f"the backup is one of {', '.join(PROVIDERS)} or {NONE}")
        if self.backup == self.main:
            raise PolicyError("the backup is another provider than the main")


def price_feeds_json(f: PriceFeeds) -> dict[str, Any]:
    return {"main": f.main, "backup": f.backup}


def price_feeds_from_json(value: dict[str, Any]) -> PriceFeeds:
    main, backup = value["main"], value["backup"]
    if not isinstance(main, str) or not isinstance(backup, str):
        raise PolicyError("providers are named in text")
    return PriceFeeds(main, backup)
