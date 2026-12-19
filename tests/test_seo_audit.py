"""SEO engine M2 audit rules (D-15.152): reading a page without scripts,
robots.txt, each page rule, duplicates and site structure; no services."""

import pytest

from propfirm.seo_engine.audit import (
    Fetched,
    Finding,
    duplicates,
    internal_links,
    page_findings,
    robots_findings,
    structure,
)
from propfirm.seo_engine.htmlread import read_page
from propfirm.seo_engine.schedule import Schedule

SITE = "https://p.example"
TEXT = "Pass the evaluation, then trade a funded account. " * 4


def html(
    title: str = "Challenges and prices for the evaluation | pipridge",
    description: str = (
        "Each pipridge challenge with its sizes, prices, profit targets and loss limits."
    ),
    canonical: str | None = "https://p.example/shop",
    robots: str = "index",
    h1s: int = 1,
    body: str = TEXT,
    extra: str = "",
) -> str:
    head = f"<title>{title}</title>" if title else ""
    head += f'<meta name="description" content="{description}">' if description else ""
    head += f'<meta name="robots" content="{robots}">'
    head += f'<link rel="canonical" href="{canonical}">' if canonical else ""
    h = "".join(f"<h1>Head {i}</h1>" for i in range(h1s))
    return (
        f"<html><head>{head}<script>var x = 'not text';</script></head>"
        f"<body>{h}<main class='prerendered'><p>{body}</p>{extra}</main></body></html>"
    )


def rules(found: list[Finding]) -> dict[str, str]:
    return {f.rule: f.severity for f in found}


def check(body: str, url: str = f"{SITE}/shop", kind: str = "product", status: int = 200,
          header: str = "") -> dict[str, str]:  # fmt: skip
    read = read_page(body) if status == 200 else None
    return rules(page_findings(Fetched(url, status, body, header), read, kind, SITE))


def test_reader_sees_what_a_crawler_sees_without_scripts() -> None:
    r = read_page(
        html(extra='<a href="/tools">T</a><a href="mailto:x@y">m</a>'
             '<script type="application/ld+json">{"@type": "Organization"}</script>')
    )  # fmt: skip
    assert r.title == "Challenges and prices for the evaluation | pipridge"
    assert r.canonical == "https://p.example/shop" and r.robots == "index" and r.h1 == 1
    assert "not text" not in r.text and "Organization" not in r.text and "Head 0" in r.text
    assert r.links == ["/tools", "mailto:x@y"] and r.json_ld == ['{"@type": "Organization"}']


def test_a_good_page_has_no_findings() -> None:
    assert check(html()) == {}


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        (html(robots="noindex, follow"), {"noindex": "high"}),
        (html(canonical=None), {"canonical_missing": "low"}),
        (html(canonical="https://evil.example/shop"), {"canonical_off_site": "critical"}),
        (html(canonical="/"), {"canonical_elsewhere": "medium"}),
        (html(title=""), {"title_missing": "high"}),
        (html(title="Shop"), {"title_length": "low"}),
        (html(description=""), {"description_missing": "medium"}),
        (html(description="Short"), {"description_length": "low"}),
        (html(h1s=0), {"h1_missing": "medium"}),
        (html(h1s=2), {"h1_multiple": "low"}),
        (html(body="Loading"), {"no_text_without_scripts": "high"}),
        (html(extra='<script type="application/ld+json">{bad</script>'),
         {"structured_data_invalid": "medium"}),
    ],
)  # fmt: skip
def test_each_page_rule(page: str, expected: dict[str, str]) -> None:
    assert check(page) == expected


def test_status_and_header_rules() -> None:
    assert check("", status=404) == {"http_error": "critical"}  # a product page
    assert check("", url=f"{SITE}/legal/terms", kind="legal", status=500) == {"http_error": "high"}
    assert check("", status=0) == {"http_error": "critical"}
    assert check("", status=301) == {"redirect": "medium"}
    assert check(html(), header="noindex") == {"noindex": "high"}
    home = html(canonical=f"{SITE}/", robots="noindex")
    assert check(home, url=f"{SITE}/", kind="home") == {"noindex": "critical"}


def test_robots() -> None:
    assert robots_findings(SITE, 200, "User-agent: *\nDisallow: /api/\n")[0] == []
    assert robots_findings(SITE, 404, "")[0] == []  # no robots.txt: everything allowed
    found, parser = robots_findings(SITE, 200, "User-agent: OAI-SearchBot\nDisallow: /\n")
    assert rules(found) == {"robots_blocks_crawler": "critical"}
    assert found[0].detail == "OAI-SearchBot"
    assert parser.can_fetch("Googlebot", f"{SITE}/shop")
    found, parser = robots_findings(SITE, 503, "")
    assert rules(found) == {"robots_error": "critical"}
    assert not parser.can_fetch("Googlebot", f"{SITE}/shop")
    blocked = robots_findings(SITE, 200, "User-agent: *\nDisallow: /\n")[0][0].detail
    assert blocked == "Googlebot, Bingbot, OAI-SearchBot, PerplexityBot, ClaudeBot"


def test_duplicates() -> None:
    other = html(title="Other page title for the site here", description="x" * 60)
    a, b, c = read_page(html()), read_page(html()), read_page(other)
    found = duplicates({"u1": a, "u2": b, "u3": c})
    assert sorted((f.url, f.rule) for f in found) == [
        ("u1", "description_duplicate"), ("u1", "title_duplicate"),
        ("u2", "description_duplicate"), ("u2", "title_duplicate"),
    ]  # fmt: skip
    assert "u2" in next(f.detail for f in found if f.url == "u1")


def test_internal_links() -> None:
    read = read_page(
        '<a href="/shop#x">a</a><a href="https://p.example/shop">b</a><a href="tools">c</a>'
        '<a href="https://evil.example/">d</a><a href="#top">e</a><a href="tel:1">f</a>'
    )
    assert internal_links(f"{SITE}/legal/", read, "https", "p.example") == [
        f"{SITE}/shop", f"{SITE}/legal/tools"
    ]  # fmt: skip


def test_structure_orphans_and_depth() -> None:
    home, a, b, c, d, e, o = (f"{SITE}/{x}" for x in ("", "a", "b", "c", "d", "e", "o"))
    links = {home: [a], a: [b], b: [c], c: [d], d: [e], o: [home]}
    found = structure(home, [home, a, b, c, d, e, o], links)
    assert {(f.url, f.rule) for f in found} == {(o, "orphan"), (d, "deep_page"), (e, "deep_page")}
    assert next(f.detail for f in found if f.url == d) == "4 clicks"
    unreached = structure(home, [home, a, b], {a: [b], b: [a]})
    assert {(f.url, f.rule, f.detail) for f in unreached} == {
        (a, "deep_page", "not reached from home"), (b, "deep_page", "not reached from home")
    }  # fmt: skip


def test_every_15_minutes() -> None:
    s = Schedule("every", every=15)
    t = 1_797_487_200_000  # 06:00Z
    assert s.slot_start(t + 14 * 60_000 + 999) == t
    assert s.slot_start(t + 15 * 60_000) == t + 15 * 60_000
    assert s.key("watch", t + 16 * 60_000) == "watch:2026-12-17T06:15Z"
    for bad in (0, 7, 61):
        with pytest.raises(ValueError):
            Schedule("every", every=bad)
