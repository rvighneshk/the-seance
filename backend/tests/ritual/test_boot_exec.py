"""Exec smoke tests (Ritual task 7.3): library smoke commands run once through runner.run."""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from app.autopsy.build import BuildRecipe, run_build  # noqa: E402
from app.autopsy.models import Limits, RunResult  # noqa: E402
from app.ritual.boot import BootResult, SmokeTest, boot_check, make_boot  # noqa: E402
from app.ritual.models import BootResult as BootResultEvent  # noqa: E402
from app.ritual.models import BootStarted, RitualConfig  # noqa: E402
from app.sandbox.runner import DockerRunner, FakeRunner, FakeService, Mount  # noqa: E402

RECIPE = BuildRecipe()
CONFIG = RitualConfig(boot_timeout_s=30)
VOLUME = "seance-venv-testvolume01"
EXEC = {"kind": "exec", "command": "python -c \"import six; print('six ok')\""}


def result(stdout: str = "", exit_code: int | None = 0, timed_out: bool = False) -> RunResult:
    return RunResult(stdout=stdout, exit_code=exit_code, timed_out=timed_out, duration_s=0.5)


def run_exec(
    runner: FakeRunner, smoke: object = EXEC, venv_volume: str | None = VOLUME
) -> tuple[BootResult, list[BaseModel]]:
    events: list[BaseModel] = []
    outcome = boot_check(
        Path("."), RECIPE, smoke, runner, CONFIG, events.append, venv_volume=venv_volume  # type: ignore[arg-type]
    )
    return outcome, events


def test_exec_success() -> None:
    runner = FakeRunner([result("six ok\n")])
    outcome, events = run_exec(runner)
    assert outcome.ok and outcome.status == "ok" and outcome.kind == "exec"
    assert outcome.detail == "exec smoke passed"
    assert outcome.url is None
    assert outcome.log_tail == ("six ok",)
    assert runner.service_calls == []
    assert [getattr(e, "type", "") for e in events] == ["boot.started", "boot.result"]
    started, finished = events
    assert isinstance(started, BootStarted) and started.kind == "exec"
    assert isinstance(finished, BootResultEvent) and finished.kind == "exec" and finished.ok


def test_exec_mounts_venv_and_wraps_command() -> None:
    runner = FakeRunner([result()])
    run_exec(runner)
    call = runner.calls[0]
    assert call.script == f". /venv/bin/activate && {EXEC['command']}"
    assert call.mounts == (Mount(volume=VOLUME, container_path="/venv"),)
    assert call.limits.timeout_s == CONFIG.boot_timeout_s


def test_exec_without_volume_runs_command_as_given() -> None:
    runner = FakeRunner([result()])
    run_exec(runner, venv_volume=None)
    assert runner.calls[0].script == EXEC["command"]
    assert runner.calls[0].mounts == ()


def test_exec_timeout_is_capped_at_the_sandbox_maximum() -> None:
    runner = FakeRunner([result()])
    events: list[BaseModel] = []
    boot_check(Path("."), RECIPE, EXEC, runner, RitualConfig(boot_timeout_s=3000), events.append)
    assert runner.calls[0].limits.timeout_s == 600


def test_exec_keeps_hardening_limits_from_caller() -> None:
    runner = FakeRunner([result()])
    custom = Limits(cpu_count=2, memory_mb=1024, pids_limit=100, timeout_s=300)
    boot_check(Path("."), RECIPE, EXEC, runner, CONFIG, lambda _e: None, limits=custom)
    got = runner.calls[0].limits
    assert (got.cpu_count, got.memory_mb, got.pids_limit, got.timeout_s) == (2, 1024, 100, 30)


def test_exec_non_zero_exit() -> None:
    runner = FakeRunner([result("Traceback\nImportError: no module named six\n", exit_code=1)])
    outcome, events = run_exec(runner)
    assert not outcome.ok and outcome.status == "exit-code"
    assert outcome.detail.startswith("exit code 1")
    assert "ImportError" in outcome.detail
    finished = events[-1]
    assert isinstance(finished, BootResultEvent) and not finished.ok and finished.kind == "exec"


def test_exec_expected_output_present() -> None:
    smoke = {**EXEC, "expect_output": "six ok"}
    outcome, _ = run_exec(FakeRunner([result("hello\nsix ok\n")]), smoke)
    assert outcome.ok


def test_exec_expected_output_missing() -> None:
    smoke = {**EXEC, "expect_output": "six ok"}
    outcome, _ = run_exec(FakeRunner([result("something else\n")]), smoke)
    assert not outcome.ok and outcome.status == "output-missing"
    assert outcome.detail.startswith("expected output not found")


def test_exec_exit_code_is_checked_before_output() -> None:
    smoke = {**EXEC, "expect_output": "six ok"}
    outcome, _ = run_exec(FakeRunner([result("six ok\n", exit_code=2)]), smoke)
    assert not outcome.ok and outcome.status == "exit-code"


def test_exec_timeout() -> None:
    runner = FakeRunner([result("still working\n", exit_code=None, timed_out=True)])
    outcome, events = run_exec(runner)
    assert not outcome.ok and outcome.status == "timeout"
    assert outcome.detail.startswith("timed out after 30s")
    finished = events[-1]
    assert isinstance(finished, BootResultEvent) and finished.timed_out


@pytest.mark.parametrize("command", [None, "", "   "])
def test_exec_missing_or_empty_command(command: str | None) -> None:
    runner = FakeRunner([])
    outcome, events = run_exec(runner, {"kind": "exec", "command": command})
    assert not outcome.ok and outcome.status == "invalid-config" and outcome.kind == "exec"
    assert "command is missing" in outcome.detail
    assert runner.calls == []
    assert [getattr(e, "type", "") for e in events] == ["boot.result"]
    assert isinstance(events[0], BootResultEvent) and events[0].kind == "exec"


def test_exec_log_tail_keeps_last_40_scrubbed_lines() -> None:
    token = "ghp_" + "A1b2C3d4E5" * 3 + "abcdef"
    lines = [f"line {i}" for i in range(60)]
    lines[-1] = f"token {token}"
    outcome, _ = run_exec(FakeRunner([result("\n".join(lines), exit_code=1)]))
    assert len(outcome.log_tail) == 40
    assert outcome.log_tail[0] == "line 20"
    assert token not in "\n".join(outcome.log_tail) and token not in outcome.detail


def test_exec_invalid_expect_output_is_rejected() -> None:
    outcome, _ = run_exec(FakeRunner([]), {**EXEC, "expect_output": ""})
    assert not outcome.ok and outcome.status == "invalid-config"


def test_exec_runner_error_is_a_failed_result() -> None:
    class Boom(FakeRunner):
        def run(self, *args: object, **kwargs: object) -> RunResult:  # type: ignore[override]
            raise OSError("docker not found")

    outcome, _ = run_exec(Boom([]))
    assert not outcome.ok and outcome.status == "start-failed" and outcome.kind == "exec"


def test_exec_smoke_model_object_and_make_boot_adapter() -> None:
    runner = FakeRunner([result("six ok\n"), result("", exit_code=3)])
    seen: list[BootResult] = []
    boot = make_boot(runner, SmokeTest(kind="exec", command="true"), on_result=seen.append, venv_volume=VOLUME)
    assert boot(Path("."), RECIPE, CONFIG, lambda _e: None).ok
    failed = boot(Path("."), RECIPE, CONFIG, lambda _e: None)
    assert not failed.ok and failed.detail.startswith("exit code 3")
    assert [r.kind for r in seen] == ["exec", "exec"]


# --------------------------------------------------------------------------- http unchanged


def test_http_is_the_default_kind() -> None:
    assert SmokeTest().kind == "http" and SmokeTest().expect_output is None
    service = FakeService(url="http://127.0.0.1:5555")
    runner = FakeRunner([], services=[service])
    events: list[BaseModel] = []
    outcome = boot_check(
        Path("."), RECIPE, {"command": "python app.py"}, runner, CONFIG, events.append,
        sleep=lambda _s: None, fetch=lambda _u: 200,
    )
    assert outcome.ok and outcome.kind == "http" and len(runner.service_calls) == 1
    assert runner.calls == []
    started, finished = events
    assert isinstance(started, BootStarted) and started.kind == "http"
    assert isinstance(finished, BootResultEvent) and finished.kind == "http"


def test_http_failure_still_carries_the_http_kind() -> None:
    runner = FakeRunner([])
    outcome, events = run_exec(runner, {"command": None})
    assert outcome.kind == "http" and outcome.status == "invalid-config"
    assert isinstance(events[0], BootResultEvent) and events[0].kind == "http"


# --------------------------------------------------------------------------- docker


def _docker_ready() -> bool:
    import shutil

    if os.environ.get("RUN_DOCKER_TESTS") != "1" or shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.docker
@pytest.mark.skipif(not _docker_ready(), reason="set RUN_DOCKER_TESTS=1 with Docker running")
def test_real_exec_smoke_uses_the_build_venv(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("six==1.16.0\n", encoding="utf-8")
    (tmp_path / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    volume = f"seance-venv-{uuid.uuid4().hex[:12]}"
    runner = DockerRunner()
    runner.create_volume(volume)
    try:
        build = run_build(
            tmp_path, "requirements.txt", RECIPE, runner, Limits(timeout_s=300), venv_volume=volume
        )
        assert build.install_exit == 0, build.tail()

        smoke = {
            "kind": "exec",
            "command": "python -c \"import six; print('six ok')\"",
            "expect_output": "six ok",
        }
        outcome = boot_check(
            tmp_path, RECIPE, smoke, runner, RitualConfig(boot_timeout_s=60), lambda _e: None,
            venv_volume=volume,
        )
        assert outcome.ok, outcome.detail
        assert outcome.kind == "exec" and "six ok" in outcome.log_tail
    finally:
        runner.remove_volume(volume)
