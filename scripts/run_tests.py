"""Run the backend test suite from any working directory.

Used by the Kiro hooks in .kiro/hooks/, so the hook command does not depend on the
shell (PowerShell, cmd, bash), the current folder, or whether a venv is activated.

- Looks for a virtualenv next to the repo (./.venv, ../.venv, backend/.venv) and uses it;
  falls back to whichever Python launched this script. Override with SEANCE_PYTHON.
- `--fast` (or SEANCE_FAST=1) skips tests/property and the model-based classifier test; the Kiro hook uses it.
- Skips tests marked `docker` unless RUN_DOCKER_TESTS is set (the hook must stay fast).
- Appends a timestamped record to backend/hook-last-run.log so you can confirm the hook
  fired even when the Kiro UI shows nothing. (This file is git-ignored.)
"""
import datetime
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
LOG = BACKEND / "hook-last-run.log"


def find_python() -> str:
    override = os.environ.get("SEANCE_PYTHON")
    if override:
        return override
    exe = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    for venv in (ROOT / ".venv", ROOT.parent / ".venv", BACKEND / ".venv"):
        candidate = venv / exe
        if candidate.exists():
            return str(candidate)
    return sys.executable


def main() -> int:
    python = find_python()
    cmd = [python, "-m", "pytest", "-q", "-x", "--no-header"]
    if not os.environ.get("RUN_DOCKER_TESTS"):
        cmd += ["-m", "not docker"]  # slow real-Docker tests only run when asked
    if "--fast" in sys.argv[1:] or os.environ.get("SEANCE_FAST"):
        # Hook mode: skip the slow Hypothesis-heavy files; run the full suite by hand before commits.
        cmd += ["--ignore=tests/property", "--ignore=tests/autopsy/test_classify_model.py"]
    cmd += ["tests"]
    proc = subprocess.run(cmd, cwd=BACKEND, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    output = (proc.stdout or "") + (proc.stderr or "")
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    summary = output.strip().splitlines()[-1] if output.strip() else "(no output)"
    try:
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] python={python} exit={proc.returncode} :: {summary}\n")
    except OSError:
        pass
    print(f"[hook] tests via {python}: exit {proc.returncode}")
    print(output)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())