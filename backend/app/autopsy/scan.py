"""Static analysis of a cloned repository.

Reads source files only — never imports or executes repo code.

Public API
----------
scan_repo(repo_dir)  ->  ScanResult

The function walks *repo_dir* once and returns a frozen :class:`ScanResult`.
No file is written, no subprocess is launched, and no code is evaluated.

Design notes
------------
- Every regex is compiled once at module level so repeated calls are cheap.
- Directory exclusions are applied at the ``os.walk`` level, so excluded trees
  are never descended into.
- Files are read with ``errors="ignore"`` so non-UTF-8 bytes are silently
  dropped rather than raising.
- ``install_manifest`` follows a strict precedence order:
  ``requirements.txt`` > ``pyproject.toml`` > ``setup.py``.
  A ``Pipfile``-only repo has manifests but no ``install_manifest``.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Excluded directory names (applied at walk time — never descended into)
# ---------------------------------------------------------------------------

_EXCLUDED_DIRS: frozenset[str] = frozenset(
    [".git", "build", "dist", "node_modules", "venv", ".venv"]
)

# ---------------------------------------------------------------------------
# Python-2 marker patterns
# Compiled once; each is applied per-file over the full text.
# ---------------------------------------------------------------------------

# ``print "hello"`` / ``print foo`` — print followed by whitespace then a
# string literal, name, or number.  Does not match ``print(...)``
# (no whitespace before paren) or ``print (...)`` (whitespace then paren).
_RE_PRINT_STMT = re.compile(r"^\s*print\s+[\"'\w]", re.MULTILINE)

# ``except SomeError, e:``
_RE_EXCEPT_COMMA = re.compile(r"\bexcept\s+[\w.,\s]+,\s*\w+\s*:")

# ``raise SomeError, "message"``
_RE_RAISE_COMMA = re.compile(r"\braise\s+[\w.]+\s*,\s*[\"'\w(]")

# Legacy octal literals: ``0755``, ``0644`` etc.
# Lookbehind excludes digits, dots, and date/path/URL separator characters
# so that ``0.05``, ``2017-01-05``, ``0o755``, and ``0xFF`` are not matched.
# Lookahead excludes a following word character or dot for the same reason.
_RE_OCTAL = re.compile(r"(?<![\w.\-/:#'\"])0[0-7]+(?![\w.])")

# Python-2-only stdlib modules imported at the top level.
_RE_PY2_IMPORTS = re.compile(
    r"^\s*(?:import|from)\s+"
    r"(?:urllib2|urlparse|ConfigParser|StringIO|cPickle|Queue|httplib)\b",
    re.MULTILINE,
)

# ---------------------------------------------------------------------------
# Framework detection pattern
# Applied across manifest text + first ~4 kB of every .py file.
# ---------------------------------------------------------------------------

_FRAMEWORKS: tuple[str, ...] = (
    "flask", "django", "fastapi", "bottle", "tornado",
    "pyramid", "aiohttp", "streamlit",
)

_RE_FRAMEWORK = re.compile(
    r"\b(" + "|".join(_FRAMEWORKS) + r")\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Entry-point filenames (checked at repo root and one level down)
# ---------------------------------------------------------------------------

_ENTRYPOINT_NAMES: tuple[str, ...] = (
    "manage.py",
    "app.py",
    "wsgi.py",
    "main.py",
    "run.py",
    "server.py",
    "Procfile",
    "docker-compose.yml",
)

# ---------------------------------------------------------------------------
# Manifest filenames and install-manifest precedence
# ---------------------------------------------------------------------------

_MANIFEST_NAMES: frozenset[str] = frozenset(
    ["requirements.txt", "setup.py", "pyproject.toml", "Pipfile"]
)

# Ordered by preference for the install step.
# Pipfile is intentionally absent: a Pipfile alone means no installable
# manifest for pip-based installation.
_INSTALL_MANIFEST_PREFERENCE: tuple[str, ...] = (
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
)

# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


class ScanResult(BaseModel):
    """Immutable output of :func:`scan_repo`.

    Field names match :class:`~app.autopsy.models.Py2Markers` and
    :class:`~app.autopsy.events.ScanDone` so callers can feed this directly
    into both without adapter code.
    """

    model_config = ConfigDict(frozen=True)

    # Python-2 counters
    print_statement: int = Field(ge=0)
    except_comma: int = Field(ge=0)
    raise_comma: int = Field(ge=0)
    octal_literal: int = Field(ge=0)
    py2_imports: int = Field(ge=0)
    py_files: int = Field(ge=0)

    # Ecosystem
    frameworks: list[str]
    entrypoints: list[str]
    manifests: list[str]
    install_manifest: str | None

    # Derived
    runnable: bool

    @property
    def py2_total_hits(self) -> int:
        """Sum of all Python-2 construct counts (matches ScanDone.py2_total_hits)."""
        return (
            self.print_statement
            + self.except_comma
            + self.raise_comma
            + self.octal_literal
            + self.py2_imports
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _is_excluded(path_parts: tuple[str, ...]) -> bool:
    """Return True if any component of *path_parts* is an excluded directory."""
    return bool(_EXCLUDED_DIRS.intersection(path_parts))


def _scan_py_file(text: str) -> dict[str, int]:
    """Return per-counter match counts for a single Python source file."""
    return {
        "print_statement": len(_RE_PRINT_STMT.findall(text)),
        "except_comma":    len(_RE_EXCEPT_COMMA.findall(text)),
        "raise_comma":     len(_RE_RAISE_COMMA.findall(text)),
        "octal_literal":   len(_RE_OCTAL.findall(text)),
        "py2_imports":     len(_RE_PY2_IMPORTS.findall(text)),
    }


def _detect_frameworks(chunks: list[str]) -> list[str]:
    """Return sorted list of detected framework names from the given text chunks."""
    combined = "\n".join(chunks)
    return sorted({m.lower() for m in _RE_FRAMEWORK.findall(combined)})


def _detect_entrypoints(repo_dir: Path) -> list[str]:
    """Return entry-point filenames found at root or one level down."""
    found: list[str] = []
    for name in _ENTRYPOINT_NAMES:
        at_root = repo_dir / name
        if at_root.exists():
            found.append(name)
            continue
        # One level down: any immediate subdirectory.
        if any(True for _ in repo_dir.glob(f"*/{name}")):
            found.append(name)
    return found


def _detect_manifests(repo_dir: Path) -> tuple[list[str], str | None]:
    """Return (manifests, install_manifest) for the repo root."""
    present = [name for name in _MANIFEST_NAMES if (repo_dir / name).exists()]
    # Stable ordering: follow _MANIFEST_NAMES definition order.
    ordered = [n for n in ["requirements.txt", "setup.py", "pyproject.toml", "Pipfile"]
               if n in present]
    install: str | None = next(
        (name for name in _INSTALL_MANIFEST_PREFERENCE if name in present),
        None,
    )
    return ordered, install


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def scan_repo(repo_dir: Path) -> ScanResult:
    """Walk *repo_dir* and return a :class:`ScanResult`.

    The walk is deterministic: directories are visited in sorted order.
    Excluded directories (.git, build, dist, node_modules, venv, .venv) are
    skipped entirely at the ``os.walk`` level.

    Parameters
    ----------
    repo_dir:
        Root of the cloned repository.  Must exist and be a directory.

    Returns
    -------
    ScanResult
        A frozen model; never raises unless *repo_dir* doesn't exist.
    """
    repo_dir = repo_dir.resolve()

    counters: dict[str, int] = {
        "print_statement": 0,
        "except_comma": 0,
        "raise_comma": 0,
        "octal_literal": 0,
        "py2_imports": 0,
        "py_files": 0,
    }

    # Text chunks for framework detection: manifests + .py file heads.
    framework_chunks: list[str] = []

    # Manifests and entry-points are root-level checks; do them first.
    manifests, install_manifest = _detect_manifests(repo_dir)
    for name in manifests:
        p = repo_dir / name
        try:
            framework_chunks.append(p.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            pass

    entrypoints = _detect_entrypoints(repo_dir)

    # Walk the tree in deterministic (sorted) order.
    for dirpath, dirnames, filenames in os.walk(repo_dir, topdown=True):
        # Prune excluded directories in-place so os.walk never descends into them.
        dirnames[:] = sorted(d for d in dirnames if d not in _EXCLUDED_DIRS)

        for filename in sorted(filenames):
            if not filename.endswith(".py"):
                continue

            filepath = Path(dirpath) / filename
            try:
                text = filepath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            counters["py_files"] += 1
            file_counts = _scan_py_file(text)
            for key, val in file_counts.items():
                counters[key] += val

            # Feed first 4 kB into framework detection.
            framework_chunks.append(text[:4096])

    frameworks = _detect_frameworks(framework_chunks)
    runnable = bool(frameworks) and bool(entrypoints)

    return ScanResult(
        print_statement=counters["print_statement"],
        except_comma=counters["except_comma"],
        raise_comma=counters["raise_comma"],
        octal_literal=counters["octal_literal"],
        py2_imports=counters["py2_imports"],
        py_files=counters["py_files"],
        frameworks=frameworks,
        entrypoints=entrypoints,
        manifests=manifests,
        install_manifest=install_manifest,
        runnable=runnable,
    )
