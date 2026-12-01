"""Tests for app/autopsy/pipeline.py (task 10).

Everything except the two ``docker`` tests runs offline: git is the real binary working
on a local repository (through the ``_runner`` seam from task 3.3) and the sandbox is a
``FakeRunner``.
"""
from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.clone import CloneError, _run_git  # noqa: E402
from app.autopsy.events import AutopsyFailed, BuildLog, ReportReady  # noqa: E402
from app.autopsy.models import Limits, RunResult  # noqa: E402
from app.autopsy.pipeline import (  # noqa: E402
    AutopsyConfig,
    AutopsyError,
    run_autopsy,
)
from app.autopsy.scrub import scrub  # noqa: E402
from app.sandbox.runner import DockerRunner, FakeRunner  # noqa: E402

URL = "https://github.com/example/dead-repo"
FAKE_SHA = "a" * 40
RUN_DATE = datetime(2026, 1, 1, tzinfo=timezone.utc)

OK_LOG = "##STAGE install\n##EXIT_INSTALL 0\n##STAGE compile\n##EXIT_COMPILE 0\n"
PY2_LOG = (
    "##STAGE install\nCollecting flask\n##EXIT_INSTALL 0\n##STAGE compile\n"
    '*** File "./app.py", line 1\n    print "x"\n'
    "SyntaxError: Missing parentheses in call to 'print'. Did you mean print(...)?\n"
    "##EXIT_COMPILE 1\n"
)

APP_FILES = {
    "requirements.txt": "flask\n",
    "app.py": "from flask import Flask\napp = Flask(__name__)\nprint \"x\"\n",
    "LICENSE": "MIT License\n",
}


# ---------------------------------------------------------------------------
# Helpers: local git repository, git seam, event recorder
# ---------------------------------------------------------------------------


def _git(*args: str, cwd: Path, date: str | None = None) -> str:
    env = os.environ.copy()
    env.update(
        GIT_AUTHOR_NAME="Seance Test",
        GIT_AUTHOR_EMAIL="test@seance.local",
        GIT_COMMITTER_NAME="Seance Test",
        GIT_COMMITTER_EMAIL="test@seance.local",
    )
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    result = subprocess.run(
        ["git", *args], check=False, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8"
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def make_bare_repo(base: Path, commits: list[dict[str, str]]) -> tuple[Path, list[str]]:
    """Create a bare repo whose commits add the given files in order. Returns (bare, shas)."""
    src = base / "src"
    src.mkdir()
    _git("init", "-b", "main", cwd=src)
    shas: list[str] = []
    for i, files in enumerate(commits):
        for name, text in files.items():
            (src / name).write_text(text, encoding="utf-8", newline="\n")
        _git("add", ".", cwd=src)
        _git("commit", "-m", f"c{i}", cwd=src, date=f"2019-0{i + 1}-01T00:00:00+00:00")
        shas.append(_git("rev-parse", "HEAD", cwd=src))
    bare = base / "bare.git"
    _git("clone", "--bare", str(src), str(bare), cwd=base)
    return bare, shas


class LocalGit:
    """Git seam: redirects the clone of the fake URL to a local bare repository."""

    def __init__(self, bare: Path, url: str = URL) -> None:
        self._bare, self._url = bare, url

    def __call__(self, *args: str, cwd: Path | None = None, timeout: int = 60) -> str:
        return _run_git(*[str(self._bare) if a == self._url else a for a in args], cwd=cwd, timeout=timeout)


class FakeGit:
    """Pure-Python git seam for the property test (no processes)."""

    def __init__(self, files: dict[str, str], fail: str | None = None, crash: bool = False) -> None:
        self.files, self.fail, self.crash = files, fail, crash

    def __call__(self, *args: str, cwd: Path | None = None, timeout: int = 60) -> str:
        if args[0] == "clone":
            if self.crash:
                raise RuntimeError("git exploded")
            if self.fail:
                raise CloneError(self.fail, "boom")  # type: ignore[arg-type]
            dest = Path(args[-1])
            dest.mkdir(parents=True)
            for name, text in self.files.items():
                (dest / name).write_text(text, encoding="utf-8")
            return ""
        if args[0] == "rev-parse":
            return FAKE_SHA + "\n"
        if args[0] == "log":
            return "2019-01-01T00:00:00+00:00\n"
        return ""


class Recorder:
    def __init__(self) -> None:
        self.events: list[BaseModel] = []

    def __call__(self, event: BaseModel) -> None:
        self.events.append(event)

    @property
    def types(self) -> list[str]:
        return [str(e.type) for e in self.events]  # type: ignore[attr-defined]


def scripted(stdout: str, *, timed_out: bool = False) -> RunResult:
    return RunResult(
        stdout=stdout, exit_code=None if timed_out else 0, timed_out=timed_out, duration_s=1.0
    )


class RaisingRunner:
    def __init__(self, exc: Exception) -> None:
        self.exc, self.calls = exc, 0

    def run(self, workspace: Path, script: str, limits: Limits) -> RunResult:
        self.calls += 1
        raise self.exc


@pytest.fixture()
def work(tmp_path: Path) -> Path:
    path = tmp_path / "work"
    path.mkdir()
    return path


def make_repo(tmp_path: Path, files: dict[str, str]) -> LocalGit:
    base = tmp_path / "repo-base"
    base.mkdir()
    return LocalGit(make_bare_repo(base, [files])[0])


def config(work: Path, **kw: object) -> AutopsyConfig:
    return AutopsyConfig(work_root=work, run_date=RUN_DATE, **kw)  # type: ignore[arg-type]


def go(
    tmp_path: Path, work: Path, files: dict[str, str], runner: object, **kw: object
) -> tuple[object, Recorder]:
    rec = Recorder()
    report = run_autopsy(URL, config(work, **kw), runner, rec, git_runner=make_repo(tmp_path, files))  # type: ignore[arg-type]
    return report, rec


SUCCESS_EVENTS = [
    "autopsy.started", "clone.done", "scan.done", "build.started",
    "build.done", "classify.done", "report.ready",
]


def without_logs(types: list[str]) -> list[str]:
    return [t for t in types if t != "build.log"]


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------


def test_alive_repo(tmp_path: Path, work: Path) -> None:
    runner = FakeRunner([scripted(OK_LOG)])
    report, rec = go(tmp_path, work, APP_FILES, runner)
    assert report.alive is True
    assert report.primary_cause == "alive"
    assert report.signals == [] and report.fixer_hints == []
    assert (report.install_exit, report.compile_exit) == (0, 0)
    assert report.score == 100
    assert report.license_spdx == "MIT"
    assert report.install_manifest == "requirements.txt"
    assert without_logs(rec.types) == SUCCESS_EVENTS
    classify_done = next(e for e in rec.events if e.type == "classify.done")  # type: ignore[attr-defined]
    assert classify_done.primary_cause == "alive"  # type: ignore[attr-defined]


def test_classified_failure(tmp_path: Path, work: Path) -> None:
    report, rec = go(tmp_path, work, APP_FILES, FakeRunner([scripted(PY2_LOG)]))
    assert report.alive is False
    assert report.primary_cause == "python2-syntax"
    assert report.signals[0].cause == "python2-syntax"
    assert report.signals[0].evidence
    assert report.fixer_hints == ["py2to3", "fix-octal"]
    assert (report.install_exit, report.compile_exit) == (0, 1)
    assert report.syntax_errors >= 1
    assert report.py2_markers.print_statement == 1
    assert report.days_dead == (RUN_DATE - report.last_commit).days
    assert 0 <= report.score <= 100
    assert without_logs(rec.types) == SUCCESS_EVENTS


def test_tool_error_when_container_prints_nothing(tmp_path: Path, work: Path) -> None:
    report, _ = go(tmp_path, work, APP_FILES, FakeRunner([scripted("")]))
    assert report.alive is False
    assert report.primary_cause == "tool-error"
    assert report.signals == []


def test_install_timeout(tmp_path: Path, work: Path) -> None:
    runner = FakeRunner([scripted("##STAGE install\nCollecting flask\n", timed_out=True)])
    report, _ = go(tmp_path, work, APP_FILES, runner)
    assert report.alive is False
    assert report.primary_cause == "install-timeout"
    assert report.install_exit is None


def test_no_installable_manifest_runs_no_build(tmp_path: Path, work: Path) -> None:
    runner = FakeRunner([])
    report, rec = go(tmp_path, work, {"app.py": "print('hi')\n", "Pipfile": "[packages]\n"}, runner)
    assert report.primary_cause == "no-installable-manifest"
    assert report.alive is False
    assert report.install_manifest is None
    assert report.manifests == ["Pipfile"]
    assert report.signals[0].cause == "no-installable-manifest"
    assert (report.install_exit, report.compile_exit) == (None, None)
    assert report.log_tail == ""
    assert runner.calls == []
    assert rec.types == ["autopsy.started", "clone.done", "scan.done", "classify.done", "report.ready"]


def test_pinned_sha_from_config_is_checked_out(tmp_path: Path, work: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    bare_repo, shas = make_bare_repo(base, [{"requirements.txt": "a\n"}, {"app.py": "x = 1\n"}])
    report = run_autopsy(
        URL, config(work, pinned_sha=shas[0]), FakeRunner([scripted(OK_LOG)]), git_runner=LocalGit(bare_repo)
    )
    assert report.sha == shas[0]
    assert report.py2_markers.py_files == 0  # app.py exists only in the second commit


def test_pinned_sha_from_manifest(tmp_path: Path, work: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    bare_repo, shas = make_bare_repo(base, [{"requirements.txt": "a\n"}, {"app.py": "x = 1\n"}])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"tombs": [{"url": URL, "sha": shas[0]}]}), encoding="utf-8")
    report = run_autopsy(
        URL, config(work, manifest_path=manifest), FakeRunner([scripted(OK_LOG)]), git_runner=LocalGit(bare_repo)
    )
    assert report.sha == shas[0]


def test_invalid_pinned_sha_is_rejected_by_config() -> None:
    with pytest.raises(ValueError):
        AutopsyConfig(pinned_sha="--upload-pack=evil")


# ---------------------------------------------------------------------------
# Failures: autopsy.failed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["https://evil.example.com/x/y", "http://github.com/a/b", "", "https://github.com/a/b;rm -rf /"])
def test_invalid_url(work: Path, bad: str) -> None:
    rec = Recorder()
    runner = FakeRunner([])
    with pytest.raises(AutopsyError) as info:
        run_autopsy(bad, config(work), runner, rec)
    assert info.value.reason == "invalid-url"
    assert rec.types == ["autopsy.started", "autopsy.failed"]
    assert rec.events[-1].reason == "invalid-url"  # type: ignore[attr-defined]
    assert runner.calls == []
    assert list(work.iterdir()) == []


@pytest.mark.parametrize("kind", ["not-found", "network-failure", "git-not-found"])
def test_clone_failure(work: Path, kind: str) -> None:
    rec = Recorder()
    with pytest.raises(AutopsyError) as info:
        run_autopsy(URL, config(work), FakeRunner([]), rec, git_runner=FakeGit({}, fail=kind))
    assert info.value.reason == kind
    assert rec.types == ["autopsy.started", "autopsy.failed"]
    assert list(work.iterdir()) == []


def test_unknown_pinned_sha_fails_as_not_found(tmp_path: Path, work: Path) -> None:
    rec = Recorder()
    with pytest.raises(AutopsyError) as info:
        run_autopsy(
            URL, config(work, pinned_sha="b" * 40), FakeRunner([]), rec,
            git_runner=make_repo(tmp_path, APP_FILES),
        )
    assert info.value.reason == "not-found"
    assert rec.types[-1] == "autopsy.failed"
    assert list(work.iterdir()) == []


def _manifest(tmp_path: Path, urls: list[str]) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"tombs": [{"url": u, "sha": "c" * 40} for u in urls]}), encoding="utf-8")
    return path


def test_hosted_mode_rejects_url_not_in_manifest(tmp_path: Path, work: Path) -> None:
    rec = Recorder()
    manifest = _manifest(tmp_path, ["https://github.com/other/tomb"])
    with pytest.raises(AutopsyError) as info:
        run_autopsy(URL, config(work, hosted=True, manifest_path=manifest), FakeRunner([]), rec,
                    git_runner=FakeGit(APP_FILES))
    assert info.value.reason == "not-allowlisted"
    assert rec.types == ["autopsy.started", "autopsy.failed"]
    assert list(work.iterdir()) == []


def test_hosted_mode_with_missing_manifest_fails_closed(tmp_path: Path, work: Path) -> None:
    with pytest.raises(AutopsyError) as info:
        run_autopsy(URL, config(work, hosted=True, manifest_path=tmp_path / "nope.json"),
                    FakeRunner([]), git_runner=FakeGit(APP_FILES))
    assert info.value.reason == "not-allowlisted"


def test_hosted_mode_accepts_allowlisted_url(tmp_path: Path, work: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    bare_repo, shas = make_bare_repo(base, [APP_FILES])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"tombs": [{"url": URL, "sha": shas[0]}]}), encoding="utf-8")
    report = run_autopsy(URL, config(work, hosted=True, manifest_path=manifest),
                         FakeRunner([scripted(PY2_LOG)]), git_runner=LocalGit(bare_repo))
    assert report.primary_cause == "python2-syntax"


def test_missing_docker_is_reported_as_sandbox_unavailable(tmp_path: Path, work: Path) -> None:
    rec = Recorder()
    with pytest.raises(AutopsyError) as info:
        run_autopsy(URL, config(work), RaisingRunner(FileNotFoundError("docker")), rec,
                    git_runner=make_repo(tmp_path, APP_FILES))
    assert info.value.reason == "sandbox-unavailable"
    assert rec.types[-1] == "autopsy.failed"
    assert list(work.iterdir()) == []


# ---------------------------------------------------------------------------
# Event order
# ---------------------------------------------------------------------------


def test_event_order_and_logs_between_build_markers(tmp_path: Path, work: Path) -> None:
    _, rec = go(tmp_path, work, APP_FILES, FakeRunner([scripted(PY2_LOG)]))
    types = rec.types
    assert types[:4] == ["autopsy.started", "clone.done", "scan.done", "build.started"]
    assert types[-1] == "report.ready"
    assert types[-2] == "classify.done"
    first, last = types.index("build.started"), types.index("build.done")
    assert set(types[first + 1 : last]) == {"build.log"} and last - first > 1
    assert "autopsy.complete" not in types and "clone.progress" not in types
    assert isinstance(rec.events[-1], ReportReady)


# ---------------------------------------------------------------------------
# Cleanup on every path
# ---------------------------------------------------------------------------


def test_temp_dir_removed_on_success_and_clone_dest_is_gone(tmp_path: Path, work: Path) -> None:
    report, _ = go(tmp_path, work, APP_FILES, FakeRunner([scripted(OK_LOG)]))
    assert report.alive
    assert list(work.iterdir()) == []


def test_temp_dir_removed_when_runner_raises(tmp_path: Path, work: Path) -> None:
    rec = Recorder()
    runner = RaisingRunner(RuntimeError("boom"))
    with pytest.raises(AutopsyError) as info:
        run_autopsy(URL, config(work), runner, rec, git_runner=make_repo(tmp_path, APP_FILES))
    assert info.value.reason == "internal-error"
    assert runner.calls == 1
    assert rec.types[-1] == "autopsy.failed"
    assert list(work.iterdir()) == []


def test_temp_dir_removed_when_scan_raises(tmp_path: Path, work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_path: Path) -> object:
        raise RuntimeError("scan exploded")

    monkeypatch.setattr("app.autopsy.pipeline.scan_repo", boom)
    rec = Recorder()
    with pytest.raises(AutopsyError):
        run_autopsy(URL, config(work), FakeRunner([]), rec, git_runner=make_repo(tmp_path, APP_FILES))
    assert rec.types == ["autopsy.started", "clone.done", "autopsy.failed"]
    assert list(work.iterdir()) == []


def test_temp_dir_removed_when_git_crashes(work: Path) -> None:
    with pytest.raises(AutopsyError) as info:
        run_autopsy(URL, config(work), FakeRunner([]), git_runner=FakeGit({}, crash=True))
    assert info.value.reason == "internal-error"
    assert list(work.iterdir()) == []


def test_temp_dir_removed_when_emit_raises(tmp_path: Path, work: Path) -> None:
    def bad_emit(event: BaseModel) -> None:
        if event.type == "scan.done":  # type: ignore[attr-defined]
            raise RuntimeError("consumer died")

    with pytest.raises(AutopsyError):
        run_autopsy(URL, config(work), FakeRunner([scripted(OK_LOG)]), bad_emit,
                    git_runner=make_repo(tmp_path, APP_FILES))
    assert list(work.iterdir()) == []


def test_internal_error_does_not_leak_message(work: Path) -> None:
    rec = Recorder()
    with pytest.raises(AutopsyError):
        run_autopsy(URL, config(work), FakeRunner([]), rec, git_runner=FakeGit({}, crash=True))
    failed = rec.events[-1]
    assert isinstance(failed, AutopsyFailed)
    assert failed.detail == "RuntimeError"


# ---------------------------------------------------------------------------
# Scrubbing rule
# ---------------------------------------------------------------------------

LEAKY_LOG = (
    "##STAGE install\n"
    "error: could not run /tmp/build-1/mysql_config\n"
    "token is hunter2-supersecret-value\n"
    "##EXIT_INSTALL 1\n##STAGE compile\n##EXIT_COMPILE 0\n"
)


def test_classification_uses_raw_text_but_stored_text_is_scrubbed(
    tmp_path: Path, work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEANCE_TEST_TOKEN", "hunter2-supersecret-value")
    from app.autopsy.classify import classify

    # Precondition: scrubbing first would change the verdict, so this test can tell the two apart.
    assert classify(LEAKY_LOG).primary_cause == "native-build-failure"
    assert classify(scrub(LEAKY_LOG, os.environ)).primary_cause != "native-build-failure"

    report, rec = go(tmp_path, work, APP_FILES, FakeRunner([scripted(LEAKY_LOG)]))
    assert report.primary_cause == "native-build-failure"

    evidence = " ".join(line for s in report.signals for line in s.evidence)
    assert "/tmp/build-1" not in evidence and "<workspace>" in evidence
    for text in (report.log_tail, evidence):
        assert "/tmp/build-1" not in text
        assert "hunter2-supersecret-value" not in text
    assert "<workspace>" in report.log_tail

    lines = [e.line for e in rec.events if isinstance(e, BuildLog)]
    assert lines, "build.log events expected"
    assert not any("/tmp/build-1" in ln or "hunter2" in ln for ln in lines)
    assert any("<workspace>" in ln for ln in lines)
    assert "hunter2-supersecret-value" not in json.dumps([e.model_dump(mode="json") for e in rec.events])


# ---------------------------------------------------------------------------
# Property: the event sequence is always well formed
# ---------------------------------------------------------------------------

TRANSITIONS: dict[str, set[str]] = {
    "autopsy.started": {"clone.done", "autopsy.failed"},
    "clone.done": {"scan.done", "autopsy.failed"},
    "scan.done": {"build.started", "classify.done", "autopsy.failed"},
    "build.started": {"build.log", "build.done", "autopsy.failed"},
    "build.log": {"build.log", "build.done", "autopsy.failed"},
    "build.done": {"classify.done", "autopsy.failed"},
    "classify.done": {"report.ready", "autopsy.failed"},
    "report.ready": set(),
    "autopsy.failed": set(),
}

FILE_SETS = [
    {},
    {"README.md": "x\n"},
    {"Pipfile": "[packages]\n"},
    {"requirements.txt": "flask\n", "app.py": "import flask\n"},
    {"setup.py": "from setuptools import setup\nsetup()\n", "main.py": "print 'x'\n"},
    APP_FILES,
]
RUNNER_CHOICES = ["ok", "py2", "empty", "timeout", "text", "raises", "no-docker"]
URL_CHOICES = [URL, URL + ".git", URL + "/", "https://evil.example.com/x/y", "", "ftp://github.com/a/b"]


def make_runner(kind: str, text: str) -> object:
    if kind == "raises":
        return RaisingRunner(RuntimeError("runner exploded"))
    if kind == "no-docker":
        return RaisingRunner(FileNotFoundError("docker"))
    results = {
        "ok": scripted(OK_LOG),
        "py2": scripted(PY2_LOG),
        "empty": scripted(""),
        "timeout": scripted("##STAGE install\n", timed_out=True),
        "text": scripted(text),
    }
    return FakeRunner([results[kind]])


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    url=st.one_of(st.sampled_from(URL_CHOICES), st.text(max_size=60)),
    files=st.sampled_from(FILE_SETS),
    git_fail=st.sampled_from([None, None, None, "not-found", "network-failure"]),
    git_crash=st.booleans(),
    runner_kind=st.sampled_from(RUNNER_CHOICES),
    text=st.text(max_size=300),
    hosted=st.booleans(),
    allowlisted=st.booleans(),
)
def test_event_sequence_is_always_well_formed(
    url: str, files: dict[str, str], git_fail: str | None, git_crash: bool,
    runner_kind: str, text: str, hosted: bool, allowlisted: bool,
) -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        work = base / "work"
        work.mkdir()
        manifest = base / "manifest.json"
        manifest.write_text(
            json.dumps({"tombs": [{"url": URL if allowlisted else "https://github.com/o/t", "sha": "d" * 40}]}),
            encoding="utf-8",
        )
        rec = Recorder()
        cfg = AutopsyConfig(hosted=hosted, manifest_path=manifest, work_root=work, run_date=RUN_DATE)
        report = None
        error: AutopsyError | None = None
        try:
            report = run_autopsy(
                url, cfg, make_runner(runner_kind, text), rec,  # type: ignore[arg-type]
                git_runner=FakeGit(files, fail=git_fail, crash=git_crash),
            )
        except AutopsyError as exc:
            error = exc

        types = rec.types
        # starts with autopsy.started, ends with exactly one terminal event, nothing after it
        assert types and types[0] == "autopsy.started"
        assert types[-1] in ("report.ready", "autopsy.failed")
        assert sum(t in ("report.ready", "autopsy.failed") for t in types) == 1
        # every step is an allowed transition
        for prev, nxt in itertools.pairwise(types):
            assert nxt in TRANSITIONS[prev], (prev, nxt, types)
        # the return value, the exception and the last event agree
        if types[-1] == "report.ready":
            assert report is not None and error is None
            assert isinstance(rec.events[-1], ReportReady) and rec.events[-1].report == report
        else:
            assert report is None and error is not None
            assert isinstance(rec.events[-1], AutopsyFailed)
            assert rec.events[-1].reason == error.reason and error.reason
        # temporary workspaces are always gone
        assert list(work.iterdir()) == []


# ---------------------------------------------------------------------------
# Real Docker (opt in: RUN_DOCKER_TESTS=1)
# ---------------------------------------------------------------------------


def _docker_ok() -> bool:
    try:
        return subprocess.run(["docker", "info"], check=False, capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


_skip_docker = pytest.mark.skipif(
    os.environ.get("RUN_DOCKER_TESTS", "").strip() in ("", "0") or not _docker_ok(),
    reason="Set RUN_DOCKER_TESTS=1 and start Docker to run the integration tests",
)


@pytest.mark.docker
@_skip_docker
class TestPipelineWithDocker:
    LIMITS = Limits(timeout_s=300)

    def _run(self, tmp_path: Path, work: Path, files: dict[str, str]) -> tuple[object, Recorder]:
        rec = Recorder()
        report = run_autopsy(
            URL,
            AutopsyConfig(work_root=work, limits=self.LIMITS),
            DockerRunner(),
            rec,
            git_runner=make_repo(tmp_path, files),
        )
        assert list(work.iterdir()) == []
        return report, rec

    def test_clean_repo_is_alive(self, tmp_path: Path, work: Path) -> None:
        report, rec = self._run(tmp_path, work, {"requirements.txt": "# no deps\n", "app.py": "print('x')\n"})
        assert report.primary_cause == "alive", report.log_tail
        assert report.alive and (report.install_exit, report.compile_exit) == (0, 0)
        assert without_logs(rec.types) == SUCCESS_EVENTS

    def test_python2_print_is_classified(self, tmp_path: Path, work: Path) -> None:
        report, _ = self._run(tmp_path, work, {"requirements.txt": "# no deps\n", "app.py": 'print "x"\n'})
        assert not report.alive
        assert report.primary_cause == "python2-syntax", report.log_tail
        assert report.compile_exit != 0 and report.syntax_errors >= 1
