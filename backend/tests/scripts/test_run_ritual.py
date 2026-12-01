"""Tests for scripts/run_ritual.py (Ritual task 10a), all with fakes."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


BACKEND = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BACKEND))

from app.autopsy.build import BuildRecipe, BuildResult  # noqa: E402
from app.autopsy.models import AutopsyReport, Grade, Signal  # noqa: E402
from app.autopsy.pipeline import AutopsyError  # noqa: E402
from app.fixers.base import FailureContext, FileEdit, Patch  # noqa: E402
from app.fixers.registry import Registry  # noqa: E402
from app.ritual.loop import BootOutcome  # noqa: E402
from app.sandbox.runner import FakeRunner  # noqa: E402

_spec = importlib.util.spec_from_file_location("run_ritual", BACKEND / "scripts" / "run_ritual.py")
assert _spec is not None and _spec.loader is not None
run_ritual = importlib.util.module_from_spec(_spec)
sys.modules["run_ritual"] = run_ritual
_spec.loader.exec_module(run_ritual)

SHA = "a" * 40
URL = "https://github.com/example/old-repo"
TOKEN = "ghp_" + "A1b2C3d4E5" * 3 + "abcdef"  # 36 chars after the prefix
VOLUME = "seance-venv-testvolume01"


def write_manifest(tmp_path: Path, smoke_command: str | None = None) -> Path:
    tomb: dict[str, Any] = {
        "id": "old-repo", "url": URL, "sha": SHA,
        "smoke_test": {"command": smoke_command, "url_path": "/", "expect_http_status": 200},
        "ritual": {"max_attempts": 4},
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"tombs": [tomb]}), encoding="utf-8")
    return path


def make_report(alive: bool = False) -> AutopsyReport:
    return AutopsyReport(
        repo_url=URL, sha=SHA, last_commit=datetime(2014, 1, 1, tzinfo=timezone.utc), days_dead=4000,
        license_file=True, runnable=False, install_manifest="requirements.txt", manifests=["requirements.txt"],
        primary_cause="alive" if alive else "dead-vcs-dependency",
        signals=[] if alive else [Signal(cause="dead-vcs-dependency", evidence=["hg clone failed"])],
        grade=Grade.GOOD, fixer_hints=[] if alive else ["replace-vcs-dep"],
        alive=alive, score=100 if alive else 70, score_explanation="x", log_tail="hg clone failed",
    )


class FixFixer:
    """Rewrites requirements.txt once."""

    id = "replace-vcs-dep"

    def matches(self, failure: FailureContext) -> bool:
        return True

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        return Patch(
            fixer_id=self.id, description="replace dead dep",
            evidence=f"hg clone failed | token {TOKEN}",
            file_edits=(FileEdit(kind="write_file", path="requirements.txt", content="six==1.16.0\n"),),
        )


OK_BUILD = BuildResult(
    install_exit=0, compile_exit=0, syntax_errors=0, timed_out=False, tool_error=False,
    output="##EXIT_INSTALL 0\n##EXIT_COMPILE 0\n",
)


class Env:
    def __init__(self, tmp_path: Path, smoke_command: str | None = None) -> None:
        self.tmp = tmp_path
        self.out = tmp_path / "out"
        self.work = tmp_path / "work"
        self.work.mkdir()
        self.runner = FakeRunner([])
        self.stdout = io.StringIO()
        self.manifest = write_manifest(tmp_path, smoke_command)
        self.autopsy_calls = 0
        self.removed_containers: list[set[str]] = []
        self.deps = run_ritual.Deps(
            runner=self.runner,
            manifest_path=self.manifest,
            out_dir=self.out,
            work_root=self.work,
            stdout=self.stdout,
            env={},
            autopsy=self._autopsy,
            clone=self._clone,
            volume_name=lambda: VOLUME,
            build=lambda path, recipe, timeout: OK_BUILD,
            classify=lambda result: None,
            boot=lambda path, recipe, config, emit: BootOutcome(ok=True),
            registry=Registry([FixFixer()]),
            list_containers=lambda: {"new"} if self.autopsy_calls else set(),
            remove_containers=self.removed_containers.append,
        )

    def _autopsy(self, url: str, config: Any, runner: Any, emit: Any) -> AutopsyReport:
        self.autopsy_calls += 1
        return make_report()

    def _clone(self, url: str, sha: str, dest: Path) -> Path:
        dest.mkdir(parents=True)
        (dest / "requirements.txt").write_text("git+hg://dead\n", encoding="utf-8")
        (dest / "app.py").write_text("print('hi')\n", encoding="utf-8")
        return dest

    def run(self, *argv: str) -> int:
        return run_ritual.main(["old-repo", *argv], self.deps)

    @property
    def tomb_out(self) -> Path:
        return self.out / "old-repo"

    def leftover_workspaces(self) -> list[Path]:
        return [p for p in self.work.iterdir()]


def test_successful_run_writes_all_five_outputs(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run() == 0

    out = env.tomb_out
    for name in ("events.jsonl", "result.json", "patch.diff", "changelog.md", "recipe.json"):
        assert (out / name).is_file(), name

    events = [json.loads(line) for line in (out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    types = [e["type"] for e in events]
    assert "ritual.started" in types and types[-1] == "ritual.finished"

    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result["outcome"] == "succeeded" and len(result["attempts"]) == 1
    assert "+six==1.16.0" in (out / "patch.diff").read_text(encoding="utf-8")
    assert json.loads((out / "recipe.json").read_text(encoding="utf-8"))["base_image"] == "python:3.12-slim"

    changelog = (out / "changelog.md").read_text(encoding="utf-8")
    assert "| 1 | replace-vcs-dep |" in changelog and "requirements.txt" in changelog
    assert "yes" in changelog and "succeeded" in changelog and "booted" in changelog

    lines = env.stdout.getvalue().splitlines()
    summary = json.loads(lines[-1])
    assert summary["tomb"] == "old-repo" and summary["outcome"] == "succeeded"
    assert summary["attempts"] == 1 and "seconds" in summary
    assert all(json.loads(line) for line in lines)  # every printed line is JSON

    # per-tomb override applied, volume cleaned, workspace gone, containers swept
    assert events[[e["type"] for e in events].index("ritual.started")]["config"]["max_attempts"] == 4
    assert env.runner.created_volumes == [VOLUME] and env.runner.removed_volumes == [VOLUME]
    assert env.leftover_workspaces() == []
    assert env.removed_containers == [{"new"}]


def test_max_attempts_flag_overrides_manifest(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run("--max-attempts", "2") == 0
    started = next(
        json.loads(line) for line in (env.tomb_out / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if '"ritual.started"' in line
    )
    assert started["config"]["max_attempts"] == 2


def test_unknown_tomb_id_is_a_clear_error(tmp_path: Path) -> None:
    env = Env(tmp_path)
    code = run_ritual.main(["nope"], env.deps)
    text = env.stdout.getvalue()
    assert code == 2
    assert "unknown tomb id 'nope'" in text and "old-repo" in text
    assert env.autopsy_calls == 0 and env.runner.created_volumes == []


def test_alive_repo_is_not_a_tomb(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.autopsy = lambda url, config, runner, emit: make_report(alive=True)
    assert env.run() == 0
    assert "not a tomb" in env.stdout.getvalue()
    assert env.runner.created_volumes == []
    assert not (env.tomb_out / "result.json").exists()


def test_autopsy_failure_exits_1(tmp_path: Path) -> None:
    env = Env(tmp_path)

    def failing(url: str, config: Any, runner: Any, emit: Any) -> AutopsyReport:
        raise AutopsyError("not-found", "gone")

    env.deps.autopsy = failing
    assert env.run() == 1
    assert "autopsy failed" in env.stdout.getvalue()


def test_cleanup_happens_when_the_loop_raises(tmp_path: Path) -> None:
    env = Env(tmp_path)

    def boom(path: Path, recipe: BuildRecipe, timeout: int) -> BuildResult:
        raise RuntimeError("docker exploded")

    env.deps.build = boom
    assert env.run() == 1
    assert "ritual crashed" in env.stdout.getvalue()
    assert env.runner.removed_volumes == [VOLUME]
    assert env.leftover_workspaces() == []
    assert env.removed_containers == [{"new"}]


def test_keep_workspace_keeps_the_directory(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run("--keep-workspace") == 0
    kept = env.leftover_workspaces()
    assert len(kept) == 1
    inner = list(kept[0].iterdir())
    assert len(inner) == 1 and (inner[0] / "requirements.txt").read_text(encoding="utf-8") == "six==1.16.0\n"
    assert "workspace kept at" in env.stdout.getvalue()
    assert env.runner.removed_volumes == [VOLUME]  # the volume is removed regardless


def test_boot_not_configured_gives_partial(tmp_path: Path) -> None:
    env = Env(tmp_path, smoke_command=None)
    env.deps.boot = None  # use the real selection: smoke_test.command is null
    assert env.run() == 0
    result = json.loads((env.tomb_out / "result.json").read_text(encoding="utf-8"))
    assert result["outcome"] == "partial"
    assert "boot not configured" in result["reason"]
    assert json.loads(env.stdout.getvalue().splitlines()[-1])["outcome"] == "partial"
    assert "partial" in (env.tomb_out / "changelog.md").read_text(encoding="utf-8")


def test_failed_outcome_exits_1(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.registry = Registry([])  # no fixer left
    assert env.run() == 1
    result = json.loads((env.tomb_out / "result.json").read_text(encoding="utf-8"))
    assert result["outcome"] == "failed"
    assert (env.tomb_out / "changelog.md").is_file()


def test_events_file_and_changelog_are_scrubbed(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.env = {"MY_SECRET_KEY": "hunter2-very-secret"}
    env.deps.build = lambda path, recipe, timeout: BuildResult(
        install_exit=0, compile_exit=0, syntax_errors=0, timed_out=False, tool_error=False,
        output="loaded hunter2-very-secret from env\n",
    )
    assert env.run() == 0
    for name in ("events.jsonl", "changelog.md", "result.json"):
        text = (env.tomb_out / name).read_text(encoding="utf-8")
        assert TOKEN not in text, name
        assert "hunter2-very-secret" not in text, name
    assert TOKEN not in env.stdout.getvalue()
    assert "hunter2-very-secret" not in env.stdout.getvalue()
    assert "<redacted>" in (env.tomb_out / "events.jsonl").read_text(encoding="utf-8")


def test_bad_max_attempts_is_a_usage_error(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run("--max-attempts", "0") == 2
    assert env.autopsy_calls == 0


# ---------------------------------------------------------------------------
# Task 10b: boot overrides
# ---------------------------------------------------------------------------

from app.sandbox.runner import FakeService  # noqa: E402

SMOKE_CMD = "cd demo && python manage.py runserver 0.0.0.0:8000"


def boot_env(tmp_path: Path, service: FakeService, status: int | None = 200) -> Env:
    env = Env(tmp_path, smoke_command="python manifest_app.py")
    env.runner = FakeRunner([], services=[service])
    env.deps.runner = env.runner
    env.deps.boot = None  # use the real boot check against the fake service
    env.deps.extra["boot_kwargs"] = {"fetch": lambda url: status, "sleep": lambda s: None}
    return env


def read_result(env: Env) -> dict[str, Any]:
    return json.loads((env.tomb_out / "result.json").read_text(encoding="utf-8"))


def test_smoke_overrides_are_applied_and_manifest_is_unchanged(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService(log_text="listening\n"), status=302)
    before = env.manifest.read_bytes()
    code = env.run(
        "--smoke-command", SMOKE_CMD, "--smoke-port", "8080", "--smoke-path", "/health",
        "--smoke-status", "302", "--boot-timeout", "5",
    )
    assert code == 0
    call = env.runner.service_calls[0]
    assert call.command == f". /venv/bin/activate && {SMOKE_CMD}"
    assert call.container_port == 8080
    assert call.ttl_s == 5 + 60
    assert env.manifest.read_bytes() == before

    events = [json.loads(x) for x in (env.tomb_out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    started = next(e for e in events if e["type"] == "boot.started")
    assert started["command"] == SMOKE_CMD and started["url_path"] == "/health" and started["boot_timeout_s"] == 5
    boot = read_result(env)["boot"]
    assert boot["ok"] is True and boot["status"] == "ok" and boot["url"] == "http://127.0.0.1:49152/health"
    assert boot["log_tail"] == ["listening"]


def test_smoke_defaults_when_only_the_command_is_given(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService())
    assert env.run("--smoke-command", "python app.py") == 0
    call = env.runner.service_calls[0]
    assert call.container_port == 8000
    assert read_result(env)["boot"]["url"].endswith(":49152/")


def test_boot_timeout_alone_overrides_the_config(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService())
    assert env.run("--boot-timeout", "7") == 0
    assert env.runner.service_calls[0].command == ". /venv/bin/activate && python manifest_app.py"
    assert env.runner.service_calls[0].ttl_s == 67


def test_failed_boot_writes_and_prints_the_log_tail(tmp_path: Path) -> None:
    log = "\n".join(f"line {i}" for i in range(60)) + f"\nsecret {TOKEN}\n"
    env = boot_env(tmp_path, FakeService(log_text=log, statuses=[False]))
    assert env.run("--smoke-command", SMOKE_CMD) == 0  # partial exits 0
    result = read_result(env)
    boot = result["boot"]
    assert result["outcome"] == "partial"
    assert boot["ok"] is False and boot["status"] == "exited"
    assert len(boot["log_tail"]) == 40 and boot["log_tail"][-2] == "line 59"
    assert TOKEN not in json.dumps(boot)

    lines = env.stdout.getvalue().splitlines()
    summary_at = next(i for i, line in enumerate(lines) if line.startswith('{"tomb"'))
    assert lines[summary_at + 1 : summary_at + 41] == boot["log_tail"]
    assert TOKEN not in env.stdout.getvalue()


def test_successful_boot_prints_no_log_lines(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService(log_text="hello\n"))
    assert env.run("--smoke-command", SMOKE_CMD) == 0
    assert json.loads(env.stdout.getvalue().splitlines()[-1])["outcome"] == "succeeded"


import pytest  # noqa: E402


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--smoke-command", ""], "must not be empty"),
        (["--smoke-command", "   "], "must not be empty"),
        (["--smoke-command", "x" * 501], "too long"),
        (["--smoke-command", "x", "--smoke-port", "0"], "--smoke-port must be between 1 and 65535"),
        (["--smoke-command", "x", "--smoke-port", "70000"], "--smoke-port must be between 1 and 65535"),
        (["--smoke-command", "x", "--smoke-status", "99"], "--smoke-status must be between 100 and 599"),
        (["--smoke-command", "x", "--smoke-status", "600"], "--smoke-status must be between 100 and 599"),
        (["--smoke-command", "x", "--smoke-path", "health"], "--smoke-path must start"),
        (["--smoke-port", "80"], "require --smoke-command"),
        (["--boot-timeout", "99999"], "at most"),
    ],
)
def test_invalid_smoke_flags_exit_2_with_a_message(tmp_path: Path, argv: list[str], message: str) -> None:
    env = Env(tmp_path)
    assert env.run(*argv) == 2
    assert message in env.stdout.getvalue()
    assert env.autopsy_calls == 0 and env.runner.created_volumes == []


def test_non_numeric_and_zero_boot_timeout_are_usage_errors(tmp_path: Path) -> None:
    env = Env(tmp_path)
    assert env.run("--boot-timeout", "0") == 2
    assert env.run("--smoke-command", "x", "--smoke-port", "abc") == 2


def test_command_of_exactly_500_characters_is_accepted(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService())
    assert env.run("--smoke-command", "x" * 500) == 0


def test_without_flags_behaviour_is_unchanged(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService(log_text="up\n"))
    assert env.run() == 0
    assert env.runner.service_calls[0].command == ". /venv/bin/activate && python manifest_app.py"
    assert env.runner.service_calls[0].container_port == 8000
    assert env.runner.service_calls[0].ttl_s == 60 + 60  # default boot timeout 60 s


def test_result_json_has_a_boot_entry_for_an_unconfigured_tomb(tmp_path: Path) -> None:
    env = Env(tmp_path, smoke_command=None)
    env.deps.boot = None
    assert env.run() == 0
    boot = read_result(env)["boot"]
    assert boot["ok"] is False and boot["status"] == "not-configured" and boot["log_tail"] == []

# ---------------------------------------------------------------------------
# Exec smoke (task 7.3)
# ---------------------------------------------------------------------------

EXEC_CMD = "python -c \"import six; print('six ok')\""


def exec_env(tmp_path: Path, stdout: str = "six ok\n", exit_code: int | None = 0, timed_out: bool = False) -> Env:
    from app.autopsy.models import RunResult

    env = Env(tmp_path, smoke_command="python manifest_app.py")
    env.runner = FakeRunner([RunResult(stdout=stdout, exit_code=exit_code, timed_out=timed_out, duration_s=0.1)])
    env.deps.runner = env.runner
    env.deps.boot = None
    return env


def test_exec_smoke_success_names_the_kind_everywhere(tmp_path: Path) -> None:
    env = exec_env(tmp_path)
    code = env.run("--smoke-command", EXEC_CMD, "--smoke-kind", "exec", "--smoke-port", "9", "--smoke-path", "/x")
    assert code == 0
    assert env.runner.service_calls == []
    call = env.runner.calls[0]
    assert call.script == f". /venv/bin/activate && {EXEC_CMD}"
    result = read_result(env)
    assert result["outcome"] == "succeeded"
    assert result["reason"] == "library smoke test (exec) passed"
    assert result["boot"]["kind"] == "exec" and result["boot"]["ok"] is True
    assert result["boot"]["detail"] == "exec smoke passed"
    assert "library smoke test (exec)" in (env.tomb_out / "changelog.md").read_text(encoding="utf-8")
    events = [json.loads(x) for x in (env.tomb_out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert next(e for e in events if e["type"] == "boot.started")["kind"] == "exec"
    assert next(e for e in events if e["type"] == "boot.result")["kind"] == "exec"


def test_exec_smoke_failure_is_partial_with_the_exec_reason(tmp_path: Path) -> None:
    env = exec_env(tmp_path, stdout="ImportError: six\n", exit_code=1)
    assert env.run("--smoke-command", EXEC_CMD, "--smoke-kind", "exec") == 0
    result = read_result(env)
    assert result["outcome"] == "partial"
    assert "exec smoke failed: exit code 1" in result["reason"]
    assert "boot failed" not in result["reason"] and result["smoke_kind"] == "exec"
    assert result["boot"]["kind"] == "exec" and result["boot"]["status"] == "exit-code"


def test_http_run_result_names_the_http_kind(tmp_path: Path) -> None:
    env = boot_env(tmp_path, FakeService())
    assert env.run("--smoke-command", "python app.py") == 0
    result = read_result(env)
    assert result["boot"]["kind"] == "http" and result["reason"] == "booted"


def test_smoke_kind_comes_from_the_manifest(tmp_path: Path) -> None:
    env = exec_env(tmp_path, stdout="nope\n")
    env.manifest.write_text(
        json.dumps({"tombs": [{
            "id": "old-repo", "url": URL, "sha": SHA,
            "smoke_test": {"kind": "exec", "command": EXEC_CMD, "expect_output": "six ok"},
        }]}),
        encoding="utf-8",
    )
    assert env.run() == 0
    boot = read_result(env)["boot"]
    assert boot["kind"] == "exec" and boot["status"] == "output-missing"


@pytest.mark.parametrize(
    "argv",
    [
        ["--smoke-command", "x", "--smoke-kind", "bogus"],
        ["--smoke-command", "x", "--smoke-kind", ""],
        ["--smoke-command", "x", "--smoke-kind", "HTTP"],
        ["--smoke-kind", "exec"],
        ["--smoke-kind", "exec", "--smoke-command", " "],
    ],
)
def test_invalid_smoke_kind_flags_exit_2(tmp_path: Path, argv: list[str]) -> None:
    env = Env(tmp_path)
    assert env.run(*argv) == 2
    assert env.autopsy_calls == 0


def test_exec_ignores_http_only_flag_values(tmp_path: Path) -> None:
    env = exec_env(tmp_path)
    assert env.run("--smoke-command", "true", "--smoke-kind", "exec", "--smoke-port", "0", "--smoke-status", "7") == 0

def summary_line(env: Env) -> dict[str, Any]:
    lines = [json.loads(x) for x in env.stdout.getvalue().splitlines() if x.startswith("{") and '"seconds"' in x]
    return lines[-1]


def test_summary_line_and_result_include_the_smoke_kind(tmp_path: Path) -> None:
    env = exec_env(tmp_path)
    assert env.run("--smoke-command", EXEC_CMD, "--smoke-kind", "exec") == 0
    assert summary_line(env)["smoke_kind"] == "exec"
    assert read_result(env)["smoke_kind"] == "exec"

    http = boot_env(tmp_path / "h", FakeService()) if (tmp_path / "h").mkdir() is None else None
    assert http is not None
    assert http.run("--smoke-command", "python app.py") == 0
    assert summary_line(http)["smoke_kind"] == "http"
    assert read_result(http)["smoke_kind"] == "http" and read_result(http)["reason"] == "booted"


def test_boot_not_configured_gives_null_smoke_kind(tmp_path: Path) -> None:
    env = Env(tmp_path, smoke_command=None)
    env.deps.boot = None
    assert env.run() == 0
    result = read_result(env)
    assert result["outcome"] == "partial" and result["smoke_kind"] is None
    assert result["boot"]["kind"] is None and result["boot"]["status"] == "not-configured"
    assert "boot failed: boot not configured" in result["reason"]
    assert summary_line(env)["smoke_kind"] is None


LLM_ENV = {"LLM_ENABLED": "true", "GEMINI_API_KEY": "test-key-123", "GEMINI_MODEL": "some-model"}


def test_llm_flag_without_consent_is_refused_before_anything_runs(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.env = dict(LLM_ENV)
    assert env.run("--llm") == 2
    text = env.stdout.getvalue()
    assert "--i-consent-to-send-code" in text and "test-key-123" not in text
    assert env.autopsy_calls == 0


def test_llm_is_refused_in_hosted_mode_even_with_consent(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.env = {**LLM_ENV, "HOSTED_MODE": "true"}
    assert env.run("--llm-only", "--i-consent-to-send-code") == 2
    assert "hosted" in env.stdout.getvalue() and env.autopsy_calls == 0


def test_default_run_records_deterministic_mode_and_llm_stays_off(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.env = dict(LLM_ENV)  # even with a key present, no flag means no LLM
    assert env.run() == 0
    result = json.loads((env.tomb_out / "result.json").read_text(encoding="utf-8"))
    assert result["mode"] == "deterministic"
    events = [json.loads(x) for x in (env.tomb_out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert next(e for e in events if e["type"] == "ritual.started")["config"]["llm_enabled"] is False


def test_llm_flag_with_consent_enables_the_llm_and_records_the_mode(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.deps.env = dict(LLM_ENV)
    assert env.run("--llm", "--i-consent-to-send-code") == 0
    result = json.loads((env.tomb_out / "result.json").read_text(encoding="utf-8"))
    assert result["mode"] == "llm-fallback"
    events = [json.loads(x) for x in (env.tomb_out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert next(e for e in events if e["type"] == "ritual.started")["config"]["llm_enabled"] is True
    assert "test-key-123" not in env.stdout.getvalue()
