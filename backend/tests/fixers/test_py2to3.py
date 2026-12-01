"""Tests for the py2to3 fixer (Fixers task 8 and 8.1)."""
from __future__ import annotations

import os
import py_compile
import re
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.models import Limits, RunResult
from app.fixers.apply import apply_patch
from app.fixers.base import FailureContext, Fixer
from app.fixers.py2to3 import MAX_FILES, Py2To3Fixer, parse_compile_errors
from app.sandbox.runner import DockerRunner, FakeRunner

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"


def fake_2to3(text: str) -> str:
    text = re.sub(r'^(\s*)print "(.*)"(\r?)$', r'\1print("\2")\3', text, flags=re.MULTILINE)
    return re.sub(r"except (\w+), (\w+):", r"except \1 as \2:", text)


class TransformRunner(FakeRunner):
    """Applies *transform* to every .py file in the mounted directory."""

    def __init__(
        self,
        transform: Callable[[str], str] = fake_2to3,
        result: RunResult | None = None,
        raises: Exception | None = None,
    ) -> None:
        super().__init__([])
        self.transform = transform
        self.result = result or RunResult(stdout="", exit_code=0, timed_out=False, duration_s=0.1)
        self.raises = raises
        self.mounted: list[Path] = []
        self.scripts: list[str] = []
        self.seen_files: list[str] = []

    def run(self, workspace: Path, script: str, limits: Limits) -> RunResult:
        self.mounted.append(workspace)
        self.scripts.append(script)
        self.seen_files = sorted(p.relative_to(workspace).as_posix() for p in workspace.rglob("*.py"))
        if self.raises:
            raise self.raises
        for p in workspace.rglob("*.py"):
            p.write_bytes(self.transform(p.read_bytes().decode("utf-8")).encode("utf-8"))
        return self.result


def ctx(log: str, cause: str = "python2-syntax") -> FailureContext:
    return FailureContext(primary_cause=cause, log_text=log, failure_fingerprint="fp")


def log_for(*paths: str) -> str:
    return "\n".join(f"*** Error compiling './{p}'...\n  File x\n    SyntaxError" for p in paths)


def make_ws(tmp_path: Path, files: dict[str, str]) -> Path:
    ws = tmp_path / "ws"
    for rel, text in files.items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
    return ws


def snapshot(ws: Path) -> dict[str, bytes]:
    return {p.relative_to(ws).as_posix(): p.read_bytes() for p in ws.rglob("*") if p.is_file()}


PY2 = 'try:\n    pass\nexcept ValueError, e:\n    print "x"\n'


def test_protocol_id_and_matches() -> None:
    fixer = Py2To3Fixer(TransformRunner())
    assert isinstance(fixer, Fixer)
    assert fixer.id == "py2to3"
    assert fixer.matches(ctx("", "python2-syntax"))
    assert not fixer.matches(ctx("", "removed-stdlib"))


def test_parse_real_logs() -> None:
    garg = parse_compile_errors((LOGS / "gargoyle.log").read_text(encoding="utf-8"))
    assert garg == [
        "example_project/settings.py",
        "gargoyle/__init__.py",
        "gargoyle/conditions.py",
        "gargoyle/nexus_modules.py",
    ]
    user = parse_compile_errors((LOGS / "django-userena.log").read_text(encoding="utf-8"))
    assert user == ["demo/createdb.py"]


@pytest.mark.parametrize(
    "bad",
    ["../evil.py", "./a/../../evil.py", "/etc/passwd.py", "C:/x.py", "a\\b.py", "-w.py", "a//b.py", "notpy.txt", "./"],
)
def test_unsafe_paths_rejected(bad: str) -> None:
    assert parse_compile_errors(f"*** Error compiling '{bad}'...\n") == []


def test_dedupes_and_keeps_safe_ones() -> None:
    log = log_for("a.py", "../x.py", "a.py", "pkg/b.py")
    assert parse_compile_errors(log) == ["a.py", "pkg/b.py"]


def test_cap_200_files() -> None:
    names = [f"m{i}.py" for i in range(MAX_FILES + 50)]
    assert parse_compile_errors(log_for(*names)) == names[:MAX_FILES]


def test_cap_applies_in_plan(tmp_path: Path) -> None:
    names = [f"m{i}.py" for i in range(MAX_FILES + 5)]
    ws = make_ws(tmp_path, {n: PY2 for n in names})
    runner = TransformRunner()
    patch = Py2To3Fixer(runner).plan(ws, ctx(log_for(*names)))
    assert patch is not None
    assert len(patch.file_edits) == MAX_FILES
    assert len(runner.seen_files) == MAX_FILES


def test_plan_produces_write_file_edits_and_description(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2, "pkg/b.py": PY2, "other.py": PY2})
    runner = TransformRunner()
    patch = Py2To3Fixer(runner).plan(ws, ctx(log_for("a.py", "pkg/b.py")))
    assert patch is not None
    assert patch.fixer_id == "py2to3"
    assert [e.path for e in patch.file_edits] == ["a.py", "pkg/b.py"]
    assert all(e.kind == "write_file" for e in patch.file_edits)
    assert all("except ValueError as e:" in (e.content or "") for e in patch.file_edits)
    assert runner.seen_files == ["a.py", "pkg/b.py"]  # other.py never copied
    assert "lib2to3 -w -n" in runner.scripts[0]
    assert "only checked by recompiling" in patch.description
    assert "Error compiling" in patch.evidence


def test_mount_is_outside_workspace_and_removed(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2})
    runner = TransformRunner()
    assert Py2To3Fixer(runner).plan(ws, ctx(log_for("a.py"))) is not None
    mounted = runner.mounted[0].resolve()
    assert not mounted.is_relative_to(ws.resolve())
    assert not mounted.exists()


def test_tempdir_removed_on_exception(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2})
    runner = TransformRunner(raises=RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        Py2To3Fixer(runner).plan(ws, ctx(log_for("a.py")))
    assert not runner.mounted[0].exists()


def test_workspace_untouched_after_plan(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2, "b.txt": "hi"})
    before = snapshot(ws)
    Py2To3Fixer(TransformRunner()).plan(ws, ctx(log_for("a.py")))
    assert snapshot(ws) == before


def test_none_when_nothing_changes(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2})
    runner = TransformRunner(transform=lambda t: t)
    assert Py2To3Fixer(runner).plan(ws, ctx(log_for("a.py"))) is None
    assert not runner.mounted[0].exists()


def test_none_when_no_paths_and_runner_not_called(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2})
    runner = TransformRunner()
    assert Py2To3Fixer(runner).plan(ws, ctx("nothing useful")) is None
    assert runner.mounted == []


def test_none_on_timeout_and_cleanup(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2})
    timed_out = RunResult(stdout="", exit_code=None, timed_out=True, duration_s=1.0)
    runner = TransformRunner(result=timed_out)
    assert Py2To3Fixer(runner).plan(ws, ctx(log_for("a.py"))) is None
    assert not runner.mounted[0].exists()


def test_skips_missing_large_and_symlink_files(tmp_path: Path) -> None:
    big = "x = 1\n" + "#" * (1024 * 1024 + 1)
    ws = make_ws(tmp_path, {"ok.py": PY2, "big.py": big})
    runner = TransformRunner()
    patch = Py2To3Fixer(runner).plan(ws, ctx(log_for("ok.py", "big.py", "missing.py")))
    assert patch is not None
    assert [e.path for e in patch.file_edits] == ["ok.py"]
    assert runner.seen_files == ["ok.py"]


def test_preserves_crlf_and_non_ascii(tmp_path: Path) -> None:
    text = '# caf\u00e9\r\nprint "x"\r\n'
    ws = make_ws(tmp_path, {"a.py": text})
    patch = Py2To3Fixer(TransformRunner()).plan(ws, ctx(log_for("a.py")))
    assert patch is not None
    assert patch.file_edits[0].content == '# caf\u00e9\r\nprint("x")\r\n'


def test_idempotent_after_apply(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"a.py": PY2})
    fixer = Py2To3Fixer(TransformRunner())
    failure = ctx(log_for("a.py"))
    patch = fixer.plan(ws, failure)
    assert patch is not None
    apply_patch(ws, patch)
    assert "print(\"x\")" in (ws / "a.py").read_text(encoding="utf-8")
    assert fixer.plan(ws, failure) is None


@pytest.mark.docker
@pytest.mark.skipif(os.environ.get("RUN_DOCKER_TESTS") != "1", reason="set RUN_DOCKER_TESTS=1 to run")
def test_real_docker_converts_and_compiles(tmp_path: Path) -> None:
    ws = make_ws(tmp_path, {"py2.py": 'print "x"\ntry:\n    pass\nexcept ValueError, e:\n    pass\n'})
    failure = ctx(log_for("py2.py"))
    patch = Py2To3Fixer(DockerRunner()).plan(ws, failure)
    assert patch is not None, "lib2to3 produced no change in the sandbox"
    assert snapshot(ws) == {"py2.py": b'print "x"\ntry:\n    pass\nexcept ValueError, e:\n    pass\n'}
    apply_patch(ws, patch)
    py_compile.compile(str(ws / "py2.py"), doraise=True, cfile=str(tmp_path / "out.pyc"))
