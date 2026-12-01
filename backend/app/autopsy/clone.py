"""URL validation, shallow clone, SHA pinning, and license detection.

Public API
----------
normalize_github_url(url)       -> str (canonical URL) or raises CloneError
validate_github_url(url)        -> str (validated URL unchanged) or raises CloneError
clone_repo(url, dest, ...)      -> CloneResult
detect_license(repo_dir)        -> tuple[bool, str | None]
load_allowlist(manifest_path)   -> frozenset[str]

Errors
------
CloneError is the single typed exception; its ``kind`` field tells callers what
happened without string-matching the message:

  - "invalid-url"      : URL doesn't match the expected GitHub HTTPS pattern
  - "not-allowlisted"  : hosted mode and the URL isn't in TOMB_ALLOWLIST
  - "not-found"        : git exited with 128 (repo doesn't exist / private)
  - "network-failure"  : git exited with another non-zero code
  - "git-not-found"    : git binary is not on PATH

All subprocess calls use argument lists (never shell=True) and quote nothing
themselves — that is the caller's concern once the URL is validated.

Allowlist
---------
In hosted mode (``HOSTED_MODE=1``) the allowlist is loaded from
``tombs/manifest.json`` at *call time* inside :func:`clone_repo`, so tests can
swap in a different manifest path without module reload.  The env var
``TOMB_MANIFEST_PATH`` overrides the default location; tests use this.

Test seam
---------
:func:`clone_repo` accepts an optional ``_runner`` keyword argument of type
``GitRunner``.  When provided, it replaces the real :func:`_run_git` for the
duration of that call.  Pass a runner built from a local bare repo to exercise
all clone logic without network access.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Exact set of URL paths accepted: https://github.com/<owner>/<repo>
# - owner must match GitHub's own naming rules: alphanumeric + single hyphens,
#   no leading/trailing hyphens, no consecutive hyphens.
# - repo allows alphanumeric, hyphens, underscores, and dots — but NOT the
#   ".git" suffix (which the git protocol uses; we normalise it away) and not
#   consecutive hyphens.
# - No trailing slash, no extra path segments, no query strings, no fragments.
_GITHUB_URL_RE = re.compile(
    r"^https://github\.com/"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9]|-(?!-))*[A-Za-z0-9]|[A-Za-z0-9])"
    r"/"
    r"(?P<repo>[A-Za-z0-9_.-](?:[A-Za-z0-9_.-]*[A-Za-z0-9_.-])?)$"
)

# SPDX identifiers we can detect from common licence-file header lines.
# Ordered so the first substring match wins.
_SPDX_HINTS: list[tuple[str, str]] = [
    ("Apache License", "Apache-2.0"),
    ("Apache-2.0", "Apache-2.0"),
    ("MIT License", "MIT"),
    ("MIT", "MIT"),
    ("GNU General Public License v3", "GPL-3.0-only"),
    ("GPLv3", "GPL-3.0-only"),
    ("GNU General Public License v2", "GPL-2.0-only"),
    ("GPLv2", "GPL-2.0-only"),
    ("GNU Lesser General Public License", "LGPL-2.1-only"),
    ("Mozilla Public License", "MPL-2.0"),
    ("BSD 3-Clause", "BSD-3-Clause"),
    ("BSD 2-Clause", "BSD-2-Clause"),
    ("BSD License", "BSD-3-Clause"),
    ("ISC License", "ISC"),
    ("ISC", "ISC"),
    ("Artistic License", "Artistic-2.0"),
    ("Unlicense", "Unlicense"),
    ("CC0", "CC0-1.0"),
    ("WTFPL", "WTFPL"),
    ("EUPL", "EUPL-1.2"),
    ("CDDL", "CDDL-1.0"),
    ("Eclipse Public License", "EPL-2.0"),
]

# Standard licence file names, checked case-insensitively on Windows.
_LICENSE_NAMES = frozenset(
    [
        "LICENSE",
        "LICENSE.txt",
        "LICENSE.md",
        "LICENSE.rst",
        "LICENCE",
        "LICENCE.txt",
        "LICENCE.md",
        "COPYING",
        "COPYING.txt",
        "COPYING.md",
    ]
)

# Default path to the tomb manifest, resolved relative to this file's location
# (backend/app/autopsy/clone.py → three parents up → repo root → tombs/).
# Tests override this by setting TOMB_MANIFEST_PATH before calling clone_repo.
_DEFAULT_MANIFEST_PATH = Path(__file__).parent.parent.parent.parent / "tombs" / "manifest.json"

# ---------------------------------------------------------------------------
# Allowlist (hosted / production mode)
# ---------------------------------------------------------------------------

# Hosted mode is still read from the environment, but only once per process.
# The *allowlist itself* is loaded from the manifest at call time.
_HOSTED_MODE: bool = os.environ.get("HOSTED_MODE", "").lower() in {"1", "true", "yes"}


def load_allowlist(manifest_path: Path | None = None) -> frozenset[str]:
    """Read ``tombs/manifest.json`` and return the set of allowed repo URLs.

    Parameters
    ----------
    manifest_path:
        Path to the manifest JSON.  Defaults to the standard location
        (``<repo-root>/tombs/manifest.json``).  Pass a custom path in tests.

    Returns an empty frozenset if the file is missing or malformed, so the
    system degrades gracefully to unrestricted mode rather than crashing.
    """
    path = manifest_path or _DEFAULT_MANIFEST_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return frozenset(
            tomb["url"]
            for tomb in data.get("tombs", [])
            if isinstance(tomb.get("url"), str) and tomb["url"].strip()
        )
    except (OSError, json.JSONDecodeError, TypeError):
        return frozenset()


# ---------------------------------------------------------------------------
# Typed error
# ---------------------------------------------------------------------------

CloneErrorKind = Literal[
    "invalid-url",
    "not-allowlisted",
    "not-found",
    "network-failure",
    "git-not-found",
]


class CloneError(Exception):
    """Raised by :func:`validate_github_url` and :func:`clone_repo`."""

    def __init__(self, kind: CloneErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: CloneErrorKind = kind
        self.message: str = message

    def __repr__(self) -> str:  # pragma: no cover
        return f"CloneError(kind={self.kind!r}, message={self.message!r})"


# ---------------------------------------------------------------------------
# Data result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CloneResult:
    """Everything the pipeline needs after a successful clone."""

    repo_url: str
    dest: Path
    sha: str                       # full 40-hex SHA of the checked-out commit
    last_commit: datetime          # UTC-aware
    days_dead: int
    license_file: bool
    license_spdx: str | None


# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------


def validate_github_url(url: str) -> str:
    """Return *url* unchanged if it is a valid, safe GitHub HTTPS URL.

    Raises :class:`CloneError` with ``kind="invalid-url"`` otherwise.

    Rules enforced:
    - Must start with ``https://github.com/``.  ``http://`` is rejected.
    - Exactly one ``<owner>/<repo>`` path; no extra segments, no ``.git``
      suffix, no query string, no fragment.
    - Owner and repo names follow GitHub's constraints (no leading/trailing
      hyphens; only ``[A-Za-z0-9._-]`` in repo names).
    - Shell metacharacters (``$``, `` `` ``;``, ``|``, ``&``, etc.) are
      implicitly excluded by the regex, but we also reject them explicitly so
      the error message is clear.
    """
    # Reject anything that contains characters that are dangerous in shells,
    # even though we never use shell=True.  Belt-and-suspenders.
    _SHELL_META = re.compile(r'[\s;|&`$<>\'\"\\{}()\[\]!#\^~]')
    if _SHELL_META.search(url):
        raise CloneError("invalid-url", f"URL contains shell metacharacters: {url!r}")

    if not _GITHUB_URL_RE.fullmatch(url):
        raise CloneError(
            "invalid-url",
            f"URL must be exactly https://github.com/<owner>/<repo>, got: {url!r}",
        )

    # Explicitly reject dot-only repo names ('.' and '..') which are
    # filesystem-special names that have no meaning as GitHub repos.
    repo_part = url.rsplit("/", 1)[-1]
    if repo_part in (".", ".."):
        raise CloneError(
            "invalid-url",
            f"Repo name must not be '.' or '..', got: {url!r}",
        )

    # Explicitly reject the .git suffix — GitHub accepts it, but we normalise
    # to the canonical form without it, and accepting it would allow confusion
    # between validated and non-validated URLs in the pipeline.
    if url.endswith(".git"):
        raise CloneError(
            "invalid-url",
            f"URL must not end with .git; use the bare repo URL: {url!r}",
        )

    return url


def normalize_github_url(url: str) -> str:
    """Return the canonical GitHub URL for *url*, or raise :class:`CloneError`.

    Normalization steps applied in order:
    1. Strip outer whitespace.
    2. Strip one trailing ``/``.
    3. Strip one trailing ``.git``.
    4. Delegate to :func:`validate_github_url` for strict validation.

    The validator remains strict: it still rejects ``.git`` suffixes,
    trailing slashes, dot-only repo names, and everything else.  Normalization
    only removes the two cosmetic suffixes before validation, so inputs like
    ``repo.git.git``, ``/a/.``, or ``/a/..`` are still rejected.
    """
    candidate = url.strip()
    if candidate.endswith("/"):
        candidate = candidate[:-1]
    if candidate.endswith(".git"):
        candidate = candidate[:-4]
    return validate_github_url(candidate)


# ---------------------------------------------------------------------------
# License detection
# ---------------------------------------------------------------------------


def detect_license(repo_dir: Path) -> tuple[bool, str | None]:
    """Return *(license_file_found, spdx_id_or_none)*.

    Looks for the first recognisable licence file in *repo_dir* (non-recursive,
    top-level only).  Reads up to 2 KB of the file and matches against
    :data:`_SPDX_HINTS`.
    """
    for path in repo_dir.iterdir():
        if not path.is_file():
            continue
        if path.name.upper() in {n.upper() for n in _LICENSE_NAMES}:
            # We have a licence file.  Try to identify the SPDX id.
            try:
                header = path.read_text(encoding="utf-8", errors="ignore")[:2048]
            except OSError:
                return True, None
            for phrase, spdx in _SPDX_HINTS:
                if phrase in header:
                    return True, spdx
            return True, None
    return False, None


# ---------------------------------------------------------------------------
# Git runner type and real implementation
# ---------------------------------------------------------------------------

# A GitRunner is any callable with the same signature as _run_git.
# Tests inject a LocalGitRunner; production uses _run_git.
GitRunner = Callable[..., str]


def _require_git() -> str:
    """Return the path to git, or raise CloneError."""
    git = shutil.which("git")
    if git is None:
        raise CloneError(
            "git-not-found",
            "git binary not found on PATH. Install git to use the autopsy pipeline.",
        )
    return git


def _run_git(*args: str, cwd: Path | None = None, timeout: int = 60) -> str:
    """Run a git command; return stdout.  Raises :class:`CloneError` on failure."""
    git = _require_git()
    result = subprocess.run(
        [git, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
    )
    if result.returncode != 0:
        stderr = result.stderr.strip()
        # Git uses exit 128 for "not found / access denied" conditions.
        if result.returncode == 128:
            raise CloneError(
                "not-found",
                f"Repository not found or not accessible. git said: {stderr[:300]}",
            )
        raise CloneError(
            "network-failure",
            f"git exited with code {result.returncode}. git said: {stderr[:300]}",
        )
    return result.stdout


# ---------------------------------------------------------------------------
# Public clone entry point
# ---------------------------------------------------------------------------


def clone_repo(
    url: str,
    dest: Path,
    *,
    pinned_sha: str | None = None,
    run_date: datetime | None = None,
    manifest_path: Path | None = None,
    _runner: GitRunner | None = None,
) -> CloneResult:
    """Shallow-clone *url* into *dest* and return a :class:`CloneResult`.

    Parameters
    ----------
    url:
        A GitHub HTTPS URL.  Normalised (whitespace, trailing ``/`` and
        ``.git`` stripped) before use, so callers may pass the raw URL they
        received from the user.
    dest:
        Target directory; must not exist yet.
    pinned_sha:
        If the tomb manifest specifies a pinned SHA, pass it here and the
        clone will check it out exactly.
    run_date:
        UTC datetime used to compute *days_dead*.  Defaults to now.
        Inject in tests to get deterministic results.
    manifest_path:
        Path to ``tombs/manifest.json`` for the allowlist check.  Defaults to
        the standard location.  Override in tests to use a temporary manifest.
    _runner:
        Callable with the same signature as :func:`_run_git`.  When provided,
        all git subprocess calls are delegated to it instead of the real git
        binary.  Use :class:`LocalGitRunner` in tests.

    Raises
    ------
    CloneError
        On invalid URL, allowlist rejection, clone failure, or missing git.
    """
    url = normalize_github_url(url)

    # Allowlist check: loaded from manifest at call time so tests can swap
    # the manifest without reloading the module.
    if _HOSTED_MODE:
        allowlist = load_allowlist(manifest_path)
        if allowlist and url not in allowlist:
            raise CloneError(
                "not-allowlisted",
                f"Hosted mode: {url!r} is not in the curated tomb allowlist.",
            )

    if run_date is None:
        run_date = datetime.now(tz=timezone.utc)

    runner: GitRunner = _runner if _runner is not None else _run_git

    # When using the real runner, verify git is on PATH before cloning.
    if _runner is None:
        _require_git()

    # --- shallow clone ---
    clone_args = ["clone", "--quiet", "--depth", "1", url, str(dest)]
    try:
        runner(*clone_args, timeout=120)
    except subprocess.TimeoutExpired:
        raise CloneError(
            "network-failure",
            f"git clone timed out after 120 s for {url!r}",
        )

    # --- pin to a specific SHA if requested ---
    if pinned_sha:
        # A depth-1 clone only has the tip; fetch the specific object first.
        try:
            runner(
                "fetch", "--quiet", "--depth", "1", "origin", pinned_sha,
                cwd=dest, timeout=60,
            )
        except CloneError:
            # Non-fatal: the SHA might already be present in the shallow clone.
            pass
        try:
            runner("checkout", "--quiet", pinned_sha, cwd=dest, timeout=30)
        except CloneError as exc:
            raise CloneError(
                "not-found",
                f"Pinned SHA {pinned_sha!r} not available in shallow clone: {exc.message}",
            )

    # --- record provenance ---
    sha = runner("rev-parse", "HEAD", cwd=dest).strip()
    last_commit_raw = runner("log", "-1", "--format=%cI", cwd=dest).strip()

    # Parse the ISO-8601 timestamp git produces; ensure UTC.
    try:
        last_commit = datetime.fromisoformat(last_commit_raw)
    except ValueError:
        # Fallback: treat as UTC epoch if git output is unexpected.
        last_commit = datetime(1970, 1, 1, tzinfo=timezone.utc)
    if last_commit.tzinfo is None:
        last_commit = last_commit.replace(tzinfo=timezone.utc)
    last_commit = last_commit.astimezone(timezone.utc)

    days_dead = max(0, (run_date.replace(tzinfo=timezone.utc) - last_commit).days)

    # --- license detection ---
    license_file, license_spdx = detect_license(dest)

    return CloneResult(
        repo_url=url,
        dest=dest,
        sha=sha,
        last_commit=last_commit,
        days_dead=days_dead,
        license_file=license_file,
        license_spdx=license_spdx,
    )
