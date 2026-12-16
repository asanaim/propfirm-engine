"""D-15.106: every test that reads the documents runs on a documents-only
pull request (.github/workflows/docs.yml)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_docs_workflow_runs_every_test_that_reads_the_documents() -> None:
    workflow = (ROOT / ".github/workflows/docs.yml").read_text("utf-8")
    listed = set(re.findall(r"tests/(test_[a-z0-9_]+\.py)", workflow))
    readers = {
        p.name
        for p in (ROOT / "tests").glob("test_*.py")
        if re.search(r"""["'/]docs["'/]|"docs\b""", p.read_text("utf-8"))
        and not re.search(r"database_url|pg_schema|asyncpg", p.read_text("utf-8"))
        and p.name != "test_docs_workflow.py"
    }
    assert readers <= listed, f"add to docs.yml: {sorted(readers - listed)}"
