"""Patch applier: path safety, size limits, atomic apply, revert, no-op detection, diff.

Self-contained (no git). All new contents are computed in memory first; files are
written only if every edit is valid. The returned receipt holds the original bytes
of every touched file (or ``None`` if it did not exist) plus the directories the
apply created, so ``revert`` restores the tree exactly.

Public API
----------
apply_patch(workspace, patch) -> ApplyResult(changed, diff, receipt)
revert(workspace, receipt)
PatchRejected(reason)  - raised, with nothing written, when a patch is invalid
"""
from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.fixers.base import FileEdit, Patch

MAX_FILE_BYTES = 1024 * 1024  # 1 MB per file
MAX_PATCH_BYTES = 256 * 1024  # 256 KB of edit payload per patch

_LINE_RE = re.compile(r"[^\n]*\n|[^\n]+")


class PatchRejected(Exception):
    """A patch was refused. The workspace is left untouched."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Receipt:
    """Everything needed to undo one apply."""

    # relative posix path -> original bytes, or None if the file did not exist
    originals: dict[str, bytes | None] = field(default_factory=dict)
    # directories created by the apply, in creation order (relative posix paths)
    created_dirs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApplyResult:
    changed: bool
    diff: str
    receipt: Receipt


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------


def _parts(rel_path: str) -> list[str]:
    """Validate the syntax of *rel_path* and return its normalized components."""
    if not isinstance(rel_path, str) or not rel_path:
        raise PatchRejected("empty path")
    if "\x00" in rel_path:
        raise PatchRejected(f"NUL byte in path {rel_path!r}")
    win = PureWindowsPath(rel_path)
    if (
        PurePosixPath(rel_path).is_absolute()
        or win.is_absolute()
        or win.drive
        or rel_path.startswith(("/", "\\"))
    ):
        raise PatchRejected(f"absolute path not allowed: {rel_path!r}")
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts:
        raise PatchRejected(f"empty path {rel_path!r}")
    if ".." in parts:
        raise PatchRejected(f"'..' component not allowed: {rel_path!r}")
    # Windows ignores trailing dots/spaces, so ".git." is ".git" there.
    if any(p.rstrip(". ").lower() == ".git" for p in parts):
        raise PatchRejected(f"path under .git not allowed: {rel_path!r}")
    return parts


def _resolve(root: Path, rel_path: str) -> tuple[str, Path]:
    """Return (relative posix key, absolute path); reject escapes via symlinks."""
    parts = _parts(rel_path)
    target = root.joinpath(*parts)
    try:
        target.resolve().relative_to(root)
    except ValueError:
        raise PatchRejected(f"path resolves outside the workspace: {rel_path!r}") from None
    return "/".join(parts), target


# ---------------------------------------------------------------------------
# In-memory computation
# ---------------------------------------------------------------------------


def _decode(data: bytes, key: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise PatchRejected(f"{key} is not valid UTF-8") from None


def _payload_size(edits: tuple[FileEdit, ...]) -> int:
    total = 0
    for e in edits:
        for s in (e.old, e.new, e.content):
            if s is not None:
                total += len(s.encode("utf-8", errors="surrogatepass"))
    return total


def _apply_edit(edit: FileEdit, key: str, data: bytes | None) -> bytes | None:
    kind = edit.kind
    if kind == "write_file":
        assert edit.content is not None
        return edit.content.encode("utf-8")
    if kind == "delete_file":
        return None

    if data is None:
        raise PatchRejected(f"{kind}: file does not exist: {key}")
    text = _decode(data, key)

    if kind == "replace_text":
        assert edit.old is not None and edit.new is not None
        if edit.old == "":
            raise PatchRejected(f"replace_text in {key}: 'old' must not be empty")
        found = text.count(edit.old)
        if found != edit.count:
            raise PatchRejected(
                f"replace_text in {key}: expected {edit.count} occurrence(s) "
                f"of the old text, found {found}"
            )
        return text.replace(edit.old, edit.new).encode("utf-8")

    # delete_lines
    assert edit.start is not None and edit.end is not None
    lines = _LINE_RE.findall(text)
    if edit.end > len(lines):
        raise PatchRejected(
            f"delete_lines in {key}: range {edit.start}-{edit.end} is outside "
            f"the file's {len(lines)} line(s)"
        )
    del lines[edit.start - 1 : edit.end]
    return "".join(lines).encode("utf-8")


def _plan(root: Path, patch: Patch) -> tuple[dict[str, bytes | None], dict[str, bytes | None], dict[str, Path]]:
    """Validate every edit and return (originals, finals, paths) without writing."""
    if _payload_size(patch.file_edits) > MAX_PATCH_BYTES:
        raise PatchRejected(f"patch exceeds {MAX_PATCH_BYTES} bytes")

    originals: dict[str, bytes | None] = {}
    finals: dict[str, bytes | None] = {}
    paths: dict[str, Path] = {}
    seen: dict[str, str] = {}  # normcase(key) -> canonical key (case-insensitive file systems)

    for edit in patch.file_edits:
        key, path = _resolve(root, edit.path)
        canon = seen.setdefault(os.path.normcase(key), key)
        key = canon
        if key not in originals:
            if path.exists() and not path.is_file():
                raise PatchRejected(f"not a regular file: {key}")
            if path.is_file():
                if path.stat().st_size > MAX_FILE_BYTES:
                    raise PatchRejected(f"file exceeds {MAX_FILE_BYTES} bytes: {key}")
                originals[key] = path.read_bytes()
            else:
                originals[key] = None
            finals[key] = originals[key]
            paths[key] = path

        new = _apply_edit(edit, key, finals[key])
        if new is not None and len(new) > MAX_FILE_BYTES:
            raise PatchRejected(f"resulting file exceeds {MAX_FILE_BYTES} bytes: {key}")
        finals[key] = new

    return originals, finals, paths


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------


def _lines(data: bytes | None) -> list[str]:
    out = []
    for line in _LINE_RE.findall((data or b"").decode("utf-8", errors="replace")):
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return out


def _diff(key: str, before: bytes | None, after: bytes | None) -> str:
    return "".join(
        difflib.unified_diff(
            _lines(before),
            _lines(after),
            fromfile="/dev/null" if before is None else f"a/{key}",
            tofile="/dev/null" if after is None else f"b/{key}",
        )
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _missing_dirs(root: Path, path: Path) -> list[Path]:
    missing = []
    d = path.parent
    while d != root and not d.exists():
        missing.append(d)
        d = d.parent
    return list(reversed(missing))


def _restore(root: Path, receipt: Receipt) -> None:
    for key, original in receipt.originals.items():
        _, path = _resolve(root, key)
        if original is None:
            if path.exists():
                path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
    for key in reversed(receipt.created_dirs):
        _, d = _resolve(root, key)
        try:
            d.rmdir()
        except OSError:
            pass  # not empty or already gone; leave it


def check_patch(workspace: Path, patch: Patch) -> None:
    """Dry run: raise PatchRejected exactly as ``apply_patch`` would, writing nothing."""
    _plan(Path(workspace).resolve(), patch)


def apply_patch(workspace: Path, patch: Patch) -> ApplyResult:
    """Apply *patch* atomically. Raises PatchRejected, writing nothing, if invalid."""
    root = Path(workspace).resolve()
    originals, finals, paths = _plan(root, patch)

    changed_keys = [k for k in originals if originals[k] != finals[k]]
    if not changed_keys:
        return ApplyResult(False, "", Receipt())

    created: list[str] = []
    for key in changed_keys:
        if finals[key] is not None:
            for d in _missing_dirs(root, paths[key]):
                rel = d.relative_to(root).as_posix()
                if rel not in created:
                    created.append(rel)
    receipt = Receipt({k: originals[k] for k in changed_keys}, tuple(created))

    try:
        for key in changed_keys:
            data = finals[key]
            if data is None:
                paths[key].unlink()
            else:
                paths[key].parent.mkdir(parents=True, exist_ok=True)
                paths[key].write_bytes(data)
    except OSError as exc:
        _restore(root, receipt)
        raise PatchRejected(f"write failed, patch rolled back: {exc}") from exc

    diff = "".join(_diff(k, originals[k], finals[k]) for k in changed_keys)
    return ApplyResult(True, diff, receipt)


def revert(workspace: Path, receipt: Receipt) -> None:
    """Restore the workspace to its state before the apply that produced *receipt*."""
    _restore(Path(workspace).resolve(), receipt)
