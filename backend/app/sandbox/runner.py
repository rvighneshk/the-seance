"""Sandbox runner: protocol, Docker implementation, and fake for tests.

Design principles (from safety.md and design.md):
- Docker is driven through the CLI via subprocess with argument *lists* only
  (never shell=True), so user-supplied paths can never become shell injections.
- Every container gets a unique name so parallel runs don't collide.
- Hardening flags are non-negotiable: --rm, --cpus, --memory, --pids-limit,
  --cap-drop ALL, --security-opt no-new-privileges.
- --user uid:gid is added only on platforms that have os.getuid (POSIX).
- env HOME=/tmp, PIP_CACHE_DIR=/tmp/pipcache, PYTHONIOENCODING=utf-8 are
  passed explicitly so the container is never influenced by the host env.
- Only the per-run workspace clone is mounted, read-write at /work, plus optional
  named volumes (``Mount``: name ``seance-venv-*``, path ``/venv``; never host paths).
- Output is decoded as UTF-8 with errors="replace" so non-UTF-8 bytes from
  native build tools never crash the pipeline.
- The script is wrapped with ``exec 2>&1`` as the first statement so stderr
  and stdout are merged in chronological order, matching vet_tomb.py.
- A per-run timeout calls ``docker kill <name>`` and returns timed_out=True.
- Cleanup (docker rm -f if anything survived) runs in a finally block.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import uuid
from collections import deque
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, field_validator

from app.autopsy.models import Limits, RunResult

# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------

DEFAULT_IMAGE = "python:3.12-slim"

MAX_COMMAND_CHARS = 4096
MAX_TTL_S = 3600
LOOPBACK = "127.0.0.1"


VENV_VOLUME_RE = re.compile(r"^seance-venv-[a-z0-9-]{8,40}$")
VENV_CONTAINER_PATH = "/venv"


class Mount(BaseModel):
    """A named Docker volume mounted into a sandbox. Host paths are never accepted."""

    model_config = ConfigDict(frozen=True)

    volume: str
    container_path: str
    read_only: bool = False

    @field_validator("volume")
    @classmethod
    def _check_volume(cls, value: str) -> str:
        if not VENV_VOLUME_RE.fullmatch(value):
            raise ValueError(f"invalid volume name: {value!r}")
        return value

    @field_validator("container_path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        if value != VENV_CONTAINER_PATH:
            raise ValueError(f"container_path must be exactly {VENV_CONTAINER_PATH!r}")
        return value

    def docker_arg(self) -> str:
        """The value for ``-v``: ``<volume>:<container_path>[:ro]``."""
        return f"{self.volume}:{self.container_path}" + (":ro" if self.read_only else "")


def _validate_volume_name(name: str) -> None:
    if not isinstance(name, str) or not VENV_VOLUME_RE.fullmatch(name):
        raise ValueError(f"invalid volume name: {name!r}")


class ServiceError(RuntimeError):
    """Raised when a sandboxed service cannot be started."""


@runtime_checkable
class ServiceHandle(Protocol):
    """A long-running sandboxed process whose port is published on loopback only."""

    @property
    def url(self) -> str:
        """``http://127.0.0.1:<ephemeral host port>``."""
        ...

    def logs(self) -> str:
        """Combined stdout+stderr produced so far."""
        ...

    def is_running(self) -> bool:
        """True while the container is still up."""
        ...

    def stop(self) -> None:
        """Remove the container. Safe to call any number of times."""
        ...


def validate_service_args(
    command: str, container_port: int, ttl_s: int
) -> None:
    """Reject unusable service arguments (shared by DockerRunner and FakeRunner)."""
    if isinstance(container_port, bool) or not isinstance(container_port, int):
        raise ValueError("container_port must be an integer")
    if not 1 <= container_port <= 65535:
        raise ValueError(f"container_port out of range: {container_port}")
    if isinstance(ttl_s, bool) or not isinstance(ttl_s, int) or not 1 <= ttl_s <= MAX_TTL_S:
        raise ValueError(f"ttl_s must be an integer between 1 and {MAX_TTL_S}")
    if not isinstance(command, str) or not command.strip():
        raise ValueError("command must not be empty")
    if "\x00" in command or len(command) > MAX_COMMAND_CHARS:
        raise ValueError("command contains NUL or is too long")


@runtime_checkable
class SandboxRunner(Protocol):
    """Minimal interface satisfied by DockerRunner and FakeRunner."""

    def run(
        self,
        workspace: Path,
        script: str,
        limits: Limits,
        mounts: tuple[Mount, ...] = (),
    ) -> RunResult:
        """Run *script* inside a sandbox rooted at *workspace*.

        Parameters
        ----------
        workspace:
            Absolute path to the cloned repo on the host.  Mounted read-write
            at ``/work`` inside the container.
        script:
            Shell script text executed via ``bash -c``.  The runner prepends
            ``exec 2>&1\\n`` so stderr is merged into stdout.
        limits:
            Resource and timeout constraints.
        mounts:
            Optional named volumes to mount (see :class:`Mount`).

        Returns
        -------
        RunResult
            Combined stdout+stderr, exit code (None on timeout), timed_out
            flag, and elapsed duration.
        """
        ...

    def start_service(
        self,
        workspace: Path,
        command: str,
        container_port: int,
        limits: Limits,
        ttl_s: int,
        mounts: tuple[Mount, ...] = (),
    ) -> ServiceHandle:
        """Start *command* as a long-running service and return its handle.

        The container port is published on 127.0.0.1 only, on an ephemeral host
        port. The container kills the command after *ttl_s* seconds.
        """
        ...

    def create_volume(self, name: str) -> None:
        """Create the named volume (name must match ``VENV_VOLUME_RE``)."""
        ...

    def remove_volume(self, name: str) -> None:
        """Remove the named volume; errors are ignored."""
        ...


# ---------------------------------------------------------------------------
# Command builder (pure function — easy to unit-test without subprocess)
# ---------------------------------------------------------------------------

def build_docker_cmd(
    *,
    workspace: Path,
    script: str,
    limits: Limits,
    name: str,
    image: str = DEFAULT_IMAGE,
    mounts: tuple[Mount, ...] = (),
    _has_getuid: bool | None = None,
    _uid: int | None = None,
    _gid: int | None = None,
) -> list[str]:
    """Return the ``docker run`` argument list for one sandbox run.

    Parameters
    ----------
    workspace:
        Host-side path that will be bind-mounted at ``/work``.
    script:
        The shell script to run inside the container.  ``exec 2>&1`` is
        prepended here so stderr is always merged into stdout.
    limits:
        Resource caps.
    name:
        Unique container name for this run.
    image:
        Docker image to use.
    _has_getuid:
        Override for the ``hasattr(os, 'getuid')`` check; ``None`` means
        perform the real check.  Used by tests to simulate Windows.
    _uid:
        Override uid for the ``--user`` flag.  ``None`` means call
        ``os.getuid()``.  Used by tests to simulate POSIX on Windows.
    _gid:
        Override gid for the ``--user`` flag.  ``None`` means call
        ``os.getgid()``.  Used by tests to simulate POSIX on Windows.
    """
    has_uid = hasattr(os, "getuid") if _has_getuid is None else _has_getuid

    # Prepend exec 2>&1 exactly as vet_tomb.py does, so stderr and stdout are
    # merged chronologically inside the container.
    full_script = "exec 2>&1\n" + script

    cmd: list[str] = [
        "docker", "run",
        "--rm",
        "--name", name,
        # Resource limits
        "--cpus", str(limits.cpu_count),
        "--memory", f"{limits.memory_mb}m",
        "--pids-limit", str(limits.pids_limit),
        # Security hardening
        "--security-opt", "no-new-privileges",
        "--cap-drop", "ALL",
        # Clean environment for the container
        "-e", "HOME=/tmp",
        "-e", "PIP_CACHE_DIR=/tmp/pipcache",
        "-e", "PYTHONIOENCODING=utf-8",
        # Workspace mount
        "-v", f"{workspace.resolve()}:/work",
        "-w", "/work",
    ]
    for mount in mounts:
        cmd += ["-v", mount.docker_arg()]

    # Non-root user: only on POSIX hosts that have os.getuid.
    # Skipped on Windows because the uid/gid concept does not apply the same way.
    if has_uid:
        uid = _uid if _uid is not None else os.getuid()  # type: ignore[attr-defined]
        gid = _gid if _gid is not None else os.getgid()  # type: ignore[attr-defined]
        cmd += ["--user", f"{uid}:{gid}"]

    cmd += [image, "bash", "-c", full_script]
    return cmd


def build_service_cmd(
    *,
    workspace: Path,
    command: str,
    container_port: int,
    limits: Limits,
    ttl_s: int,
    name: str,
    image: str = DEFAULT_IMAGE,
    mounts: tuple[Mount, ...] = (),
    _has_getuid: bool | None = None,
    _uid: int | None = None,
    _gid: int | None = None,
    detach: bool = True,
) -> list[str]:
    """Return the ``docker run`` argument list for one service.

    ``detach=False`` keeps the client attached so the caller can stream the output; the
    runner uses that, because with ``--rm`` a crashed container is gone before
    ``docker logs`` could read why it crashed.

    Same hardening as :func:`build_docker_cmd`. The port is published on loopback
    with an ephemeral host port, and the command runs under ``timeout`` so the
    container exits by itself after *ttl_s* seconds (``--rm`` then removes it).
    """
    validate_service_args(command, container_port, ttl_s)
    has_uid = hasattr(os, "getuid") if _has_getuid is None else _has_getuid

    cmd: list[str] = ["docker", "run"]
    if detach:
        cmd.append("-d")
    cmd += [
        "--rm",
        "--name", name,
        "--cpus", str(limits.cpu_count),
        "--memory", f"{limits.memory_mb}m",
        "--pids-limit", str(limits.pids_limit),
        "--security-opt", "no-new-privileges",
        "--cap-drop", "ALL",
        "-e", "HOME=/tmp",
        "-e", "PIP_CACHE_DIR=/tmp/pipcache",
        "-e", "PYTHONIOENCODING=utf-8",
        "-e", "PYTHONUNBUFFERED=1",
        "-p", f"{LOOPBACK}::{container_port}",
        "-v", f"{workspace.resolve()}:/work",
        "-w", "/work",
    ]
    for mount in mounts:
        cmd += ["-v", mount.docker_arg()]
    if has_uid:
        uid = _uid if _uid is not None else os.getuid()  # type: ignore[attr-defined]
        gid = _gid if _gid is not None else os.getgid()  # type: ignore[attr-defined]
        cmd += ["--user", f"{uid}:{gid}"]

    cmd += [
        image,
        "timeout", "--kill-after=5", str(ttl_s),
        "bash", "-c", "exec 2>&1\n" + command,
    ]
    return cmd


def build_chown_cmd(
    *,
    volume: str,
    uid: int,
    gid: int,
    name: str,
    image: str = DEFAULT_IMAGE,
) -> list[str]:
    """Return the one-off ``docker run`` that gives *uid*:*gid* ownership of a new volume.

    Runs as root with only the CHOWN capability, no network, and only the volume mounted.
    """
    _validate_volume_name(volume)
    return [
        "docker", "run",
        "--rm",
        "--name", name,
        "--network", "none",
        "--memory", "64m",
        "--pids-limit", "16",
        "--security-opt", "no-new-privileges",
        "--cap-drop", "ALL",
        "--cap-add", "CHOWN",
        "--user", "0:0",
        "-v", f"{volume}:{VENV_CONTAINER_PATH}",
        image,
        "chown", f"{int(uid)}:{int(gid)}", VENV_CONTAINER_PATH,
    ]


_PORT_LINE_RE = re.compile(r"^(?P<host>127\.0\.0\.1):(?P<port>\d{1,5})$")


def parse_docker_port(output: str) -> str:
    """Return ``http://127.0.0.1:<port>`` from ``docker port`` output.

    Only a loopback mapping is accepted; anything else is an error, so a port can
    never be exposed on another interface by mistake.
    """
    for line in output.splitlines():
        match = _PORT_LINE_RE.match(line.strip())
        if match:
            return f"http://{match['host']}:{match['port']}"
    raise ServiceError("no loopback port mapping found")


SERVICE_LOG_MAX_LINES = 5000
PORT_WAIT_S = 60.0


class DockerService:
    """Handle for a container started by :meth:`DockerRunner.start_service`.

    With a ``process`` (the attached ``docker run`` client) the output is read into memory
    as it arrives, so it survives the container being removed by ``--rm`` when it exits.
    Without one, ``docker logs`` and ``docker inspect`` are used.
    """

    def __init__(self, name: str, url: str, process: subprocess.Popen[bytes] | None = None) -> None:
        self.name = name
        self._url = url
        self._proc = process
        self._lines: deque[str] = deque(maxlen=SERVICE_LOG_MAX_LINES)
        self._reader: threading.Thread | None = None
        if process is not None and process.stdout is not None:
            self._reader = threading.Thread(target=self._read, daemon=True)
            self._reader.start()

    def _read(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for raw in iter(self._proc.stdout.readline, b""):
            self._lines.append(raw.decode("utf-8", errors="replace"))

    @property
    def url(self) -> str:
        return self._url

    def logs(self) -> str:
        if self._proc is None:
            proc = subprocess.run(
                ["docker", "logs", self.name],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=False,
                check=False,
            )
            return proc.stdout.decode("utf-8", errors="replace")
        if self._proc.poll() is not None and self._reader is not None:
            self._reader.join(timeout=2)  # let the reader drain what the client printed last
        return "".join(self._lines)

    def is_running(self) -> bool:
        if self._proc is not None:
            return self._proc.poll() is None
        proc = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", self.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
            check=False,
        )
        return proc.returncode == 0 and proc.stdout.decode("utf-8", errors="replace").strip() == "true"

    def stop(self) -> None:
        """``docker rm -f``; errors are ignored so repeated calls are safe."""
        subprocess.run(
            ["docker", "rm", "-f", self.name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            check=False,
        )
        if self._proc is not None:
            try:
                self._proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            if self._reader is not None:
                self._reader.join(timeout=2)

    def __enter__(self) -> "DockerService":
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()


def _tail(text: str, lines: int = 5) -> str:
    return " | ".join(line.strip() for line in text.splitlines()[-lines:] if line.strip())


# ---------------------------------------------------------------------------
# Docker runner
# ---------------------------------------------------------------------------

class DockerRunner:
    """Runs a script inside a hardened Docker container.

    Parameters
    ----------
    image:
        Docker image tag.  Defaults to ``python:3.12-slim``.
    """

    def __init__(self, image: str = DEFAULT_IMAGE) -> None:
        self.image = image

    def run(
        self,
        workspace: Path,
        script: str,
        limits: Limits,
        mounts: tuple[Mount, ...] = (),
    ) -> RunResult:
        name = f"seance-{uuid.uuid4().hex[:12]}"
        start = time.monotonic()
        proc: subprocess.Popen[bytes] | None = None

        try:
            cmd = build_docker_cmd(
                workspace=workspace,
                script=script,
                limits=limits,
                name=name,
                image=self.image,
                mounts=mounts,
            )

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,  # captured separately; merged inside by exec 2>&1
                shell=False,
            )

            try:
                raw_out, raw_err = proc.communicate(timeout=limits.timeout_s)
            except subprocess.TimeoutExpired:
                # Kill the container so it doesn't linger.
                _docker_kill(name)
                proc.wait()
                duration = time.monotonic() - start
                # Collect whatever output arrived before the timeout.
                raw_out = b""
                raw_err = b""
                try:
                    raw_out, raw_err = proc.communicate(timeout=5)
                except Exception:
                    pass
                stdout = raw_out.decode("utf-8", errors="replace")
                stderr = raw_err.decode("utf-8", errors="replace")
                return RunResult(
                    stdout=stdout,
                    stderr=stderr,
                    exit_code=None,
                    timed_out=True,
                    duration_s=duration,
                )

            duration = time.monotonic() - start
            stdout = raw_out.decode("utf-8", errors="replace")
            stderr = raw_err.decode("utf-8", errors="replace")
            return RunResult(
                stdout=stdout,
                stderr=stderr,
                exit_code=proc.returncode,
                timed_out=False,
                duration_s=duration,
            )

        finally:
            # Belt-and-suspenders: if anything survived (e.g. communicate() raised
            # an unexpected exception), force-remove the container.
            _docker_kill(name)


    def start_service(
        self,
        workspace: Path,
        command: str,
        container_port: int,
        limits: Limits,
        ttl_s: int,
        mounts: tuple[Mount, ...] = (),
    ) -> ServiceHandle:
        name = f"seance-svc-{uuid.uuid4().hex[:12]}"
        cmd = build_service_cmd(
            workspace=workspace,
            command=command,
            container_port=container_port,
            limits=limits,
            ttl_s=ttl_s,
            name=name,
            image=self.image,
            mounts=mounts,
            detach=False,
        )
        try:
            process = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, shell=False
            )
        except OSError as exc:
            _docker_kill(name)
            raise ServiceError(f"docker run failed: {exc}") from exc
        service = DockerService(name, "", process)
        try:
            service._url = self._wait_for_port(service, container_port)
        except BaseException:
            # Never leave a half-started container behind.
            service.stop()
            raise
        return service

    def _wait_for_port(self, service: DockerService, container_port: int) -> str:
        """Poll ``docker port`` until the loopback mapping exists or the container exits."""
        deadline = time.monotonic() + PORT_WAIT_S
        while True:
            if not service.is_running():
                tail = _tail(service.logs())
                raise ServiceError(
                    "the container exited during startup" + (f"; last output: {tail}" if tail else "")
                )
            port = subprocess.run(
                ["docker", "port", service.name, f"{container_port}/tcp"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                check=False,
                timeout=30,
            )
            text = port.stdout.decode("utf-8", errors="replace")
            if port.returncode == 0 and text.strip():
                return parse_docker_port(text)  # anything but loopback raises
            if time.monotonic() >= deadline:
                raise ServiceError("docker port failed (container may have exited)")
            time.sleep(0.25)

    def create_volume(self, name: str) -> None:
        _validate_volume_name(name)
        created = subprocess.run(
            ["docker", "volume", "create", name],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            check=False,
            timeout=60,
        )
        if created.returncode != 0:
            detail = created.stderr.decode("utf-8", errors="replace").strip()
            raise ServiceError(f"docker volume create failed: {detail[-300:]}")
        if hasattr(os, "getuid"):
            # The sandbox runs as uid:gid; a fresh volume is root-owned, so hand it over.
            chown_name = f"seance-chown-{uuid.uuid4().hex[:12]}"
            cmd = build_chown_cmd(
                volume=name,
                uid=os.getuid(),  # type: ignore[attr-defined]
                gid=os.getgid(),  # type: ignore[attr-defined]
                name=chown_name,
                image=self.image,
            )
            try:
                chowned = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False,
                    check=False,
                    timeout=60,
                )
            except BaseException:
                _docker_kill(chown_name)
                self.remove_volume(name)
                raise
            if chowned.returncode != 0:
                self.remove_volume(name)
                detail = chowned.stderr.decode("utf-8", errors="replace").strip()
                raise ServiceError(f"could not chown volume: {detail[-300:]}")

    def remove_volume(self, name: str) -> None:
        """``docker volume rm -f``; errors are ignored so cleanup never raises."""
        _validate_volume_name(name)
        subprocess.run(
            ["docker", "volume", "rm", "-f", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            check=False,
        )


def _docker_kill(name: str) -> None:
    """Best-effort ``docker kill`` followed by ``docker rm -f``.

    Both calls are fire-and-forget; errors are suppressed because the
    container may already be gone.
    """
    subprocess.run(
        ["docker", "kill", name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        shell=False,
    )
    subprocess.run(
        ["docker", "rm", "-f", name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        shell=False,
    )


# ---------------------------------------------------------------------------
# Fake runner for tests
# ---------------------------------------------------------------------------

class FakeRunner:
    """Test double that returns pre-scripted RunResults in FIFO order.

    Parameters
    ----------
    results:
        Sequence of RunResult objects to return on successive ``run()`` calls.
        If more calls are made than results provided, raises IndexError.

    Usage::

        fake = FakeRunner([RunResult(stdout="ok", exit_code=0, ...)])
        result = fake.run(workspace, script, limits)
        assert fake.calls[0].script == script
    """

    def __init__(
        self,
        results: list[RunResult],
        services: Sequence[FakeService] | None = None,
    ) -> None:
        self._results: list[RunResult] = list(results)
        self._index: int = 0
        self.calls: list[_FakeCall] = []
        self._services: list[FakeService] = list(services or [])
        self.service_calls: list[_FakeServiceCall] = []
        self.created_volumes: list[str] = []
        self.removed_volumes: list[str] = []

    def create_volume(self, name: str) -> None:
        _validate_volume_name(name)
        self.created_volumes.append(name)

    def remove_volume(self, name: str) -> None:
        _validate_volume_name(name)
        self.removed_volumes.append(name)

    def start_service(
        self,
        workspace: Path,
        command: str,
        container_port: int,
        limits: Limits,
        ttl_s: int,
        mounts: tuple[Mount, ...] = (),
    ) -> ServiceHandle:
        validate_service_args(command, container_port, ttl_s)
        self.service_calls.append(
            _FakeServiceCall(workspace, command, container_port, limits, ttl_s, mounts)
        )
        index = len(self.service_calls) - 1
        if index < len(self._services):
            return self._services[index]
        service = FakeService()
        self._services.append(service)
        return service

    def run(
        self,
        workspace: Path,
        script: str,
        limits: Limits,
        mounts: tuple[Mount, ...] = (),
    ) -> RunResult:
        if self._index >= len(self._results):
            raise IndexError(
                f"FakeRunner has no result for call #{self._index + 1} "
                f"(only {len(self._results)} result(s) were scripted)"
            )
        self.calls.append(
            _FakeCall(workspace=workspace, script=script, limits=limits, mounts=mounts)
        )
        result = self._results[self._index]
        self._index += 1
        return result


class _FakeCall:
    """Record of a single call received by FakeRunner."""

    __slots__ = ("workspace", "script", "limits", "mounts")

    def __init__(
        self, workspace: Path, script: str, limits: Limits, mounts: tuple[Mount, ...] = ()
    ) -> None:
        self.workspace = workspace
        self.script = script
        self.limits = limits
        self.mounts = mounts


class _FakeServiceCall:
    """Record of a single start_service call received by FakeRunner."""

    __slots__ = ("workspace", "command", "container_port", "limits", "ttl_s", "mounts")

    def __init__(
        self,
        workspace: Path,
        command: str,
        container_port: int,
        limits: Limits,
        ttl_s: int,
        mounts: tuple[Mount, ...] = (),
    ) -> None:
        self.workspace = workspace
        self.command = command
        self.container_port = container_port
        self.limits = limits
        self.ttl_s = ttl_s
        self.mounts = mounts


class FakeService:
    """Scriptable ServiceHandle for tests.

    Parameters
    ----------
    url:
        Value of ``url``.
    log_text:
        Value returned by ``logs()``.
    statuses:
        Optional sequence of ``is_running()`` answers, consumed one per call; the
        last value repeats. Without it the service runs until ``stop()``.
        After ``stop()`` ``is_running()`` is always False.
    """

    def __init__(
        self,
        url: str = "http://127.0.0.1:49152",
        log_text: str = "",
        statuses: Sequence[bool] | None = None,
    ) -> None:
        self._url = url
        self._log_text = log_text
        self._statuses: list[bool] = list(statuses) if statuses else []
        self._status_index = 0
        self.stop_calls = 0
        self.stopped = False

    @property
    def url(self) -> str:
        return self._url

    def logs(self) -> str:
        return self._log_text

    def is_running(self) -> bool:
        if self.stopped:
            return False
        if not self._statuses:
            return True
        value = self._statuses[min(self._status_index, len(self._statuses) - 1)]
        self._status_index += 1
        return value

    def stop(self) -> None:
        self.stop_calls += 1
        self.stopped = True


@contextmanager
def running_service(
    runner: SandboxRunner,
    workspace: Path,
    command: str,
    container_port: int,
    limits: Limits,
    ttl_s: int,
    mounts: tuple[Mount, ...] = (),
) -> Iterator[ServiceHandle]:
    """Start a service and always stop it when the block exits (also on errors)."""
    if mounts:
        handle = runner.start_service(workspace, command, container_port, limits, ttl_s, mounts)
    else:
        handle = runner.start_service(workspace, command, container_port, limits, ttl_s)
    try:
        yield handle
    finally:
        handle.stop()
