"""A circuit breaker per provider (M0; blueprint section 8).

Five failures in a row from one provider open its breaker for an hour:
calls to it are refused at once (`BreakerOpen`, a retryable failure), so a
provider that is down is not hammered, and the jobs that need it run in
their degraded mode. One success closes the count. The state lives in the
engine process (one engine runs per site); a restart closes every breaker,
which at worst costs five more failed calls. Times are given, not read.
"""

from dataclasses import dataclass, field
from typing import Final

from propfirm.seo_engine.errors import BreakerOpen

FAILURES_TO_OPEN: Final = 5
OPEN_MS: Final = 3_600_000


@dataclass(slots=True)
class _State:
    failures: int = 0
    open_until_ms: int = 0


@dataclass(slots=True)
class Breakers:
    failures_to_open: int = FAILURES_TO_OPEN
    open_ms: int = OPEN_MS
    _states: dict[str, _State] = field(default_factory=dict)

    def _state(self, provider: str) -> _State:
        return self._states.setdefault(provider, _State())

    def is_open(self, provider: str, now_ms: int) -> bool:
        return self._state(provider).open_until_ms > now_ms

    def check(self, provider: str, now_ms: int) -> None:
        state = self._state(provider)
        if state.open_until_ms > now_ms:
            raise BreakerOpen(provider, state.open_until_ms)

    def success(self, provider: str) -> None:
        state = self._state(provider)
        state.failures = 0

    def failure(self, provider: str, now_ms: int) -> bool:
        """Count a failure; True when this one opened the breaker."""
        state = self._state(provider)
        state.failures += 1
        if state.failures >= self.failures_to_open:
            state.failures = 0
            state.open_until_ms = now_ms + self.open_ms
            return True
        return False

    def open_until(self, provider: str) -> int:
        return self._state(provider).open_until_ms

    def open_providers(self, now_ms: int) -> list[str]:
        return sorted(p for p, s in self._states.items() if s.open_until_ms > now_ms)
