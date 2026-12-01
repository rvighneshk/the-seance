"""Tests for backend/app/ritual/workspace.py (Ritual task 3 and 3.1). Needs git on PATH."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.apply import PatchRejected
from app.fixers.base import EnvChanges, FileEdit, Patch
from app.ritual.workspace import Workspace, WorkspaceError

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

REPOS = Path(__file__).parent.parent / "fixtures" / "repos"


def snapshot(root: Path) -> dict[str, bytes]:
    """Relative posix path -> bytes for every file outside .git."""
    out: dict[str, bytes] = {}
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            p = Path(current) / name
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def git(ws: Workspace, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    done = subprocess.run(["git", *args], cwd=ws.path, env=env, capture_output=True, check=True)
    return done.stdout.decode("utf-8", errors="replace")


def patch(fixer: str, *edits: FileEdit, env: EnvChanges | None = None) -> Patch:
    return Patch(fixer_id=fixer, description="d", evidence="e", file_edits=tuple(edits), env=env or EnvChanges())


def write(path: str, content: str) -> FileEdit:
    return FileEdit(kind="write_file", path=path, content=content)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    src = tmp_path / "clone"
    shutil.copytree(REPOS / "open-data-catalog", src)  # CRLF requirements.txt
    (src / ".git").mkdir()
    (src / ".git" / "config").write_text("[core]\n\tfsmonitor = evil-command\n", encoding="utf-8")
    (src / "pkg" / "sub").mkdir(parents=True)
    (src / "pkg" / "sub" / "m.py").write_bytes("x = 'é'\r\ny = 2\r\n".encode())
    (src / "pkg" / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")  # nested .git file
    (src / "unix.txt").write_bytes(b"a\nb\n")
    (src / ".gitattributes").write_text("* text=auto eol=crlf\n*.txt filter=lfs\n", encoding="utf-8")
    (src / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (src / "ignored.txt").write_bytes(b"keep me\n")
    return src


@pytest.fixture
def ws(source: Path, tmp_path: Path) -> Workspace:
    workspace = Workspace.create(source, tmp_path / ".workspaces", "w1")
    yield workspace
    workspace.cleanup()


def expected_source(source: Path) -> dict[str, bytes]:
    snap = snapshot(source)
    return {k: v for k, v in snap.items() if not k.startswith(".git/") and k != "pkg/.git"}


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------


def test_baseline_equals_source_files_without_dot_git(source: Path, ws: Workspace) -> None:
    assert ws.path.name == "w1" and ws.path.parent.name == ".workspaces"
    assert snapshot(ws.path) == expected_source(source)
    assert b"\r\n" in (ws.path / "requirements.txt").read_bytes()
    # the clone's own .git was not copied: our repo's config does not contain it
    assert "evil-command" not in (ws.path / ".git" / "config").read_text(encoding="utf-8")
    assert not (ws.path / "pkg" / ".git").exists()


def test_baseline_commit_contains_every_file_byte_exact(ws: Workspace, source: Path) -> None:
    assert git(ws, "log", "--format=%s").strip() == "baseline"
    assert git(ws, "rev-parse", "HEAD").strip() == ws.baseline_sha
    tracked = set(git(ws, "ls-files").split())
    assert tracked == set(expected_source(source))  # includes the ignored file (staged with --force)
    assert git(ws, "status", "--porcelain").strip() == ""
    assert ws.diff() == ""
    cfg = git(ws, "config", "--local", "--list")
    assert "core.autocrlf=false" not in cfg  # passed per command, not relied on
    assert "user.name=The Seance" in cfg and "user.email=" in cfg


def test_hooks_are_not_installed_and_attributes_neutralised(ws: Workspace) -> None:
    hooks = ws.path / ".git" / "hooks"
    assert not hooks.exists() or not any(hooks.iterdir())
    assert "-text" in (ws.path / ".git" / "info" / "attributes").read_text(encoding="utf-8")


def test_create_rejects_bad_ids_existing_and_nested(source: Path, tmp_path: Path) -> None:
    base = tmp_path / "ws"
    for bad in ("..", "a/b", "a\\b", "", ".hidden", "x" * 80):
        with pytest.raises(WorkspaceError):
            Workspace.create(source, base, bad)
    first = Workspace.create(source, base, "dup")
    with pytest.raises(WorkspaceError):
        Workspace.create(source, base, "dup")
    first.cleanup()
    with pytest.raises(WorkspaceError):
        Workspace.create(tmp_path / "missing", base, "z")
    with pytest.raises(WorkspaceError):
        Workspace.create(source, source / "inside", "z")
    assert not (base / "z").exists()


def test_default_id_is_generated(source: Path, tmp_path: Path) -> None:
    a = Workspace.create(source, tmp_path / "ws")
    b = Workspace.create(source, tmp_path / "ws")
    assert a.path != b.path
    a.cleanup()
    b.cleanup()


# ---------------------------------------------------------------------------
# apply / revert_last
# ---------------------------------------------------------------------------


def test_apply_commits_with_attempt_and_fixer_label(ws: Workspace) -> None:
    result = ws.apply(patch("replace-vcs-dep", write("new.txt", "hello\r\n")), attempt=1)
    assert result.changed
    assert git(ws, "log", "-1", "--format=%s").strip() == "ritual: attempt 1 replace-vcs-dep"
    assert ws.history == ((1, "replace-vcs-dep"),)
    assert (ws.path / "new.txt").read_bytes() == b"hello\r\n"


def test_apply_then_revert_last_restores_bytes_exactly_including_crlf(ws: Workspace) -> None:
    before = snapshot(ws.path)
    ws.apply(
        patch(
            "x",
            FileEdit(kind="replace_text", path="requirements.txt", old="Django==1.5.1", new="Django==1.5.2"),
            write("pkg/sub/m.py", "changed\r\n"),
            FileEdit(kind="delete_file", path="unix.txt"),
            write("deep/new/dir/f.txt", "n\n"),
        ),
        attempt=1,
    )
    assert snapshot(ws.path) != before
    ws.revert_last()
    assert snapshot(ws.path) == before
    assert not (ws.path / "deep").exists()
    assert git(ws, "rev-parse", "HEAD").strip() == ws.baseline_sha
    assert git(ws, "status", "--porcelain").strip() == ""
    assert ws.history == () and ws.diff() == ""


def test_revert_only_the_last_of_two(ws: Workspace) -> None:
    ws.apply(patch("one", write("a.txt", "1\n")), attempt=1)
    after_first = snapshot(ws.path)
    ws.apply(patch("two", write("a.txt", "2\n"), write("b.txt", "b\n")), attempt=2)
    ws.revert_last()
    assert snapshot(ws.path) == after_first
    assert git(ws, "log", "-1", "--format=%s").strip() == "ritual: attempt 1 one"
    assert ws.history == ((1, "one"),)


def test_env_only_patch_makes_an_empty_commit_and_reverts(ws: Workspace) -> None:
    env = EnvChanges(pip_preinstall=("setuptools",), pip_flags=("--no-build-isolation",))
    result = ws.apply(patch("preinstall-build-dep", env=env), attempt=1)
    assert result.changed is False
    assert git(ws, "rev-list", "--count", "HEAD").strip() == "2"
    assert ws.diff() == ""
    ws.revert_last()
    assert git(ws, "rev-list", "--count", "HEAD").strip() == "1"


def test_rejected_patch_changes_nothing(ws: Workspace) -> None:
    before = snapshot(ws.path)
    bad = patch("x", write("ok.txt", "x"), write("../escape.txt", "x"))
    with pytest.raises(PatchRejected):
        ws.apply(bad, attempt=1)
    assert snapshot(ws.path) == before and ws.history == ()
    assert git(ws, "rev-list", "--count", "HEAD").strip() == "1"
    stale = patch("x", FileEdit(kind="replace_text", path="unix.txt", old="nope", new="y"))
    with pytest.raises(PatchRejected):
        ws.apply(stale, attempt=1)


def test_revert_with_nothing_applied_raises(ws: Workspace) -> None:
    with pytest.raises(WorkspaceError):
        ws.revert_last()


def test_gitignored_and_gitattributes_files_are_handled_byte_exact(ws: Workspace) -> None:
    ws.apply(patch("x", write("ignored.txt", "changed\r\n"), write("unix.txt", "a\r\nb\r\n")), attempt=1)
    assert (ws.path / "ignored.txt").read_bytes() == b"changed\r\n"
    assert (ws.path / "unix.txt").read_bytes() == b"a\r\nb\r\n"
    diff = ws.diff()
    assert "ignored.txt" in diff and "unix.txt" in diff
    ws.revert_last()
    assert (ws.path / "ignored.txt").read_bytes() == b"keep me\n"
    assert (ws.path / "unix.txt").read_bytes() == b"a\nb\n"


# ---------------------------------------------------------------------------
# would_change
# ---------------------------------------------------------------------------


def test_would_change_does_not_write(ws: Workspace) -> None:
    before = snapshot(ws.path)
    head = git(ws, "rev-parse", "HEAD")
    assert ws.would_change(patch("x", write("brand-new.txt", "x"))) is True
    assert ws.would_change(patch("x", write("unix.txt", "a\nb\n"))) is False  # same bytes
    assert ws.would_change(patch("x", FileEdit(kind="delete_file", path="unix.txt"))) is True
    assert ws.would_change(patch("x", FileEdit(kind="delete_file", path="absent.txt"))) is False
    assert ws.would_change(patch("x", FileEdit(kind="replace_text", path="unix.txt", old="a", new="a"))) is False
    assert ws.would_change(patch("x")) is False  # env-only patches: caller checks the recipe
    assert snapshot(ws.path) == before
    assert git(ws, "rev-parse", "HEAD") == head and ws.history == ()
    assert not (ws.path / "brand-new.txt").exists()


def test_would_change_propagates_rejection(ws: Workspace) -> None:
    with pytest.raises(PatchRejected):
        ws.would_change(patch("x", write(".git/config", "x")))


# ---------------------------------------------------------------------------
# diff
# ---------------------------------------------------------------------------


def test_diff_equals_composition_of_applied_patches(ws: Workspace, source: Path, tmp_path: Path) -> None:
    ws.apply(patch("a", write("req.txt", "one\r\ntwo\r\n"), write("unix.txt", "a\nB\n")), attempt=1)
    ws.apply(patch("b", write("req.txt", "one\r\nthree\r\n"), FileEdit(kind="delete_file", path="pkg/sub/m.py")),
             attempt=2)
    ws.apply(patch("c", write("sub/dir/new.py", "print('é')\n")), attempt=3)
    diff = ws.diff()
    assert "+three" in diff and "-y = 2" in diff and "+print('é')" in diff
    assert "ritual:" not in diff

    fresh = tmp_path / "fresh"
    shutil.copytree(source, fresh, ignore=shutil.ignore_patterns(".git"))
    (fresh / "diff.patch").write_bytes(diff.encode("utf-8"))
    subprocess.run(
        ["git", "-c", "core.autocrlf=false", "apply", "--whitespace=nowarn", "diff.patch"], cwd=fresh, check=True, capture_output=True
    )
    (fresh / "diff.patch").unlink()
    assert snapshot(fresh) == snapshot(ws.path)


def test_diff_after_revert_last_drops_that_patch(ws: Workspace) -> None:
    ws.apply(patch("a", write("one.txt", "1\n")), attempt=1)
    only_first = ws.diff()
    ws.apply(patch("b", write("two.txt", "2\n")), attempt=2)
    assert "two.txt" in ws.diff()
    ws.revert_last()
    assert ws.diff() == only_first


# ---------------------------------------------------------------------------
# cleanup
# ---------------------------------------------------------------------------


def test_cleanup_removes_directory_and_is_idempotent(source: Path, tmp_path: Path) -> None:
    workspace = Workspace.create(source, tmp_path / "ws", "gone")
    workspace.apply(patch("a", write("x.txt", "x")), attempt=1)
    assert workspace.path.exists()
    workspace.cleanup()
    assert not workspace.path.exists()
    workspace.cleanup()
    assert (tmp_path / "ws").exists()  # only the workspace directory is removed


def test_context_manager_cleans_up_on_error(source: Path, tmp_path: Path) -> None:
    created: list[Path] = []
    with pytest.raises(RuntimeError), Workspace.create(source, tmp_path / "ws", "ctx") as w:
        created.append(w.path)
        raise RuntimeError("boom")
    assert not created[0].exists()


def test_source_is_never_modified(source: Path, tmp_path: Path) -> None:
    before = snapshot(source)
    w = Workspace.create(source, tmp_path / "ws", "ro")
    w.apply(patch("a", write("requirements.txt", "changed")), attempt=1)
    w.cleanup()
    assert snapshot(source) == before


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

_paths = st.sampled_from(["a.txt", "unix.txt", "requirements.txt", "dir/b.txt", "dir/sub/c.txt", "new/x/y.py"])
_text = st.text(alphabet=st.sampled_from(list("ab \t\r\n\u00e9\u4e2d#=")), max_size=40)


@st.composite
def _edit(draw: st.DrawFn) -> FileEdit:
    path = draw(_paths)
    if draw(st.integers(0, 3)) == 0:
        return FileEdit(kind="delete_file", path=path)
    return FileEdit(kind="write_file", path=path, content=draw(_text))


_patches = st.lists(
    st.builds(
        lambda edits, n: patch(f"fx{n}", *edits),
        st.lists(_edit(), max_size=4),
        st.integers(0, 9),
    ),
    min_size=1,
    max_size=5,
)


@pytest.fixture(scope="module")
def prop_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    src = tmp_path_factory.mktemp("propsrc")
    (src / "unix.txt").write_bytes(b"a\nb\n")
    (src / "requirements.txt").write_bytes(b"Django==1.5.1\r\nPIL==1.1.7\r\n")
    (src / "dir").mkdir()
    (src / "dir" / "b.txt").write_bytes("caf\u00e9\r\n".encode())
    return src


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(patches=_patches)
def test_property_apply_all_then_revert_all_returns_baseline(
    patches: list[Patch], prop_source: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    w = Workspace.create(prop_source, tmp_path_factory.mktemp("prop"))
    try:
        baseline = snapshot(w.path)
        for n, p in enumerate(patches, start=1):
            w.apply(p, attempt=n)
        assert len(w.history) == len(patches)
        # the diff always describes the net change between baseline and the tree
        assert (w.diff() == "") == (snapshot(w.path) == baseline)
        for _ in patches:
            w.revert_last()
        assert snapshot(w.path) == baseline
        assert w.diff() == ""
        assert git(w, "rev-parse", "HEAD").strip() == w.baseline_sha
        assert git(w, "status", "--porcelain").strip() == ""
    finally:
        w.cleanup()


def test_build_output_in_the_workspace_never_enters_the_patch(ws: Workspace) -> None:
    """Seen on django-userena: the sandbox build wrote build/lib/ into /work and the patch had 124 files."""
    (ws.path / "build" / "lib").mkdir(parents=True)
    (ws.path / "build" / "lib" / "generated.py").write_text("x = 1\n", encoding="utf-8")
    (ws.path / "pkg.egg-info").mkdir()
    (ws.path / "pkg.egg-info" / "PKG-INFO").write_text("Name: pkg\n", encoding="utf-8")
    ws.apply(Patch(fixer_id="relax-pins", description="d", evidence="e",
                   file_edits=(FileEdit(kind="write_file", path="new.txt", content="hello\n"),)), 1)  # fmt: skip
    diff = ws.diff()
    assert "new.txt" in diff
    assert "build/lib" not in diff and "egg-info" not in diff


def test_a_deleted_file_is_still_committed(ws: Workspace) -> None:
    ws.apply(Patch(fixer_id="relax-pins", description="d", evidence="e",
                   file_edits=(FileEdit(kind="write_file", path="gone.txt", content="x\n"),)), 1)  # fmt: skip
    ws.apply(Patch(fixer_id="py2to3", description="d", evidence="e",
                   file_edits=(FileEdit(kind="delete_file", path="gone.txt"),)), 2)  # fmt: skip
    assert "gone.txt" not in ws.diff()
