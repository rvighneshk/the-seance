"""Boot check: start the app in the sandbox and poll its smoke URL (Ritual R7).

``boot_check`` starts the tomb's ``smoke_test.command`` with ``runner.start_service``
(loopback-only ephemeral port, TTL, same hardening as builds), polls the URL from the
host with ``urllib`` once a second, and succeeds on the expected HTTP status. The
service is always stopped in a ``finally`` block.

Virtualenv: when ``venv_volume`` is given, the build's virtualenv volume is mounted at
``/venv`` and the command runs as ``. /venv/bin/activate && <command>``, so the app sees
the installed dependencies. Without it the command runs with the image's own Python,
exactly as given, and a boot that needs dependencies fails honestly with the import
error in the log tail.

Smoke kinds: ``kind="http"`` (default) is the service flow above. ``kind="exec"`` is for
libraries and command-line tools: the command runs once through ``runner.run`` with the
same hardening as builds and the same ``boot_timeout_s`` (capped at the sandbox maximum,
``MAX_EXEC_TIMEOUT_S``). It passes on exit code 0 and, when ``expect_output`` is set, that
substring in the output. An exec pass means the project installs, compiles and imports;
it does not mean an app served pages.

``make_boot`` adapts ``boot_check`` to the loop's ``BootFn`` without changing
``run_ritual``'s signature.
"""
from __future__ import annotations

import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr, ValidationError

from app.autopsy.build import BuildRecipe
from app.autopsy.models import Limits
from app.autopsy.scrub import scrub as scrub_text
from app.ritual.loop import BootFn, BootOutcome
from app.ritual.models import BootResult as BootResultEvent
from app.ritual.models import BootStarted, RitualConfig
from app.sandbox.runner import (
    LOOPBACK,
    VENV_CONTAINER_PATH,
    Mount,
    SandboxRunner,
    ServiceError,
    ServiceHandle,
    validate_service_args,
)

LOG_TAIL_LINES = 80
POLL_INTERVAL_S = 1.0
REQUEST_TIMEOUT_S = 3.0
TTL_MARGIN_S = 60
DETAIL_LOG_LINES = 3
DETAIL_MAX_CHARS = 600
EXEC_LOG_LINES = 40
MAX_EXEC_TIMEOUT_S = 600  # the sandbox's per-run cap (Limits.timeout_s)
MAX_EXEC_COMMAND_CHARS = 4000

BootStatus = Literal[
    "ok",
    "wrong-status",
    "timeout",
    "exited",
    "invalid-config",
    "start-failed",
    "exit-code",
    "output-missing",
]
SmokeKind = Literal["http", "exec"]

Emit = Callable[[BaseModel], None]
Fetch = Callable[[str], int | None]


class SmokeTest(BaseModel):
    """The ``smoke_test`` object of a tomb's manifest entry."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: SmokeKind = "http"
    command: str | None = None
    expect_output: StrictStr | None = None
    container_port: StrictInt = 8000
    url_path: str = "/"
    expect_http_status: StrictInt = 200


@dataclass(frozen=True)
class BootResult:
    ok: bool
    status: BootStatus
    detail: str
    url: str | None = None
    log_tail: tuple[str, ...] = ()
    kind: SmokeKind = "http"


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_status(url: str) -> int | None:
    """GET *url* and return the HTTP status, or None when nothing answered.

    Redirects are not followed, so a tomb can expect a 301/302 as its status.
    """
    try:
        with _OPENER.open(url, timeout=REQUEST_TIMEOUT_S) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (urllib.error.URLError, OSError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def parse_smoke(smoke: SmokeTest | Mapping[str, Any] | None) -> tuple[SmokeTest | None, str]:
    """Validate the smoke config. Returns ``(config, "")`` or ``(None, reason)``."""
    if smoke is None:
        return None, "no smoke_test configured"
    try:
        config = smoke if isinstance(smoke, SmokeTest) else SmokeTest.model_validate(dict(smoke))
    except (ValidationError, TypeError, ValueError) as exc:
        return None, f"invalid smoke_test: {exc.__class__.__name__}"
    if config.command is None or not config.command.strip():
        return None, "smoke_test.command is missing"
    if config.kind == "exec":
        if "\x00" in config.command or len(config.command) > MAX_EXEC_COMMAND_CHARS:
            return None, "invalid smoke_test: command contains NUL or is too long"
        if config.expect_output is not None and (
            not config.expect_output or "\x00" in config.expect_output
        ):
            return None, "invalid smoke_test.expect_output: must be a non-empty string"
        return config, ""
    path = config.url_path
    if not path.startswith("/") or path.startswith("//") or any(c.isspace() for c in path):
        return None, f"invalid smoke_test.url_path: {path!r}"
    if not 100 <= config.expect_http_status <= 599:
        return None, f"invalid smoke_test.expect_http_status: {config.expect_http_status}"
    try:
        validate_service_args(config.command, config.container_port, 1)
    except ValueError as exc:
        return None, f"invalid smoke_test: {exc}"
    return config, ""


def _configured_kind(smoke: SmokeTest | Mapping[str, Any] | None) -> SmokeKind:
    if isinstance(smoke, SmokeTest):
        return smoke.kind
    if isinstance(smoke, Mapping) and smoke.get("kind") == "exec":
        return "exec"
    return "http"


def _scrubbed_tail(handle: ServiceHandle) -> tuple[str, ...]:
    try:
        text = handle.logs()
    except Exception:  # noqa: BLE001 - logs are best effort
        return ()
    lines = [scrub_text(line) for line in text.splitlines() if line.strip()]
    return tuple(lines[-LOG_TAIL_LINES:])


def _detail(reason: str, tail: tuple[str, ...]) -> str:
    if not tail:
        return reason
    last = " | ".join(tail[-DETAIL_LOG_LINES:])
    return f"{reason}; last log lines: {last}"[:DETAIL_MAX_CHARS]


# ---------------------------------------------------------------------------
# Exec smoke
# ---------------------------------------------------------------------------


def _exec_check(
    workspace_path: Path,
    smoke: SmokeTest,
    runner: SandboxRunner,
    config: RitualConfig,
    emit: Emit,
    clock: Callable[[], float],
    started_at: float,
    limits: Limits | None,
    venv_volume: str | None,
) -> BootResult:
    """Run the smoke command once and judge exit code and optional expected output."""
    assert smoke.command is not None
    emit(
        BootStarted(
            kind="exec",
            command=smoke.command,
            url_path="",
            boot_timeout_s=config.boot_timeout_s,
        )
    )

    def finish(result: BootResult, timed_out: bool = False) -> BootResult:
        emit(
            BootResultEvent(
                kind="exec",
                ok=result.ok,
                timed_out=timed_out,
                duration_s=max(0.0, clock() - started_at),
                log_tail=result.log_tail,
            )
        )
        return result

    script = smoke.command
    mounts: tuple[Mount, ...] = ()
    try:
        if venv_volume is not None:
            mounts = (Mount(volume=venv_volume, container_path=VENV_CONTAINER_PATH),)
            script = f". {VENV_CONTAINER_PATH}/bin/activate && {smoke.command}"
        base = limits or Limits()
        run_limits = base.model_copy(
            update={"timeout_s": min(config.boot_timeout_s, MAX_EXEC_TIMEOUT_S)}
        )
        result = runner.run(workspace_path, script, run_limits, mounts)
    except (ValueError, OSError) as exc:
        detail = scrub_text(f"could not run the smoke command: {exc}")
        return finish(BootResult(False, "start-failed", detail, kind="exec"))

    lines = [scrub_text(line) for line in result.stdout.splitlines() if line.strip()]
    tail = tuple(lines[-EXEC_LOG_LINES:])

    if result.timed_out:
        reason = f"timed out after {config.boot_timeout_s}s"
        return finish(BootResult(False, "timeout", _detail(reason, tail), None, tail, "exec"), True)
    if result.exit_code != 0:
        reason = f"exit code {result.exit_code}"
        return finish(BootResult(False, "exit-code", _detail(reason, tail), None, tail, "exec"))
    if smoke.expect_output is not None and smoke.expect_output not in result.stdout:
        reason = "expected output not found"
        return finish(BootResult(False, "output-missing", _detail(reason, tail), None, tail, "exec"))
    return finish(BootResult(True, "ok", "exec smoke passed", None, tail, "exec"))


# ---------------------------------------------------------------------------
# Boot check
# ---------------------------------------------------------------------------


def boot_check(
    workspace_path: Path,
    recipe: BuildRecipe,
    smoke: SmokeTest | Mapping[str, Any] | None,
    runner: SandboxRunner,
    config: RitualConfig,
    emit: Emit,
    clock: Callable[[], float] = time.monotonic,
    *,
    sleep: Callable[[float], None] = time.sleep,
    fetch: Fetch = http_status,
    limits: Limits | None = None,
    venv_volume: str | None = None,
) -> BootResult:
    """Start the app, poll its smoke URL, stop it, and report honestly.

    ``recipe`` is accepted for the loop's interface; the base image of the service is
    whatever the runner was built with. Unexpected exceptions from polling propagate
    after the service has been stopped; ``make_boot`` turns them into a failed boot.
    """
    started_at = clock()

    def finish(result: BootResult, status_seen: int | None, timed_out: bool) -> BootResult:
        emit(
            BootResultEvent(
                kind=result.kind,
                ok=result.ok,
                http_status=status_seen,
                timed_out=timed_out,
                duration_s=max(0.0, clock() - started_at),
                log_tail=result.log_tail,
            )
        )
        return result

    kind = _configured_kind(smoke)

    parsed, reason = parse_smoke(smoke)
    if parsed is None or parsed.command is None:
        return finish(BootResult(False, "invalid-config", reason, kind=kind), None, False)

    if parsed.kind == "exec":
        return _exec_check(
            workspace_path, parsed, runner, config, emit, clock, started_at, limits, venv_volume
        )

    emit(
        BootStarted(
            command=parsed.command,
            url_path=parsed.url_path,
            boot_timeout_s=config.boot_timeout_s,
        )
    )

    try:
        if venv_volume is None:
            handle = runner.start_service(
                workspace_path,
                parsed.command,
                parsed.container_port,
                limits or Limits(),
                config.boot_timeout_s + TTL_MARGIN_S,
            )
        else:
            mount = Mount(volume=venv_volume, container_path=VENV_CONTAINER_PATH)
            handle = runner.start_service(
                workspace_path,
                f". {VENV_CONTAINER_PATH}/bin/activate && {parsed.command}",
                parsed.container_port,
                limits or Limits(),
                config.boot_timeout_s + TTL_MARGIN_S,
                (mount,),
            )
    except (ServiceError, ValueError, OSError) as exc:
        detail = scrub_text(f"could not start the app: {exc}")
        return finish(BootResult(False, "start-failed", detail), None, False)

    last_status: int | None = None
    try:
        if not handle.url.startswith(f"http://{LOOPBACK}:"):
            return finish(
                BootResult(False, "start-failed", "service URL is not loopback; refusing to poll"),
                None,
                False,
            )
        url = handle.url + parsed.url_path
        deadline = started_at + config.boot_timeout_s

        while True:
            if not handle.is_running():
                tail = _scrubbed_tail(handle)
                reason = "the app process exited before answering"
                return finish(BootResult(False, "exited", _detail(reason, tail), url, tail), last_status, False)

            status = fetch(url)
            if status is not None:
                last_status = status
            if status == parsed.expect_http_status:
                tail = _scrubbed_tail(handle)
                return finish(BootResult(True, "ok", f"answered HTTP {status}", url, tail), status, False)

            if clock() >= deadline:
                tail = _scrubbed_tail(handle)
                if last_status is not None:
                    reason = (
                        f"answered HTTP {last_status}, expected {parsed.expect_http_status}, "
                        f"within {config.boot_timeout_s}s"
                    )
                    return finish(
                        BootResult(False, "wrong-status", _detail(reason, tail), url, tail),
                        last_status,
                        False,
                    )
                reason = f"no answer within {config.boot_timeout_s}s"
                return finish(BootResult(False, "timeout", _detail(reason, tail), url, tail), None, True)

            sleep(POLL_INTERVAL_S)
    finally:
        handle.stop()


# ---------------------------------------------------------------------------
# Loop adapter
# ---------------------------------------------------------------------------


def make_boot(
    runner: SandboxRunner,
    smoke: SmokeTest | Mapping[str, Any] | None,
    clock: Callable[[], float] = time.monotonic,
    on_result: Callable[[BootResult], None] | None = None,
    **kwargs: Any,
) -> BootFn:
    """Return a ``BootFn`` for ``run_ritual(boot=...)`` that never raises.

    ``on_result`` receives the full ``BootResult`` (status, url, log tail) of each check,
    including a synthetic failed result when the check crashes.
    """

    def boot(
        workspace: Path, recipe: BuildRecipe, config: RitualConfig, emit: Emit
    ) -> BootOutcome:
        try:
            result = boot_check(workspace, recipe, smoke, runner, config, emit, clock, **kwargs)
        except Exception as exc:  # noqa: BLE001 - a crashing boot must end as partial, not crash the loop
            crashed = BootResult(
                False,
                "start-failed",
                scrub_text(f"boot check crashed: {exc.__class__.__name__}"),
                kind=_configured_kind(smoke),
            )
            if on_result is not None:
                on_result(crashed)
            return BootOutcome(ok=False, detail=crashed.detail, kind=crashed.kind)
        if on_result is not None:
            on_result(result)
        return BootOutcome(
            ok=result.ok,
            detail="" if result.ok else result.detail,
            kind=result.kind,
            log="" if result.ok else "\n".join(result.log_tail),
        )

    return boot
