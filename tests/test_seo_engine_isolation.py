"""The SEO engine is isolated from the trading platform (D-15.143;
blueprint, system architecture): it imports nothing from the trading,
journal, ledger, customer, staff, settings or API packages, so it cannot
read a trader's data or touch a rule outcome. Only the shared schema
helper (`propfirm.pgschema`) and its own package are allowed."""

import ast
from pathlib import Path

import propfirm.seo_engine

PACKAGE = Path(propfirm.seo_engine.__file__).parent
ALLOWED_PROPFIRM = {"propfirm.pgschema", "propfirm.seo_engine"}


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_engine_imports_only_its_own_package_and_the_schema_helper() -> None:
    files = sorted(PACKAGE.rglob("*.py"))
    assert files
    for path in files:
        for name in _imports(path):
            if name == "propfirm" or name.startswith("propfirm."):
                allowed = any(name == a or name.startswith(a + ".") for a in ALLOWED_PROPFIRM)
                assert allowed, f"{path.name} imports {name}"


def test_no_relative_imports_hide_a_dependency() -> None:
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert not any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(tree)), path
