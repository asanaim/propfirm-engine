"""How a job's failure is classed (M0).

- `ProviderError`: an outside service answered with an HTTP status, or did
  not answer (status 0). 429, 5xx and no answer are worth trying again;
  any other 4xx is not (the request itself is wrong), so the job goes to
  the dead letter state at once.
- `Retryable` / `Fatal`: the same split for failures that are not one
  provider's answer.
- `OverBudget`: a call would pass a provider's daily quota or monthly
  spend cap. The job pauses until `resume_ms` (the next UTC day or month)
  without using up one of its attempts, and a High alert is raised.
- Any other exception is a fault in the engine: dead letter at once, so a
  bug never loops through retries unseen.
"""


class Retryable(Exception):
    """A transient failure: try again later."""


class Fatal(Exception):
    """A failure trying again cannot fix."""


class ProviderError(Exception):
    def __init__(self, provider: str, status: int, message: str = "") -> None:
        super().__init__(f"{provider}: HTTP {status} {message}".rstrip())
        self.provider = provider
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.status == 0 or self.status == 429 or self.status >= 500


class OverBudget(Exception):
    def __init__(self, provider: str, reason: str, resume_ms: int) -> None:
        super().__init__(f"{provider}: {reason}")
        self.provider = provider
        self.reason = reason  # "daily_quota" or "monthly_cap"
        self.resume_ms = resume_ms


class BreakerOpen(Exception):
    """A provider's circuit breaker is open: its calls are skipped."""

    def __init__(self, provider: str, until_ms: int) -> None:
        super().__init__(f"{provider}: breaker open until {until_ms}")
        self.provider = provider
        self.until_ms = until_ms


def error_class(exc: BaseException) -> str:
    """The short class recorded in the run log."""
    if isinstance(exc, ProviderError):
        return f"http_{exc.status}" if exc.status else "no_answer"
    if isinstance(exc, OverBudget):
        return exc.reason
    if isinstance(exc, BreakerOpen):
        return "breaker_open"
    if isinstance(exc, Retryable):
        return "retryable"
    if isinstance(exc, Fatal):
        return "fatal"
    return "fault"


def retryable(exc: BaseException) -> bool:
    if isinstance(exc, ProviderError):
        return exc.retryable
    return isinstance(exc, (Retryable, BreakerOpen))
