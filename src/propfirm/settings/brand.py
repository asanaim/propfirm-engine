"""Brand customisation by tokens (rule AC30, D-15.18).

A buyer changes the public site's name, colours, logo and font through a
handful of tokens, approved by a second admin or owner (rule AC00); never
through raw CSS. Three colours carry the brand, as pipridge's do:

- ink: text, buttons and the dark theme's surfaces (pipridge #0F2B33)
- pip: the accent dot and summit, and the dark theme's buttons (#F2A93B)
- paper: the light theme's background and the text on buttons (#F8F7F3)

The other shades are derived from them here, so the site's two themes keep
working with any choice. A choice is refused when a text and its
background would fall below WCAG 2.2 AA contrast (4.5 to 1), in either
theme. Fonts come from a fixed list of open licence (SIL OFL) fonts the
portal ships and serves itself, so no font is fetched from another site.

With no brand approved, the site keeps its built-in look exactly: the
portal sets no token and its style sheet's own values apply.
"""

import re
from dataclasses import dataclass
from typing import Any

from propfirm.policy import PolicyError
from propfirm.settings.site import check_image

BRAND = "brand"

# token: the family as the portal's style sheet names it (all SIL OFL 1.1,
# served from the portal's own files by the @fontsource-variable packages)
FONTS: dict[str, str] = {
    "inter": "Inter Variable",
    "manrope": "Manrope Variable",
    "dm-sans": "DM Sans Variable",
    "ibm-plex-sans": "IBM Plex Sans Variable",
    "source-sans-3": "Source Sans 3 Variable",
    "nunito-sans": "Nunito Sans Variable",
    "plus-jakarta-sans": "Plus Jakarta Sans Variable",
}

HEX = re.compile(r"^#[0-9a-f]{6}$")
NAME_MAX = 40
LOGO_MAX = 300
AA = 4.5  # WCAG 2.2 AA, normal text

# fixed shades of the style sheet that a brand does not change
WHITE = "#ffffff"
MUTED_LIGHT = "#4b5d63"
MUTED_DARK = "#a7bbc0"


@dataclass(frozen=True, slots=True)
class Brand:
    name: str
    ink: str
    pip: str
    paper: str
    font: str
    logo: str
    logo_on_dark: str

    def __post_init__(self) -> None:
        name = self.name
        if not isinstance(name, str) or not name.strip() or len(name) > NAME_MAX:
            raise PolicyError(f"the name is 1 to {NAME_MAX} characters")
        if name != name.strip():
            raise PolicyError("the name has no leading or trailing spaces")
        for key in ("ink", "pip", "paper"):
            value = getattr(self, key)
            if not isinstance(value, str) or not HEX.match(value):
                raise PolicyError(f"{key}: a colour written #rrggbb in lower case")
        if self.font not in FONTS:
            raise PolicyError(f"the font is one of {', '.join(FONTS)}")
        for key in ("logo", "logo_on_dark"):
            value = getattr(self, key)
            check_image(key, value, LOGO_MAX)
            if not value:
                raise PolicyError(f"{key}: the path of the logo image on the site")
        for what, text, background in contrast_pairs(self):
            ratio = contrast(text, background)
            if ratio < AA:
                raise PolicyError(
                    f"{what}: contrast {ratio:.2f} to 1, below the 4.5 to 1 that WCAG 2.2 AA asks"
                )


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def mix(colour: str, toward: str, percent: int) -> str:
    """`colour` moved `percent` of the way toward `toward`, per channel,
    rounded half up to a whole channel value (named rounding, CLAUDE.md)."""
    if not 0 <= percent <= 100:
        raise ValueError("percent is 0 to 100")
    out = [
        (a * (100 - percent) + b * percent + 50) // 100
        for a, b in zip(_rgb(colour), _rgb(toward), strict=True)
    ]
    return "#" + "".join(f"{c:02x}" for c in out)


def derived(b: Brand) -> dict[str, str]:
    """Every token the portal's style sheet reads, from the three colours."""
    return {
        "ink": b.ink,
        "ink-hover": mix(b.ink, WHITE, 12),  # buttons under the pointer, focus rings
        "ink-deep": mix(b.ink, "#000000", 55),  # the dark theme's background
        "pip": b.pip,
        "pip-hover": mix(b.pip, WHITE, 20),
        "paper": b.paper,
    }


def contrast_pairs(b: Brand) -> list[tuple[str, str, str]]:
    """(what, text colour, background) for every pair the site draws text
    with that the brand decides."""
    d = derived(b)
    return [
        ("ink text on paper", d["ink"], d["paper"]),
        ("ink text on white cards", d["ink"], WHITE),
        ("button text on an ink button under the pointer", d["paper"], d["ink-hover"]),
        ("secondary text on paper", MUTED_LIGHT, d["paper"]),
        ("dark theme: text on the background", d["paper"], d["ink-deep"]),
        ("dark theme: text on cards", d["paper"], d["ink"]),
        ("dark theme: secondary text on cards", MUTED_DARK, d["ink"]),
        ("dark theme: button text on pip", d["ink"], d["pip"]),
        ("dark theme: button text on pip under the pointer", d["ink"], d["pip-hover"]),
        ("dark theme: pip links on the background", d["pip"], d["ink-deep"]),
    ]


def _luminance(colour: str) -> float:
    # WCAG relative luminance; floats are fine here: no money, no price
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _rgb(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(text: str, background: str) -> float:
    """The WCAG contrast ratio of two colours, 1 to 21."""
    hi, lo = sorted((_luminance(text), _luminance(background)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def brand_json(b: Brand) -> dict[str, Any]:
    return {
        "name": b.name,
        "ink": b.ink,
        "pip": b.pip,
        "paper": b.paper,
        "font": b.font,
        "logo": b.logo,
        "logo_on_dark": b.logo_on_dark,
    }


def brand_from_json(value: dict[str, Any]) -> Brand:
    keys = ("name", "ink", "pip", "paper", "font", "logo", "logo_on_dark")
    if set(value) != set(keys):
        raise PolicyError(f"a brand has exactly {', '.join(keys)}")
    return Brand(*(value[k] for k in keys))


# the built-in look (portal.css); defined after the checks it runs
DEFAULT = Brand(
    "pipridge",
    "#0f2b33",
    "#f2a93b",
    "#f8f7f3",
    "inter",
    "/brand/logo.svg",
    "/brand/logo-on-dark.svg",
)


def public_view(b: Brand | None) -> dict[str, Any]:
    """What the portal reads: the brand in force, and the tokens to set
    (None: the built-in look, nothing to set)."""
    shown = b or DEFAULT
    return {
        **brand_json(shown),
        "font_family": FONTS[shown.font],
        "tokens": None if b is None or b == DEFAULT else derived(b),
    }
