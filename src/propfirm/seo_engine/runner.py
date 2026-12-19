"""The job runner (M0; blueprint section 8).

Each job is a `JobSpec`: a name, a schedule and an async handler. Every
tick the runner
1. enqueues the current slot of every job (once per slot: `JobStore.enqueue`);
2. claims due jobs one at a time under a lease (a crashed worker's job
   comes back when its lease runs out) and runs each handler with a
   `JobContext`;
3. closes the attempt with one run log row (a job whose worker kept
   stopping mid-run, so its lease ran out more than the retries allow, is
   dead without running again): ok; retry (after about 1, 4,
   16 minutes); paused until the provider's budget resets (no attempt
   used, a High alert); or dead (out of retries, a request a retry cannot
   fix, or a fault in the engine; a High alert).

Handlers reach outside services only through `JobContext.call`, which
checks the provider's circuit breaker, reserves quota and spend, makes the
call, settles what it really used and feeds the breaker. Handlers are
idempotent for their slot key: a repeated run replaces its own rows.

Alerts go to the log and metrics now; M2 routes them to the Office and the
staff channel. The engine sends nothing to traders (owner decision,
14 Nov 2026). The clock and the random source are given to the runner.
"""

import asyncio
import contextlib
import logging
import random
import traceback
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Final

from propfirm.seo_engine import metrics
from propfirm.seo_engine.breaker import Breakers
from propfirm.seo_engine.errors import (
    BreakerOpen,
    OverBudget,
    ProviderError,
    error_class,
    retryable,
)
from propfirm.seo_engine.quota import QuotaLedger, Reservation
from propfirm.seo_engine.retry import MAX_ATTEMPTS, delay_ms
from propfirm.seo_engine.schedule import Schedule
from propfirm.seo_engine.store import Job, JobStore, Run

log = logging.getLogger("propfirm.seo_engine")

ERROR_TEXT_MAX: Final = 2_000


@dataclass(frozen=True, slots=True)
class Spent:
    """What a call really used, when it differs from what was reserved."""

    units: int
    cost_micro: int


@dataclass(slots=True)
class JobContext:
    job: str
    key: str
    attempt: int
    slot_ms: int
    now: Callable[[], int]
    quota: QuotaLedger
    breakers: Breakers
    units: int = 0
    cost_micro: int = 0
    _open: list[Reservation] = field(default_factory=list)

    async def call[T](
        self,
        provider: str,
        units: int,
        cost_micro: int,
        fn: Callable[[], Awaitable[T]],
        spent: Callable[[T], Spent] | None = None,
    ) -> T:
        """One outside call: breaker, reservation, the call, settlement."""
        self.breakers.check(provider, self.now())
        r = await self.quota.reserve(provider, units, cost_micro, self.now(), self.job, self.key)
        self._open.append(r)
        try:
            result = await fn()
        except ProviderError as exc:
            await self.quota.release(r, self.now())
            self._open.remove(r)
            if exc.retryable and self.breakers.failure(provider, self.now()):
                metrics.BREAKER_OPEN.labels(provider).set(1)
                alert("high", "breaker_open", f"{provider} failed 5 times in a row: paused 1 hour")
            raise
        except BaseException:
            await self.quota.release(r, self.now())
            self._open.remove(r)
            raise
        self.breakers.success(provider)
        metrics.BREAKER_OPEN.labels(provider).set(0)
        used = spent(result) if spent is not None else Spent(units, cost_micro)
        await self.quota.settle(r, used.units, used.cost_micro, self.now())
        self._open.remove(r)
        self.units += used.units
        self.cost_micro += used.cost_micro
        metrics.PROVIDER_UNITS.labels(provider).inc(used.units)
        metrics.VENDOR_COST.labels(provider).inc(used.cost_micro)
        return result


type Handler = Callable[[JobContext], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class JobSpec:
    name: str
    schedule: Schedule
    handler: Handler


def alert(severity: str, kind: str, message: str) -> None:
    """Raise an alert: High and Critical are logged as errors."""
    metrics.ALERTS.labels(severity, kind).inc()
    (log.error if severity in ("high", "critical") else log.warning)(
        "seo alert %s %s: %s", severity, kind, message
    )


class Runner:
    def __init__(
        self,
        store: JobStore,
        quota: QuotaLedger,
        specs: Sequence[JobSpec],
        worker: str,
        lease_ms: int,
        now: Callable[[], int],
        rng: random.Random,
        breakers: Breakers | None = None,
    ) -> None:
        names = [s.name for s in specs]
        if len(set(names)) != len(names):
            raise ValueError("job names must be unique")
        self._store = store
        self._quota = quota
        self._specs = {s.name: s for s in specs}
        self._worker = worker
        self._lease_ms = lease_ms
        self._now = now
        self._rng = rng
        self.breakers = breakers or Breakers()

    async def enqueue_due(self) -> int:
        now = self._now()
        added = 0
        for spec in self._specs.values():
            slot = spec.schedule.slot_start(now)
            if await self._store.enqueue(spec.name, spec.schedule.key(spec.name, now), slot, now):
                added += 1
        return added

    async def tick(self, limit: int = 100) -> int:
        """Enqueue due slots, then run up to `limit` due jobs; the number run."""
        await self.enqueue_due()
        ran = 0
        while ran < limit:
            job = await self._store.claim(self._worker, self._now(), self._lease_ms,
                                          list(self._specs))  # fmt: skip
            if job is None:
                break
            await self.run_one(job)
            ran += 1
        return ran

    async def run_one(self, job: Job) -> str:
        spec = self._specs[job.job]
        started = self._now()
        ctx = JobContext(job.job, job.key, job.attempt, job.due_ms, self._now, self._quota,
                         self.breakers)  # fmt: skip
        outcome, due, error, cls = "ok", None, None, None
        try:
            if job.attempt > MAX_ATTEMPTS:
                # only a worker that stopped mid-job (its lease ran out) gets here:
                # a job that keeps stopping its worker is not run again
                raise RuntimeError(f"lease ran out {job.attempt - 1} times")
            await spec.handler(ctx)
        except OverBudget as exc:
            outcome, due, error, cls = "paused", exc.resume_ms, str(exc), error_class(exc)
            alert("high", exc.reason, f"{job.key} paused: {exc}")
        except Exception as exc:  # every failure is recorded, then classed
            cls = error_class(exc)
            error = _text(exc)
            wait = delay_ms(job.attempt, self._rng) if retryable(exc) else None
            if isinstance(exc, BreakerOpen) and wait is not None:
                wait = max(wait, exc.until_ms - self._now())
            if wait is None:
                outcome = "dead"
                tries = f"{job.attempt} attempt(s)"
                alert("high", "job_dead", f"{job.key} failed ({cls}) after {tries}")
            else:
                outcome, due = "retry", self._now() + wait
                log.warning("seo job %s attempt %d failed (%s): retry", job.key, job.attempt, cls)
        ended = self._now()
        run = Run(job.job, job.key, job.attempt, self._worker, started, ended, outcome, cls,
                  error, ctx.units, ctx.cost_micro)  # fmt: skip
        if not await self._store.record(job, run, due):
            log.warning("seo job %s: lease lost, attempt %d not recorded", job.key, job.attempt)
            return "lost"
        metrics.JOB_RUNS.labels(job.job, outcome).inc()
        metrics.JOB_SECONDS.labels(job.job).observe((ended - started) / 1000)
        return outcome

    async def run_forever(self, tick_ms: int, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.tick()
            except Exception:  # the loop outlives a database hiccup
                log.exception("seo runner tick failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), tick_ms / 1000)


def _text(exc: BaseException) -> str:
    if isinstance(exc, (ProviderError, BreakerOpen)):
        return str(exc)[:ERROR_TEXT_MAX]
    lines = traceback.format_exception_only(exc)
    return "".join(lines).strip()[:ERROR_TEXT_MAX]
