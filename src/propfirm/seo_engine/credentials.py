"""Secrets for the engine's providers (M0).

A secret comes from the environment variable `NAME`, or from the file named
by `NAME_FILE` (a Docker or SOPS secret mounted as a file); the file wins
when both are set. The value is held in a `Secret`, whose text form is
masked, so a secret never reaches a log line, an error or a test snapshot.
The operator holds every vendor account (blueprint: binding constraints);
no secret lives in the code or the repository.
"""

import os
from collections.abc import Mapping
from pathlib import Path


class Secret:
    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not value:
            raise ValueError("a secret cannot be empty")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret('****')"

    __str__ = __repr__

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)


def secret(name: str, env: Mapping[str, str] | None = None) -> Secret | None:
    """The secret `name`, or None when it is not set (or set empty)."""
    env = os.environ if env is None else env
    path = env.get(f"{name}_FILE")
    value = Path(path).read_text(encoding="utf-8") if path else env.get(name, "")
    value = value.strip()
    return Secret(value) if value else None
