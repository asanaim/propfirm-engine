"""Which ways traders may sign in (rule AC26; D-15.44, owner's decision 11 Dec 2026).

Three ways: email (the pipridge account's email and password), Google and
Apple. An admin or owner switches each on or off; a second admin or owner
approves (rule AC00), as for the site mode. At least one way stays on, so
the switch can never close the portal to every trader.

A way switched on here is offered only once Keycloak can do it: Google
needs the firm's Google keys, Apple the Apple key and the Keycloak
extension (`config/keycloak/setup.sh`). Switching a way off is enforced by
the API: a portal sign-in made that way is refused (`sign_in_method_off`)
however the sign-in page was reached. Staff are not affected: the Office
takes a pipridge sign-in only (audit pass 4, D06).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from propfirm.policy import PolicyError

SIGN_IN = "sign_in"
EMAIL = "email"
# in the order the Office lists them
METHODS = (EMAIL, "google", "apple")


def _all() -> frozenset[str]:
    return frozenset(METHODS)


@dataclass(frozen=True, slots=True)
class SignIn:
    """The ways switched on; by default all three (each still needs its keys)."""

    on: frozenset[str] = field(default_factory=_all)

    def __post_init__(self) -> None:
        if not isinstance(self.on, frozenset) or not all(isinstance(m, str) for m in self.on):
            raise PolicyError("sign-in ways are a set of names")
        unknown = self.on - set(METHODS)
        if unknown:
            raise PolicyError(f"unknown sign-in way: {', '.join(sorted(unknown))}")
        if not self.on:
            raise PolicyError("at least one sign-in way stays on")

    def allows(self, idp: str | None) -> bool:
        """Whether a sign-in through `idp` (the token's `idp` claim; None for
        the email and password form) is allowed. An outside sign-in this
        module does not know is never allowed."""
        return method_of(idp) in self.on


def method_of(idp: str | None) -> str:
    """The way a token was signed in with: its outside sign-in, else email."""
    return EMAIL if idp is None else idp


def ordered(on: frozenset[str]) -> list[str]:
    return [m for m in METHODS if m in on]


def sign_in_json(s: SignIn) -> dict[str, Any]:
    return {"on": ordered(s.on)}


def sign_in_from_json(value: Mapping[str, Any]) -> SignIn:
    on = value["on"]
    if not isinstance(on, list) or not all(isinstance(m, str) for m in on):
        raise PolicyError("on is a list of sign-in ways")
    if len(set(on)) != len(on):
        raise PolicyError("a sign-in way is listed twice")
    return SignIn(frozenset(on))
