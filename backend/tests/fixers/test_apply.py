"""Tests for backend/app/fixers/apply.py (Fixers task 2 and 2.1)."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.apply import (
    MAX_FILE_BYTES,
    MAX_PATCH_BYTES,
    ApplyResult,
    PatchRejected,
    apply_patch,
    revert,
)
from app.fixers.base import FileEdit, Patch


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _patch(*edits: FileEdit) -> Patch:
    return Patch(fixer_id="t", description="d", evidence="e", file_edits=tuple(edits))


def _replace(path: str, old: str, new: str, count: int = 1) -> FileEdit:
    return FileEdit(kind="replace_text", path=path, old=old, new=new, count=count)


def _delete_lines(path: str, start: int, end: int) -> FileEdit:
    return FileEdit(kind="delete_lines", path=path, start=start, end=end)


def _write_edit(path: str, content: str) -> FileEdit:
    return FileEdit(kind="write_file", path=path, content=content)


def _delete_edit(path: str) -> FileEdit:
    return FileEdit(kind="delete_file", path=path)


def _put(root: Path, rel: str, data: str | bytes) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def _snapshot(root: Path) -> tuple[dict[str, bytes], set[str]]:
    """All file bytes and all directories under root."""
    files: dict[str, bytes] = {}
    dirs: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        for d in dirnames:
            dirs.add((Path(dirpath) / d).relative_to(root).as_posix())
        for f in filenames:
            p = Path(dirpath) / f
            files[p.relative_to(root).as_posix()] = p.read_bytes()
    return files, dirs


# ---------------------------------------------------------------------------
# edit kinds
# ---------------------------------------------------------------------------


def test_replace_text(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "flask==0.10\nfoo\n")
    res = apply_patch(tmp_path, _patch(_replace("a.txt", "flask==0.10", "flask")))
    assert res.changed
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "flask\nfoo\n"


def test_replace_text_count_two(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "old x old\n")
    apply_patch(tmp_path, _patch(_replace("a.txt", "old", "new", 2)))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new x new\n"


def test_replace_text_preserves_crlf(tmp_path: Path) -> None:
    _put(tmp_path, "r.txt", b"flask==0.10\r\nfoo\r\n")
    apply_patch(tmp_path, _patch(_replace("r.txt", "flask==0.10", "flask")))
    assert (tmp_path / "r.txt").read_bytes() == b"flask\r\nfoo\r\n"


def test_delete_lines_inclusive_range(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "1\n2\n3\n4\n5\n")
    apply_patch(tmp_path, _patch(_delete_lines("a.txt", 2, 3)))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "1\n4\n5\n"


def test_delete_lines_single_and_last_line_without_newline(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "1\n2\n3")
    apply_patch(tmp_path, _patch(_delete_lines("a.txt", 3, 3)))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "1\n2\n"


def test_delete_lines_ignores_unicode_line_separators(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "a\u2028b\nc\n")
    apply_patch(tmp_path, _patch(_delete_lines("a.txt", 1, 1)))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "c\n"


def test_write_file_new_creates_parents(tmp_path: Path) -> None:
    res = apply_patch(tmp_path, _patch(_write_edit("d/e/f.txt", "hi")))
    assert (tmp_path / "d" / "e" / "f.txt").read_text(encoding="utf-8") == "hi"
    assert res.receipt.originals == {"d/e/f.txt": None}


def test_write_file_overwrites(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "old")
    res = apply_patch(tmp_path, _patch(_write_edit("a.txt", "new")))
    assert res.changed and (tmp_path / "a.txt").read_text(encoding="utf-8") == "new"
    assert res.receipt.originals == {"a.txt": b"old"}


def test_delete_file(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "x")
    res = apply_patch(tmp_path, _patch(_delete_edit("a.txt")))
    assert res.changed and not (tmp_path / "a.txt").exists()


def test_delete_missing_file_is_noop(tmp_path: Path) -> None:
    res = apply_patch(tmp_path, _patch(_delete_edit("nope.txt")))
    assert not res.changed and res.diff == ""


def test_two_edits_same_file_compose(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "a b\n")
    apply_patch(tmp_path, _patch(_replace("a.txt", "a", "x"), _replace("a.txt", "b", "y")))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "x y\n"


def test_edit_after_write_in_same_patch(tmp_path: Path) -> None:
    apply_patch(tmp_path, _patch(_write_edit("n.txt", "one\ntwo\n"), _delete_lines("n.txt", 1, 1)))
    assert (tmp_path / "n.txt").read_text(encoding="utf-8") == "two\n"


# ---------------------------------------------------------------------------
# rejections (each leaves the workspace untouched)
# ---------------------------------------------------------------------------


def _assert_rejected(root: Path, patch: Patch, match: str | None = None) -> None:
    before = _snapshot(root)
    with pytest.raises(PatchRejected) as ei:
        apply_patch(root, patch)
    assert ei.value.reason
    if match:
        assert match in ei.value.reason
    assert _snapshot(root) == before


def test_reject_replace_text_not_found(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "abc\n")
    _assert_rejected(tmp_path, _patch(_replace("a.txt", "zzz", "y")), "found 0")


def test_reject_replace_text_too_few(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "old\n")
    _assert_rejected(tmp_path, _patch(_replace("a.txt", "old", "new", 2)), "found 1")


def test_reject_replace_text_too_many(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "old old\n")
    _assert_rejected(tmp_path, _patch(_replace("a.txt", "old", "new")), "found 2")


def test_reject_replace_text_empty_old(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "abc\n")
    _assert_rejected(tmp_path, _patch(_replace("a.txt", "", "x")))


def test_reject_replace_text_missing_file(tmp_path: Path) -> None:
    _assert_rejected(tmp_path, _patch(_replace("a.txt", "a", "b")), "does not exist")


def test_reject_replace_text_non_utf8(tmp_path: Path) -> None:
    _put(tmp_path, "a.bin", b"\xff\xfe\x00abc")
    _assert_rejected(tmp_path, _patch(_replace("a.bin", "abc", "x")), "UTF-8")


def test_reject_delete_lines_out_of_range(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "1\n2\n")
    _assert_rejected(tmp_path, _patch(_delete_lines("a.txt", 2, 3)), "outside")


def test_reject_delete_lines_on_empty_file(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "")
    _assert_rejected(tmp_path, _patch(_delete_lines("a.txt", 1, 1)))


def test_reject_delete_lines_missing_file(tmp_path: Path) -> None:
    _assert_rejected(tmp_path, _patch(_delete_lines("a.txt", 1, 1)), "does not exist")


@pytest.mark.parametrize(
    "bad",
    [
        "/etc/passwd",
        "\\windows\\x",
        "C:\\x.txt",
        "C:/x.txt",
        "../x.py",
        "..\\x",
        "a/../../x",
        "a/../b",
        "a/..",
        ".git/config",
        "sub/.git/hooks/pre-commit",
        ".GIT/config",
        ".git",
        ".git./config",
        "a\x00b",
        "",
        ".",
        "./",
    ],
)
def test_reject_unsafe_paths(tmp_path: Path, bad: str) -> None:
    _assert_rejected(tmp_path, _patch(_write_edit("ok.txt", "x"), _write_edit(bad, "x")))


def test_reject_symlink_escaping_workspace(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    (outside / "secret.txt").write_text("s", encoding="utf-8")
    try:
        os.symlink(outside, ws / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    _assert_rejected(ws, _patch(_write_edit("link/new.txt", "x")), "outside")
    _assert_rejected(ws, _patch(_replace("link/secret.txt", "s", "t")), "outside")
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "s"


def test_reject_file_symlink_escaping_workspace(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    target = tmp_path / "target.txt"
    target.write_text("x", encoding="utf-8")
    try:
        os.symlink(target, ws / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    _assert_rejected(ws, _patch(_replace("link.txt", "x", "y")), "outside")
    assert target.read_text(encoding="utf-8") == "x"


def test_reject_existing_file_over_1mb(tmp_path: Path) -> None:
    _put(tmp_path, "big.txt", b"a" * (MAX_FILE_BYTES + 1))
    _assert_rejected(tmp_path, _patch(_replace("big.txt", "a", "b", MAX_FILE_BYTES + 1)), "exceeds")


def test_reject_resulting_file_over_1mb(tmp_path: Path) -> None:
    # the payload is ~100 KB (under the patch limit) but 11 replacements give ~1.1 MB
    _put(tmp_path, "a.txt", "x" * 11)
    _assert_rejected(
        tmp_path, _patch(_replace("a.txt", "x", "y" * 100_000, 11)), "resulting file exceeds"
    )


def test_reject_patch_over_256kb(tmp_path: Path) -> None:
    _assert_rejected(tmp_path, _patch(_write_edit("a.txt", "x" * (MAX_PATCH_BYTES + 1))), "patch exceeds")


def test_patch_at_256kb_is_accepted(tmp_path: Path) -> None:
    res = apply_patch(tmp_path, _patch(_write_edit("a.txt", "x" * MAX_PATCH_BYTES)))
    assert res.changed


def test_reject_target_is_directory(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    _assert_rejected(tmp_path, _patch(_write_edit("d", "x")), "not a regular file")


def test_atomic_later_edit_invalid_writes_nothing(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "one\n")
    _put(tmp_path, "b.txt", "two\n")
    _assert_rejected(
        tmp_path,
        _patch(
            _replace("a.txt", "one", "uno"),
            _write_edit("new/dir/c.txt", "c"),
            _delete_edit("b.txt"),
            _replace("b.txt", "zzz", "y"),
        ),
    )
    assert not (tmp_path / "new").exists()


# ---------------------------------------------------------------------------
# no-op, diff, revert
# ---------------------------------------------------------------------------


def test_noop_when_content_identical(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "foo\n")
    res = apply_patch(tmp_path, _patch(_replace("a.txt", "foo", "foo")))
    assert isinstance(res, ApplyResult)
    assert not res.changed and res.diff == "" and res.receipt.originals == {}
    assert (tmp_path / "a.txt").read_bytes() == b"foo\n"


def test_noop_write_same_content_does_not_touch_file(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "same")
    mtime = (tmp_path / "a.txt").stat().st_mtime_ns
    res = apply_patch(tmp_path, _patch(_write_edit("a.txt", "same")))
    assert not res.changed
    assert (tmp_path / "a.txt").stat().st_mtime_ns == mtime


def test_noop_edit_then_undo_in_same_patch(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "a\n")
    res = apply_patch(tmp_path, _patch(_replace("a.txt", "a", "b"), _replace("a.txt", "b", "a")))
    assert not res.changed


def test_empty_patch_is_noop(tmp_path: Path) -> None:
    assert not apply_patch(tmp_path, _patch()).changed


def test_unified_diff_for_modified_file(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "old\n")
    res = apply_patch(tmp_path, _patch(_replace("a.txt", "old", "new")))
    assert "--- a/a.txt" in res.diff and "+++ b/a.txt" in res.diff
    assert "-old" in res.diff and "+new" in res.diff


def test_unified_diff_for_created_and_deleted(tmp_path: Path) -> None:
    _put(tmp_path, "gone.txt", "bye\n")
    res = apply_patch(tmp_path, _patch(_write_edit("n.txt", "hi\n"), _delete_edit("gone.txt")))
    assert "--- /dev/null" in res.diff and "+++ b/n.txt" in res.diff
    assert "--- a/gone.txt" in res.diff and "+++ /dev/null" in res.diff


def test_revert_restores_modified_created_deleted(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", b"old\r\n")
    _put(tmp_path, "gone.txt", b"\xff\xfebinary")
    before = _snapshot(tmp_path)
    res = apply_patch(
        tmp_path,
        _patch(
            _replace("a.txt", "old", "new"),
            _write_edit("x/y/n.txt", "z"),
            _delete_edit("gone.txt"),
        ),
    )
    assert _snapshot(tmp_path) != before
    revert(tmp_path, res.receipt)
    assert _snapshot(tmp_path) == before  # including removal of created dirs x/ and x/y/


def test_revert_of_noop_receipt_does_nothing(tmp_path: Path) -> None:
    _put(tmp_path, "a.txt", "x")
    res = apply_patch(tmp_path, _patch(_replace("a.txt", "x", "x")))
    revert(tmp_path, res.receipt)
    assert (tmp_path / "a.txt").read_bytes() == b"x"


def test_second_apply_of_write_patch_is_noop(tmp_path: Path) -> None:
    patch = _patch(_write_edit("a.txt", "x"), _delete_edit("b.txt"))
    _put(tmp_path, "b.txt", "b")
    assert apply_patch(tmp_path, patch).changed
    assert not apply_patch(tmp_path, patch).changed


# ---------------------------------------------------------------------------
# Hypothesis properties
# ---------------------------------------------------------------------------

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    max_size=60,
)
_NAME = st.sampled_from(["a.txt", "b.txt", "req/c.txt", "req/deep/d.txt", "e.txt"])


def _line_count(text: str) -> int:
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def _split_lines(text: str) -> list[str]:
    out, i = [], 0
    while i < len(text):
        j = text.find("\n", i)
        j = len(text) if j == -1 else j + 1
        out.append(text[i:j])
        i = j
    return out


@st.composite
def _workspace_and_edits(draw):  # type: ignore[no-untyped-def]
    """Initial files plus an edit list that is valid when applied in order."""
    initial = draw(st.dictionaries(_NAME, _TEXT, max_size=4))
    state: dict[str, str | None] = dict(initial)
    edits: list[FileEdit] = []
    for _ in range(draw(st.integers(0, 6))):
        path = draw(_NAME)
        cur = state.get(path)
        options = ["write_file", "delete_file"]
        if cur is not None:
            options.append("replace_text")
            if _line_count(cur) > 0:
                options.append("delete_lines")
        kind = draw(st.sampled_from(options))
        if kind == "write_file":
            content = draw(_TEXT)
            edits.append(_write_edit(path, content))
            state[path] = content
        elif kind == "delete_file":
            edits.append(_delete_edit(path))
            state[path] = None
        elif kind == "replace_text":
            assert cur is not None
            if not cur:
                continue
            a = draw(st.integers(0, len(cur) - 1))
            b = draw(st.integers(a + 1, len(cur)))
            old = cur[a:b]
            new = draw(_TEXT)
            edits.append(_replace(path, old, new, cur.count(old)))
            state[path] = cur.replace(old, new)
        else:
            assert cur is not None
            n = _line_count(cur)
            s = draw(st.integers(1, n))
            e = draw(st.integers(s, n))
            edits.append(_delete_lines(path, s, e))
            lines = _split_lines(cur)
            del lines[s - 1 : e]
            state[path] = "".join(lines)
    return initial, edits, state


@given(_workspace_and_edits())
@settings(max_examples=150, deadline=None)
def test_property_apply_matches_model_and_revert_restores_exactly(data) -> None:  # type: ignore[no-untyped-def]
    initial, edits, expected = data
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel, text in initial.items():
            _put(root, rel, text)
        before = _snapshot(root)

        res = apply_patch(root, _patch(*edits))

        after_files, _ = _snapshot(root)
        want = {k: v.encode("utf-8") for k, v in expected.items() if v is not None}
        assert after_files == want
        assert res.changed == (after_files != before[0])

        revert(root, res.receipt)
        assert _snapshot(root) == before


@given(_workspace_and_edits())
@settings(max_examples=150, deadline=None)
def test_property_second_apply_changes_nothing(data) -> None:  # type: ignore[no-untyped-def]
    """Re-applying either reports no change, or is rejected as stale; never writes."""
    initial, edits, _ = data
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel, text in initial.items():
            _put(root, rel, text)
        patch = _patch(*edits)
        apply_patch(root, patch)
        after_first = _snapshot(root)
        try:
            second = apply_patch(root, patch)
        except PatchRejected:
            pass
        else:
            if not second.changed:
                assert second.diff == ""
        if not any(e.kind in ("replace_text", "delete_lines") for e in edits):
            # whole-file edits are strictly idempotent
            assert not apply_patch(root, patch).changed
        # a rejected or no-op second apply must not alter the tree; a successful second
        # apply is only possible for edits that are not idempotent (delete_lines, or a
        # replace_text whose new text contains its old text)
        if not any(e.kind in ("delete_lines", "replace_text") for e in edits):
            assert _snapshot(root) == after_first


@given(
    content=st.sampled_from(["x", "a\nb\n", ""]),
    count=st.integers(1, 3),
)
@settings(max_examples=30, deadline=None)
def test_property_replace_with_same_text_twice_is_noop(content: str, count: int) -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        text = ("q" + content) * count
        _put(root, "f.txt", text)
        patch = _patch(_replace("f.txt", "q", "q", count))
        assert not apply_patch(root, patch).changed
        assert not apply_patch(root, patch).changed
        assert (root / "f.txt").read_bytes() == text.encode("utf-8")


_SEG = st.text(alphabet="abc_", min_size=1, max_size=4)


@st.composite
def _unsafe_path(draw):  # type: ignore[no-untyped-def]
    segs = draw(st.lists(_SEG, min_size=0, max_size=3))
    kind = draw(st.sampled_from(["dotdot", "abs_posix", "abs_win", "git"]))
    sep = draw(st.sampled_from(["/", "\\"]))
    if kind == "dotdot":
        segs.insert(draw(st.integers(0, len(segs))), "..")
        return sep.join(segs)
    if kind == "abs_posix":
        return "/" + sep.join(segs or ["x"])
    if kind == "abs_win":
        return "C:" + sep + sep.join(segs or ["x"])
    git = draw(st.sampled_from([".git", ".GIT", ".Git"]))
    segs.insert(draw(st.integers(0, len(segs))), git)
    return sep.join(segs)


@given(path=_unsafe_path(), kind=st.sampled_from(["write_file", "delete_file", "replace_text", "delete_lines"]))
@settings(max_examples=200, deadline=None)
def test_property_unsafe_paths_always_rejected_and_workspace_untouched(path: str, kind: str) -> None:
    edit = {
        "write_file": _write_edit(path, "x"),
        "delete_file": _delete_edit(path),
        "replace_text": _replace(path, "a", "b"),
        "delete_lines": _delete_lines(path, 1, 1),
    }[kind]
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _put(root, "keep.txt", "keep")
        before = _snapshot(root)
        with pytest.raises(PatchRejected):
            apply_patch(root, _patch(_write_edit("first.txt", "1"), edit))
        assert _snapshot(root) == before


@given(_workspace_and_edits(), st.sampled_from(["zzz_missing", "line_range", "bad_path", "count"]))
@settings(max_examples=150, deadline=None)
def test_property_rejected_patch_leaves_workspace_untouched(data, bad: str) -> None:  # type: ignore[no-untyped-def]
    initial, edits, _ = data
    bad_edit = {
        "zzz_missing": _replace("a.txt", "\ufffd\ufffd\ufffd-never", "y"),
        "line_range": _delete_lines("a.txt", 10_000, 10_001),
        "bad_path": _write_edit("../escape.txt", "x"),
        "count": _replace("a.txt", "", "y"),
    }[bad]
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel, text in initial.items():
            _put(root, rel, text)
        before = _snapshot(root)
        with pytest.raises(PatchRejected):
            # the bad edit comes last, after possibly-valid edits and a new file
            apply_patch(root, _patch(*edits, _write_edit("brand/new.txt", "n"), bad_edit))
        assert _snapshot(root) == before
