"""The API reference (D-15.31) matches the application: a route added or
changed fails here until `scripts/api_reference.py --write` is run."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "api_reference", ROOT / "scripts" / "api_reference.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reference = load()


def test_the_api_reference_is_current() -> None:
    for path, text in reference.rendered().items():
        assert path.read_text("utf-8") == text, (
            f"{path.name} is out of date: uv run python scripts/api_reference.py --write"
        )


def test_every_operation_is_listed_once() -> None:
    document = json.loads(reference.SPEC.read_text("utf-8"))
    operations = sum(
        1 for item in document["paths"].values() for method in reference.METHODS if method in item
    )
    rows = [
        line
        for line in reference.INDEX.read_text("utf-8").splitlines()
        if line.split(" ", 2)[1:2]
        and line.split(" ", 2)[1] in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    ]
    assert len(rows) == operations
    assert len(set(rows)) == operations


def test_a_summary_is_the_docstrings_first_sentence() -> None:
    operation = {"description": "Ask for a payout. Then more.\n\nDetail.", "summary": "Payout"}
    assert reference._summary(operation) == "Ask for a payout."
    assert reference._summary({"summary": "Account"}) == "Account"
    assert reference._summary({"description": "a | b"}) == "a \\| b"
