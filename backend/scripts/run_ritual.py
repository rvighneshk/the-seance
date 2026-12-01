#!/usr/bin/env python3
"""Run the Ritual (autopsy, fix-and-rebuild loop, boot check) on one curated tomb.

Usage
-----
    python backend\\scripts\\run_ritual.py <tomb-id> [--max-attempts N] [--keep-workspace] [--out-dir out]
                                         [--smoke-command CMD [--smoke-kind http|exec] [--smoke-port N] [--smoke-path /] [--smoke-status 200]]
                                         [--boot-timeout SECONDS]

Flow: load the tomb from tombs/manifest.json, run the Autopsy (a repo that is already
alive is reported as "not a tomb" and the script exits 0), copy the pinned clone into a
Ritual workspace, create a per-run virtualenv volume, run the loop, and write the
outputs under ``<out-dir>/<tomb-id>/``:

    events.jsonl  every event, one scrubbed JSON object per line
    result.json   the RitualResult
    patch.diff    the workspace diff from baseline to the last kept patch
    changelog.md  one table row per attempt, plus the outcome and the reason
    recipe.json   the final BuildRecipe

Every event is also printed as a JSON line, followed by one summary line.
Exit code: 0 for succeeded or partial (and for "not a tomb"), 1 for failed or an
operational error, 2 for bad usage or an unknown tomb.

Boot overrides (this run only; the manifest is never modified): ``--smoke-command`` replaces
the tomb's smoke_test with a shell command that the boot check runs inside the sandbox after
``. /venv/bin/activate &&`` (so ``cd demo && python manage.py runserver 0.0.0.0:8000`` works).
``--smoke-kind exec`` (default ``http``) runs the command once as a library smoke test and
ignores ``--smoke-port``, ``--smoke-path`` and ``--smoke-status``.
``--smoke-port``, ``--smoke-path`` and ``--smoke-status`` describe where and what to poll and
need ``--smoke-command``. ``--boot-timeout`` overrides the seconds the app gets to answer.
When the boot stage runs, result.json gets a ``boot`` object (ok, status, detail, url, the last
40 scrubbed log lines) and a failed boot prints those lines right after the summary line.

The repo's code runs only inside hardened Docker containers. The volume, the workspace
and any container started during the run are removed in a ``finally`` block.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

# Allow running from either the repo root or the backend/ directory.
_HERE = Path(__file__).resolve().parent
_BACKEND = _HERE.parent if _HERE.name == "scripts" else _HERE
sys.path.insert(0, str(_BACKEND))

from pydantic import BaseModel  # noqa: E402

from app.autopsy.build import (  # noqa: E402
    TIMEOUT_MARKER,
    BuildRecipe,
    BuildResult,
    parse_output,
    run_build,
)
from app.autopsy.classify import ClassifyResult  # noqa: E402
from app.autopsy.clone import clone_repo  # noqa: E402
from app.autopsy.models import AutopsyReport, Grade, Limits, RunResult  # noqa: E402
from app.autopsy.pipeline import AutopsyConfig, AutopsyError, run_autopsy  # noqa: E402
from app.autopsy.scrub import scrub  # noqa: E402
from app.fixers.base import FailureContext  # noqa: E402
from app.fixers.llm_patch import LlmPatchFixer  # noqa: E402
from app.fixers.registry import Registry  # noqa: E402
from app.llm.factory import LLMNotAllowed, build_client  # noqa: E402
from app.ritual.boot import BootResult, make_boot, parse_smoke  # noqa: E402
from app.ritual.glue import (  # noqa: E402
    classify_build,
    default_registry,
    failure_from_classification,
)
from app.ritual.loop import BootFn, BootOutcome, BuildFn, ClassifyFn, run_ritual  # noqa: E402
from app.ritual.models import (  # noqa: E402
    Outcome,
    PatchApplied,
    RitualConfig,
    RitualResult,
    config_from_manifest_entry,
)
from app.ritual.workspace import Workspace  # noqa: E402
from app.sandbox.runner import DockerRunner, Mount, SandboxRunner, ServiceHandle  # noqa: E402

DEFAULT_MANIFEST = _BACKEND.parent / "tombs" / "manifest.json"
DEFAULT_OUT_DIR = Path("out")
CONTAINER_PREFIX = "seance-"
BOOT_LOG_LINES = 40
MAX_SMOKE_COMMAND_CHARS = 500
SMOKE_KINDS = ("http", "exec")
MAX_BOOT_TIMEOUT_S = 3000  # the sandbox caps a service TTL at 3600 s; boot adds a 60 s margin

Emit = Callable[[BaseModel], None]
AutopsyFn = Callable[[str, AutopsyConfig, SandboxRunner, Emit], AutopsyReport]
CloneFn = Callable[[str, str, Path], Path]


class CliError(Exception):
    """A usage or data problem that ends the run with a message and an exit code."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------


def _default_autopsy(
    url: str, config: AutopsyConfig, runner: SandboxRunner, emit: Emit
) -> AutopsyReport:
    return run_autopsy(url, config, runner, emit=emit)


def _default_clone(url: str, sha: str, dest: Path) -> Path:
    return clone_repo(url, dest, pinned_sha=sha).dest


def _docker_list_containers() -> set[str]:
    proc = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"name={CONTAINER_PREFIX}"],
        capture_output=True,
        shell=False,
        check=False,
        timeout=30,
    )
    return set(proc.stdout.decode("utf-8", errors="replace").split())


def _docker_remove_containers(ids: Iterable[str]) -> None:
    listed = sorted(ids)
    if listed:
        subprocess.run(
            ["docker", "rm", "-f", *listed],
            capture_output=True,
            shell=False,
            check=False,
            timeout=60,
        )


def _new_volume_name() -> str:
    return f"seance-venv-{uuid.uuid4().hex[:12]}"


@dataclass
class Deps:
    """Everything with a side effect, so ``main`` runs against fakes in tests.

    ``None`` means "use the real thing". ``build``, ``classify``, ``boot`` and
    ``registry`` replace the corresponding pieces the script would otherwise assemble.
    """

    runner: SandboxRunner | None = None
    clock: Callable[[], float] = time.monotonic
    emit: Emit | None = None  # called for every event, after scrubbing is not applied
    stdout: TextIO | None = None
    manifest_path: Path | None = None
    out_dir: Path | None = None
    work_root: Path | None = None
    env: Mapping[str, str] | None = None
    autopsy: AutopsyFn = _default_autopsy
    clone: CloneFn = _default_clone
    volume_name: Callable[[], str] = _new_volume_name
    build: BuildFn | None = None
    classify: ClassifyFn | None = None
    boot: BootFn | None = None
    registry: Registry | None = None
    list_containers: Callable[[], set[str]] | None = None
    remove_containers: Callable[[Iterable[str]], None] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def load_tomb(manifest_path: Path, tomb_id: str) -> dict[str, Any]:
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        tombs = data["tombs"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CliError(f"cannot read tomb manifest {manifest_path.name}: {type(exc).__name__}", 1) from exc
    for tomb in tombs:
        if isinstance(tomb, dict) and tomb.get("id") == tomb_id:
            return tomb
    known = ", ".join(sorted(str(t.get("id")) for t in tombs if isinstance(t, dict)))
    raise CliError(f"unknown tomb id {tomb_id!r}; known tombs: {known}")


def _scrub_value(value: Any, env: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        return scrub(value, env)
    if isinstance(value, list):
        return [_scrub_value(v, env) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_value(v, env) for k, v in value.items()}
    return value


def scrubbed_json(
    model: BaseModel, env: Mapping[str, str], extra: Mapping[str, Any] | None = None, **dump: Any
) -> str:
    """JSON text of *model* with every string value scrubbed (keys and structure intact).

    ``extra`` adds top-level keys to the dumped object before scrubbing.
    """
    raw = model.model_dump(mode="json")
    if extra:
        raw.update(extra)
    data = _scrub_value(raw, env)
    return json.dumps(data, ensure_ascii=False, **dump)


def _rmtree(path: Path) -> None:
    def _onexc(func: Callable[..., Any], target: str, _exc: BaseException) -> None:
        os.chmod(target, stat.S_IWRITE)
        func(target)

    shutil.rmtree(path, onexc=_onexc)


class _RecordingRunner:
    """Delegating runner that remembers the last ``run`` result (the autopsy's raw build)."""

    def __init__(self, inner: SandboxRunner) -> None:
        self._inner = inner
        self.last: RunResult | None = None

    def run(
        self, workspace: Path, script: str, limits: Limits, mounts: tuple[Mount, ...] = ()
    ) -> RunResult:
        result = self._inner.run(workspace, script, limits, mounts) if mounts else self._inner.run(
            workspace, script, limits
        )
        self.last = result
        return result

    def start_service(
        self,
        workspace: Path,
        command: str,
        container_port: int,
        limits: Limits,
        ttl_s: int,
        mounts: tuple[Mount, ...] = (),
    ) -> ServiceHandle:
        if mounts:
            return self._inner.start_service(workspace, command, container_port, limits, ttl_s, mounts)
        return self._inner.start_service(workspace, command, container_port, limits, ttl_s)

    def create_volume(self, name: str) -> None:
        self._inner.create_volume(name)

    def remove_volume(self, name: str) -> None:
        self._inner.remove_volume(name)


def initial_failure(report: AutopsyReport, recorded: RunResult | None) -> FailureContext:
    """The loop's starting failure.

    Uses the raw output of the autopsy's own build when it was recorded, so the
    fingerprint matches what ``classify_build`` computes after later rebuilds.
    Falls back to the report (scrubbed evidence) when no build ran.
    """
    if recorded is not None:
        output = recorded.stdout + recorded.stderr
        if recorded.timed_out:
            output += f"\n{TIMEOUT_MARKER}"
        build_result = parse_output(output, timed_out=recorded.timed_out)
        failure = classify_build(build_result, report.install_manifest)
        if failure is not None:
            return failure
    classification = ClassifyResult(
        primary_cause=report.primary_cause,
        signals=list(report.signals),
        grade=report.grade if isinstance(report.grade, Grade) else Grade.SKIP,
        fixer_hints=list(report.fixer_hints),
    )
    return failure_from_classification(classification, report.log_tail, report.install_manifest)


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def render_changelog(
    tomb_id: str,
    result: RitualResult,
    applied: Mapping[int, PatchApplied],
    env: Mapping[str, str],
) -> str:
    lines = [
        f"# Changelog: {tomb_id}",
        "",
        f"Outcome: **{result.outcome.value}**",
        "",
        f"Reason: {_cell(scrub(result.reason, env))}",
        "",
        "| Attempt | Fixer | Evidence | Files changed | Progress |",
        "|---|---|---|---|---|",
    ]
    for attempt in result.attempts:
        patch = applied.get(attempt.number)
        evidence = _cell(scrub(patch.evidence, env)) if patch else ""
        files = ", ".join(patch.files) if patch and patch.files else "none"
        lines.append(
            f"| {attempt.number} | {attempt.fixer_id} | {evidence} | {_cell(files)} | "
            f"{'yes' if attempt.progress else 'no'} |"
        )
    if not result.attempts:
        lines.append("| - | - | - | - | - |")
    lines.append("")
    return "\n".join(lines)


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def smoke_override(args: argparse.Namespace) -> dict[str, Any] | None:
    """Validated ``smoke_test`` replacement from the CLI flags, or None. Raises ``CliError(.., 2)``."""
    command = args.smoke_command
    kind = "http" if args.smoke_kind is None else args.smoke_kind
    if kind not in SMOKE_KINDS:
        raise CliError(f"--smoke-kind must be one of {', '.join(SMOKE_KINDS)} (got {kind!r})")
    if command is None:
        stray = [
            flag
            for flag, value in (
                ("--smoke-kind", args.smoke_kind),
                ("--smoke-port", args.smoke_port),
                ("--smoke-path", args.smoke_path),
                ("--smoke-status", args.smoke_status),
            )
            if value is not None
        ]
        if stray:
            raise CliError(f"{', '.join(stray)} require --smoke-command")
        return None
    if not command.strip():
        raise CliError("--smoke-command must not be empty")
    if len(command) > MAX_SMOKE_COMMAND_CHARS:
        raise CliError(
            f"--smoke-command is too long ({len(command)} characters; the limit is {MAX_SMOKE_COMMAND_CHARS})"
        )
    if "\x00" in command:
        raise CliError("--smoke-command must not contain NUL characters")
    if kind == "exec":  # port, path and status do not apply to a one-shot command
        override_exec = {"kind": "exec", "command": command}
        parsed_exec, reason_exec = parse_smoke(override_exec)
        if parsed_exec is None:
            raise CliError(f"invalid smoke settings: {reason_exec}")
        return override_exec
    port = 8000 if args.smoke_port is None else args.smoke_port
    if not 1 <= port <= 65535:
        raise CliError(f"--smoke-port must be between 1 and 65535 (got {port})")
    status = 200 if args.smoke_status is None else args.smoke_status
    if not 100 <= status <= 599:
        raise CliError(f"--smoke-status must be between 100 and 599 (got {status})")
    path = "/" if args.smoke_path is None else args.smoke_path
    if not path.startswith("/") or path.startswith("//") or any(c.isspace() for c in path):
        raise CliError(f"--smoke-path must start with a single '/' and contain no spaces (got {path!r})")
    override = {
        "command": command,
        "container_port": port,
        "url_path": path,
        "expect_http_status": status,
    }
    parsed, reason = parse_smoke(override)
    if parsed is None:
        raise CliError(f"invalid smoke settings: {reason}")
    return override


def _boot_record(result: BootResult) -> dict[str, Any]:
    return {
        "kind": result.kind,
        "ok": result.ok,
        "status": result.status,
        "detail": result.detail,
        "url": result.url,
        "log_tail": [scrub(line) for line in result.log_tail[-BOOT_LOG_LINES:]],
    }


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    deps = deps or Deps()
    parser = argparse.ArgumentParser(description="Run the Ritual on a curated tomb.")
    parser.add_argument("tomb_id", help="id of a tomb in tombs/manifest.json")
    parser.add_argument("--max-attempts", type=_positive_int, default=None)
    parser.add_argument("--keep-workspace", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--smoke-command", default=None, help="shell command that starts the app (replaces smoke_test)")
    parser.add_argument(
        "--smoke-kind", choices=SMOKE_KINDS, default=None,
        help="http (default): start an app and poll it; exec: run the command once (libraries)",
    )
    parser.add_argument("--smoke-port", type=int, default=None, help="container port (default 8000)")
    parser.add_argument("--smoke-path", default=None, help='URL path to poll (default "/")')
    parser.add_argument("--smoke-status", type=int, default=None, help="expected HTTP status (default 200)")
    parser.add_argument("--boot-timeout", type=_positive_int, default=None, help="seconds the app gets to answer")
    parser.add_argument("--llm", action="store_true", help="deterministic fixers first, LLM fixer as the last resort")
    parser.add_argument("--llm-only", action="store_true", help="LLM fixer only (for comparison runs)")
    parser.add_argument(
        "--i-consent-to-send-code",
        action="store_true",
        help="required with --llm/--llm-only: failure logs and repo files are sent to the model provider",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    stdout = deps.stdout or sys.stdout
    reconfigure = getattr(stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8")
    env: Mapping[str, str] = deps.env if deps.env is not None else os.environ

    def say(text: str) -> None:
        print(text, file=stdout, flush=True)

    manifest_path = deps.manifest_path or DEFAULT_MANIFEST
    started = deps.clock()
    try:
        tomb = load_tomb(manifest_path, args.tomb_id)
        config = config_from_manifest_entry(tomb)
        if args.max_attempts is not None:
            config = config.model_copy(update={"max_attempts": args.max_attempts})
        if args.boot_timeout is not None:
            if args.boot_timeout > MAX_BOOT_TIMEOUT_S:
                raise CliError(f"--boot-timeout must be at most {MAX_BOOT_TIMEOUT_S} seconds")
            config = config.model_copy(update={"boot_timeout_s": args.boot_timeout})
        llm_mode = "llm-only" if args.llm_only else "llm-fallback" if args.llm else "deterministic"
        try:
            llm_client = build_client(env, consent=args.i_consent_to_send_code, requested=llm_mode != "deterministic")
        except LLMNotAllowed as exc:
            raise CliError(f"LLM not allowed: {exc}") from None
        if llm_mode != "deterministic":
            config = config.model_copy(update={"llm_enabled": True})
        smoke_override_value = smoke_override(args)
        url, sha = str(tomb["url"]), str(tomb["sha"])
    except CliError as err:
        say(f"error: {err}")
        return err.code
    except (ValueError, KeyError, TypeError) as exc:
        say(f"error: invalid manifest entry for {args.tomb_id!r}: {type(exc).__name__}")
        return 2

    out_root = args.out_dir or deps.out_dir or DEFAULT_OUT_DIR
    out = Path(out_root) / args.tomb_id
    out.mkdir(parents=True, exist_ok=True)

    runner: SandboxRunner = deps.runner if deps.runner is not None else DockerRunner()
    list_containers = deps.list_containers
    remove_containers = deps.remove_containers
    if list_containers is None and remove_containers is None and isinstance(runner, DockerRunner):
        list_containers, remove_containers = _docker_list_containers, _docker_remove_containers

    applied: dict[int, PatchApplied] = {}
    events_file = (out / "events.jsonl").open("w", encoding="utf-8", newline="\n")

    def emit(event: BaseModel) -> None:
        if isinstance(event, PatchApplied):
            applied[event.attempt] = event
        line = scrubbed_json(event, env)
        events_file.write(line + "\n")
        events_file.flush()
        say(line)
        if deps.emit is not None:
            deps.emit(event)

    volume: str | None = None
    workspace: Workspace | None = None
    ws_base: Path | None = None
    temp_dirs: list[Path] = []
    before: set[str] = set()
    try:
        before = list_containers() if list_containers is not None else set()
    except Exception:  # noqa: BLE001 - the sweep is best effort
        list_containers = None

    exit_code = 1
    try:
        # ---- autopsy ----------------------------------------------------
        recorder = _RecordingRunner(runner)
        try:
            report = deps.autopsy(
                url,
                AutopsyConfig(manifest_path=manifest_path, pinned_sha=sha, work_root=deps.work_root),
                recorder,
                emit,
            )
        except AutopsyError as err:
            say(f"error: autopsy failed: {scrub(str(err), env)}")
            return 1
        if report.alive:
            say(f"not a tomb: {args.tomb_id} already installs and compiles; nothing to resurrect")
            return 0
        failure = initial_failure(report, recorder.last)

        # ---- workspace --------------------------------------------------
        clone_root = Path(tempfile.mkdtemp(prefix="seance-clone-", dir=deps.work_root))
        temp_dirs.append(clone_root)
        source = deps.clone(url, sha, clone_root / "repo")
        ws_base = Path(tempfile.mkdtemp(prefix="seance-ws-", dir=deps.work_root))
        temp_dirs.append(ws_base)
        workspace = Workspace.create(source, ws_base)
        _rmtree(clone_root)
        temp_dirs.remove(clone_root)

        # ---- volume, callables -----------------------------------------
        volume = deps.volume_name()
        runner.create_volume(volume)

        install_manifest = report.install_manifest
        build_fn: BuildFn
        if deps.build is not None:
            build_fn = deps.build
        else:
            def build_fn(path: Path, recipe: BuildRecipe, timeout_s: int) -> BuildResult:
                return run_build(
                    path, install_manifest, recipe, runner, Limits(timeout_s=timeout_s),
                    venv_volume=volume,
                )

        classify_fn: ClassifyFn = deps.classify or functools.partial(
            classify_build, install_manifest=install_manifest
        )

        # the CLI override replaces the tomb's smoke_test for this run only (never saved)
        smoke = smoke_override_value if smoke_override_value is not None else tomb.get("smoke_test")
        boot_record: dict[str, Any] | None = None

        def record_boot(result: BootResult) -> None:
            nonlocal boot_record
            boot_record = _boot_record(result)

        inner_boot: BootFn
        unconfigured = False
        if deps.boot is not None:
            inner_boot = deps.boot
        elif isinstance(smoke, dict) and smoke.get("command"):
            inner_boot = make_boot(
                runner, smoke, deps.clock, on_result=record_boot, venv_volume=volume,
                **deps.extra.get("boot_kwargs", {}),
            )
        else:
            unconfigured = True

            def inner_boot(
                workspace_path: Path, recipe: BuildRecipe, cfg: RitualConfig, emit_: Emit
            ) -> BootOutcome:
                return BootOutcome(
                    ok=False,
                    detail="boot not configured for this tomb (smoke_test.command is null)",
                )

        def boot_fn(
            workspace_path: Path, recipe: BuildRecipe, cfg: RitualConfig, emit_: Emit
        ) -> BootOutcome:
            nonlocal boot_record
            boot_record = None
            outcome = inner_boot(workspace_path, recipe, cfg, emit_)
            if boot_record is None:  # no BootResult came back: describe the outcome
                boot_record = {
                    "kind": outcome.kind,
                    "ok": outcome.ok,
                    "status": "ok" if outcome.ok else ("not-configured" if unconfigured else "failed"),
                    "detail": scrub(outcome.detail),
                    "url": None,
                    "log_tail": [],
                }
            return outcome

        if deps.registry is not None:
            registry = deps.registry
        elif llm_mode == "llm-only":
            registry = Registry([LlmPatchFixer(llm_client, emit)])
        else:
            registry = default_registry(runner)
            if llm_mode == "llm-fallback":
                registry.register(LlmPatchFixer(llm_client, emit))

        # ---- the Ritual -------------------------------------------------
        result = run_ritual(
            sha=report.sha,
            failure=failure,
            workspace=workspace,
            config=config,
            registry=registry,
            build=build_fn,
            classify=classify_fn,
            boot=boot_fn,
            clock=deps.clock,
            emit=emit,
            scrub=lambda line: scrub(line, env),
        )

        # ---- outputs ----------------------------------------------------
        extra: dict[str, Any] = {"mode": llm_mode}
        if boot_record is not None:
            extra["boot"] = boot_record
        _write(out / "result.json", scrubbed_json(result, env, extra, indent=2) + "\n")
        _write(out / "patch.diff", workspace.diff())
        _write(out / "changelog.md", render_changelog(args.tomb_id, result, applied, env))
        _write(out / "recipe.json", scrubbed_json(result.recipe, env, indent=2) + "\n")

        seconds = round(max(0.0, deps.clock() - started), 1)
        say(
            json.dumps(
                {
                    "tomb": args.tomb_id,
                    "outcome": result.outcome.value,
                    "smoke_kind": result.smoke_kind,
                    "attempts": len(result.attempts),
                    "seconds": seconds,
                }
            )
        )
        if boot_record is not None and not boot_record["ok"]:
            for line in _scrub_value(boot_record["log_tail"], env):
                say(line)
        exit_code = 1 if result.outcome is Outcome.FAILED else 0
        return exit_code
    except CliError as err:
        say(f"error: {err}")
        return err.code
    except Exception as exc:  # noqa: BLE001 - report the class only; details may hold paths
        say(f"error: the ritual crashed: {type(exc).__name__}: {scrub(str(exc), env)[:300]}")
        return 1
    finally:
        events_file.close()
        if volume is not None:
            try:
                runner.remove_volume(volume)
            except Exception:  # noqa: BLE001
                say(f"warning: could not remove volume {volume}")
        if workspace is not None and args.keep_workspace:
            say(f"workspace kept at {workspace.path}")
            temp_dirs = [d for d in temp_dirs if d != ws_base]
        elif workspace is not None:
            try:
                workspace.cleanup()
            except Exception:  # noqa: BLE001
                say("warning: could not clean up the workspace")
        for directory in temp_dirs:
            try:
                _rmtree(directory)
            except OSError:
                shutil.rmtree(directory, ignore_errors=True)
        if list_containers is not None and remove_containers is not None:
            try:
                remove_containers(list_containers() - before)
            except Exception:  # noqa: BLE001
                say("warning: could not sweep seance-* containers")


def _load_dotenv(path: Path) -> None:
    """Fill os.environ from a KEY=value file without overriding values already set. No quoting rules beyond quotes."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("\"'")
        if key and value and key not in os.environ:
            os.environ[key] = value


if __name__ == "__main__":
    _load_dotenv(_BACKEND.parent / ".env")
    sys.exit(main())
