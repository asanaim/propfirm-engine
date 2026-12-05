"""The Office manual (D-15.34) keeps up with the Office: every menu page and
settings card in `backoffice/src/places.ts`, and every permission, tier and
desk of the staff model, is in `docs/office-manual.md`. A new page or
permission fails here until the manual describes it."""

import re
from pathlib import Path

from propfirm.staff.model import PERMISSIONS, ROLES, TITLES, Tier

ROOT = Path(__file__).resolve().parents[1]
MANUAL = (ROOT / "docs" / "office-manual.md").read_text("utf-8")
PLACES = (ROOT / "backoffice" / "src" / "places.ts").read_text("utf-8")


def test_every_menu_page_is_described() -> None:
    labels = re.findall(r'\{ group: [^}]*?label: "([^"]+)", path: "/', PLACES)
    assert len(labels) >= 40
    missing = [label for label in labels if f"| {label} |" not in MANUAL]
    assert missing == []


def test_every_settings_card_is_described() -> None:
    titles = re.findall(r'^\s+title: "([^"]+)",\n\s+explains:', PLACES, re.MULTILINE)
    assert len(titles) >= 10
    missing = [t for t in titles if t not in MANUAL.split("### 3.7 Settings cards", 1)[1]]
    assert missing == []


def test_every_permission_is_listed_with_its_tier_and_desk() -> None:
    for name, p in PERMISSIONS.items():
        row = re.search(rf"^\| `{re.escape(name)}` \| T(\d) \| ?([a-z]*) ?\|", MANUAL, re.MULTILINE)
        assert row is not None, name
        assert int(row.group(1)) == int(p.tier), name
        desk = row.group(2) or None
        assert desk == (p.role if p.tier < Tier.ADMIN else None) or (
            desk == "any" and p.role is None
        ), name


def test_every_tier_and_desk_is_named() -> None:
    for tier, title in TITLES.items():
        assert f"| T{int(tier)} | {title} |" in MANUAL
    desks = MANUAL.split("### 2.2 Desks (sections)", 1)[1].split("###", 1)[0]
    for role in ROLES:
        assert role in desks
