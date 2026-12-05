"""The data dictionary (D-15.31) matches the schemas the code creates: a
migration that adds or changes a table fails here until
`scripts/data_dictionary.py --write` is run."""

import asyncio
import importlib.util
import re
from pathlib import Path
from types import ModuleType

import asyncpg
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "data_dictionary", ROOT / "scripts" / "data_dictionary.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dictionary = load()


def test_the_data_dictionary_is_current(database_url: str) -> None:
    generated = asyncio.run(dictionary.generate(database_url))
    assert generated == dictionary.DOC.read_text("utf-8"), (
        "docs/data-dictionary.md is out of date: uv run python scripts/data_dictionary.py --write"
    )


def test_it_documents_every_table_and_leaves_nothing_behind(database_url: str) -> None:
    text = asyncio.run(dictionary.generate(database_url))
    counted = sum(
        int(m.group(1)) for m in re.finditer(r"^\| `[a-z_]+` \| (\d+) \|", text, re.MULTILINE)
    )
    assert counted >= 100  # 118 tables on 6 Dec 2026
    assert text.count("\n### `") == counted
    for schema in dictionary.SCHEMAS:
        assert f"## Schema `{schema}`" in text
    assert not re.search(r"dd_[0-9a-f]{10}", text)  # temporary names never appear

    async def left() -> int:
        conn = await asyncpg.connect(database_url)
        try:
            return int(
                await conn.fetchval("SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'dd\\_%'")
            )
        finally:
            await conn.close()

    assert asyncio.run(left()) == 0
