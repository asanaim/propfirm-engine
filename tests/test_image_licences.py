"""Every container image the platform pins is in the licence inventory, with
the same reference (D-15.94); the weekly package report reads Syft's JSON."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from image_licences import NOT_STATED, licences_of, summary  # noqa: E402

INVENTORY = (ROOT / "docs/licences-images.md").read_text()
SOURCES = [
    "compose.yaml",
    "compose.prod.yaml",
    "compose.live.yaml",
    "Dockerfile",
    "web/Dockerfile",
    "deploy/postgres/Dockerfile",
]
REF = re.compile(r"^\s*(?:image:\s*|FROM\s+|COPY\s+--from=)(\S+)", re.MULTILINE)


def pinned() -> set[str]:
    refs: set[str] = set()
    for name in SOURCES:
        path = ROOT / name
        if not path.exists():
            continue
        for ref in REF.findall(path.read_text()):
            if "/" in ref or ":" in ref:  # an image, not a build stage's name
                refs.add(ref.split()[0])
    return refs


def test_every_pinned_image_is_listed_with_its_reference() -> None:
    refs = pinned()
    assert "postgres:18.6-alpine" in refs and any(r.startswith("python:") for r in refs)
    missing = sorted(r for r in refs if f"`{r}`" not in INVENTORY and r not in INVENTORY)
    assert missing == [], f"add these to docs/licences-images.md: {missing}"


def test_the_report_counts_licences_per_image() -> None:
    report = {
        "source": {"metadata": {"userInput": "pipridge-runtime:ci"}},
        "artifacts": [
            {
                "name": "bash",
                "version": "5.2",
                "type": "deb",
                "licenses": [{"value": "GPL-3.0-or-later"}],
            },
            {"name": "zlib", "version": "1.3", "type": "deb", "licenses": [{"value": "Zlib"}]},
            {
                "name": "libc6",
                "version": "2.41",
                "type": "deb",
                "licenses": [
                    {"spdxExpression": "LGPL-2.1-or-later"},
                    {"value": "LGPL-2.1-or-later"},
                ],
            },
            {"name": "blob", "version": "1", "type": "binary", "licenses": []},
        ],
    }
    text = "\n".join(summary(json.loads(json.dumps(report))))
    assert text.startswith("## pipridge-runtime:ci")
    assert "4 packages." in text
    assert "| libc6 | 2.41 | deb | LGPL-2.1-or-later |" in text  # once, not twice
    assert f"| {NOT_STATED} | 1 |" in text
    assert licences_of({"licenses": ["MIT"]}) == ["MIT"]
