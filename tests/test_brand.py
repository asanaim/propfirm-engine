"""Rule AC30: brand customisation by tokens, never raw CSS."""

import pytest

from propfirm.policy import PolicyError
from propfirm.settings.brand import (
    DEFAULT,
    FONTS,
    Brand,
    brand_from_json,
    brand_json,
    contrast,
    contrast_pairs,
    derived,
    mix,
    public_view,
)
from propfirm.settings.overlay import from_json, to_json

NAVY = Brand(
    "acme", "#1b2a4a", "#e0a020", "#fbfaf7", "manrope", "/brand/acme.svg", "/brand/acme-dark.svg"
)


def test_contrast_follows_wcag() -> None:
    assert round(contrast("#000000", "#ffffff"), 2) == 21.0
    assert contrast("#777777", "#777777") == 1.0
    assert round(contrast("#767676", "#ffffff"), 2) == 4.54  # the known AA grey


def test_shades_are_derived_with_named_rounding() -> None:
    assert mix("#000000", "#ffffff", 50) == "#808080"  # 127.5 rounds half up
    assert mix("#102030", "#102030", 37) == "#102030"
    with pytest.raises(ValueError):
        mix("#000000", "#ffffff", 101)
    d = derived(NAVY)
    assert set(d) == {"ink", "ink-hover", "ink-deep", "pip", "pip-hover", "paper"}
    assert d["ink-deep"] == mix(NAVY.ink, "#000000", 55)


def test_every_text_keeps_aa_contrast_in_both_themes() -> None:
    assert all(contrast(t, b) >= 4.5 for _, t, b in contrast_pairs(DEFAULT))
    assert all(contrast(t, b) >= 4.5 for _, t, b in contrast_pairs(NAVY))
    with pytest.raises(PolicyError, match="ink text on paper"):
        Brand("x", "#9aa0a6", "#e0a020", "#fbfaf7", "inter", "/brand/x.svg", "/brand/y.svg")
    with pytest.raises(PolicyError, match="button text on pip"):
        Brand("x", "#1b2a4a", "#3a3a8a", "#fbfaf7", "inter", "/brand/x.svg", "/brand/y.svg")
    with pytest.raises(PolicyError, match="secondary text on paper"):
        Brand("x", "#0b1020", "#e0a020", "#c8c8c8", "inter", "/brand/x.svg", "/brand/y.svg")


@pytest.mark.parametrize(
    "change",
    [
        {"name": ""},
        {"name": " acme"},
        {"name": "x" * 41},
        {"ink": "#1B2A4A"},
        {"pip": "red"},
        {"font": "comic-sans"},
        {"logo": ""},
        {"logo": "https://evil.example/logo.svg"},
        {"logo_on_dark": "/brand/../secrets.svg"},
    ],
)
def test_a_brand_is_checked(change: dict[str, str]) -> None:
    with pytest.raises(PolicyError):
        Brand(**(brand_json(NAVY) | change))


def test_the_portal_sees_tokens_only_for_a_brand_of_its_own() -> None:
    built_in = public_view(None)
    assert built_in["tokens"] is None and built_in["name"] == "pipridge"
    assert built_in["font_family"] == "Inter Variable"
    assert public_view(DEFAULT)["tokens"] is None  # the built-in look, exactly
    own = public_view(NAVY)
    assert own["tokens"] == derived(NAVY) and own["font_family"] == FONTS["manrope"]


def test_a_brand_keeps_its_form() -> None:
    assert brand_from_json(brand_json(NAVY)) == NAVY
    assert from_json(*to_json(NAVY)) == NAVY
    with pytest.raises(PolicyError):
        brand_from_json(brand_json(NAVY) | {"css": "body{}"})  # no raw CSS


def test_page_titles_name_the_brand_in_force() -> None:
    from propfirm.seo import head_html, meta

    m = meta("/shop", None, [], {}, "Acme Funded")
    assert m.title == "Challenges and prices | Acme Funded"
    assert "Each Acme Funded challenge" in m.description
    assert meta("/legal/terms", None, ["terms"], {"terms": "Terms"}, "Acme").title == "Terms | Acme"
    assert 'og:site_name" content="Acme"' in head_html(
        "/", meta("/", None, [], {}), "https://x", "Acme"
    )
    assert meta("/shop", None, [], {}).title.endswith("| pipridge")  # unchanged without one
