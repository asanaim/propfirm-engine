"""Sale readiness evidence scripts (D-15.20): the runtime licence inventory
(scripts/licences.py) and the full-history secret scan
(scripts/history_secrets.py)."""

import importlib.util
import json
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


licences = load("licences")
history = load("history_secrets")


@pytest.mark.parametrize(
    ("expression", "ok"),
    [
        ("MIT", True),
        ("MIT-0", True),
        ("Apache-2.0 OR BSD-3-Clause", True),
        ("LGPL-2.1-only", False),
        ("MPL-2.0", False),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("GPL-3.0-only", False),
        ("AGPL-3.0-or-later", False),
        ("SSPL-1.0", False),
        ("MIT OR GPL-2.0-only", False),  # conservative: every alternative must be accepted
        ("UNKNOWN", False),
        ("", False),
    ],
)
def test_acceptable(expression: str, ok: bool) -> None:
    assert licences.acceptable(expression) is ok


def test_no_copyleft_is_accepted() -> None:
    for name in licences.ACCEPTED:
        assert not name.startswith(("GPL", "AGPL", "LGPL", "MPL", "SSPL", "EUPL", "OSL")), name
        assert licences.ACCEPTED[name].strip(), f"{name} needs a reason"


def fake_meta(**fields: str | list[str]) -> Message:
    meta = Message()
    for key, value in fields.items():
        for item in value if isinstance(value, list) else [value]:
            meta[key.replace("_", "-")] = item
    return meta


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"License_Expression": "MIT", "License": "BSD"}, ("MIT", "License-Expression")),
        (
            {"Classifier": ["License :: OSI Approved :: BSD License",
                            "Programming Language :: Python"]},
            ("BSD", "classifier"),
        ),
        (
            {"Classifier": "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)"},
            ("MPL-2.0", "classifier"),
        ),
        ({"License": "Apache-2.0\nlong text follows"}, ("Apache-2.0", "License field")),
        ({}, ("UNKNOWN", "License field")),
    ],
)  # fmt: skip
def test_licence_of_reads_metadata_in_order(
    monkeypatch: pytest.MonkeyPatch,
    fields: dict[str, str | list[str]],
    expected: tuple[str, str],
) -> None:
    monkeypatch.setattr(licences.metadata, "metadata", lambda _name: fake_meta(**fields))
    assert licences.licence_of("anything") == expected


HASHED = "hashed_secret"  # the scanner's field name  # pragma: allowlist secret


def write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data))
    return path


def test_history_accepts_baseline_and_reviewed_hashes(tmp_path: Path) -> None:
    baseline = write(
        tmp_path / "baseline",
        # a finding reviewed as not secret (only those count; audit pass 4, D08)
        {"results": {"a.py": [{"type": "Secret Keyword", HASHED: "h1", "is_secret": False}]}},
    )
    reviewed = write(tmp_path / "reviewed", {"accepted": [{HASHED: "h2", "reason": "test vector"}]})
    current, past = history.accepted(baseline, reviewed)
    assert current == {("Secret Keyword", "h1")}
    assert past == {"h2"}
    assert history.accepted(baseline, tmp_path / "missing") == (current, set())


def test_history_refuses_a_value_without_a_reason(tmp_path: Path) -> None:
    baseline = write(tmp_path / "baseline", {"results": {}})
    reviewed = write(tmp_path / "reviewed", {"accepted": [{"hashed_secret": "h", "reason": " "}]})
    with pytest.raises(SystemExit, match="needs a reason"):
        history.accepted(baseline, reviewed)


def test_reviewed_history_values_each_have_a_reason() -> None:
    data = json.loads((ROOT / "security" / "history-accepted.json").read_text())
    assert data["accepted"]
    for item in data["accepted"]:
        assert len(item["hashed_secret"]) == 40
        assert item["reason"].strip()


def test_the_data_room_index_counts_and_paths_hold() -> None:
    """docs/data-room.md (D-15.31): 26 items, the stated counts match the
    rows, and every repository path it names exists."""
    import re
    from collections import Counter

    text = (ROOT / "docs" / "data-room.md").read_text("utf-8")
    rows = re.findall(r"^\| (\d+) \| [^|]+ \| (Done|Partial|Open)", text, re.MULTILINE)
    assert [int(n) for n, _ in rows] == list(range(1, 27))
    counted = Counter(state for _, state in rows)
    stated = re.search(r"\*\*(\d+) done, (\d+) partial, (\d+) open\*\*", text)
    assert stated is not None
    assert (counted["Done"], counted["Partial"], counted["Open"]) == tuple(
        int(g) for g in stated.groups()
    )
    folders = "docs|deploy|scripts|config|security|brand|portal|backoffice"
    named = set(re.findall(rf"`((?:{folders})/[^`*<> ]+)`", text))
    named |= {p for p in ("LICENSE", "OWNERSHIP.md", "CLAUDE.md", "README.md") if f"`{p}`" in text}
    missing = [
        p for p in sorted(named) if not (ROOT / p).exists() and not (ROOT / p.rstrip("/")).exists()
    ]
    assert missing == []
