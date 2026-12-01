"""Tests for backend/app/autopsy/clone.py — task 3.3.

All tests that exercise clone_repo run against a local temporary git
repository via LocalGitRunner; no network access is required or attempted.

Coverage
--------
- not-found and network-failure give typed CloneErrors.
- A pinned SHA is checked out at the right commit.
- detect_license returns the expected SPDX id for each supported header.
- days_dead is computed correctly from a fixed run_date.
- Hosted mode (HOSTED_MODE=1) rejects a URL absent from the manifest and
  accepts one that is present.
- load_allowlist reads URLs from tombs/manifest.json at call time.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.clone import (
    CloneError,
    CloneResult,
    _HOSTED_MODE,
    _run_git,
    clone_repo,
    detect_license,
    load_allowlist,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_REAL_GIT = subprocess.run(
    ["git", "--version"], capture_output=True
).returncode == 0

pytestmark = pytest.mark.skipif(
    not _REAL_GIT, reason="git not found on PATH"
)


def _git(*args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    """Run git directly (bypassing CloneError wrapping) for fixture setup."""
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd) if cwd else None,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _git_env(date_iso: str) -> dict[str, str]:
    """Return an env dict that pins both author and committer date."""
    env = os.environ.copy()
    env["GIT_AUTHOR_DATE"] = date_iso
    env["GIT_COMMITTER_DATE"] = date_iso
    return env


# ---------------------------------------------------------------------------
# LocalGitRunner
# ---------------------------------------------------------------------------


class LocalGitRunner:
    """A GitRunner that redirects 'clone <remote> <dest>' to a local bare repo.

    Every other git command is run as-is against `cwd`.  This lets clone_repo
    exercise its full logic (SHA pinning, log parsing, etc.) without touching
    the network.

    Parameters
    ----------
    local_bare:
        Path to a bare git repository that acts as the "remote".
    fake_url:
        The URL that clone_repo will try to clone.  When the runner sees it as
        the clone target it replaces it with `local_bare`.
    """

    def __init__(self, local_bare: Path, fake_url: str) -> None:
        self._bare = local_bare
        self._fake_url = fake_url

    def __call__(self, *args: str, cwd: Path | None = None, timeout: int = 60) -> str:
        # Intercept: clone <flags> <url> <dest>  →  clone <flags> <bare> <dest>
        replaced = [str(self._bare) if a == self._fake_url else a for a in args]
        return _run_git(*replaced, cwd=cwd, timeout=timeout)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_FAKE_URL = "https://github.com/example/dead-repo"
_MIT_TEXT = (
    "MIT License\n\n"
    "Copyright (c) 2019 Example Author\n\n"
    "Permission is hereby granted, free of charge, to any person obtaining a copy\n"
)
_APACHE_TEXT = (
    "Apache License\n"
    "Version 2.0, January 2004\n"
)


@pytest.fixture()
def bare_repo(tmp_path: Path) -> Path:
    """A bare git repo with two commits and a LICENSE file (MIT)."""
    src = tmp_path / "src"
    src.mkdir()

    # Configure a local identity so git doesn't fail on CI.
    _git("init", "-b", "main", cwd=src)
    _git("config", "user.email", "test@seance.local", cwd=src)
    _git("config", "user.name", "Seance Test", cwd=src)

    # First commit — adds the LICENSE.
    (src / "LICENSE").write_text(_MIT_TEXT, encoding="utf-8")
    (src / "README.md").write_text("# dead repo\n", encoding="utf-8")
    _git("add", ".", cwd=src)
    _git(
        "commit", "-m", "initial",
        cwd=src,
        env=_git_env("2019-06-15T10:00:00+00:00"),
    )

    # Second commit — adds a Python file.
    (src / "app.py").write_text("print('hello')\n", encoding="utf-8")
    _git("add", "app.py", cwd=src)
    _git(
        "commit", "-m", "add app",
        cwd=src,
        env=_git_env("2019-07-01T12:00:00+00:00"),
    )

    # Create a bare clone to act as the "remote".
    bare = tmp_path / "bare.git"
    _git("clone", "--bare", str(src), str(bare))

    return bare


@pytest.fixture()
def runner(bare_repo: Path) -> LocalGitRunner:
    return LocalGitRunner(bare_repo, _FAKE_URL)


@pytest.fixture()
def dest(tmp_path: Path) -> Path:
    return tmp_path / "clone"


# ---------------------------------------------------------------------------
# 1. Typed errors for not-found and network failures
# ---------------------------------------------------------------------------


class _ErrorRunner:
    """A runner that raises a CloneError with the specified kind."""

    def __init__(self, kind: str, code: int) -> None:
        self._kind = kind
        self._code = code

    def __call__(self, *args: str, cwd: Path | None = None, timeout: int = 60) -> str:
        if args[0] == "clone":
            # Simulate the subprocess returncode path in _run_git.
            raise CloneError(self._kind, f"simulated git exit {self._code}")  # type: ignore[arg-type]
        raise CloneError(self._kind, f"simulated git exit {self._code}")  # type: ignore[arg-type]


def test_not_found_gives_typed_error(dest: Path) -> None:
    runner = _ErrorRunner("not-found", 128)
    with pytest.raises(CloneError) as exc_info:
        clone_repo(_FAKE_URL, dest, _runner=runner)
    assert exc_info.value.kind == "not-found"


def test_network_failure_gives_typed_error(dest: Path) -> None:
    runner = _ErrorRunner("network-failure", 1)
    with pytest.raises(CloneError) as exc_info:
        clone_repo(_FAKE_URL, dest, _runner=runner)
    assert exc_info.value.kind == "network-failure"


# ---------------------------------------------------------------------------
# 2. Pinned SHA is checked out
# ---------------------------------------------------------------------------


def test_pinned_sha_is_checked_out(bare_repo: Path, dest: Path) -> None:
    # Grab the SHA of the first commit (the one with just the LICENSE).
    all_shas = _git("log", "--format=%H", "--reverse", cwd=bare_repo).splitlines()
    first_sha = all_shas[0]

    local_runner = LocalGitRunner(bare_repo, _FAKE_URL)
    result = clone_repo(
        _FAKE_URL,
        dest,
        pinned_sha=first_sha,
        run_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        _runner=local_runner,
    )

    assert result.sha == first_sha


def test_invalid_pinned_sha_raises_not_found(bare_repo: Path, dest: Path) -> None:
    bad_sha = "0" * 40
    local_runner = LocalGitRunner(bare_repo, _FAKE_URL)
    with pytest.raises(CloneError) as exc_info:
        clone_repo(_FAKE_URL, dest, pinned_sha=bad_sha, _runner=local_runner)
    assert exc_info.value.kind == "not-found"


# ---------------------------------------------------------------------------
# 3. License detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename, content, expected_spdx",
    [
        ("LICENSE", _MIT_TEXT, "MIT"),
        ("LICENSE.txt", _APACHE_TEXT, "Apache-2.0"),
        ("COPYING", "GNU General Public License v3\n", "GPL-3.0-only"),
        ("LICENSE.md", "BSD 3-Clause License\n", "BSD-3-Clause"),
        ("LICENSE", "ISC License\n", "ISC"),
        ("LICENCE", "Mozilla Public License\n", "MPL-2.0"),
        ("LICENSE", "Unlicense\n", "Unlicense"),
        ("LICENSE", "completely unknown text\n", None),
    ],
)
def test_detect_license_spdx(
    tmp_path: Path, filename: str, content: str, expected_spdx: str | None
) -> None:
    (tmp_path / filename).write_text(content, encoding="utf-8")
    found, spdx = detect_license(tmp_path)
    assert found is True
    assert spdx == expected_spdx


def test_detect_license_no_file(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("no license here\n", encoding="utf-8")
    found, spdx = detect_license(tmp_path)
    assert found is False
    assert spdx is None


def test_clone_repo_detects_mit_license(bare_repo: Path, dest: Path) -> None:
    """End-to-end: clone_repo itself returns the detected SPDX id."""
    local_runner = LocalGitRunner(bare_repo, _FAKE_URL)
    result = clone_repo(
        _FAKE_URL,
        dest,
        run_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        _runner=local_runner,
    )
    assert result.license_file is True
    assert result.license_spdx == "MIT"


# ---------------------------------------------------------------------------
# 4. days_dead computed from a fixed run_date
# ---------------------------------------------------------------------------


def test_days_dead_from_fixed_run_date(bare_repo: Path, dest: Path) -> None:
    """The tip commit is 2019-07-01T12:00Z; run_date is 2024-07-01T00:00Z.

    timedelta.days truncates to whole days: (2024-07-01 00:00) - (2019-07-01 12:00)
    = 4 years, 364 days, 12 hours → 1826 whole days.
    2020 and 2024 are both leap years, so 5 * 365 + 2 = 1827 calendar days
    between the two July-1 dates, minus 1 because the commit is 12 h into the
    day and the run_date is at midnight → 1826.
    """
    local_runner = LocalGitRunner(bare_repo, _FAKE_URL)
    run_date = datetime(2024, 7, 1, tzinfo=timezone.utc)
    result = clone_repo(_FAKE_URL, dest, run_date=run_date, _runner=local_runner)
    assert result.days_dead == 1826


def test_days_dead_zero_when_run_date_equals_commit(bare_repo: Path, dest: Path) -> None:
    local_runner = LocalGitRunner(bare_repo, _FAKE_URL)
    # Exact same day as the tip commit — should be 0.
    run_date = datetime(2019, 7, 1, 12, 0, 0, tzinfo=timezone.utc)
    result = clone_repo(_FAKE_URL, dest, run_date=run_date, _runner=local_runner)
    assert result.days_dead == 0


def test_days_dead_never_negative(bare_repo: Path, dest: Path) -> None:
    local_runner = LocalGitRunner(bare_repo, _FAKE_URL)
    # run_date before the last commit — clamped to 0.
    run_date = datetime(2010, 1, 1, tzinfo=timezone.utc)
    result = clone_repo(_FAKE_URL, dest, run_date=run_date, _runner=local_runner)
    assert result.days_dead == 0


# ---------------------------------------------------------------------------
# 5. Hosted mode allowlist
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_manifest(tmp_path: Path) -> Path:
    """A minimal manifest containing exactly one allowed URL."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({
            "schema_version": 1,
            "tombs": [
                {"url": "https://github.com/allowed/repo"},
                {"url": "https://github.com/also/allowed"},
            ],
        }),
        encoding="utf-8",
    )
    return manifest


def test_load_allowlist_reads_urls(tmp_manifest: Path) -> None:
    allowlist = load_allowlist(tmp_manifest)
    assert "https://github.com/allowed/repo" in allowlist
    assert "https://github.com/also/allowed" in allowlist
    assert len(allowlist) == 2


def test_load_allowlist_missing_file_returns_empty(tmp_path: Path) -> None:
    allowlist = load_allowlist(tmp_path / "nonexistent.json")
    assert allowlist == frozenset()


def test_load_allowlist_malformed_json_returns_empty(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    assert load_allowlist(bad) == frozenset()


def test_hosted_mode_rejects_unlisted_url(
    monkeypatch: pytest.MonkeyPatch,
    tmp_manifest: Path,
    dest: Path,
) -> None:
    monkeypatch.setattr("app.autopsy.clone._HOSTED_MODE", True)

    unlisted = "https://github.com/not/allowed"
    with pytest.raises(CloneError) as exc_info:
        clone_repo(unlisted, dest, manifest_path=tmp_manifest)
    assert exc_info.value.kind == "not-allowlisted"


def test_hosted_mode_accepts_listed_url(
    monkeypatch: pytest.MonkeyPatch,
    bare_repo: Path,
    tmp_manifest: Path,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("app.autopsy.clone._HOSTED_MODE", True)

    # The manifest URL we'll use; the runner redirects it to the local bare repo.
    listed_url = "https://github.com/allowed/repo"
    local_runner = LocalGitRunner(bare_repo, listed_url)
    clone_dest = tmp_path / "hosted-clone"

    result = clone_repo(
        listed_url,
        clone_dest,
        run_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        manifest_path=tmp_manifest,
        _runner=local_runner,
    )
    assert result.repo_url == listed_url


def test_hosted_mode_off_does_not_check_allowlist(
    monkeypatch: pytest.MonkeyPatch,
    bare_repo: Path,
    tmp_manifest: Path,
    dest: Path,
) -> None:
    monkeypatch.setattr("app.autopsy.clone._HOSTED_MODE", False)

    unlisted = "https://github.com/example/dead-repo"
    local_runner = LocalGitRunner(bare_repo, unlisted)
    # Should not raise even though the URL isn't in the manifest.
    result = clone_repo(
        unlisted,
        dest,
        run_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        manifest_path=tmp_manifest,
        _runner=local_runner,
    )
    assert result.repo_url == unlisted
