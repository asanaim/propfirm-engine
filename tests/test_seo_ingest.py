"""SEO engine M5 (D-15.150): positions, Bing dates, fetch windows, the
property setting and the service account key; no services needed."""

import json
from datetime import date

import pytest

from propfirm.seo_engine.bing import bing_date
from propfirm.seo_engine.config import SeoConfig, gsc_property
from propfirm.seo_engine.credentials import Secret
from propfirm.seo_engine.google import ServiceAccount
from propfirm.seo_engine.ingest import windows
from propfirm.seo_engine.units import position_milli


@pytest.mark.parametrize(
    ("position", "milli"),
    [(1.0, 1_000), (7.1235, 7_124), (7.1234, 7_123), (2.0005, 2_001), (0.0, 0),
     (12.345678, 12_346), (3.9995, 4_000)],
)  # fmt: skip
def test_position_milli_rounds_half_up_from_the_written_decimal(
    position: float, milli: int
) -> None:
    assert position_milli(position) == milli


def test_bing_dates() -> None:
    # 2026-12-14T08:00:00Z, written as midnight Pacific
    assert bing_date("/Date(1797235200000-0800)/") == "2026-12-14"
    assert bing_date("/Date(1797235200000)/") == "2026-12-14"
    assert bing_date("/Date(1797206400000+0530)/") == "2026-12-14"
    with pytest.raises(ValueError):
        bing_date("2026-12-14")


def test_windows_fill_16_months_31_days_a_run() -> None:
    today = date(2026, 12, 19)
    first = windows(today, None)
    assert first == [
        (date(2026, 12, 9), date(2026, 12, 18)),
        (date(2026, 11, 8), date(2026, 12, 8)),
    ]
    # later runs step back from the oldest stored day
    assert windows(today, date(2026, 11, 8))[1] == (date(2026, 10, 8), date(2026, 11, 7))
    # never past 16 months
    floor = date(2025, 8, 20)  # 486 days before
    assert windows(today, date(2025, 9, 1))[1] == (floor, date(2025, 8, 31))
    assert windows(today, floor) == [(date(2026, 12, 9), date(2026, 12, 18))]
    # a stored oldest day inside the recent window still backfills before the window
    assert windows(today, date(2026, 12, 15))[1] == (date(2026, 11, 8), date(2026, 12, 8))


def test_gsc_property() -> None:
    assert gsc_property("") is None
    assert gsc_property(" sc-domain:pipridge.example ") == "sc-domain:pipridge.example"
    assert gsc_property("https://pipridge.example/") == "https://pipridge.example/"
    for bad in ("sc-domain:", "pipridge.example", "https://pipridge.example", "ftp://x/"):
        with pytest.raises(ValueError):
            gsc_property(bad)


def test_config_bing_site() -> None:
    c = SeoConfig.from_env({"DATABASE_URL": "x", "SEO_SITE_URL": "https://p.example"})
    assert c.bing_site == "https://p.example/" and c.gsc_property is None
    c = SeoConfig.from_env({"DATABASE_URL": "x", "SEO_BING_SITE": "https://b.example/"})
    assert c.bing_site == "https://b.example/"
    assert SeoConfig.from_env({"DATABASE_URL": "x"}).bing_site is None


def test_service_account_key() -> None:
    fake = "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----"  # pragma: allowlist secret
    key = {"client_email": "seo@p.iam.gserviceaccount.com", "private_key_id": "k1",
           "private_key": fake}  # fmt: skip
    account = ServiceAccount.parse(Secret(json.dumps(key)))
    assert (account.email, account.key_id) == ("seo@p.iam.gserviceaccount.com", "k1")
    assert "PRIVATE" not in repr(account)
    for bad in ("not json", "{}", '{"client_email": "a"}', "[1]"):
        with pytest.raises(ValueError):
            ServiceAccount.parse(Secret(bad))
