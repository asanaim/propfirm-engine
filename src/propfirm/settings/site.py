"""The public website's text (rules AC07 and AC08, decided 8 Nov 2026).

Each section of the home page has fixed fields and, where the section has
them, a list of items (the "How it works" steps). A change is a settings
proposal approved by a second person (rule AC00); the site then shows the
latest approved text of each section, and its own wording where none is.

AC08: a figure about the firm's products (a profit split, a price, an
account size, a loss limit, a payout term) is never typed: the text names
it with a token, such as {max_split}, and the token is filled from the
products and policy in force when the page is read. Text that types a
money amount or a percentage is refused.

AC07 (11 Dec 2026, D-15.38): the home page's questions and answers are a
section too, up to twenty, each answer up to a thousand characters.

AC07 (11 Dec 2026, D-15.40): the About page and the payouts page
(`/about`, `/how-payouts-work`) are two more sections, each a heading, a
lead and up to ten items. Their own words are here (`BUILT_IN`), with
figures as tokens, so the site, the text written for search engines, the
editor's starting form and the translators all read one copy, and the
figures are filled the same way as in approved text.

AC17 (8 Nov 2026): the maintenance page and the registration closed page
are two more sections, each with a title, a message and an optional image
(a path on the site: the site's content security policy loads images only
from itself). Whether either is shown is the
site mode, a separate setting with the same two-person approval: in
maintenance the firm takes no registrations and sells no challenges;
trading, payouts and sign in carry on, so no trader is ever kept from
managing an open position.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from propfirm.policy import Policy, PolicyError, percent_text

SITE_SECTION = "site_section"
SITE_MODE = "site_mode"


@dataclass(frozen=True, slots=True)
class Shape:
    fields: Mapping[str, int]  # field -> its longest text
    items: Mapping[str, int] = field(default_factory=dict)  # item field -> longest
    max_items: int = 0
    optional: frozenset[str] = frozenset()  # fields that may be left empty
    images: frozenset[str] = frozenset()  # fields holding an image address
    figures: frozenset[str] = frozenset()  # item fields where a typed figure is the point
    private: frozenset[str] = frozenset()  # item fields kept off the public site
    item_optional: frozenset[str] = frozenset()  # item fields that may be left empty
    # item fields whose value must match a pattern (a page path, a robots value)
    patterns: Mapping[str, re.Pattern[str]] = field(default_factory=dict)
    # fields whose value must match a pattern (an email address)
    field_patterns: Mapping[str, re.Pattern[str]] = field(default_factory=dict)
    # fields of plain facts (a name, an address), not checked for typed figures
    literal: frozenset[str] = frozenset()


# a public page of the portal (review D10)
PUBLIC_PATH = re.compile(
    r"^/(shop|about|how-payouts-work|proof|tools(/(symbols|reset|simulator))?"
    r"|legal/[a-z0-9][a-z0-9-]{0,39})?$"
)
ROBOTS = re.compile(r"^(index|noindex)$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
# an outside page (the status page, D-15.103): https, a host, a plain path
HTTPS_URL = re.compile(r"^https://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(/[A-Za-z0-9._~/-]*)?$")

SECTIONS: dict[str, Shape] = {
    "hero": Shape({"title_line_1": 80, "title_line_2": 80, "lead": 300, "button": 40}),
    "challenges": Shape({"heading": 80}),
    "how": Shape({"heading": 80, "footnote": 300}, {"title": 60, "text": 200}, 6),
    # rule AC07 (11 Dec 2026, D-15.38): the questions traders ask, on the
    # home page; each answer's figures are tokens (AC08). No items: the
    # site's own questions are shown.
    "faq": Shape({"heading": 80}, {"question": 150, "answer": 1000}, 20),
    # rule AC07 (11 Dec 2026, D-15.40): the About page and the payouts page,
    # each a heading, a lead and its items; figures are tokens (AC08). Until
    # text is approved the site shows its own words (`BUILT_IN`).
    "about": Shape({"heading": 80, "lead": 600}, {"title": 80, "text": 1000}, 10),
    "payouts": Shape({"heading": 80, "lead": 600}, {"title": 80, "text": 1000}, 10),
    # rule AC15 (10 Nov 2026): identity checks run at the provider (document
    # and selfie); staff edit only the words traders see at each state
    "kyc": Shape(
        {
            "required_title": 60,
            "required_text": 400,
            "pending_title": 60,
            "pending_text": 400,
            "declined_text": 300,
        }
    ),
    # rule AC09 (10 Nov 2026; D-15.6): a figure is either live, a token such
    # as {traders} counted from the records when the page is read (the
    # records are its evidence), or typed, and then only with its evidence
    # on file (what record backs it, where it is kept): shown to staff and
    # approvers, never on the public site. No items: the strip is not shown.
    "stats": Shape(
        {"heading": 60},
        {"label": 40, "value": 16, "evidence": 300},
        4,
        figures=frozenset({"value"}),
        private=frozenset({"evidence"}),
        item_optional=frozenset({"evidence"}),
    ),
    # rule AC09 (D-15.6): testimonials a trader wrote and consented to; the
    # editors only choose which (by number) and in what order. The words,
    # name and verified label come from the trader's own record when the
    # page is read; a testimonial whose consent was withdrawn is not shown.
    "testimonials": Shape(
        {"heading": 60},
        {"testimonial": 9},
        6,
        patterns={"testimonial": re.compile(r"^[1-9][0-9]{0,8}$")},
    ),
    # rule AC09 (D-15.6): a partner's logo only with its written permission
    # on file (where the permission is kept, and its date), never public
    "partners": Shape(
        {"heading": 60},
        {"name": 60, "logo": 300, "permission": 300, "permission_date": 10},
        8,
        private=frozenset({"permission", "permission_date"}),
        patterns={
            "logo": re.compile(r"^/[A-Za-z0-9][A-Za-z0-9/._-]*\.(svg|png|jpe?g|webp)$"),
            "permission_date": re.compile(r"^20[0-9]{2}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$"),
        },
    ),
    # rule AC11 and review D10 (12 Nov 2026): the title and description
    # search engines and link previews show. Site wide (empty: built in), and
    # one entry per page that overrides it; an empty field falls back.
    "seo": Shape(
        {"site_title": 60, "description": 160, "image": 300},
        {"path": 60, "title": 60, "description": 160, "robots": 7},
        20,
        optional=frozenset({"site_title", "description", "image"}),
        images=frozenset({"image"}),
        item_optional=frozenset({"title", "description", "robots"}),
        patterns={"path": PUBLIC_PATH, "robots": ROBOTS},
    ),
    # rule AC05, General (14 Nov 2026): the firm's contact details, shown in
    # the public site's footer; empty fields are not shown. status_url
    # (D-15.103): the status page hosted outside the firm's server
    # (UptimeRobot, D-15.97), linked as "System status"
    "contact": Shape(
        {"company_name": 120, "support_email": 120, "address": 300, "status_url": 200},
        optional=frozenset({"company_name", "support_email", "address", "status_url"}),
        field_patterns={"support_email": EMAIL, "status_url": HTTPS_URL},
        literal=frozenset({"company_name", "address"}),
    ),
    "maintenance": Shape(
        {"title": 80, "message": 600, "image": 300},
        optional=frozenset({"image"}),
        images=frozenset({"image"}),
    ),
    "registration_closed": Shape(
        {"title": 80, "message": 600, "image": 300},
        optional=frozenset({"image"}),
        images=frozenset({"image"}),
    ),
}
# an image on the site itself ("/brand/closed.svg")
IMAGE = re.compile(r"^/[A-Za-z0-9][A-Za-z0-9/._-]*\.(svg|png|jpe?g|webp)$")

TOKEN = re.compile(r"\{([a-z_]+)\}")
# a typed figure: a money amount or a percentage written as digits
TYPED_FIGURE = re.compile(
    r"[$€£]\s?\d|\d\s?(%|percent\b|per cent\b|usd\b|dollars?\b)|\d[\d,.]*\s?[kKmM]\b",
    re.IGNORECASE,
)
# live figures (rule AC09, D-15.6): counted from the records when the page is
# read, rounded down (`round_down_figure`)
LIVE_TOKENS = frozenset({"traders", "funded_traders", "payouts_paid", "paid_out", "countries"})
LIVE_FIGURE = re.compile(r"^\{(" + "|".join(sorted(LIVE_TOKENS)) + r")\}$")


@dataclass(frozen=True, slots=True)
class SiteSection:
    section: str
    fields: Mapping[str, str]
    items: tuple[Mapping[str, str], ...] = ()

    def __post_init__(self) -> None:
        shape = SECTIONS.get(self.section)
        if shape is None:
            raise PolicyError(f"section must be one of {sorted(SECTIONS)}")
        if set(self.fields) != set(shape.fields):
            raise PolicyError(f"{self.section}: fields must be {sorted(shape.fields)}")
        texts = []
        for k, v in self.fields.items():
            if k in shape.images:
                check_image(k, v, shape.fields[k])
            elif k in shape.optional and v == "":
                continue
            elif k in shape.field_patterns:
                if not (isinstance(v, str) and len(v) <= shape.fields[k]):
                    raise PolicyError(f"{k}: at most {shape.fields[k]} characters")
                if not shape.field_patterns[k].match(v):
                    raise PolicyError(f"{k}: {v!r} is not a valid address")
            elif k in shape.literal:
                check_plain(k, v, shape.fields[k])
            else:
                texts.append((k, v, shape.fields[k]))
        if len(self.items) > shape.max_items:
            raise PolicyError(f"{self.section}: at most {shape.max_items} items")
        for item in self.items:
            if set(item) != set(shape.items):
                raise PolicyError(f"{self.section}: each item has {sorted(shape.items)}")
            for k, v in item.items():
                if k in shape.patterns:
                    if not (v == "" and k in shape.item_optional) and not (
                        isinstance(v, str) and shape.patterns[k].match(v)
                    ):
                        raise PolicyError(f"{self.section}: {k} {v!r} is not allowed")
                elif k in shape.figures:
                    check_figure(k, v, shape.items[k])
                elif not (k in shape.item_optional and v == ""):
                    texts.append((k, v, shape.items[k]))
            if (
                self.section == "stats"
                and not LIVE_FIGURE.match(item.get("value", ""))
                and not item.get("evidence", "").strip()
            ):
                raise PolicyError(
                    "stats: a typed figure needs its evidence; or use a live figure "
                    f"such as {{traders}} (rule AC09; live: {sorted(LIVE_TOKENS)})"
                )
            if "path" in shape.patterns:
                paths = [i.get("path") for i in self.items]
                if len(set(paths)) != len(paths):
                    raise PolicyError(f"{self.section}: one entry per page")
        for key, text, longest in texts:
            check_text(key, text, longest)


FIGURE = re.compile(r"^[$€£]?[0-9][0-9.,]*\s?(%|[KMB]\+?|\+)?$|^[0-9]+(\.[0-9]+)?/[0-9]+$|^24/7$")


def check_figure(key: str, value: str, longest: int) -> None:
    """A statistic's figure: a live one ("{traders}"), or digits with an
    optional currency sign, K, M or B, plus or percent ("$500M+", "140+",
    "4.8/5"); nothing else."""
    if not isinstance(value, str) or not 1 <= len(value) <= longest:
        raise PolicyError(f"{key}: 1 to {longest} characters")
    if LIVE_FIGURE.match(value):
        return
    if not FIGURE.match(value):
        raise PolicyError(f"{key}: a figure such as $500M+, 140+, 98% or 4.8/5")


def check_image(key: str, address: str, longest: int) -> None:
    """An image field: empty, or the path of an image on the site."""
    if not isinstance(address, str) or len(address) > longest:
        raise PolicyError(f"{key}: at most {longest} characters")
    if address and (".." in address or not IMAGE.match(address)):
        raise PolicyError(
            f"{key}: the path of an svg, png, jpg or webp image on the site, such as /brand/a.svg"
        )


@dataclass(frozen=True, slots=True)
class SiteMode:
    """Whether the maintenance page is up and registration is open (AC17)."""

    maintenance: bool = False
    registration_open: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.maintenance, bool) or not isinstance(self.registration_open, bool):
            raise PolicyError("maintenance and registration_open are true or false")

    @property
    def registering(self) -> bool:
        """Whether a new trader may register now."""
        return self.registration_open and not self.maintenance

    @property
    def selling(self) -> bool:
        """Whether challenges are on sale now."""
        return not self.maintenance


def mode_json(m: SiteMode) -> dict[str, Any]:
    return {"maintenance": m.maintenance, "registration_open": m.registration_open}


def mode_from_json(value: Mapping[str, Any]) -> SiteMode:
    return SiteMode(value["maintenance"], value["registration_open"])


def check_plain(key: str, text: str, longest: int) -> None:
    """A plain fact (a name, an address): length and no braces; digits allowed."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= longest:
        raise PolicyError(f"{key}: 1 to {longest} characters")
    if "{" in text or "}" in text:
        raise PolicyError(f"{key}: no braces")


def check_text(key: str, text: str, longest: int) -> None:
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= longest:
        raise PolicyError(f"{key}: 1 to {longest} characters")
    if TYPED_FIGURE.search(TOKEN.sub("", text)):
        raise PolicyError(
            f"{key}: a figure is not typed; use a token such as {{max_split}} (rule AC08)"
        )
    for name in TOKEN.findall(text):
        if name not in TOKENS:
            raise PolicyError(f"{key}: unknown token {{{name}}}; known: {sorted(TOKENS)}")


def _money(cents: int) -> str:
    """Whole dollars when exact, else dollars and cents: "$100,000", "$49.50"."""
    dollars, rest = divmod(cents, 100)
    return f"${dollars:,}" if rest == 0 else f"${dollars:,}.{rest:02d}"


def _percent(text: str | None) -> str:
    return "" if text is None else f"{text}%"


def token_values(policy: Policy) -> dict[str, str]:
    """Each token's value from the products and policy in force.

    `min_price`, `min_size` and `max_size` are catalogue figures (the lowest
    or highest of any product). The first stage figures (`first_target`,
    `first_daily_loss`, `first_max_loss`) all come from one product, named
    by `entry_product`: the cheapest that has an evaluation stage, the first
    listed on a tie, so a figure never mixes products or depends on the
    listing order alone (audit L25)."""
    products = policy.products
    splits = [p.profit_split for p in products]
    prices = [c for p in products for _, c in p.prices_cents]
    sizes = [s for p in products for s, _ in p.prices_cents]
    assessed = [
        (min(c for _, c in p.prices_cents), i, p)
        for i, p in enumerate(products)
        if p.prices_cents and any(r.profit_target is not None for r in p.rule_sets)
    ]
    entry = min(assessed, key=lambda t: (t[0], t[1]))[2] if assessed else None
    first = next(r for r in entry.rule_sets if r.profit_target is not None) if entry else None
    return {
        "max_split": _percent(percent_text(max(splits))) if splits else "",
        "scaled_split": _percent(percent_text(policy.scaling.split_after)),
        "min_price": _money(min(prices)) if prices else "",
        "min_size": _money(min(sizes)) if sizes else "",
        "max_size": _money(max(sizes)) if sizes else "",
        "max_allocation": _money(policy.scaling.max_allocation_cents),
        "first_target": _percent(percent_text(first.profit_target)) if first else "",
        "first_daily_loss": _percent(percent_text(first.daily_loss)) if first else "",
        "first_max_loss": _percent(percent_text(first.max_loss)) if first else "",
        "payout_minimum": _money(policy.payouts.minimum_cents),
        "first_payout_days": str(policy.payouts.first_after_days),
        "payout_interval_days": str(policy.payouts.interval_days),
        "product_count": str(len(products)),
        "entry_product": entry.name if entry else "",
    }


TOKENS = frozenset(
    {
        "max_split",
        "scaled_split",
        "min_price",
        "min_size",
        "max_size",
        "max_allocation",
        "first_target",
        "first_daily_loss",
        "first_max_loss",
        "payout_minimum",
        "first_payout_days",
        "payout_interval_days",
        "product_count",
        "entry_product",
    }
)


def render(text: str, values: Mapping[str, str]) -> str:
    return TOKEN.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def section_json(s: SiteSection) -> dict[str, Any]:
    return {"section": s.section, "fields": dict(s.fields), "items": [dict(i) for i in s.items]}


def section_from_json(value: Mapping[str, Any]) -> SiteSection:
    fields, items = value.get("fields"), value.get("items", [])
    if not isinstance(fields, dict) or not isinstance(items, list):
        raise PolicyError("a section has fields and items")
    section = str(value["section"])
    shape = SECTIONS.get(section)
    if shape is not None:  # an optional field added later reads as empty
        fields = {**{k: "" for k in shape.optional if k not in fields}, **fields}
    return SiteSection(section, dict(fields), tuple(dict(i) for i in items if isinstance(i, dict)))


def _is_text(shape: Shape, key: str, value: str, item: bool) -> bool:
    """Whether a field holds words (not an image, an address, a link, a
    figure or a private record), so may be translated."""
    if item:
        return not (
            key in shape.patterns
            or key in shape.figures
            or key in shape.private
            or (key in shape.item_optional and value == "")
        )
    return not (
        key in shape.images
        or key in shape.field_patterns
        or key in shape.literal
        or (key in shape.optional and value == "")
    )


def section_texts(s: SiteSection) -> list[tuple[str, str]]:
    """The approved words of a section, as (where, text), for translators
    (rule AC18): its text fields and its items' text fields, with their
    tokens as written (the figures are filled after translation)."""
    shape = SECTIONS[s.section]
    found = [(f"{s.section}.{k}", v) for k, v in s.fields.items() if _is_text(shape, k, v, False)]
    for n, item in enumerate(s.items, 1):
        found += [
            (f"{s.section}.{n}.{k}", v) for k, v in item.items() if _is_text(shape, k, v, True)
        ]
    return [(where, text) for where, text in found if text.strip()]


def rendered(
    s: SiteSection, values: Mapping[str, str], translate: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """A section as the public site shows it: tokens filled, private fields
    (evidence, permissions) left out. A live figure with nothing to count
    yet (empty) drops its item rather than show a zero or a token. With
    `translate` (English text -> approved translation, rule AC18) each text
    field is shown translated when its exact approved English has one; the
    tokens are filled after, so figures still come from the products."""
    shape = SECTIONS[s.section]
    words = translate or {}

    def shown_text(key: str, value: str, item: bool) -> str:
        if _is_text(shape, key, value, item):
            value = words.get(value, value)
        return render(value, values)

    items = []
    for i in s.items:
        shown = {k: shown_text(k, v, True) for k, v in i.items() if k not in shape.private}
        if any(k in shape.figures and (v == "" or TOKEN.search(v)) for k, v in shown.items()):
            continue
        items.append(shown)
    return {"fields": {k: shown_text(k, v, False) for k, v in s.fields.items()}, "items": items}


def round_down_figure(n: int) -> str:
    """A live count as the site shows it, never more than the records hold:
    exact below 100; above, rounded down to two significant digits with a
    plus (1,234 -> "1,200+", 99 -> "99", 100 -> "100+"). Zero is empty: a
    strip does not show nothing."""
    if n <= 0:
        return ""
    if n < 100:
        return str(n)
    step = 10 ** (len(str(n)) - 2)
    return f"{n // step * step:,}+"


def round_down_money(cents: int) -> str:
    """A live amount in whole dollars, rounded down like `round_down_figure`
    ($12,345.67 -> "$12,000+")."""
    figure = round_down_figure(cents // 100)
    return "" if figure == "" else f"${figure}"


# The site's own words for the About and payouts pages (AC07, D-15.40),
# shown until text is approved. They pass the same checks as approved text:
# every figure is a token, filled from the policy in force when read. They
# claim only what the engine enforces whatever the switches: identity checked
# before a funded account opens (AC15, AC16), staff checking every payout
# before it is sent, two people on every change of rules, prices or website
# (AC00, locked on by AC16), accounts keeping the rules they were bought
# under and notice before a trading condition changes (AC03), and USDT as
# the only payout destination stored today (D-14.25).
BUILT_IN: dict[str, SiteSection] = {
    "about": SiteSection(
        "about",
        {
            "heading": "About us",
            "lead": "We are a proprietary trading firm. We give traders a way to prove their "
            "skill on a simulated account and to be paid a share of the profit they make, "
            "without risking their own money beyond the challenge fee.",
        },
        (
            {
                "title": "What we do",
                "text": "You choose a challenge and trade it on a simulated account at real "
                "market prices. Pass the evaluation and you trade a funded account, also "
                "simulated, and are paid a share of its profit.",
            },
            {
                "title": "Rules you can read first",
                "text": "Every challenge shows its profit target and loss limits before you "
                "buy, and an account keeps the rules it was bought under. We announce a "
                "change to trading conditions before it applies.",
            },
            {
                "title": "Two people on every change",
                "text": "Every change to our rules, prices and website is proposed by one of "
                "our staff and approved by a second, never by one person alone.",
            },
            {
                "title": "Your identity",
                "text": "Before a funded account opens, we check your identity with our "
                "verification provider: a photo ID and a selfie.",
            },
        ),
    ),
    "payouts": SiteSection(
        "payouts",
        {
            "heading": "How payouts work",
            "lead": "On a funded account you are paid a share of the profit you make: "
            "{max_split} to start, and up to {scaled_split} once your account is scaled up. "
            "Each challenge shows its own split before you buy.",
        },
        (
            {
                "title": "When you can request one",
                "text": "Your first payout can be requested {first_payout_days} days after "
                "your first trade on the funded account. After that you can request one "
                "every {payout_interval_days} days.",
            },
            {
                "title": "How much",
                "text": "A payout is your share of the profit made since your last payout, "
                "and it must come to at least {payout_minimum}.",
            },
            {
                "title": "What else is checked",
                "text": "Your Payouts page shows whether you can request a payout now and, if "
                "not, which condition is still open, such as the trading days your account "
                "needs.",
            },
            {
                "title": "Who checks it",
                "text": "Our staff check every payout request before it is sent.",
            },
            {
                "title": "How it is sent",
                "text": "It is sent in USDT to the payout wallet you add on your Payouts page.",
            },
            {
                "title": "If a payout is held",
                "text": "A payout can be held for review. Your Payouts page shows where each "
                "request stands.",
            },
        ),
    ),
}


def with_built_in(sections: Mapping[str, SiteSection]) -> dict[str, SiteSection]:
    """The approved sections, with the site's own words for a page section
    (`BUILT_IN`) that has no approved text yet."""
    return {**BUILT_IN, **sections}
