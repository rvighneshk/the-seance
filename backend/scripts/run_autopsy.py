#!/usr/bin/env python3
"""Run the autopsy pipeline on a GitHub URL using the real Docker sandbox.

Usage
-----
    python scripts/run_autopsy.py <github-url> [--hosted]

Output (UTF-8, one JSON object per line)
----------------------------------------
Every pipeline event as it happens, then the final AutopsyReport JSON.
Exit code: 0 on a report, 1 on ``autopsy.failed``, 2 on bad usage.

``--hosted`` turns on hosted mode: only URLs in tombs/manifest.json are accepted.
The repo's code runs only inside the hardened Docker container, never on the host.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running from either the repo root or the backend/ directory.
_HERE = Path(__file__).resolve().parent
_BACKEND = _HERE.parent if _HERE.name == "scripts" else _HERE
sys.path.insert(0, str(_BACKEND))

from pydantic import BaseModel  # noqa: E402

from app.autopsy.pipeline import AutopsyConfig, AutopsyError, run_autopsy  # noqa: E402
from app.sandbox.runner import DockerRunner  # noqa: E402


def _print_event(event: BaseModel) -> None:
    print(event.model_dump_json(), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run an autopsy on a GitHub repository.")
    parser.add_argument("url", help="https://github.com/<owner>/<repo>")
    parser.add_argument(
        "--hosted",
        action="store_true",
        help="hosted mode: accept only the curated tombs from tombs/manifest.json",
    )
    args = parser.parse_args(argv)

    # Logs and repo text are UTF-8; do not depend on the console code page.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8")

    try:
        report = run_autopsy(
            args.url,
            AutopsyConfig(hosted=args.hosted),
            DockerRunner(),
            emit=_print_event,
        )
    except AutopsyError:
        return 1  # the autopsy.failed event was already printed

    print(report.model_dump_json(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
