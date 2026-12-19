"""SEO engine M3 (D-15.154): page speed rounding, ratings, the sample of
pages and reading PageSpeed Insights and CrUX answers; no services needed."""

from typing import Any

import pytest

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.inventory import Page
from propfirm.seo_engine.perf import (
    Sample,
    crux_field,
    lcp_turned_poor,
    pick,
    psi_field,
    psi_lab,
    rating,
)
from propfirm.seo_engine.units import scaled_half_up

SITE = "https://pipridge.example"


def page(path: str, kind: str, status: int = 200, removed: int | None = None) -> Page:
    return Page(SITE + path, path, kind, status, "h", "t", 0, 0, 0, removed)


@pytest.mark.parametrize(
    ("value", "scale", "whole"),
    [(2512.5, 1, 2513), (2512.4999, 1, 2512), (0.05, 1_000, 50), ("0.05", 1_000, 50),
     ("0.1255", 1_000, 126), (0.0, 1_000, 0), (0.995, 100, 100), (0.904, 100, 90),
     (5, 10, 50), (1234, 1, 1234), (0.1 + 0.2, 1_000, 300)],
)  # fmt: skip
def test_scaled_half_up(value: float | int | str, scale: int, whole: int) -> None:
    assert scaled_half_up(value, scale) == whole


def test_scaled_half_up_refuses_what_is_not_a_number() -> None:
    for bad in ("x", "nan", "inf", True):
        with pytest.raises(ValueError):
            scaled_half_up(bad, 1)
    with pytest.raises(ValueError):
        scaled_half_up(1, 0)


@pytest.mark.parametrize(
    ("metric", "value", "want"),
    [("lcp", 2_500, "good"), ("lcp", 2_501, "needs_improvement"), ("lcp", 4_000,
      "needs_improvement"), ("lcp", 4_001, "poor"), ("inp", 200, "good"), ("inp", 501, "poor"),
     ("cls", 100, "good"), ("cls", 250, "needs_improvement"), ("cls", 251, "poor")],
)  # fmt: skip
def test_rating_uses_the_core_web_vitals_thresholds(metric: str, value: int, want: str) -> None:
    assert rating(metric, value) == want


def test_pick_takes_the_most_clicked_pages_of_each_type() -> None:
    pages = [
        page("/", "home"), page("/rules/a", "rule"), page("/rules/b", "rule"),
        page("/rules/c", "rule"), page("/legal/terms", "legal"), page("/gone", "other", 404),
        page("/old", "other", removed=5), page("/shop", "product"),
    ]  # fmt: skip
    clicks = {SITE + "/rules/c": 40, SITE + "/rules/b": 7, SITE + "/shop": 90, SITE + "/": 60}
    got = [p.path for p in pick(pages, clicks, per_type=2, max_urls=100)]
    # round robin: the best page of each type first, types by their best page
    assert got == ["/shop", "/", "/rules/c", "/legal/terms", "/rules/b"]
    # a low cap still reaches every type before a second page of one
    assert [p.path for p in pick(pages, clicks, 2, 3)] == ["/shop", "/", "/rules/c"]
    # no clicks yet: types by name, pages by address
    assert [p.path for p in pick(pages, {}, 1, 10)] == ["/", "/legal/terms", "/shop", "/rules/a"]
    assert pick([], {}, 5, 60) == []


def psi_body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "lighthouseResult": {
            "audits": {
                "largest-contentful-paint": {"numericValue": 3120.5},
                "cumulative-layout-shift": {"numericValue": 0.0525},
                "total-blocking-time": {"numericValue": 180.4},
            },
            "categories": {"performance": {"score": 0.875}},
        },
        "loadingExperience": {
            "id": SITE + "/shop",
            "metrics": {
                "LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 4300, "category": "SLOW"},
                "INTERACTION_TO_NEXT_PAINT": {"percentile": 180},
                "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 5},
            },
        },
    }
    body.update(over)
    return body


def test_psi_lab_reads_lighthouse() -> None:
    s = psi_lab(page("/shop", "product"), "phone", psi_body())
    assert s == Sample("url", SITE + "/shop", "product", "phone", "lab", lcp_ms=3121,
                       cls_milli=53, tbt_ms=180, score=88)  # fmt: skip
    failed = psi_lab(page("/shop", "product"), "phone",
                     {"lighthouseResult": {"runtimeError": {"code": "NO_FCP",
                                                            "message": "No paint"}}})  # fmt: skip
    assert failed.error == "No paint" and failed.lcp_ms is None
    assert psi_lab(page("/", "home"), "desktop", {}).error == "no Lighthouse result"


def test_psi_field_takes_only_the_page_s_own_data() -> None:
    s = psi_field(page("/shop", "product"), "phone", psi_body())
    assert s == Sample("url", SITE + "/shop", "product", "phone", "field", lcp_ms=4300,
                       inp_ms=180, cls_milli=50)  # fmt: skip
    fallback = psi_body()
    fallback["loadingExperience"]["origin_fallback"] = True
    assert psi_field(page("/shop", "product"), "phone", fallback) is None
    assert psi_field(page("/shop", "product"), "phone", psi_body(loadingExperience={})) is None
    partial = psi_body(loadingExperience={"metrics": {"INTERACTION_TO_NEXT_PAINT": {}}})
    assert psi_field(page("/shop", "product"), "phone", partial) is None


def test_crux_field_reads_the_origin_record() -> None:
    body = {"record": {"key": {"origin": SITE, "formFactor": "DESKTOP"}, "metrics": {
        "largest_contentful_paint": {"percentiles": {"p75": 2100}},
        "interaction_to_next_paint": {"percentiles": {"p75": 90}},
        "cumulative_layout_shift": {"percentiles": {"p75": "0.12"}},
    }}}  # fmt: skip
    assert crux_field(SITE, "desktop", body) == Sample(
        "origin", SITE, "origin", "desktop", "field", lcp_ms=2100, inp_ms=90, cls_milli=120
    )
    assert crux_field(SITE, "desktop", {"record": {"metrics": {}}}) is None


def test_lcp_turned_poor_alerts_on_the_move_only() -> None:
    poor = Sample("url", SITE, "home", "phone", "field", lcp_ms=4_001)
    assert lcp_turned_poor(poor, -1)  # first field value, already poor
    assert lcp_turned_poor(poor, 3_900)
    assert not lcp_turned_poor(poor, 4_500)  # was poor already
    assert not lcp_turned_poor(Sample("url", SITE, "home", "phone", "field", lcp_ms=4_000), -1)
    assert not lcp_turned_poor(Sample("url", SITE, "home", "phone", "lab", lcp_ms=9_000), -1)
    assert not lcp_turned_poor(Sample("url", SITE, "home", "phone", "field"), -1)


def test_config_perf_settings() -> None:
    c = SeoConfig.from_env({"DATABASE_URL": "x"})
    assert (c.perf_urls_per_type, c.perf_max_urls, c.perf_budget_ms, c.perf_parallel) == (
        5, 60, 600_000, 4,
    )  # fmt: skip
    # a short lease shortens the default budget to two thirds of it
    assert SeoConfig.from_env({"DATABASE_URL": "x", "SEO_LEASE_SECONDS": "60"}).perf_budget_ms == (
        40_000
    )
    c = SeoConfig.from_env({"DATABASE_URL": "x", "SEO_PERF_URLS_PER_TYPE": "2",
                            "SEO_PERF_MAX_URLS": "10", "SEO_PERF_BUDGET_SECONDS": "120",
                            "SEO_PERF_PARALLEL": "1"})  # fmt: skip
    assert (c.perf_urls_per_type, c.perf_max_urls, c.perf_budget_ms, c.perf_parallel) == (
        2, 10, 120_000, 1,
    )  # fmt: skip
    with pytest.raises(ValueError):
        SeoConfig.from_env({"DATABASE_URL": "x", "SEO_PERF_BUDGET_SECONDS": "900"})
    with pytest.raises(ValueError):
        SeoConfig.from_env({"DATABASE_URL": "x", "SEO_PERF_MAX_URLS": "0"})
