"""Secret scan over the whole git history (sale readiness H1, D-15.20).

    python3 scripts/history_secrets.py [--baseline .secrets.baseline]

CI's secrets gate scans the files as they are now; a key committed once and
deleted later stays in the history and in every clone. This scan writes
every distinct file version ever committed (every branch and tag) to a
temporary folder and runs the same scanner as CI, detect-secrets 1.5.0,
with the same exclusions. A finding is accepted when the reviewed baseline
holds the same secret (same type and hash), as a test fixture or a public
placeholder, or when `security/history-accepted.json` lists its hash with a
reviewed reason (a value marked allowed in today's files but not in older
versions). Anything else is printed with the first commit that has it,
and the exit code is 1.

Reads only: it changes no file in the repository. Needs a full clone
(`git fetch --unshallow`); a shallow one is refused, as it hides history.
"""

import argparse
import json
import subprocess  # nosec B404: git and uvx only, fixed arguments
import sys
import tempfile
from pathlib import Path

DETECT_SECRETS = "detect-secrets==1.5.0"  # pragma: allowlist secret
# the baseline and the reviewed list hold hashes only
EXCLUDE = ("package-lock.json", "uv.lock", ".secrets.baseline", "history-accepted.json")
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff", ".woff2", ".pdf", ".zip")


def git(*args: str) -> str:
    return subprocess.run(  # nosec B603 B607: git with fixed arguments
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def blobs() -> dict[str, str]:
    """Every distinct file version in the history: blob id -> one path."""
    found: dict[str, str] = {}
    for line in git("rev-list", "--objects", "--all").splitlines():
        sha, _, path = line.partition(" ")
        if not path or sha in found:
            continue
        name = path.rsplit("/", 1)[-1]
        if name in EXCLUDE or name.lower().endswith(SKIP_SUFFIXES):
            continue
        found[sha] = path
    kinds = git("cat-file", "--batch-check=%(objectname) %(objecttype)", "--batch-all-objects")
    is_blob = {s for s, _, t in (line.partition(" ") for line in kinds.splitlines()) if t == "blob"}
    return {sha: path for sha, path in found.items() if sha in is_blob}


def first_commit(sha: str, path: str) -> str:
    """The oldest commit that holds this file version, for the report."""
    out = git("log", "--all", "--reverse", "--format=%h %ad", "--date=short", "--find-object", sha)
    return out.splitlines()[0] if out else "?"


def accepted(baseline: Path, reviewed: Path) -> tuple[set[tuple[str, str]], set[str]]:
    """The baseline's secrets (type and hash), and the hashes reviewed for
    history only (`security/history-accepted.json`, each with its reason)."""
    data = json.loads(baseline.read_text())
    # only findings reviewed as not secret: a real or unreviewed one is
    # never allowed (the secrets gate refuses them too; audit pass 4, D08)
    current = {
        (s["type"], s["hashed_secret"])
        for items in data["results"].values()
        for s in items
        if s.get("is_secret") is False
    }
    past = json.loads(reviewed.read_text())["accepted"] if reviewed.exists() else []
    if any(not str(a.get("reason", "")).strip() for a in past):
        raise SystemExit(f"{reviewed}: every accepted value needs a reason")
    return current, {a["hashed_secret"] for a in past}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline", default=".secrets.baseline", type=Path)
    parser.add_argument("--reviewed", default="security/history-accepted.json", type=Path)
    args = parser.parse_args()
    if git("rev-parse", "--is-shallow-repository").strip() == "true":
        print("a shallow clone hides history: run git fetch --unshallow first", file=sys.stderr)
        return 2
    allowed, reviewed = accepted(args.baseline, args.reviewed)
    versions = blobs()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        where: dict[str, tuple[str, str]] = {}
        for i, (sha, path) in enumerate(sorted(versions.items())):
            target = root / f"{i:06d}" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(
                subprocess.run(  # nosec B603 B607: git with fixed arguments
                    ["git", "cat-file", "blob", sha], check=True, capture_output=True
                ).stdout
            )
            where[str(target.relative_to(root))] = (sha, path)
        scan = subprocess.run(  # nosec B603 B607: the pinned scanner CI uses
            ["uvx", DETECT_SECRETS, "scan", "--all-files", "."],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
    results = json.loads(scan.stdout)["results"]
    found = []
    for name, items in sorted(results.items()):
        sha, path = where.get(name, ("?", name))
        for s in items:
            if (s["type"], s["hashed_secret"]) in allowed or s["hashed_secret"] in reviewed:
                continue
            found.append((path, s["type"], s["line_number"], sha, s["hashed_secret"]))
    commits = git("rev-list", "--count", "--all").strip()
    print(f"file versions scanned: {len(versions)} (commits: {commits})")
    if not found:
        print("history: no secret outside the reviewed baseline")
        return 0
    for path, kind, line, sha, hashed in found:
        print(f"{path}:{line}: {kind} {hashed} (first in {first_commit(sha, path)})")
    print(f"history: {len(found)} finding(s) outside the reviewed baseline")
    return 1


if __name__ == "__main__":
    sys.exit(main())
