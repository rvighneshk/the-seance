"""Tests for backend/app/sandbox/runner.py.

Unit tests (no Docker required)
--------------------------------
- build_docker_cmd: all hardening flags, no --privileged, only workspace
  mounted, unique names across calls, --user absent when _has_getuid=False.
- Timeout path: subprocess.communicate raises TimeoutExpired; docker kill
  is called; RunResult has timed_out=True and exit_code=None.
- Invalid UTF-8 bytes in output are replaced, not raised.
- Cleanup (docker kill/rm) runs even when communicate() raises an unexpected
  exception.
- FakeRunner: returns results in order, records calls, raises IndexError on
  exhaustion.

Integration tests  (@pytest.mark.docker, skipped when Docker is unavailable
or RUN_DOCKER_TESTS env var is not set)
----------------------------------------
- Run ``echo hello`` and confirm stdout contains "hello".
- Run ``sleep 30`` with a 3-second timeout; confirm timed_out=True and that
  no container with that name still exists.
- Run ``exit 3`` and confirm exit_code==3.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.models import Limits, RunResult
from app.sandbox.runner import (
    DEFAULT_IMAGE,
    DockerRunner,
    FakeRunner,
    SandboxRunner,
    _docker_kill,
    build_docker_cmd,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DEFAULT_LIMITS = Limits(cpu_count=1.0, memory_mb=512, pids_limit=64, timeout_s=30)


def _cmd(workspace: Path, script: str = "echo hi", limits: Limits = _DEFAULT_LIMITS, **kw) -> list[str]:
    return build_docker_cmd(workspace=workspace, script=script, limits=limits,
                            name="test-container", **kw)


# ---------------------------------------------------------------------------
# build_docker_cmd — hardening flags
# ---------------------------------------------------------------------------

class TestBuildDockerCmd:
    def test_starts_with_docker_run_rm(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        assert cmd[:3] == ["docker", "run", "--rm"]

    def test_name_flag_present(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        assert "--name" in cmd
        idx = cmd.index("--name")
        assert cmd[idx + 1] == "test-container"

    def test_cpu_limit(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path, limits=Limits(cpu_count=0.5, memory_mb=256, pids_limit=32, timeout_s=10))
        idx = cmd.index("--cpus")
        assert cmd[idx + 1] == "0.5"

    def test_memory_limit(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path, limits=Limits(cpu_count=1.0, memory_mb=256, pids_limit=32, timeout_s=10))
        idx = cmd.index("--memory")
        assert cmd[idx + 1] == "256m"

    def test_pids_limit(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path, limits=Limits(cpu_count=1.0, memory_mb=256, pids_limit=128, timeout_s=10))
        idx = cmd.index("--pids-limit")
        assert cmd[idx + 1] == "128"

    def test_no_new_privileges(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        assert "--security-opt" in cmd
        idx = cmd.index("--security-opt")
        assert cmd[idx + 1] == "no-new-privileges"

    def test_cap_drop_all(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        assert "--cap-drop" in cmd
        idx = cmd.index("--cap-drop")
        assert cmd[idx + 1] == "ALL"

    def test_no_privileged_flag(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        assert "--privileged" not in cmd

    def test_env_home(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        assert "-e" in cmd
        # Find -e HOME=/tmp
        pairs = [cmd[i + 1] for i in range(len(cmd)) if cmd[i] == "-e"]
        assert "HOME=/tmp" in pairs

    def test_env_pip_cache(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        pairs = [cmd[i + 1] for i in range(len(cmd)) if cmd[i] == "-e"]
        assert "PIP_CACHE_DIR=/tmp/pipcache" in pairs

    def test_env_pythonioencoding(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        pairs = [cmd[i + 1] for i in range(len(cmd)) if cmd[i] == "-e"]
        assert "PYTHONIOENCODING=utf-8" in pairs

    def test_only_workspace_mounted(self, tmp_path: Path) -> None:
        """Only one -v bind mount and it maps the workspace to /work."""
        cmd = _cmd(tmp_path)
        mounts = [cmd[i + 1] for i in range(len(cmd)) if cmd[i] == "-v"]
        assert len(mounts) == 1
        mount_str = mounts[0]
        # The mount format is "<host_path>:/work".  On Windows the host path
        # contains a drive-letter colon (C:\...), so we cannot naively split
        # on the first ":".  Instead we strip the known ":/work" suffix.
        assert mount_str.endswith(":/work"), f"unexpected mount target: {mount_str!r}"
        host_part = mount_str[: -len(":/work")]
        assert Path(host_part) == tmp_path.resolve()
        assert mount_str.endswith(":/work")

    def test_working_dir_is_work(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path)
        idx = cmd.index("-w")
        assert cmd[idx + 1] == "/work"

    def test_image_at_end_before_command(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path, image="python:3.11-slim")
        # image is immediately before "bash"
        bash_idx = cmd.index("bash")
        assert cmd[bash_idx - 1] == "python:3.11-slim"

    def test_bash_c_invocation(self, tmp_path: Path) -> None:
        cmd = _cmd(tmp_path, script="echo test")
        bash_idx = cmd.index("bash")
        assert cmd[bash_idx + 1] == "-c"
        # The script is the final element
        assert cmd[-1].endswith("echo test")

    def test_exec_2_1_prepended_to_script(self, tmp_path: Path) -> None:
        """stderr-merge directive must be the first statement in the script."""
        cmd = _cmd(tmp_path, script="echo hello")
        full_script = cmd[-1]
        assert full_script.startswith("exec 2>&1\n")

    def test_no_shell_true_possible(self, tmp_path: Path) -> None:
        """Confirm the command is a list; callers should never use shell=True."""
        cmd = _cmd(tmp_path)
        assert isinstance(cmd, list)
        for item in cmd:
            assert isinstance(item, str)

    def test_user_flag_absent_on_windows_simulation(self, tmp_path: Path) -> None:
        """When _has_getuid=False (Windows), --user must not appear."""
        cmd = build_docker_cmd(
            workspace=tmp_path,
            script="echo hi",
            limits=_DEFAULT_LIMITS,
            name="test",
            _has_getuid=False,
        )
        assert "--user" not in cmd

    def test_user_flag_present_on_posix_simulation(self, tmp_path: Path) -> None:
        """When _has_getuid=True (POSIX), --user uid:gid must be present."""
        cmd = build_docker_cmd(
            workspace=tmp_path,
            script="echo hi",
            limits=_DEFAULT_LIMITS,
            name="test",
            _has_getuid=True,
            _uid=1000,   # stub so the test works on Windows where os.getuid() is absent
            _gid=1000,
        )
        assert "--user" in cmd
        idx = cmd.index("--user")
        uid_gid = cmd[idx + 1]
        # Must be "N:M" with two integers
        parts = uid_gid.split(":")
        assert len(parts) == 2
        assert all(p.isdigit() for p in parts)

    def test_unique_names_from_docker_runner(self, tmp_path: Path) -> None:
        """DockerRunner generates a different container name for each call."""
        runner = DockerRunner()
        names: set[str] = set()

        # Intercept Popen to capture names without actually running Docker.
        launched: list[list[str]] = []

        def fake_popen(cmd, **kw):  # type: ignore[override]
            launched.append(cmd)
            m = MagicMock()
            m.communicate.return_value = (b"", b"")
            m.returncode = 0
            return m

        with patch("app.sandbox.runner.subprocess.Popen", side_effect=fake_popen):
            with patch("app.sandbox.runner._docker_kill"):
                for _ in range(5):
                    runner.run(tmp_path, "echo hi", _DEFAULT_LIMITS)

        for cmd in launched:
            idx = cmd.index("--name")
            names.add(cmd[idx + 1])

        assert len(names) == 5, "every run must get a unique container name"


# ---------------------------------------------------------------------------
# Timeout handling
# ---------------------------------------------------------------------------

class TestTimeout:
    def test_timeout_returns_timed_out_true(self, tmp_path: Path) -> None:
        """When communicate() raises TimeoutExpired, result has timed_out=True."""
        runner = DockerRunner()

        mock_proc = MagicMock()
        mock_proc.communicate.side_effect = subprocess.TimeoutExpired(
            cmd=["docker"], timeout=1
        )
        mock_proc.returncode = None
        # Second communicate() call (after kill) returns empty bytes
        mock_proc.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd=["docker"], timeout=1),
            (b"partial output", b""),
        ]

        with patch("app.sandbox.runner.subprocess.Popen", return_value=mock_proc):
            with patch("app.sandbox.runner._docker_kill") as mock_kill:
                result = runner.run(tmp_path, "sleep 100", _DEFAULT_LIMITS)

        assert result.timed_out is True
        assert result.exit_code is None
        assert mock_kill.called

    def test_timeout_exit_code_is_none(self, tmp_path: Path) -> None:
        """RunResult with timed_out=True must have exit_code=None (model enforced)."""
        runner = DockerRunner()
        mock_proc = MagicMock()
        mock_proc.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd=["docker"], timeout=1),
            (b"", b""),
        ]
        with patch("app.sandbox.runner.subprocess.Popen", return_value=mock_proc):
            with patch("app.sandbox.runner._docker_kill"):
                result = runner.run(tmp_path, "sleep 100", _DEFAULT_LIMITS)
        assert result.exit_code is None

    def test_docker_kill_called_with_container_name(self, tmp_path: Path) -> None:
        """docker kill must receive the exact container name used in this run."""
        runner = DockerRunner()
        launched_name: list[str] = []

        def fake_popen(cmd, **kw):
            idx = cmd.index("--name")
            launched_name.append(cmd[idx + 1])
            m = MagicMock()
            m.communicate.side_effect = [
                subprocess.TimeoutExpired(cmd=cmd, timeout=1),
                (b"", b""),
            ]
            return m

        killed_names: list[str] = []

        def fake_kill(name: str) -> None:
            killed_names.append(name)

        with patch("app.sandbox.runner.subprocess.Popen", side_effect=fake_popen):
            with patch("app.sandbox.runner._docker_kill", side_effect=fake_kill):
                runner.run(tmp_path, "sleep 100", _DEFAULT_LIMITS)

        assert launched_name[0] in killed_names


# ---------------------------------------------------------------------------
# Invalid UTF-8 output
# ---------------------------------------------------------------------------

class TestInvalidUtf8:
    def test_invalid_utf8_replaced_not_raised(self, tmp_path: Path) -> None:
        """Non-UTF-8 bytes in stdout must be decoded with replacement, not raised."""
        runner = DockerRunner()
        # Bytes that are not valid UTF-8
        bad_bytes = b"valid prefix \xff\xfe invalid suffix"

        mock_proc = MagicMock()
        mock_proc.communicate.return_value = (bad_bytes, b"")
        mock_proc.returncode = 0

        with patch("app.sandbox.runner.subprocess.Popen", return_value=mock_proc):
            with patch("app.sandbox.runner._docker_kill"):
                result = runner.run(tmp_path, "echo hi", _DEFAULT_LIMITS)

        assert isinstance(result.stdout, str)
        assert "valid prefix" in result.stdout
        assert "invalid suffix" in result.stdout

    def test_invalid_utf8_in_stderr_replaced(self, tmp_path: Path) -> None:
        """Non-UTF-8 bytes in stderr are also decoded with replacement."""
        runner = DockerRunner()
        bad_stderr = b"\x80\x81\x82"

        mock_proc = MagicMock()
        mock_proc.communicate.return_value = (b"stdout", bad_stderr)
        mock_proc.returncode = 0

        with patch("app.sandbox.runner.subprocess.Popen", return_value=mock_proc):
            with patch("app.sandbox.runner._docker_kill"):
                result = runner.run(tmp_path, "echo hi", _DEFAULT_LIMITS)

        assert isinstance(result.stderr, str)


# ---------------------------------------------------------------------------
# Cleanup on exception
# ---------------------------------------------------------------------------

class TestCleanup:
    def test_docker_kill_called_even_on_popen_communicate_exception(
        self, tmp_path: Path
    ) -> None:
        """_docker_kill must be called even when communicate() raises unexpectedly."""
        runner = DockerRunner()
        launched_name: list[str] = []

        def fake_popen(cmd, **kw):
            idx = cmd.index("--name")
            launched_name.append(cmd[idx + 1])
            m = MagicMock()
            m.communicate.side_effect = RuntimeError("unexpected failure")
            return m

        killed: list[str] = []

        with patch("app.sandbox.runner.subprocess.Popen", side_effect=fake_popen):
            with patch("app.sandbox.runner._docker_kill", side_effect=killed.append):
                with pytest.raises(RuntimeError):
                    runner.run(tmp_path, "echo hi", _DEFAULT_LIMITS)

        assert launched_name[0] in killed, (
            "_docker_kill must be called with the container name even after an exception"
        )

    def test_docker_kill_called_on_success(self, tmp_path: Path) -> None:
        """_docker_kill is called on the happy path too (belt-and-suspenders)."""
        runner = DockerRunner()
        killed: list[str] = []

        mock_proc = MagicMock()
        mock_proc.communicate.return_value = (b"hello", b"")
        mock_proc.returncode = 0

        with patch("app.sandbox.runner.subprocess.Popen", return_value=mock_proc):
            with patch("app.sandbox.runner._docker_kill", side_effect=killed.append):
                runner.run(tmp_path, "echo hi", _DEFAULT_LIMITS)

        assert len(killed) >= 1


# ---------------------------------------------------------------------------
# FakeRunner
# ---------------------------------------------------------------------------

class TestFakeRunner:
    def _result(self, stdout: str = "ok", exit_code: int = 0) -> RunResult:
        return RunResult(stdout=stdout, stderr="", exit_code=exit_code,
                         timed_out=False, duration_s=0.1)

    def test_returns_first_result(self, tmp_path: Path) -> None:
        fake = FakeRunner([self._result("first")])
        result = fake.run(tmp_path, "echo hi", _DEFAULT_LIMITS)
        assert result.stdout == "first"

    def test_returns_results_in_order(self, tmp_path: Path) -> None:
        fake = FakeRunner([self._result("a"), self._result("b"), self._result("c")])
        outputs = [fake.run(tmp_path, "s", _DEFAULT_LIMITS).stdout for _ in range(3)]
        assert outputs == ["a", "b", "c"]

    def test_records_calls(self, tmp_path: Path) -> None:
        fake = FakeRunner([self._result(), self._result()])
        fake.run(tmp_path, "first script", _DEFAULT_LIMITS)
        fake.run(tmp_path, "second script", _DEFAULT_LIMITS)
        assert len(fake.calls) == 2
        assert fake.calls[0].script == "first script"
        assert fake.calls[1].script == "second script"

    def test_records_workspace(self, tmp_path: Path) -> None:
        fake = FakeRunner([self._result()])
        fake.run(tmp_path, "s", _DEFAULT_LIMITS)
        assert fake.calls[0].workspace == tmp_path

    def test_records_limits(self, tmp_path: Path) -> None:
        limits = Limits(cpu_count=2.0, memory_mb=1024, pids_limit=128, timeout_s=60)
        fake = FakeRunner([self._result()])
        fake.run(tmp_path, "s", limits)
        assert fake.calls[0].limits == limits

    def test_raises_on_exhaustion(self, tmp_path: Path) -> None:
        fake = FakeRunner([self._result()])
        fake.run(tmp_path, "s", _DEFAULT_LIMITS)  # consumes the only result
        with pytest.raises(IndexError, match="FakeRunner has no result"):
            fake.run(tmp_path, "s", _DEFAULT_LIMITS)

    def test_satisfies_protocol(self, tmp_path: Path) -> None:
        """FakeRunner must satisfy the SandboxRunner Protocol at runtime."""
        assert isinstance(FakeRunner([]), SandboxRunner)

    def test_docker_runner_satisfies_protocol(self) -> None:
        assert isinstance(DockerRunner(), SandboxRunner)

    def test_timed_out_result(self, tmp_path: Path) -> None:
        timed = RunResult(stdout="partial", stderr="", exit_code=None,
                          timed_out=True, duration_s=5.0)
        fake = FakeRunner([timed])
        result = fake.run(tmp_path, "sleep 100", _DEFAULT_LIMITS)
        assert result.timed_out is True
        assert result.exit_code is None


# ---------------------------------------------------------------------------
# Integration tests (require Docker)
# ---------------------------------------------------------------------------

def _docker_available() -> bool:
    """Return True if the docker CLI is reachable and the daemon is up."""
    try:
        r = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            shell=False,
        )
        return r.returncode == 0
    except Exception:
        return False


_RUN_DOCKER = os.environ.get("RUN_DOCKER_TESTS", "").strip() not in ("", "0")
_DOCKER_OK = _docker_available()

_skip_docker = pytest.mark.skipif(
    not (_RUN_DOCKER and _DOCKER_OK),
    reason="Set RUN_DOCKER_TESTS=1 and ensure Docker is running to enable integration tests",
)


@pytest.mark.docker
@_skip_docker
class TestDockerIntegration:
    """Integration tests that run real containers.

    Marked with @pytest.mark.docker; skipped automatically unless
    RUN_DOCKER_TESTS=1 is set in the environment.
    """

    _runner = DockerRunner()
    _limits = Limits(cpu_count=1.0, memory_mb=256, pids_limit=64, timeout_s=15)

    def test_echo_hello(self, tmp_path: Path) -> None:
        """Container runs echo and returns the output."""
        slow_start_limits = Limits(cpu_count=1.0, memory_mb=256, pids_limit=64, timeout_s=60)
        result = self._runner.run(tmp_path, "echo hello", slow_start_limits)
        assert result.timed_out is False
        assert result.exit_code == 0
        assert "hello" in result.stdout

    def test_timeout_timed_out_true(self, tmp_path: Path) -> None:
        """sleep 30 with a 3-second timeout sets timed_out=True."""
        short_limits = Limits(cpu_count=1.0, memory_mb=256, pids_limit=64, timeout_s=3)
        result = self._runner.run(tmp_path, "sleep 30", short_limits)
        assert result.timed_out is True
        assert result.exit_code is None

    def test_timeout_no_container_remains(self, tmp_path: Path) -> None:
        """After a timeout, the named container must not appear in docker ps -a."""
        short_limits = Limits(cpu_count=1.0, memory_mb=256, pids_limit=64, timeout_s=3)

        # Capture the name by intercepting the command build.  We run the real
        # container but snoop on the generated name.
        original_popen = subprocess.Popen
        seen_names: list[str] = []

        def popen_spy(cmd, **kw):  # type: ignore[override]
            if isinstance(cmd, list) and len(cmd) > 3 and cmd[0] == "docker" and "--name" in cmd:
                idx = cmd.index("--name")
                seen_names.append(cmd[idx + 1])
            return original_popen(cmd, **kw)

        with patch("app.sandbox.runner.subprocess.Popen", side_effect=popen_spy):
            result = self._runner.run(tmp_path, "sleep 30", short_limits)

        assert result.timed_out is True
        assert seen_names, "No container name was captured"
        container_name = seen_names[0]

        # Give Docker a moment to process the kill.
        time.sleep(1)

        ps = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}"],
            capture_output=True, text=True, shell=False,
        )
        running_names = ps.stdout.splitlines()
        assert container_name not in running_names, (
            f"Container {container_name!r} still appears in docker ps -a after timeout"
        )

    def test_exit_code_propagated(self, tmp_path: Path) -> None:
        """A script that exits with code 3 must produce exit_code==3."""
        result = self._runner.run(tmp_path, "exit 3", self._limits)
        assert result.timed_out is False
        assert result.exit_code == 3
