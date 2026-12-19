"""Operational metrics for Prometheus (monitoring, part 1; D-15.96).

Every long-running process calls `start(process)` once: with
PROPFIRM_METRICS_PORT set (production: 9100; Compose gives each container
its own address) it serves `/metrics` on that port, inside the Compose
network only (Caddy never routes it). Unset or 0: nothing is served, and
the counters still count (tests read them from `REGISTRY`).

Every process exports:
    propfirm_log_errors_total{process,logger}    log records at ERROR or above
    process_* (start time, CPU, memory, open files), from the client library

The engine adds (`EngineMetrics`):
    propfirm_engine_decision_seconds{kind}   input written to the stream ->
                                             its journal row committed
                                             (acceptance test 6's measure)
    propfirm_engine_inputs_total{kind}
    propfirm_engine_journal_seq, propfirm_engine_last_commit_timestamp_seconds
    propfirm_engine_publish_seconds          one live publish
    propfirm_engine_accounts
    propfirm_engine_price_age_seconds{symbol}  wall clock minus the last
                                             price's receive time, for symbols
                                             inside their trading hours only
    propfirm_engine_frozen_symbols           open symbols the gap or delay
                                             guard has frozen
    propfirm_engine_anchor_pending           1 while an anchor waits to be
                                             published (D-15.100)

The auditor adds (`AuditMetrics`, audit L8, D-15.146):
    propfirm_audit_chain_ok                  1 when its last pass found the
                                             audit trail's hash chain and
                                             anchors intact, 0 when broken
    propfirm_audit_checked_timestamp_seconds when it last finished a pass
    propfirm_audit_verified_seq, propfirm_audit_anchored_seq
    propfirm_audit_anchor_error              1 when the anchor store could
                                             not be read on the last pass

The API adds `propfirm_api_requests_total{method,route,status}`,
`propfirm_api_request_seconds{route}` (route templates, never paths with
ids) and `propfirm_api_round_timestamp_seconds{round}` (when each background
loop last started a round: a loop stuck or ended stops it).

Metrics hold no prices, no account ids and no personal data. Nothing here
is read by decision code: the wall clock is read only to measure.
"""

import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Final

from prometheus_client import REGISTRY, Counter, Gauge, Histogram, start_http_server

from propfirm.journal.machine import Machine
from propfirm.trading.hours import ALWAYS

if TYPE_CHECKING:
    from propfirm.audit.store import Status

METHODS: Final = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
PORT_ENV: Final = "PROPFIRM_METRICS_PORT"
# seconds; acceptance test 6's sandbox p99 is 0.066 (D-15.95)
LATENCY_BUCKETS: Final = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

LOG_ERRORS: Final = Counter(
    "propfirm_log_errors",
    "Log records at ERROR or above",
    ["process", "logger"],
)


class _ErrorCounter(logging.Handler):
    def __init__(self, process: str) -> None:
        super().__init__(logging.ERROR)
        self._process = process

    def emit(self, record: logging.LogRecord) -> None:
        LOG_ERRORS.labels(self._process, record.name).inc()


_started: set[str] = set()


def start(process: str, env: Mapping[str, str] = os.environ) -> int:
    """Count error logs for `process` and serve /metrics on the configured
    port; return the port (0: not served). A second call does nothing."""
    if process in _started:
        return 0
    _started.add(process)
    logging.getLogger().addHandler(_ErrorCounter(process))
    port = int(env.get(PORT_ENV) or 0)
    if port:
        start_http_server(port)
    return port


def stream_ms(entry_id: str) -> int | None:
    """The write time a Valkey stream id carries ("<ms>-<n>"), else None."""
    head, sep, _ = entry_id.partition("-")
    return int(head) if sep and head.isdigit() else None


class EngineMetrics:
    decision = Histogram(
        "propfirm_engine_decision_seconds",
        "From an input's write to the stream to its journal row committed",
        ["kind"],
        buckets=LATENCY_BUCKETS,
    )
    inputs = Counter("propfirm_engine_inputs", "Inputs journaled", ["kind"])
    seq = Gauge("propfirm_engine_journal_seq", "The journal's last sequence number")
    last_commit = Gauge(
        "propfirm_engine_last_commit_timestamp_seconds", "When the engine last committed a batch"
    )
    publish = Histogram(
        "propfirm_engine_publish_seconds", "One live publish", buckets=LATENCY_BUCKETS
    )
    accounts = Gauge("propfirm_engine_accounts", "Accounts the engine holds")
    price_age = Gauge(
        "propfirm_engine_price_age_seconds",
        "Seconds since the last price, symbols inside their trading hours only",
        ["symbol"],
    )
    frozen = Gauge("propfirm_engine_frozen_symbols", "Open symbols frozen by a price guard")
    anchor_pending = Gauge(
        "propfirm_engine_anchor_pending",
        "1 while the latest checkpoint's anchor waits to be published (store unreachable)",
    )
    chain_ok = Gauge(
        "propfirm_engine_chain_ok",
        "1 when the last periodic re-read of the journal's hash chain and anchors passed, "
        "0 when it failed (audit L12)",
    )
    chain_checked = Gauge(
        "propfirm_engine_chain_checked_timestamp_seconds",
        "When the journal's hash chain was last re-read",
    )

    def __init__(self) -> None:
        self._aged: set[str] = set()

    def batch(self, committed: Sequence[tuple[str, str]], now_ms: int) -> None:
        """`committed`: (stream entry id, input kind) of each input journaled."""
        if not committed:
            return
        self.last_commit.set(now_ms / 1000)
        for entry_id, kind in committed:
            self.inputs.labels(kind).inc()
            written = stream_ms(entry_id)
            if written is not None:
                self.decision.labels(kind).observe(max(0, now_ms - written) / 1000)

    def state(self, machine: Machine, now_ms: int) -> None:
        """Gauges from the engine's state; `now_ms` is the wall clock."""
        engine = machine.supervisor.engine
        self.seq.set(machine.seq)
        self.accounts.set(len(machine.supervisor.accounts()))
        aged: set[str] = set()
        frozen = 0
        for name, spec in engine.instruments.items():
            if not (spec.hours or ALWAYS).is_open(now_ms):
                continue
            quote = engine.quote(name)
            if quote is not None:
                self.price_age.labels(name).set(max(0, now_ms - quote.receive_ts) / 1000)
                aged.add(name)
            frozen += engine.is_frozen(name)
        for gone in self._aged - aged:  # closed now: no age, no false alert
            self.price_age.remove(gone)
        self._aged = aged
        self.frozen.set(frozen)


class AuditMetrics:
    """The auditor's pass, so a broken audit trail can raise an alert
    (audit L8): the journal has `propfirm_engine_chain_ok`, this is the
    same for the staff audit trail."""

    chain_ok = Gauge(
        "propfirm_audit_chain_ok",
        "1 when the auditor's last pass found the audit trail's hash chain and anchors intact, "
        "0 when it found a break (audit L8)",
    )
    checked = Gauge(
        "propfirm_audit_checked_timestamp_seconds", "When the auditor last finished a pass"
    )
    verified_seq = Gauge(
        "propfirm_audit_verified_seq", "The last audit record checked against the chain"
    )
    anchored_seq = Gauge(
        "propfirm_audit_anchored_seq", "The last audit record covered by an external anchor"
    )
    anchor_error = Gauge(
        "propfirm_audit_anchor_error",
        "1 when the anchor store could not be read on the last pass (not a break)",
    )

    def status(self, status: Status) -> None:
        """Gauges from one pass's result. `checked_at` is the auditor's
        clock (milliseconds), read only to measure."""
        self.chain_ok.set(0 if status.broken_seq is not None else 1)
        self.checked.set(status.checked_at / 1000)
        self.verified_seq.set(status.verified_seq)
        self.anchored_seq.set(status.anchored_seq)
        self.anchor_error.set(0 if status.anchor_error is None else 1)


AUDIT_METRICS: Final = AuditMetrics()


class ApiMetrics:
    requests = Counter("propfirm_api_requests", "Requests answered", ["method", "route", "status"])
    seconds = Histogram(
        "propfirm_api_request_seconds", "Time to answer", ["route"], buckets=LATENCY_BUCKETS
    )
    rounds = Gauge(
        "propfirm_api_round_timestamp_seconds",
        "When a background loop last started a round",
        ["round"],
    )

    def request(self, method: str, route: str, status: int, seconds: float) -> None:
        method = method if method in METHODS else "OTHER"  # the caller chooses it
        self.requests.labels(method, route, f"{status // 100}xx").inc()
        self.seconds.labels(route).observe(seconds)

    def round_started(self, name: str, now_ms: int) -> None:
        self.rounds.labels(name).set(now_ms / 1000)


API_METRICS: Final = ApiMetrics()


def sample(name: str, labels: Mapping[str, str] | None = None) -> float | None:
    """One value from the default registry (tests, the load test)."""
    return REGISTRY.get_sample_value(name, dict(labels or {}))


def label_values(name: str, label: str) -> Iterable[str]:
    for metric in REGISTRY.collect():
        for s in metric.samples:
            if s.name == name and label in s.labels:
                yield s.labels[label]
