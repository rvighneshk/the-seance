"""py2to3 fixer: run ``2to3 -w -n`` in the sandbox on the files named by compile errors.

plan() never touches the real workspace. It copies only the offending files into a
temporary directory outside the workspace, runs ``python -m lib2to3`` there through the
SandboxRunner, reads the results back, and returns them as ``write_file`` edits. The
applier writes the edits and keeps the receipt used for revert.

``lib2to3`` exists in python:3.12-slim and was removed in Python 3.13, so the sandbox
image must stay on 3.12.
"""
from __future__ import annotations

import re
import shlex
import shutil
import tempfile
from pathlib import Path

from app.autopsy.models import Limits
from app.fixers.base import FailureContext, FileEdit, Patch
from app.sandbox.runner import SandboxRunner

PYTHON2_CAUSE = "python2-syntax"
MAX_FILES = 200
MAX_FILE_BYTES = 1024 * 1024  # 1 MB

_COMPILE_ERROR_RE = re.compile(r"^\*\*\* Error compiling '(?P<path>[^']+)'\.\.\.\s*$", re.MULTILINE)


def _safe_relative(raw: str) -> str | None:
    """Return a normalised POSIX relative path, or None if *raw* is unsafe."""
    path = raw.strip()
    while path.startswith("./"):
        path = path[2:]
    if not path or path.startswith(("/", "\\")) or "\\" in path or ":" in path or "\x00" in path:
        return None
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    if not path.endswith(".py") or path.startswith("-"):
        return None
    return path


def parse_compile_errors(log_text: str) -> list[str]:
    """Relative paths from ``*** Error compiling './x.py'...`` lines (unsafe ones dropped).

    Order of first appearance is kept, duplicates are removed, and the list is capped
    at MAX_FILES.
    """
    seen: dict[str, None] = {}
    for match in _COMPILE_ERROR_RE.finditer(log_text):
        rel = _safe_relative(match.group("path"))
        if rel is not None and rel not in seen:
            seen[rel] = None
            if len(seen) >= MAX_FILES:
                break
    return list(seen)


class Py2To3Fixer:
    id = "py2to3"

    def __init__(self, runner: SandboxRunner, limits: Limits | None = None) -> None:
        self._runner = runner
        self._limits = limits or Limits()

    def matches(self, failure: FailureContext) -> bool:
        return failure.primary_cause == PYTHON2_CAUSE

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        root = workspace.resolve()
        files = self._collect(root, parse_compile_errors(failure.log_text))
        if not files:
            return None

        tmp = Path(tempfile.mkdtemp(prefix="seance-2to3-"))
        try:
            originals: dict[str, bytes] = {}
            for rel in files:
                data = (root / rel).read_bytes()
                dest = tmp / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                originals[rel] = data

            script = "python -m lib2to3 -w -n -- " + " ".join(shlex.quote(r) for r in files)
            result = self._runner.run(tmp, script, self._limits)
            # Timeouts mean the output is unreliable. A non-zero exit is tolerated
            # because lib2to3 exits 1 when some files fail to parse while others
            # were converted; every changed file is still checked by recompiling.
            if result.timed_out or result.exit_code is None:
                return None

            edits: list[FileEdit] = []
            for rel in files:
                out = tmp / rel
                if not out.is_file():
                    continue
                new_bytes = out.read_bytes()
                if new_bytes == originals[rel]:
                    continue
                try:
                    content = new_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                edits.append(FileEdit(kind="write_file", path=rel, content=content))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        if not edits:
            return None
        evidence = next(
            (line for line in failure.log_text.splitlines() if "Error compiling" in line), ""
        )
        return Patch(
            fixer_id=self.id,
            description=(
                f"Convert Python 2 syntax to Python 3 with lib2to3 in {len(edits)} file(s). "
                "Behaviour is not guaranteed to be preserved; the result is only checked "
                "by recompiling."
            ),
            evidence=evidence,
            file_edits=tuple(edits),
        )

    @staticmethod
    def _collect(root: Path, candidates: list[str]) -> list[str]:
        files: list[str] = []
        for rel in candidates:
            path = root / rel
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                if not path.resolve().is_relative_to(root):
                    continue
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            files.append(rel)
        return files
