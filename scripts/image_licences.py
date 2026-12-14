"""Licences of the packages inside container images (D-15.94; sale readiness
H1, item 3): reads Syft JSON reports (`syft <image> -o json`) and writes, per
image, every package with its version, type and licences, after a count of
packages per licence. Unknown licences are counted as "not stated".

Usage: python scripts/image_licences.py report1.json [report2.json ...]
"""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

NOT_STATED = "not stated"


def licences_of(package: dict[str, Any]) -> list[str]:
    """The licence names Syft found for one package, in order, once each."""
    found: list[str] = []
    for entry in package.get("licenses") or []:
        name = (
            entry.get("spdxExpression") or entry.get("value") if isinstance(entry, dict) else entry
        )
        if isinstance(name, str) and name.strip() and name.strip() not in found:
            found.append(name.strip())
    return found or [NOT_STATED]


def image_name(report: dict[str, Any]) -> str:
    target = (report.get("source") or {}).get("metadata") or {}
    return str(target.get("userInput") or (report.get("source") or {}).get("name") or "image")


def summary(report: dict[str, Any]) -> list[str]:
    """One image's section in Markdown."""
    packages = sorted(
        report.get("artifacts") or [], key=lambda p: (str(p.get("name")), str(p.get("version")))
    )
    counts: Counter[str] = Counter()
    for p in packages:
        counts.update(licences_of(p))
    lines = [f"## {image_name(report)}", "", f"{len(packages)} packages.", ""]
    lines += ["| Licence | Packages |", "| --- | --- |"]
    lines += [
        f"| {name} | {n} |" for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    lines += ["", "| Package | Version | Type | Licences |", "| --- | --- | --- | --- |"]
    lines += [
        f"| {p.get('name')} | {p.get('version')} | {p.get('type')} | {', '.join(licences_of(p))} |"
        for p in packages
    ]
    return [*lines, ""]


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__, file=sys.stderr)
        return 2
    out = ["# Licences inside the container images", ""]
    for path in paths:
        out += summary(json.loads(Path(path).read_text()))
    sys.stdout.write("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
