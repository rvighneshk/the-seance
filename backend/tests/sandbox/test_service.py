"""Tests for sandbox service support (Ritual task 6 and 6.1)."""
from __future__ import annotations

import io
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.models import Limits
from app.sandbox.runner import (
    DockerRunner,
    DockerService,
    FakeRunner,
    FakeService,
    SandboxRunner,
    ServiceError,
    ServiceHandle,
    build_service_cmd,
    parse_docker_port,
    running_service,
)

LIMITS = Limits(cpu_count=1.0, memory_mb=256, pids_limit=32, timeout_s=30)


def cmd(**kw: object) -> list[str]:
    args: dict[str, object] = {
        "workspace": Path("."),
        "command": "python -m http.server 8000",
        "container_port": 8000,
        "limits": LIMITS,
        "ttl_s": 120,
        "name": "seance-svc-test",
        "_has_getuid": False,
    }
    args.update(kw)
    return build_service_cmd(**args)  # type: ignore[arg-type]


def pair(c: list[str], flag: str) -> str:
    return c[c.index(flag) + 1]


# ---------------------------------------------------------------------------
# Command builder
# ---------------------------------------------------------------------------


def test_hardening_flags_present() -> None:
    c = cmd()
    assert c[:3] == ["docker", "run", "-d"]
    assert "--rm" in c
    assert pair(c, "--cap-drop") == "ALL"
    assert pair(c, "--security-opt") == "no-new-privileges"
    assert pair(c, "--cpus") == "1.0"
    assert pair(c, "--memory") == "256m"
    assert pair(c, "--pids-limit") == "32"
    assert "HOME=/tmp" in c
    assert pair(c, "-w") == "/work"


def test_publish_is_loopback_only_with_ephemeral_port() -> None:
    c = cmd(container_port=8123)
    publishes = [c[i + 1] for i, a in enumerate(c) if a in ("-p", "--publish")]
    assert publishes == ["127.0.0.1::8123"]
    assert "-P" not in c
    assert "--network=host" not in c
    assert "host" not in c


def test_exactly_one_mount_and_no_privileged() -> None:
    c = cmd(workspace=Path("somedir"))
    mounts = [c[i + 1] for i, a in enumerate(c) if a in ("-v", "--volume", "--mount")]
    assert len(mounts) == 1
    assert mounts[0].endswith(":/work")
    assert "--privileged" not in c
    assert not any(a.startswith("--privileged") for a in c)
    assert "docker.sock" not in " ".join(c)


def test_no_secrets_only_whitelisted_env() -> None:
    c = cmd()
    envs = [c[i + 1] for i, a in enumerate(c) if a == "-e"]
    assert all("=" in e for e in envs)  # never "-e NAME" which would copy the host value
    assert {e.split("=")[0] for e in envs} <= {
        "HOME", "PIP_CACHE_DIR", "PYTHONIOENCODING", "PYTHONUNBUFFERED",
    }
    assert "--env-file" not in c


def test_ttl_wrapper() -> None:
    c = cmd(ttl_s=45)
    i = c.index("timeout")
    assert "45" in c[i : i + 3]
    assert c[i + 3 : i + 5] == ["bash", "-c"]
    assert c[-1].endswith("python -m http.server 8000")
    assert c.index("python:3.12-slim") < i


def test_user_flag_on_posix_only() -> None:
    assert "--user" not in cmd(_has_getuid=False)
    posix = cmd(_has_getuid=True, _uid=1000, _gid=1000)
    assert pair(posix, "--user") == "1000:1000"


class FakePopen:
    """Stands in for the attached ``docker run`` client. ``exit_code=None`` means still running."""

    instances: ClassVar[list[FakePopen]] = []

    def __init__(self, argv: list[str], output: bytes = b"", exit_code: int | None = None) -> None:
        self.args = argv
        self.stdout = io.BytesIO(output)
        self.returncode = exit_code
        FakePopen.instances.append(self)

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def kill(self) -> None:
        self.returncode = -9


def popen(output: bytes = b"", exit_code: int | None = None):  # type: ignore[no-untyped-def]
    FakePopen.instances = []
    return patch(
        "app.sandbox.runner.subprocess.Popen",
        side_effect=lambda argv, **kw: FakePopen(argv, output, exit_code),
    )


def port_ok(argv: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
    if argv[:2] == ["docker", "port"]:
        return subprocess.CompletedProcess(argv, 0, b"127.0.0.1:40000\n", b"")
    return subprocess.CompletedProcess(argv, 0, b"", b"")


def test_service_cmd_detaches_only_when_asked() -> None:
    assert cmd()[:3] == ["docker", "run", "-d"]
    attached = cmd(detach=False)
    assert "-d" not in attached and attached[:3] == ["docker", "run", "--rm"]


def test_unique_names_from_runner() -> None:
    with popen(), patch("app.sandbox.runner.subprocess.run", side_effect=port_ok):
        runner = DockerRunner()
        runner.start_service(Path("."), "sleep 1", 80, LIMITS, 10)
        runner.start_service(Path("."), "sleep 1", 80, LIMITS, 10)
    names = [pair(p.args, "--name") for p in FakePopen.instances]
    assert len(names) == 2 and names[0] != names[1]
    assert all(n.startswith("seance-svc-") for n in names)
    assert all("-d" not in p.args and "--rm" in p.args and "--cap-drop" in p.args for p in FakePopen.instances)


def test_start_service_uses_url_from_docker_port() -> None:
    def fake_run(argv: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
        if argv[:2] == ["docker", "port"]:
            assert argv[3] == "8000/tcp"
            return subprocess.CompletedProcess(argv, 0, b"127.0.0.1:41234\n", b"")
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    with popen(), patch("app.sandbox.runner.subprocess.run", side_effect=fake_run):
        handle = DockerRunner().start_service(Path("."), "sleep 1", 8000, LIMITS, 10)
    assert handle.url == "http://127.0.0.1:41234"


def test_failed_start_cleans_up_and_raises_with_the_output() -> None:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1, b"", b"")

    with (
        popen(b"docker: Error response from daemon: no such image\n", 125),
        patch("app.sandbox.runner.subprocess.run", side_effect=fake_run),
        pytest.raises(ServiceError) as err,
    ):
        DockerRunner().start_service(Path("."), "sleep 1", 8000, LIMITS, 10)
    assert "no such image" in str(err.value)
    assert any(c[:3] == ["docker", "rm", "-f"] for c in calls)


def test_crash_during_startup_keeps_the_app_output() -> None:
    crash = b"Traceback (most recent call last):\nImportError: cannot import name 'get_cache'\n"
    with (
        popen(crash, 1),
        patch("app.sandbox.runner.subprocess.run", side_effect=port_ok),
        pytest.raises(ServiceError) as err,
    ):
        DockerRunner().start_service(Path("."), "python manage.py runserver", 8000, LIMITS, 10)
    assert "ImportError: cannot import name 'get_cache'" in str(err.value)


def test_logs_survive_the_container_exiting() -> None:
    """With --rm the container is gone after it exits; the output must come from the stream."""
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(argv)
        return port_ok(argv, **kw)

    with popen(b"starting\nKeyError: 'SECRET'\n"), patch("app.sandbox.runner.subprocess.run", side_effect=fake_run):
        handle = DockerRunner().start_service(Path("."), "run", 8000, LIMITS, 10)
        assert handle.is_running()
        FakePopen.instances[0].returncode = 1  # the app crashes
        assert not handle.is_running()
        assert handle.logs() == "starting\nKeyError: 'SECRET'\n"
        handle.stop()
    assert not any(c[:2] == ["docker", "logs"] for c in calls)


def test_parse_docker_port_accepts_only_loopback() -> None:
    assert parse_docker_port("127.0.0.1:5000\n") == "http://127.0.0.1:5000"
    for bad in ("0.0.0.0:5000", "[::]:5000", "", "garbage"):
        with pytest.raises(ServiceError):
            parse_docker_port(bad)


@pytest.mark.parametrize("port", [0, -1, 65536, "80", None, True, 1.5])
def test_invalid_port_rejected(port: object) -> None:
    with pytest.raises(ValueError):
        cmd(container_port=port)
    with pytest.raises(ValueError):
        FakeRunner([]).start_service(Path("."), "x", port, LIMITS, 10)  # type: ignore[arg-type]


@pytest.mark.parametrize("command", ["", "   ", "a\x00b", "x" * 5000])
def test_invalid_command_rejected(command: str) -> None:
    with pytest.raises(ValueError):
        cmd(command=command)
    with pytest.raises(ValueError):
        FakeRunner([]).start_service(Path("."), command, 80, LIMITS, 10)


@pytest.mark.parametrize("ttl", [0, -5, 3601, True])
def test_invalid_ttl_rejected(ttl: int) -> None:
    with pytest.raises(ValueError):
        cmd(ttl_s=ttl)


# ---------------------------------------------------------------------------
# DockerService.stop
# ---------------------------------------------------------------------------


def test_stop_is_idempotent_and_never_raises() -> None:
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kw: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1, b"", b"No such container")

    svc = DockerService("seance-svc-x", "http://127.0.0.1:1")
    with patch("app.sandbox.runner.subprocess.run", side_effect=fake_run):
        svc.stop()
        svc.stop()
    assert calls == [["docker", "rm", "-f", "seance-svc-x"]] * 2


def test_protocols_satisfied() -> None:
    assert isinstance(FakeRunner([]), SandboxRunner)
    assert isinstance(DockerRunner(), SandboxRunner)
    assert isinstance(FakeService(), ServiceHandle)
    assert isinstance(DockerService("n", "u"), ServiceHandle)


# ---------------------------------------------------------------------------
# Fake service
# ---------------------------------------------------------------------------


def test_fake_service_scripted_values() -> None:
    svc = FakeService(url="http://127.0.0.1:5555", log_text="hello\n", statuses=[True, True, False])
    runner = FakeRunner([], services=[svc])
    handle = runner.start_service(Path("."), "run it", 8000, LIMITS, 30)
    assert handle is svc
    assert handle.url == "http://127.0.0.1:5555"
    assert handle.logs() == "hello\n"
    assert [handle.is_running() for _ in range(5)] == [True, True, False, False, False]
    call = runner.service_calls[0]
    assert (call.command, call.container_port, call.ttl_s) == ("run it", 8000, 30)


def test_fake_service_stop_idempotent() -> None:
    svc = FakeService()
    assert svc.is_running()
    svc.stop()
    svc.stop()
    assert svc.stop_calls == 2
    assert not svc.is_running()


def test_fake_runner_default_service() -> None:
    handle = FakeRunner([]).start_service(Path("."), "x", 80, LIMITS, 5)
    assert handle.url.startswith("http://127.0.0.1:")


def test_running_service_stops_on_exit_and_on_error() -> None:
    svc = FakeService()
    with running_service(FakeRunner([], services=[svc]), Path("."), "x", 80, LIMITS, 5) as h:
        assert h is svc and svc.is_running()
    assert svc.stopped

    svc2 = FakeService()
    with pytest.raises(RuntimeError):
        with running_service(FakeRunner([], services=[svc2]), Path("."), "x", 80, LIMITS, 5):
            raise RuntimeError("boom")
    assert svc2.stopped


# ---------------------------------------------------------------------------
# Integration (real Docker)
# ---------------------------------------------------------------------------


@pytest.mark.docker
@pytest.mark.skipif(os.environ.get("RUN_DOCKER_TESTS") != "1", reason="set RUN_DOCKER_TESTS=1 to run")
def test_real_http_server_service(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<h1>alive</h1>", encoding="utf-8")
    runner = DockerRunner()
    handle = runner.start_service(tmp_path, "python -m http.server 8000", 8000, LIMITS, 60)
    assert isinstance(handle, DockerService)
    name = handle.name
    try:
        assert handle.url.startswith("http://127.0.0.1:")
        status = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(handle.url, timeout=3) as resp:  # noqa: S310
                    status = resp.status
                    break
            except OSError:
                time.sleep(0.5)
        assert status == 200
        assert handle.is_running()
        assert "GET /" in handle.logs()
    finally:
        handle.stop()
    handle.stop()  # second call must be harmless
    listing = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"name={name}", "--format", "{{.Names}}"],
        capture_output=True, check=True, shell=False,
    )
    assert listing.stdout.decode().strip() == ""
    assert not handle.is_running()


@pytest.mark.docker
@pytest.mark.skipif(os.environ.get("RUN_DOCKER_TESTS") != "1", reason="set RUN_DOCKER_TESTS=1 to run")
def test_real_crashing_service_keeps_its_output(tmp_path: Path) -> None:
    command = "python -c \"print('seance-crash-marker'); raise SystemExit(3)\""
    with pytest.raises(ServiceError) as err:
        DockerRunner().start_service(tmp_path, command, 8000, LIMITS, 30)
    assert "seance-crash-marker" in str(err.value)
