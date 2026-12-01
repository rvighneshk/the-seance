"""Tests for the shared virtualenv volume (Ritual task 7.2)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.build import BuildRecipe, build_script, run_build  # noqa: E402
from app.autopsy.models import Limits, RunResult  # noqa: E402
from app.ritual.boot import boot_check  # noqa: E402
from app.ritual.models import RitualConfig  # noqa: E402
from app.sandbox.runner import (  # noqa: E402
    DockerRunner,
    FakeRunner,
    FakeService,
    Mount,
    build_chown_cmd,
    build_docker_cmd,
    build_service_cmd,
)

VOLUME = "seance-venv-abcdef123456"
MOUNT = Mount(volume=VOLUME, container_path="/venv")
LIMITS = Limits()
WORKSPACE = Path("fake-workspace")
EMPTY = BuildRecipe()


# --------------------------------------------------------------------------- Mount


def test_mount_defaults() -> None:
    assert MOUNT.read_only is False
    assert MOUNT.docker_arg() == f"{VOLUME}:/venv"
    assert Mount(volume=VOLUME, container_path="/venv", read_only=True).docker_arg() == f"{VOLUME}:/venv:ro"


def test_mount_is_frozen() -> None:
    with pytest.raises(ValidationError):
        MOUNT.volume = "seance-venv-other-name"  # type: ignore[misc]


@pytest.mark.parametrize(
    "name",
    [
        "",
        "venv",
        "seance-venv-short",  # 5 chars after the prefix
        "seance-venv-" + "a" * 41,
        "seance-venv-ABCDEFGH",
        "seance-venv-abcdefgh\n",
        "seance-venv-abc_defgh",
        "other-venv-abcdefgh",
        "/home/user",
        "C:\\Users\\me",
        "./seance-venv-abcdefgh",
        "seance-venv-abcdefgh:/etc",
    ],
)
def test_mount_rejects_bad_volume_names(name: str) -> None:
    with pytest.raises(ValidationError):
        Mount(volume=name, container_path="/venv")


@pytest.mark.parametrize("name", ["seance-venv-abcdefgh", "seance-venv-" + "a1-" * 13 + "z"])
def test_mount_accepts_boundary_names(name: str) -> None:
    assert Mount(volume=name, container_path="/venv").volume == name


@pytest.mark.parametrize(
    "path", ["", "/work", "/venv/", "/venv/x", "venv", "/tmp/venv", "/", "C:\\venv", "/venv\n", "/etc"]
)
def test_mount_rejects_wrong_container_path(path: str) -> None:
    with pytest.raises(ValidationError):
        Mount(volume=VOLUME, container_path=path)


# --------------------------------------------------------------------------- command builders


def _volume_args(cmd: list[str]) -> list[str]:
    return [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "-v"]


def _hardening_present(cmd: list[str]) -> None:
    for flag in ("--rm", "--cpus", "--memory", "--pids-limit"):
        assert flag in cmd
    assert cmd[cmd.index("--cap-drop") + 1] == "ALL"
    assert cmd[cmd.index("--security-opt") + 1] == "no-new-privileges"


def test_run_cmd_has_volume_flag_and_no_extra_mounts(tmp_path: Path) -> None:
    cmd = build_docker_cmd(
        workspace=tmp_path, script="true", limits=LIMITS, name="n", mounts=(MOUNT,), _has_getuid=False
    )
    assert _volume_args(cmd) == [f"{tmp_path.resolve()}:/work", f"{VOLUME}:/venv"]
    _hardening_present(cmd)


def test_service_cmd_has_volume_flag_and_no_extra_mounts(tmp_path: Path) -> None:
    cmd = build_service_cmd(
        workspace=tmp_path, command="x", container_port=8000, limits=LIMITS, ttl_s=5,
        name="n", mounts=(MOUNT,), _has_getuid=False,
    )
    assert _volume_args(cmd) == [f"{tmp_path.resolve()}:/work", f"{VOLUME}:/venv"]
    assert "127.0.0.1::8000" in cmd
    _hardening_present(cmd)


def test_cmds_without_mounts_are_unchanged(tmp_path: Path) -> None:
    plain = build_docker_cmd(workspace=tmp_path, script="true", limits=LIMITS, name="n", _has_getuid=False)
    assert _volume_args(plain) == [f"{tmp_path.resolve()}:/work"]
    assert plain == build_docker_cmd(
        workspace=tmp_path, script="true", limits=LIMITS, name="n", mounts=(), _has_getuid=False
    )


def test_user_flag_still_applied_with_mounts(tmp_path: Path) -> None:
    cmd = build_docker_cmd(
        workspace=tmp_path, script="true", limits=LIMITS, name="n", mounts=(MOUNT,),
        _has_getuid=True, _uid=1000, _gid=1001,
    )
    assert cmd[cmd.index("--user") + 1] == "1000:1001"


def test_chown_cmd_is_minimal() -> None:
    cmd = build_chown_cmd(volume=VOLUME, uid=1000, gid=1001, name="n")
    assert _volume_args(cmd) == [f"{VOLUME}:/venv"]
    assert cmd[-3:] == ["chown", "1000:1001", "/venv"]
    assert "--network" in cmd and cmd[cmd.index("--network") + 1] == "none"
    assert cmd[cmd.index("--cap-drop") + 1] == "ALL"
    assert cmd[cmd.index("--cap-add") + 1] == "CHOWN"
    with pytest.raises(ValueError):
        build_chown_cmd(volume="/etc", uid=1, gid=1, name="n")


# --------------------------------------------------------------------------- build_script


@pytest.mark.parametrize("manifest", ["requirements.txt", "pyproject.toml", "setup.py", None])
def test_build_script_default_venv_dir_is_unchanged(manifest: str | None) -> None:
    assert build_script(manifest, EMPTY) == build_script(manifest, EMPTY, "/tmp/venv")
    script = build_script(manifest, EMPTY)
    assert "python -m venv /tmp/venv\n. /tmp/venv/bin/activate\n" in script
    assert "find" not in script.split("##STAGE install")[0]


def test_build_script_venv_volume_cleans_then_activates() -> None:
    script = build_script("requirements.txt", EMPTY, "/venv")
    lines = script.splitlines()
    assert lines[:2] == ["set -u", "exec 2>&1"]
    assert lines[2:5] == [
        "find /venv -mindepth 1 -delete",
        "python -m venv /venv",
        ". /venv/bin/activate",
    ]
    assert "/tmp/venv" not in script


def test_build_script_rejects_other_venv_dirs() -> None:
    for bad in ("/work", "/venv; rm -rf /", "", "venv"):
        with pytest.raises(ValueError):
            build_script("requirements.txt", EMPTY, bad)


_OK = RunResult(
    stdout="##STAGE install\n##EXIT_INSTALL 0\n##STAGE compile\n##EXIT_COMPILE 0\n",
    stderr="", exit_code=0, timed_out=False, duration_s=1.0,
)


def test_run_build_passes_mount_and_venv_script() -> None:
    runner = FakeRunner([_OK])
    run_build(WORKSPACE, "requirements.txt", EMPTY, runner, LIMITS, venv_volume=VOLUME)
    call = runner.calls[0]
    assert call.mounts == (MOUNT,)
    assert "find /venv -mindepth 1 -delete" in call.script


def test_run_build_without_volume_has_no_mounts() -> None:
    runner = FakeRunner([_OK])
    run_build(WORKSPACE, "requirements.txt", EMPTY, runner, LIMITS)
    assert runner.calls[0].mounts == ()
    assert runner.calls[0].script == build_script("requirements.txt", EMPTY)


# --------------------------------------------------------------------------- boot


SMOKE = {"command": "python app.py", "container_port": 8000, "url_path": "/", "expect_http_status": 200}


def _boot(runner: FakeRunner, **kwargs: object) -> None:
    events: list[BaseModel] = []
    boot_check(
        WORKSPACE, EMPTY, SMOKE, runner, RitualConfig(boot_timeout_s=5), events.append,
        sleep=lambda _s: None, fetch=lambda _u: 200, **kwargs,  # type: ignore[arg-type]
    )


def test_boot_wraps_command_when_volume_given() -> None:
    runner = FakeRunner([], services=[FakeService()])
    _boot(runner, venv_volume=VOLUME)
    call = runner.service_calls[0]
    assert call.command == ". /venv/bin/activate && python app.py"
    assert call.mounts == (MOUNT,)


def test_boot_without_volume_is_unchanged() -> None:
    runner = FakeRunner([], services=[FakeService()])
    _boot(runner)
    call = runner.service_calls[0]
    assert call.command == "python app.py"
    assert call.mounts == ()


def test_boot_with_invalid_volume_name_fails_cleanly() -> None:
    runner = FakeRunner([], services=[FakeService()])
    events: list[BaseModel] = []
    result = boot_check(
        WORKSPACE, EMPTY, SMOKE, runner, RitualConfig(boot_timeout_s=5), events.append,
        sleep=lambda _s: None, fetch=lambda _u: 200, venv_volume="/etc",
    )
    assert not result.ok and result.status == "start-failed"
    assert runner.service_calls == []


# --------------------------------------------------------------------------- fake runner


def test_fake_runner_records_mounts() -> None:
    runner = FakeRunner([_OK])
    runner.run(WORKSPACE, "true", LIMITS, (MOUNT,))
    runner.start_service(WORKSPACE, "x", 80, LIMITS, 5, (MOUNT,))
    assert runner.calls[0].mounts == (MOUNT,)
    assert runner.service_calls[0].mounts == (MOUNT,)


def test_fake_runner_default_mounts_empty() -> None:
    runner = FakeRunner([_OK])
    runner.run(WORKSPACE, "true", LIMITS)
    runner.start_service(WORKSPACE, "x", 80, LIMITS, 5)
    assert runner.calls[0].mounts == () and runner.service_calls[0].mounts == ()


def test_fake_runner_records_volume_calls() -> None:
    runner = FakeRunner([])
    runner.create_volume(VOLUME)
    runner.remove_volume(VOLUME)
    assert runner.created_volumes == [VOLUME]
    assert runner.removed_volumes == [VOLUME]
    with pytest.raises(ValueError):
        runner.create_volume("/etc")
    with pytest.raises(ValueError):
        runner.remove_volume("nope")


# --------------------------------------------------------------------------- docker


def _docker_ready() -> bool:
    if os.environ.get("RUN_DOCKER_TESTS") != "1" or shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _volume_names() -> list[str]:
    out = subprocess.run(
        ["docker", "volume", "ls", "--format", "{{.Name}}"], capture_output=True, check=True, shell=False
    )
    return out.stdout.decode("utf-8", errors="replace").split()


@pytest.mark.docker
@pytest.mark.skipif(not _docker_ready(), reason="set RUN_DOCKER_TESTS=1 with Docker running")
def test_real_venv_shared_between_build_and_boot(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("six==1.16.0\n", encoding="utf-8")
    (tmp_path / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    volume = f"seance-venv-{uuid.uuid4().hex[:12]}"
    runner = DockerRunner()
    runner.create_volume(volume)
    try:
        assert volume in _volume_names()
        build = run_build(
            tmp_path, "requirements.txt", EMPTY, runner, Limits(timeout_s=300), venv_volume=volume
        )
        assert build.install_exit == 0, build.tail()
        assert build.compile_exit == 0, build.tail()

        smoke = {
            "command": 'python -c "import six" && python -m http.server 8000',
            "container_port": 8000, "url_path": "/", "expect_http_status": 200,
        }
        result = boot_check(
            tmp_path, EMPTY, smoke, runner, RitualConfig(boot_timeout_s=60), lambda _e: None,
            venv_volume=volume,
        )
        assert result.ok, result.detail
    finally:
        runner.remove_volume(volume)
    assert volume not in _volume_names()
