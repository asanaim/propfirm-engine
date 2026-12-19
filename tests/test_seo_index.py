"""SEO engine M4 (D-15.156): reading URL Inspection and sitemap answers,
the inspection order, the drop rule, crawler names, published ranges,
verification and access log lines; no services needed."""

import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from propfirm.seo_engine.config import SeoConfig
from propfirm.seo_engine.crawlers import (
    bot_of,
    count_hits,
    day_of_ts,
    parse_ranges,
    read_hit,
    verified,
)
from propfirm.seo_engine.index import (
    IndexCheck,
    SitemapCheck,
    dropped,
    index_check,
    order,
    rfc3339_ms,
    sitemap_check,
)
from propfirm.seo_engine.inventory import Page

SITE = "https://pipridge.example"
TS = 1_797_465_600.75  # 2026-12-17T00:00:00.75Z


def page(path: str, status: int = 200, removed: int | None = None) -> Page:
    return Page(SITE + path, path, "other", status, "h", "t", 0, 0, 0, removed)


def test_rfc3339_ms() -> None:
    assert rfc3339_ms("2026-12-17T00:00:00Z") == 1_797_465_600_000
    assert rfc3339_ms("2026-12-17T00:00:00.1239Z") == 1_797_465_600_123  # cut, not rounded
    assert rfc3339_ms("2026-12-17T06:00:00+06:00") == 1_797_465_600_000
    for bad in (None, "", "yesterday", "2026-12-17T00:00:00", 5):
        assert rfc3339_ms(bad) is None


def test_index_check_reads_the_index_status() -> None:
    result = {"indexStatusResult": {
        "verdict": "PASS", "coverageState": "Submitted and indexed",
        "indexingState": "INDEXING_ALLOWED", "robotsTxtState": "ALLOWED",
        "pageFetchState": "SUCCESSFUL", "googleCanonical": SITE + "/",
        "userCanonical": SITE + "/", "lastCrawlTime": "2026-12-17T00:00:00Z",
    }}  # fmt: skip
    assert index_check(SITE + "/", result) == IndexCheck(
        SITE + "/", "PASS", "Submitted and indexed", "INDEXING_ALLOWED", "ALLOWED",
        "SUCCESSFUL", SITE + "/", SITE + "/", 1_797_465_600_000,
    )  # fmt: skip
    assert index_check(SITE + "/x", {}).verdict == "VERDICT_UNSPECIFIED"
    odd = index_check(SITE + "/x", {"indexStatusResult": {"verdict": "MAYBE"}})
    assert odd.verdict == "VERDICT_UNSPECIFIED"


def test_sitemap_check_sums_web_contents() -> None:
    raw = {"path": SITE + "/sitemap.xml", "lastDownloaded": "2026-12-17T00:00:00Z",
           "errors": "2", "warnings": "0", "isPending": False,
           "contents": [{"type": "web", "submitted": "40", "indexed": "31"},
                        {"type": "image", "submitted": "9", "indexed": "1"}]}  # fmt: skip
    assert sitemap_check(raw) == SitemapCheck(
        SITE + "/sitemap.xml", 1_797_465_600_000, 2, 0, False, 40, 31
    )
    bare = sitemap_check({"path": "p"})
    assert (bare.errors, bare.submitted, bare.indexed, bare.last_downloaded_ms) == (
        0, None, None, None,
    )  # fmt: skip


def test_order_inspects_new_pages_first_then_the_oldest() -> None:
    pages = [page("/a"), page("/b"), page("/c"), page("/gone", 404), page("/old", removed=1)]
    last = {SITE + "/a": 50, SITE + "/b": 10}
    assert [p.path for p in order(pages, last)] == ["/c", "/b", "/a"]


def test_dropped_means_more_than_ten_percent() -> None:
    assert not dropped(0, 0)
    assert not dropped(100, 90)  # exactly 10%
    assert dropped(100, 89)
    assert dropped(9, 8)  # 11%
    assert not dropped(10, 9)
    assert not dropped(50, 60)


@pytest.mark.parametrize(
    ("agent", "bot"),
    [("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "googlebot"),
     ("Mozilla/5.0 (compatible; bingbot/2.0)", "bingbot"),
     ("Mozilla/5.0; compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot", "oai-searchbot"),
     ("Mozilla/5.0; compatible; ChatGPT-User/1.0", "chatgpt-user"),
     ("Mozilla/5.0; compatible; GPTBot/1.2", "gptbot"),
     ("Mozilla/5.0 (compatible; PerplexityBot/1.0)", "perplexitybot"),
     ("Mozilla/5.0 (compatible; ClaudeBot/1.0)", "claudebot"),
     ("Mozilla/5.0 (Windows NT 10.0) Chrome/131", None)],
)  # fmt: skip
def test_bot_of(agent: str, bot: str | None) -> None:
    assert bot_of(agent) == bot


def test_ranges_and_verification() -> None:
    nets = parse_ranges({"prefixes": [{"ipv4Prefix": "66.249.64.0/27"},
                                      {"ipv6Prefix": "2001:4860:4801:10::/64"},
                                      {"ipv4Prefix": "not a net"}, "x"]})  # fmt: skip
    assert len(nets) == 2
    assert parse_ranges([]) == [] and parse_ranges({"prefixes": 3}) == []
    ranges = {"googlebot": nets, "claudebot": None}
    assert verified("googlebot", "66.249.64.5", ranges) == "yes"
    assert verified("googlebot", "2001:4860:4801:10::1", ranges) == "yes"
    assert verified("googlebot", "203.0.113.9", ranges) == "no"
    assert verified("googlebot", "", ranges) == "no"
    assert verified("claudebot", "203.0.113.9", ranges) == "unknown"
    assert verified("bingbot", "203.0.113.9", ranges) == "unknown"


def line(agent: str, uri: str = "/rules/a?id=7", ts: float = TS, status: Any = 200,
         host: str = "pipridge.example", ip: str = "66.249.64.5") -> str:  # fmt: skip
    return json.dumps({"level": "info", "ts": ts, "logger": "http.log.access",
                       "request": {"remote_ip": "10.0.0.1", "client_ip": ip, "host": host,
                                   "uri": uri, "headers": {"User-Agent": [agent]}},
                       "status": status})  # fmt: skip


def test_read_hit() -> None:
    hit = read_hit(line("Googlebot/2.1"), "pipridge.example")
    assert hit is not None
    assert (hit.day, hit.bot, hit.ip, hit.path, hit.status) == (
        date(2026, 12, 17), "googlebot", "66.249.64.5", "/rules/a", 200,
    )  # fmt: skip
    assert read_hit(line("Chrome/131"), None) is None
    assert read_hit(line("Googlebot/2.1", host="other.example"), "pipridge.example") is None
    assert read_hit("not json", None) is None
    assert read_hit("[1]", None) is None
    assert read_hit(json.dumps({"ts": "x", "request": {}}), None) is None
    odd = read_hit(line("bingbot", uri="", status="200"), None)
    assert odd is not None and (odd.path, odd.status) == ("/", 0)


def test_day_of_ts_cuts_the_fraction() -> None:
    assert day_of_ts(TS) == date(2026, 12, 17)
    assert day_of_ts(1_797_465_599.999) == date(2026, 12, 16)


def test_count_hits_reads_plain_and_gzipped_files(tmp_path: Path) -> None:
    plain = tmp_path / "access.log"
    plain.write_text("\n".join([line("Googlebot/2.1"), line("Googlebot/2.1"),
                                line("Googlebot/2.1", ip="203.0.113.9"),
                                line("Chrome/131"), "garbage",
                                line("Googlebot/2.1", ts=TS + 86_400)]) + "\n")  # fmt: skip
    rolled = tmp_path / "access-1.log.gz"
    with gzip.open(rolled, "wt") as f:
        f.write(line("bingbot/2.0", uri="/", status=503) + "\n")
    ranges = {"googlebot": parse_ranges({"prefixes": [{"ipv4Prefix": "66.249.64.0/27"}]})}
    got = count_hits([str(plain), str(rolled)], [date(2026, 12, 17)], "pipridge.example", ranges)
    assert dict(got) == {
        (date(2026, 12, 17), "googlebot", "yes", "/rules/a", 200): 2,
        (date(2026, 12, 17), "googlebot", "no", "/rules/a", 200): 1,
        (date(2026, 12, 17), "bingbot", "unknown", "/", 503): 1,
    }


def test_config_index_settings() -> None:
    c = SeoConfig.from_env({"DATABASE_URL": "x"})
    assert (c.index_max_daily, c.index_budget_ms, c.access_log) == (1_500, 600_000, None)
    c = SeoConfig.from_env({"DATABASE_URL": "x", "SEO_INDEX_MAX_DAILY": "200",
                            "SEO_ACCESS_LOG": " /var/log/caddy/access*.log "})  # fmt: skip
    assert (c.index_max_daily, c.access_log) == (200, "/var/log/caddy/access*.log")
    with pytest.raises(ValueError):
        SeoConfig.from_env({"DATABASE_URL": "x", "SEO_INDEX_BUDGET_SECONDS": "900"})
