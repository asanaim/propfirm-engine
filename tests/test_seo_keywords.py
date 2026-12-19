"""SEO engine M6 (D-15.158): keyword normalizing, signatures, intent rules,
clusters and their target pages, and reading DataForSEO answers and costs;
no services needed."""

from typing import Any

import pytest

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.dataforseo import (
    IDEAS_RESERVE_MICRO,
    Idea,
    check_status,
    cost_of,
    parse_ideas,
    parse_volumes,
)
from propfirm.seo_engine.errors import Fatal, ProviderError
from propfirm.seo_engine.inventory import Page
from propfirm.seo_engine.keywords import (
    Keyword,
    ads_ok,
    clusters,
    intent,
    normalize,
    related,
    signature,
    stem,
)
from propfirm.seo_engine.runner import Spent
from propfirm.seo_engine.units import usd_to_micro_up

SITE = "https://pipridge.example"
BRANDS = ("pipridge",)


def test_normalize_and_signature() -> None:
    assert normalize("  Prop   FIRM, Instant-Funding! ") == "prop firm instant-funding"
    assert signature("Instant funding prop firms") == signature("prop firm with instant funding")
    assert signature("Instant funding prop firms") == "firm funding instant prop"
    assert signature("the") == "the"  # only filler words: kept whole
    assert [stem(w) for w in ("firms", "strategies", "class", "status", "vs", "rules")] == [
        "firm", "strategy", "class", "status", "vs", "rule",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("keyword", "want"),
    [("pipridge", "navigational"), ("pipridge login", "navigational"),
     ("PipRidge sign in", "navigational"), ("pipridge vs ftmo", "commercial"),
     ("pipridge discount code", "transactional"), ("best prop firm 2027", "commercial"),
     ("how does a prop firm work", "informational"), ("prop firm rules", "informational"),
     ("instant funding prop firm", "commercial"), ("funded trading account", "commercial"),
     ("forex news calendar", "informational"), ("prop firm sign up", "transactional")],
)  # fmt: skip
def test_intent_rules(keyword: str, want: str) -> None:
    assert intent(keyword, BRANDS) == want


def test_google_ads_limits_and_relatedness() -> None:
    assert ads_ok("prop firm") and not ads_ok("") and not ads_ok("x" * 81)
    assert not ads_ok("one two three four five six seven eight nine ten eleven")
    assert related("cheap prop firms", "prop firm")
    assert not related("weather today", "prop firm")
    assert not related("the best", "for the")  # filler words alone are no link


def page(path: str, title: str, status: int = 200) -> Page:
    return Page(SITE + path, path, "other", status, "h", title, 0, 0, 0, None)


def test_clusters_label_intent_and_target() -> None:
    kws = [
        Keyword("instant funding prop firm", 900, 40, 3),
        Keyword("prop firms instant funding", 100, 0, 0),
        Keyword("prop firm rules", None, 300, 12),
        Keyword("crypto payout prop firm", 50, 0, 0),
        Keyword("weather", None, 0, 0),
    ]
    query_pages = [("prop firm rules", SITE + "/rules/a", 10, 200),
                   ("prop firm rules", SITE + "/rules/b", 2, 100)]  # fmt: skip
    pages = [page("/rules/a", "Rules"), page("/instant", "Instant funding prop firm"),
             page("/crypto", "Crypto payouts", status=404)]  # fmt: skip
    got = {c.signature: c for c in clusters(kws, query_pages, pages, BRANDS)}
    assert len(got) == 4
    instant = got[signature("instant funding prop firm")]
    assert (instant.label, instant.keywords, instant.volume, instant.intent) == (
        "instant funding prop firm", 2, 1_000, "commercial",
    )  # fmt: skip
    assert (instant.target_url, instant.target_source) == (SITE + "/instant", "match")
    rules = got[signature("prop firm rules")]
    assert (rules.target_url, rules.target_source, rules.volume) == (SITE + "/rules/a", "gsc", None)
    assert (rules.impressions, rules.clicks) == (300, 12)
    # a page that does not answer 200 is never a target; too little overlap is a gap
    crypto = got[signature("crypto payout prop firm")]
    assert crypto.target_url is None and crypto.target_source is None
    assert got["weather"].target_url is None and got["weather"].intent == "informational"


def ok(result: Any, cost: Any = 0.0123) -> dict[str, Any]:
    return {"status_code": 20000, "cost": cost,
            "tasks": [{"status_code": 20000, "cost": cost, "result": result}]}  # fmt: skip


def test_parse_ideas_and_volumes() -> None:
    body = ok([{"items": [
        {"keyword": "prop firm uk", "keyword_info": {"search_volume": 880}},
        {"keyword": "prop firm list", "keyword_info": {"search_volume": None}},
        {"keyword": 5}, "x",
    ]}])  # fmt: skip
    assert parse_ideas(body) == [Idea("prop firm uk", 880), Idea("prop firm list", None)]
    vol = ok([{"keyword": "prop firm", "search_volume": 12100},
              {"keyword": "pipridge", "search_volume": -1}, {"nope": 1}])  # fmt: skip
    assert parse_volumes(vol) == {"prop firm": 12100, "pipridge": None}
    assert parse_ideas(ok(None)) == []


@pytest.mark.parametrize(
    ("code", "error", "status"),
    [(40100, Fatal, None), (40200, Fatal, None), (40202, ProviderError, 429),
     (50000, ProviderError, 500), (40501, ProviderError, 400), ("x", ProviderError, 502)],
)  # fmt: skip
def test_status_codes(code: object, error: type[Exception], status: int | None) -> None:
    check_status(20000, "x")
    with pytest.raises(error) as raised:
        check_status(code, "x")
    if status is not None:
        assert isinstance(raised.value, ProviderError) and raised.value.status == status
    task_error = {"status_code": 20000, "tasks": [{"status_code": 40501}]}
    with pytest.raises(ProviderError):
        parse_volumes(task_error)
    bodies: list[object] = [[], {"status_code": 20000, "tasks": []}]
    for body in bodies:
        with pytest.raises(ProviderError):
            parse_ideas(body)


def test_costs_round_up_to_the_micro_dollar() -> None:
    assert usd_to_micro_up(0.0123) == 12_300
    assert usd_to_micro_up("0.0000001") == 1
    assert usd_to_micro_up(0) == 0
    for bad in (-0.01, "x", True, "inf"):
        with pytest.raises(ValueError):
            usd_to_micro_up(bad)
    assert cost_of(ok([], cost=0.096), IDEAS_RESERVE_MICRO) == Spent(1, 96_000)
    assert cost_of({"cost": None}, IDEAS_RESERVE_MICRO) == Spent(1, IDEAS_RESERVE_MICRO)
    assert cost_of("x", 5) == Spent(1, 5)
    assert IDEAS_RESERVE_MICRO == 96_000  # $0.012 + 700 x $0.00012


def test_config_keyword_settings() -> None:
    c = SeoConfig.from_env({"DATABASE_URL": "x"})
    assert (c.keywords_ideas, c.keywords_volume_tasks, c.keywords_max, c.keyword_seeds,
            c.brand_terms, c.dataforseo_location, c.dataforseo_language) == (
        4, 1, 2_000, None, ("pipridge",), 2840, "en")  # fmt: skip
    env = {"DATABASE_URL": "x", "SEO_KEYWORD_SEEDS": "prop firm, ,funded",
           "SEO_BRAND_TERMS": "pipridge,pip ridge", "SEO_DATAFORSEO_LANGUAGE": "EN",
           "SEO_KEYWORDS_IDEAS": "0"}  # fmt: skip
    c = SeoConfig.from_env(env)
    assert c.keyword_seeds == ("prop firm", "funded")
    assert c.brand_terms == ("pipridge", "pip ridge")
    assert (c.dataforseo_language, c.keywords_ideas) == ("en", 0)
    with pytest.raises(ValueError):
        SeoConfig.from_env({"DATABASE_URL": "x", "SEO_DATAFORSEO_LANGUAGE": "e n;"})
