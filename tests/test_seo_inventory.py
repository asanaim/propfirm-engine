"""SEO engine M1 inventory (D-15.144): page types, sitemap reading, page
hashing and the site address; no services needed."""

import pytest

from propfirm.seo_engine.config import SeoConfig, site_url
from propfirm.seo_engine.inventory import (
    content_hash,
    page_type,
    parse_sitemap,
    same_site,
    title_of,
)


@pytest.mark.parametrize(
    ("path", "kind"),
    [("/", "home"), ("/shop", "product"), ("/how-payouts-work", "rule"), ("/proof", "trust"),
     ("/about", "about"), ("/tools", "tool"), ("/tools/reset", "tool"), ("/toolsy", "other"),
     ("/legal/terms", "legal"), ("/legal", "other"), ("/rules/news", "rule"),
     ("/accounts", "other")],
)  # fmt: skip
def test_page_type(path: str, kind: str) -> None:
    assert page_type(path) == kind


def test_parse_sitemap_unescapes_and_keeps_order() -> None:
    xml = (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://a.example/</loc></url>"
        "<url><loc> https://a.example/legal/t?x=1&amp;y=2 </loc></url></urlset>"
    )
    assert parse_sitemap(xml) == (
        False,
        ["https://a.example/", "https://a.example/legal/t?x=1&y=2"],
    )


def test_parse_sitemap_index_and_no_entity_expansion() -> None:
    index = "<sitemapindex><sitemap><loc>https://a.example/s1.xml</loc></sitemap></sitemapindex>"
    assert parse_sitemap(index) == (True, ["https://a.example/s1.xml"])
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><urlset><url><loc>&a;</loc></url></urlset>'
    assert parse_sitemap(bomb) == (False, ["&a;"])  # left as text, never expanded


def test_same_site() -> None:
    assert same_site("https://a.example/x", "https", "a.example")
    assert not same_site("http://a.example/x", "https", "a.example")
    assert not same_site("https://evil.example/x", "https", "a.example")
    assert not same_site("https://a.example.evil.example/x", "https", "a.example")


def test_title_and_hash_read_what_a_search_engine_reads() -> None:
    page = (
        "<html><head><title> Proof  &amp; records </title><script src='/a1.js'></script></head>"
        '<body><main class="prerendered"><h1>Proof</h1></main></body></html>'
    )
    assert title_of(page) == "Proof & records"
    assert title_of("<html></html>") == ""
    assert title_of("<title>" + "x" * 400 + "</title>") == "x" * 300
    # a new script file name is not a content change
    assert content_hash(page) == content_hash(page.replace("/a1.js", "/b2.js"))
    assert content_hash(page) != content_hash(page.replace("<h1>Proof", "<h1>Proofs"))
    assert content_hash(page) != content_hash(page.replace("Proof  &amp;", "Proof and"))
    # without prerendered text, the whole body counts
    assert content_hash("<p>a</p>") != content_hash("<p>b</p>")


def test_site_url() -> None:
    assert site_url("") is None
    assert site_url(" https://pipridge.example/ ") == "https://pipridge.example"
    for bad in ("pipridge.example", "ftp://x", "https://x/path", "https://u@x", "https://x?a=1"):
        with pytest.raises(ValueError):
            site_url(bad)
    c = SeoConfig.from_env(
        {"DATABASE_URL": "x", "SEO_SITE_URL": "https://p.example", "SEO_CRAWL_DELAY_MS": "0"}
    )
    assert (c.site_url, c.crawl_delay_ms) == ("https://p.example", 0)
    assert SeoConfig.from_env({"DATABASE_URL": "x"}).crawl_delay_ms == 1_000
