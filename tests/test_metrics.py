"""Operational metrics (D-15.96): what the engine, the API and every process
export, measured from the right clock, with no ids or prices in labels."""

import logging

from fastapi.testclient import TestClient

from propfirm.api.app import create_app
from propfirm.journal.inputs import OpenAccount
from propfirm.journal.machine import CODEC, Machine
from propfirm.market.types import PriceUpdate
from propfirm.policy import load_policy
from propfirm.service import metrics
from propfirm.service.metrics import API_METRICS, EngineMetrics, sample, stream_ms
from propfirm.service.setup import setup_from_policy

T0 = 1_790_000_000_000  # a Monday, 14:13 UTC: forex is open
SATURDAY = T0 + 5 * 86_400_000


def machine() -> Machine:
    m = Machine(CODEC.encode(setup_from_policy(load_policy())), {1: bytes(32)})
    m.use_price_key(1)
    return m


def test_a_stream_id_carries_its_write_time() -> None:
    assert stream_ms("1790000000123-4") == 1_790_000_000_123
    assert stream_ms("7-0") == 7
    assert stream_ms("loadtest") is None
    assert stream_ms("x-1") is None


def test_decisions_are_timed_from_the_stream_write_to_the_commit() -> None:
    m = EngineMetrics()
    before = sample("propfirm_engine_decision_seconds_count", {"kind": "PriceUpdate"}) or 0
    inputs = sample("propfirm_engine_inputs_total", {"kind": "PriceUpdate"}) or 0
    m.batch([(f"{T0}-0", "PriceUpdate"), (f"{T0 + 40}-0", "PriceUpdate")], T0 + 70)
    labels = {"kind": "PriceUpdate"}
    assert sample("propfirm_engine_decision_seconds_count", labels) == before + 2
    assert sample("propfirm_engine_inputs_total", labels) == inputs + 2
    assert sample("propfirm_engine_last_commit_timestamp_seconds") == (T0 + 70) / 1000
    le = {"kind": "PriceUpdate", "le": "0.05"}
    low = sample("propfirm_engine_decision_seconds_bucket", le)
    m.batch([(f"{T0}-0", "PriceUpdate")], T0 + 70)  # 70 ms: above 0.05
    assert sample("propfirm_engine_decision_seconds_bucket", le) == low


def test_an_empty_poll_changes_nothing() -> None:
    m = EngineMetrics()
    m.batch([], T0)
    m.batch([(f"{T0}-0", "OpenAccount")], T0 + 5)
    stamp = sample("propfirm_engine_last_commit_timestamp_seconds")
    m.batch([], T0 + 10_000)
    assert sample("propfirm_engine_last_commit_timestamp_seconds") == stamp


def test_price_age_is_kept_for_open_symbols_only() -> None:
    mach = machine()
    mach.apply("1-0", OpenAccount("A", "lite-s1-v3", 1_000_000, T0))
    mach.apply("2-0", PriceUpdate("EUR/USD", 1, T0, T0, 110_000))
    m = EngineMetrics()
    m.state(mach, T0 + 30_000)
    assert sample("propfirm_engine_price_age_seconds", {"symbol": "EUR/USD"}) == 30.0
    assert sample("propfirm_engine_accounts") == 1
    assert sample("propfirm_engine_journal_seq") == mach.seq
    assert sample("propfirm_engine_frozen_symbols") is not None
    # a symbol with no price yet has no age (nothing to compare)
    assert sample("propfirm_engine_price_age_seconds", {"symbol": "GBP/USD"}) is None
    m.state(mach, SATURDAY)  # forex closed: the age goes, no stale alert
    assert sample("propfirm_engine_price_age_seconds", {"symbol": "EUR/USD"}) is None


def test_the_api_counts_by_route_template_never_by_path() -> None:
    client = TestClient(create_app())
    labels = {"method": "GET", "route": "/<unmatched>", "status": "4xx"}
    before = sample("propfirm_api_requests_total", labels) or 0
    client.get("/no/such/page/12345")
    assert sample("propfirm_api_requests_total", labels) == before + 1
    routes = set(metrics.label_values("propfirm_api_requests_total", "route"))
    assert not any("12345" in r for r in routes)
    weird = {"method": "OTHER", "route": "/<unmatched>", "status": "4xx"}
    before = sample("propfirm_api_requests_total", weird) or 0
    client.request("BREW", "/")
    assert sample("propfirm_api_requests_total", weird) == before + 1


def test_background_rounds_and_error_logs_are_counted() -> None:
    API_METRICS.round_started("lifecycle", T0)
    assert sample("propfirm_api_round_timestamp_seconds", {"round": "lifecycle"}) == T0 / 1000
    assert metrics.start("test-process", {}) == 0  # no port: nothing served
    assert metrics.start("test-process", {}) == 0  # once only
    labels = {"process": "test-process", "logger": "propfirm.somewhere"}
    before = sample("propfirm_log_errors_total", labels) or 0
    logging.getLogger("propfirm.somewhere").warning("not counted")
    logging.getLogger("propfirm.somewhere").error("counted")
    assert sample("propfirm_log_errors_total", labels) == before + 1


def test_the_auditor_gauges_its_chain_so_a_break_can_alert() -> None:
    """Audit L8 (D-15.146): each pass sets the audit trail's own gauges."""
    from propfirm.audit.store import Status
    from propfirm.service.metrics import AUDIT_METRICS

    AUDIT_METRICS.status(Status(T0, 7, 5, None, None))
    assert sample("propfirm_audit_chain_ok") == 1
    assert sample("propfirm_audit_checked_timestamp_seconds") == T0 / 1000
    assert sample("propfirm_audit_verified_seq") == 7
    assert sample("propfirm_audit_anchored_seq") == 5
    assert sample("propfirm_audit_anchor_error") == 0
    # an anchor store that cannot be read is reported, and is not a break
    AUDIT_METRICS.status(Status(T0 + 60_000, 7, 5, None, None, "bucket unreachable"))
    assert sample("propfirm_audit_chain_ok") == 1
    assert sample("propfirm_audit_anchor_error") == 1
    # a break sets the gauge to 0; the next intact pass clears the anchor error only
    AUDIT_METRICS.status(Status(T0 + 120_000, 3, 3, 4, "checked earlier, now different"))
    assert sample("propfirm_audit_chain_ok") == 0
    assert sample("propfirm_audit_anchor_error") == 0
    assert sample("propfirm_audit_checked_timestamp_seconds") == (T0 + 120_000) / 1000
