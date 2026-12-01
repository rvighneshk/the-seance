#!/usr/bin/env python3
"""Print a JSON scan report for a local repository folder.

Usage
-----
    python scripts/scan_repo.py <repo-dir>

Output
------
JSON object with all ScanResult fields plus ``py2_total_hits``, written to
stdout.  Exits 0 on success, 1 on error.

Example
-------
    python scripts/scan_repo.py /tmp/clones/gargoyle
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running from either the repo root or the backend/ directory.
_HERE = Path(__file__).parent
_BACKEND = _HERE.parent if _HERE.name == "scripts" else _HERE
sys.path.insert(0, str(_BACKEND))

from app.autopsy.scan import scan_repo  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <repo-dir>", file=sys.stderr)
        return 1

    repo_dir = Path(sys.argv[1])
    if not repo_dir.is_dir():
        print(f"Error: {repo_dir} is not a directory", file=sys.stderr)
        return 1

    result = scan_repo(repo_dir)

    data = result.model_dump()
    data["py2_total_hits"] = result.py2_total_hits  # computed property

    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
