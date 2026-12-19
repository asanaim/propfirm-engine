"""SEO engine M0 (D-15.143): schedules, retries, breakers, units,
secrets, configuration and error classes; no services needed."""

import random
from datetime import UTC, datetime
from pathlib import Path

import pytest

from propfirm.seo_engine.breaker import Breakers
from propfirm.seo_engine.config import DEFAULT_CAPS_CENTS, DEFAULT_QUOTAS, SeoConfig
from propfirm.seo_engine.credentials import Secret, secret
from propfirm.seo_engine.errors import (
    BreakerOpen,
    Fatal,
    OverBudget,
    ProviderError,
    Retryable,
    error_class,
    retryable,
)
from propfirm.seo_engine.retry import DELAYS_MS, MAX_ATTEMPTS, delay_ms
from propfirm.seo_engine.schedule import (
    Schedule,
    day_of,
    month_of,
    next_day,
    next_month,
)
from propfirm.seo_engine.units import cents_to_micro, micro_to_cents_up


def ms(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> int:
    return int(datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp()) * 1000


# schedules -------------------------------------------------------------


def test_hourly_slot() -> None:
    s = Schedule("hourly", minute=15)
    assert s.slot_start(ms(2026, 12, 17, 10, 20)) == ms(2026, 12, 17, 10, 15)
    assert s.slot_start(ms(2026, 12, 17, 10, 15)) == ms(2026, 12, 17, 10, 15)
    assert s.slot_start(ms(2026, 12, 17, 10, 14, 59)) == ms(2026, 12, 17, 9, 15)
    assert s.key("inventory", ms(2026, 12, 17, 10, 20)) == "inventory:2026-12-17T10:15Z"


def test_daily_slot_before_its_time_is_yesterdays() -> None:
    s = Schedule("daily", hour=6)
    assert s.slot_start(ms(2026, 12, 17, 6, 0)) == ms(2026, 12, 17, 6, 0)
    assert s.slot_start(ms(2026, 12, 17, 5, 59)) == ms(2026, 12, 16, 6, 0)
    assert s.slot_start(ms(2026, 1, 1, 0, 0)) == ms(2025, 12, 31, 6, 0)
    assert s.key("gsc_daily", ms(2026, 12, 17, 9)) == "gsc_daily:2026-12-17T06:00Z"


def test_weekly_slot() -> None:
    s = Schedule("weekly", weekday=0, hour=4)  # Monday 04:00
    # 21 Dec 2026 is a Monday
    assert s.slot_start(ms(2026, 12, 21, 4, 0)) == ms(2026, 12, 21, 4, 0)
    assert s.slot_start(ms(2026, 12, 21, 3, 59)) == ms(2026, 12, 14, 4, 0)
    assert s.slot_start(ms(2026, 12, 24, 12)) == ms(2026, 12, 21, 4, 0)
    assert s.slot_start(ms(2026, 12, 27, 23, 59)) == ms(2026, 12, 21, 4, 0)


def test_monthly_slot_wraps_the_year() -> None:
    s = Schedule("monthly", day=1, hour=0)
    assert s.slot_start(ms(2026, 12, 19)) == ms(2026, 12, 1)
    s3 = Schedule("monthly", day=3, hour=2)
    assert s3.slot_start(ms(2027, 1, 2)) == ms(2026, 12, 3, 2)
    assert s3.slot_start(ms(2027, 3, 3, 1)) == ms(2027, 2, 3, 2)


def test_slot_keeps_milliseconds_out() -> None:
    s = Schedule("hourly")
    assert s.slot_start(ms(2026, 12, 17, 10, 0) + 123) == ms(2026, 12, 17, 10, 0)


@pytest.mark.parametrize(
    "kwargs",
    [{"minute": 60}, {"hour": 24}, {"weekday": 7}, {"day": 29}, {"day": 0}, {"minute": -1}],
)
def test_schedule_refuses_impossible_slots(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        Schedule("daily", **kwargs)


def test_days_and_months() -> None:
    t = ms(2026, 12, 31, 23, 59)
    assert day_of(t) == "2026-12-31"
    assert month_of(t) == "2026-12"
    assert next_day(t) == ms(2027, 1, 1)
    assert next_month(t) == ms(2027, 1, 1)
    assert next_month(ms(2026, 2, 10)) == ms(2026, 3, 1)


# retries ---------------------------------------------------------------


def test_retry_delays_are_about_1_4_16_minutes_then_none() -> None:
    rng = random.Random(7)
    for attempt, base in enumerate(DELAYS_MS, start=1):
        for _ in range(200):
            d = delay_ms(attempt, rng)
            assert d is not None
            assert base - base // 10 <= d <= base + base // 10
    assert delay_ms(len(DELAYS_MS) + 1, rng) is None
    assert MAX_ATTEMPTS == 4
    assert DELAYS_MS == (60_000, 240_000, 960_000)


def test_retry_jitter_is_seeded_not_clocked() -> None:
    a = [delay_ms(1, random.Random(3)) for _ in range(3)]
    assert len(set(a)) == 1


def test_retry_attempts_count_from_one() -> None:
    with pytest.raises(ValueError):
        delay_ms(0, random.Random(1))


# errors ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "again", "cls"),
    [(429, True, "http_429"), (500, True, "http_500"), (503, True, "http_503"),
     (0, True, "no_answer"), (400, False, "http_400"), (403, False, "http_403"),
     (404, False, "http_404")],
)  # fmt: skip
def test_provider_errors(status: int, again: bool, cls: str) -> None:
    exc = ProviderError("gsc", status, "x")
    assert retryable(exc) is again
    assert error_class(exc) == cls


def test_other_error_classes() -> None:
    assert error_class(OverBudget("dataforseo", "monthly_cap", 1)) == "monthly_cap"
    assert error_class(BreakerOpen("gsc", 1)) == "breaker_open"
    assert retryable(BreakerOpen("gsc", 1))
    assert error_class(Retryable()) == "retryable" and retryable(Retryable())
    assert error_class(Fatal()) == "fatal" and not retryable(Fatal())
    assert error_class(KeyError("x")) == "fault" and not retryable(KeyError("x"))


# breakers --------------------------------------------------------------


def test_breaker_opens_after_five_failures_in_a_row_for_an_hour() -> None:
    b = Breakers()
    for _ in range(4):
        assert b.failure("gsc", 1_000) is False
    b.success("gsc")  # a success resets the count
    for _ in range(4):
        assert b.failure("gsc", 1_000) is False
    assert not b.is_open("gsc", 1_000)
    assert b.failure("gsc", 1_000) is True
    assert b.is_open("gsc", 1_000)
    assert b.open_providers(1_000) == ["gsc"]
    assert b.open_until("gsc") == 3_601_000
    with pytest.raises(BreakerOpen) as caught:
        b.check("gsc", 3_600_999)
    assert caught.value.until_ms == 3_601_000
    b.check("gsc", 3_601_000)  # closed again after the hour
    b.check("bing", 0)  # other providers are unaffected
    assert b.open_providers(3_601_000) == []


# units -----------------------------------------------------------------


def test_cents_and_micro_dollars() -> None:
    assert cents_to_micro(2_000) == 20_000_000  # $20
    assert micro_to_cents_up(600) == 1  # one SERP check shows as a cent
    assert micro_to_cents_up(10_000) == 1
    assert micro_to_cents_up(10_001) == 2
    assert micro_to_cents_up(0) == 0


# secrets ---------------------------------------------------------------


def test_secret_is_masked() -> None:
    s = Secret("abc123")
    assert s.reveal() == "abc123"
    assert "abc123" not in repr(s) and "abc123" not in str(s) and "abc123" not in f"{s}"
    assert s == Secret("abc123") and s != Secret("x") and s != "abc123"
    assert hash(s) == hash(Secret("abc123"))
    with pytest.raises(ValueError):
        Secret("")


def test_secret_from_env_or_file(tmp_path: Path) -> None:
    assert secret("SEO_KEY", {}) is None
    assert secret("SEO_KEY", {"SEO_KEY": "  "}) is None
    found = secret("SEO_KEY", {"SEO_KEY": " k1 "})
    assert found is not None and found.reveal() == "k1"
    f = tmp_path / "key"
    f.write_text("k2\n", encoding="utf-8")
    found = secret("SEO_KEY", {"SEO_KEY": "k1", "SEO_KEY_FILE": str(f)})
    assert found is not None and found.reveal() == "k2"


def test_secret_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEO_TEST_KEY", "k3")
    found = secret("SEO_TEST_KEY")
    assert found is not None and found.reveal() == "k3"


# configuration ---------------------------------------------------------


def test_config_defaults() -> None:
    c = SeoConfig.from_env({"DATABASE_URL": "postgresql://x"})
    assert c.schema == "seo" and c.tick_ms == 30_000 and c.lease_ms == 900_000
    assert dict(c.caps_cents) == DEFAULT_CAPS_CENTS
    assert dict(c.quotas) == DEFAULT_QUOTAS
    assert c.caps_cents["dataforseo"] == 2_000 and c.quotas["gsc_url_inspection"] == 1_500
    assert c.worker


def test_config_overrides() -> None:
    c = SeoConfig.from_env({
        "DATABASE_URL": "postgresql://x", "SEO_SCHEMA": "seo_test", "SEO_WORKER": "w1",
        "SEO_TICK_SECONDS": "5", "SEO_LEASE_SECONDS": "60",
        "SEO_CAP_DEEPSEEK_CENTS": "0", "SEO_QUOTA_PSI_DAILY": "100",
    })  # fmt: skip
    assert (c.schema, c.worker, c.tick_ms, c.lease_ms) == ("seo_test", "w1", 5_000, 60_000)
    assert c.caps_cents["deepseek"] == 0 and c.quotas["psi"] == 100


@pytest.mark.parametrize(
    "env",
    [{}, {"DATABASE_URL": "x", "SEO_SCHEMA": "Bad-Name"}, {"DATABASE_URL": "x",
     "SEO_TICK_SECONDS": "0"}, {"DATABASE_URL": "x", "SEO_CAP_DATAFORSEO_CENTS": "-1"}],
)  # fmt: skip
def test_config_refuses_bad_values(env: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        SeoConfig.from_env(env)
