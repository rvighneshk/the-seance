"""Ritual workspace: a private git repository holding the files being resurrected.

The workspace is a copy of the clone's working tree at the pinned SHA, **without the
clone's own ``.git``** (and without any nested ``.git``), initialised as a brand-new
repository with one ``baseline`` commit. Because the repository is fresh, git on the
host never reads hooks, filters or config supplied by the target repo, and no command
from the repository is ever executed here. Extra hardening:

* ``git init --template=`` (no sample hooks), ``core.autocrlf=false``,
  ``core.safecrlf=false`` and ``core.fsmonitor=false`` on every call;
* the user's and system git config are ignored (``GIT_CONFIG_GLOBAL``/``NOSYSTEM``);
* ``.git/info/attributes`` switches off ``text``/``eol``/``filter`` handling for all
  paths, so a ``.gitattributes`` file from the repo cannot change bytes or name a filter;
* files are staged with ``--force`` so ``.gitignore`` cannot hide a change;
* symbolic links in the source are skipped, never followed.

Every applied patch becomes one commit (``ritual: attempt N <fixer_id>``), including
patches that only change the build environment (empty commit), so ``revert_last`` is
always "undo the last apply". Reverting uses the applier's receipt (exact original
bytes) and then moves the git branch back one commit.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from app.fixers.apply import ApplyResult, Receipt, _plan, apply_patch, revert
from app.fixers.base import Patch

GIT_TIMEOUT_S = 60
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ATTRIBUTES = "* -text -eol -filter -ident -working-tree-encoding\n"
_USER_NAME = "The Seance"
_USER_EMAIL = "ritual@seance.invalid"


class WorkspaceError(RuntimeError):
    """A workspace operation failed (git error, bad id, nothing to revert)."""


@dataclass(frozen=True)
class _Entry:
    attempt: int
    fixer_id: str
    receipt: Receipt


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return env


def _on_rm_error(func, path, _exc_info) -> None:  # type: ignore[no-untyped-def]
    """Clear the read-only bit (git object files on Windows) and retry."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _copy_tree(source: Path, dest: Path) -> None:
    """Copy regular files and directories, skipping every ``.git`` (dir or file) and symlinks."""
    for current, dirs, files in os.walk(source, followlinks=False):
        here = Path(current)
        rel = here.relative_to(source)
        dirs[:] = [
            d for d in dirs if d.lower() != ".git" and not (here / d).is_symlink()
        ]
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for name in files:
            src = here / name
            if name.lower() == ".git" or src.is_symlink() or not src.is_file():
                continue
            shutil.copyfile(src, dest / rel / name)


class Workspace:
    """A git-backed working copy. Create with :meth:`create`."""

    def __init__(self, path: Path, baseline: str) -> None:
        self._path = path
        self._baseline = baseline
        self._history: list[_Entry] = []
        self._cleaned = False

    # -- construction -------------------------------------------------------

    @classmethod
    def create(cls, source: Path, base_dir: Path, workspace_id: str | None = None) -> Workspace:
        """Copy *source* into ``base_dir/<id>/`` and commit it as ``baseline``."""
        source = Path(source).resolve()
        if not source.is_dir():
            raise WorkspaceError(f"source is not a directory: {source}")
        wid = uuid.uuid4().hex[:12] if workspace_id is None else workspace_id
        if not _ID_RE.fullmatch(wid):
            raise WorkspaceError(f"invalid workspace id: {wid!r}")
        base_dir = Path(base_dir).resolve()
        path = base_dir / wid
        if path.exists():
            raise WorkspaceError(f"workspace already exists: {wid}")
        if path == source or source in path.parents:
            raise WorkspaceError("workspace must not be inside the source tree")

        path.mkdir(parents=True)
        try:
            _copy_tree(source, path)
            ws = cls(path, "")
            ws._git("init", "--quiet", "--template=")
            ws._git("config", "user.name", _USER_NAME)
            ws._git("config", "user.email", _USER_EMAIL)
            ws._git("config", "commit.gpgsign", "false")
            info = path / ".git" / "info"
            info.mkdir(parents=True, exist_ok=True)
            (info / "attributes").write_text(_ATTRIBUTES, encoding="utf-8", newline="")
            ws._commit("baseline")
            ws._baseline = ws._git("rev-parse", "HEAD").decode("ascii").strip()
        except BaseException:
            shutil.rmtree(path, onerror=_on_rm_error)
            raise
        return ws

    # -- properties ---------------------------------------------------------

    @property
    def path(self) -> Path:
        return self._path

    @property
    def baseline_sha(self) -> str:
        return self._baseline

    @property
    def history(self) -> tuple[tuple[int, str], ...]:
        """(attempt, fixer_id) of every applied, not reverted patch, oldest first."""
        return tuple((e.attempt, e.fixer_id) for e in self._history)

    # -- git plumbing -------------------------------------------------------

    def _git(self, *args: str) -> bytes:
        cmd = [
            "git",
            "-c", "core.autocrlf=false",
            "-c", "core.safecrlf=false",
            "-c", "core.fsmonitor=false",
            "-c", "core.quotepath=false",
            *args,
        ]  # fmt: skip
        try:
            proc = subprocess.run(
                cmd,
                cwd=self._path,
                env=_git_env(),
                capture_output=True,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WorkspaceError(f"git {args[0]} failed to run: {exc}") from exc
        if proc.returncode != 0:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
            raise WorkspaceError(f"git {args[0]} exited with {proc.returncode}: {detail}")
        return proc.stdout

    def _commit(self, message: str, paths: Iterable[str] | None = None) -> None:
        """Commit. ``paths=None`` stages everything (baseline only); otherwise only *paths*.

        Patches stage only the files they changed: builds run in this directory, so it also
        holds build output (``build/``, ``*.egg-info``) that must never enter the patch.
        """
        if paths is None:
            self._git("add", "-A", "--force")
        else:
            staged = sorted(paths)
            if staged:
                self._git("add", "-A", "--force", "--", *staged)
        self._git("commit", "--quiet", "--allow-empty", "--no-verify", "--no-gpg-sign", "-m", message)

    # -- operations ---------------------------------------------------------

    def would_change(self, patch: Patch) -> bool:
        """Dry run: would the patch's *file edits* change any file? Writes nothing.

        Raises ``PatchRejected`` for an invalid patch. A patch with only environment
        changes returns False here; the caller must compare its env with the recipe.
        """
        originals, finals, _ = _plan(self._path.resolve(), patch)
        return any(originals[k] != finals[k] for k in originals)

    def apply(self, patch: Patch, attempt: int) -> ApplyResult:
        """Apply *patch* and commit it as ``ritual: attempt N <fixer_id>``.

        ``PatchRejected`` propagates with nothing written and nothing committed.
        """
        result = apply_patch(self._path, patch)
        try:
            self._commit(f"ritual: attempt {attempt} {patch.fixer_id}", result.receipt.originals.keys())
        except WorkspaceError:
            revert(self._path, result.receipt)
            raise
        self._history.append(_Entry(attempt, patch.fixer_id, result.receipt))
        return result

    def revert_last(self) -> None:
        """Undo the most recent :meth:`apply`: exact bytes restored, commit dropped."""
        if not self._history:
            raise WorkspaceError("nothing to revert")
        entry = self._history[-1]
        revert(self._path, entry.receipt)
        self._git("reset", "--quiet", "--hard", "HEAD~1")
        self._history.pop()

    def diff(self) -> str:
        """Unified diff from the baseline commit to HEAD (the deliverable patch)."""
        out = self._git(
            "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--binary",
            self._baseline, "HEAD",
        )  # fmt: skip
        return out.decode("utf-8", errors="replace")

    def cleanup(self) -> None:
        """Delete the workspace directory. Safe to call more than once."""
        if self._path.exists():
            shutil.rmtree(self._path, onerror=_on_rm_error)
        self._cleaned = True

    def __enter__(self) -> Workspace:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.cleanup()
