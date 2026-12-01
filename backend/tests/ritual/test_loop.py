"""Tests for backend/app/ritual/loop.py (Ritual task 5, 5.1 and 5.2). Needs git on PATH."""
from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.build import BuildRecipe, BuildResult
from app.autopsy.events import BuildLog
from app.autopsy.models import Signal
from app.fixers.apply import apply_patch
from app.fixers.base import EnvChanges, FailureContext, FileEdit, Patch
from app.fixers.registry import Registry
from app.ritual.loop import BootOutcome, merge_recipe, run_ritual
from app.ritual.models import (
    AttemptBuildResult,
    AttemptStarted,
    FixerSelected,
    Outcome,
    PatchApplied,
    PatchNoop,
    ProgressChanged,
    RitualConfig,
    RitualFinished,
    RitualResult,
)
from app.ritual.workspace import Workspace

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

SHA = "c" * 40


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def failure(fid: int, hints: Iterable[str]) -> FailureContext:
    return FailureContext(
        primary_cause="unknown",
        signals=(Signal(cause="unknown", evidence=[f"error {fid}"]),),
        log_text="",
        failure_fingerprint=f"fp-{fid}",
        fixer_hints=tuple(hints),
    )


def file_patch(fixer_id: str, path: str, content: str, env: EnvChanges | None = None) -> Patch:
    return Patch(
        fixer_id=fixer_id,
        description=f"{fixer_id} writes {path}",
        evidence="ev",
        file_edits=(FileEdit(kind="write_file", path=path, content=content),),
        env=env or EnvChanges(),
    )


def env_patch(fixer_id: str, pre: tuple[str, ...] = (), flags: tuple[str, ...] = ()) -> Patch:
    return Patch(fixer_id=fixer_id, description="env", evidence="ev",
                 env=EnvChanges(pip_preinstall=pre, pip_flags=flags))  # fmt: skip


class FakeFixer:
    def __init__(self, fixer_id: str, behaviour: Callable[[FailureContext], Patch | None]) -> None:
        self._id = fixer_id
        self._behaviour = behaviour
        self.plan_calls: list[str] = []

    @property
    def id(self) -> str:
        return self._id

    def matches(self, failure: FailureContext) -> bool:
        return True

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        self.plan_calls.append(failure.failure_fingerprint)
        return self._behaviour(failure)


def build_result(output: str) -> BuildResult:
    ok = output == "OK"
    return BuildResult(
        install_exit=0 if ok else 1, compile_exit=0 if ok else None, syntax_errors=0,
        timed_out=False, tool_error=False, output=output,
    )  # fmt: skip


@dataclass
class Harness:
    tmp: Path
    failures: dict[int, FailureContext]
    fixers: list[FakeFixer]
    outputs: list[str] = field(default_factory=list)  # one per build call, e.g. "FAIL 2" or "OK"
    config: RitualConfig = field(default_factory=RitualConfig)
    clock: FakeClock = field(default_factory=FakeClock)
    build_seconds: float = 0.0
    boot: Callable[..., BootOutcome] | None = None
    cancel_after_builds: int | None = None
    cancel_now: bool = False
    events: list[BaseModel] = field(default_factory=list)
    build_calls: list[tuple[BuildRecipe, int]] = field(default_factory=list)
    workspace: Workspace | None = None
    source: Path | None = None

    def run(self, **overrides: Any) -> RitualResult:
        self.source = self.tmp / "source"
        self.source.mkdir()
        (self.source / "requirements.txt").write_bytes(b"Django==1.5.1\r\nPIL==1.1.7\r\n")
        (self.source / "unix.txt").write_bytes(b"a\nb\n")
        self.workspace = Workspace.create(self.source, self.tmp / "ws", "w")
        outputs = iter(self.outputs)

        def build(path: Path, recipe: BuildRecipe, timeout: int) -> BuildResult:
            self.build_calls.append((recipe, timeout))
            self.clock.advance(self.build_seconds)
            return build_result(next(outputs))

        def classify(result: BuildResult) -> FailureContext | None:
            if result.output == "OK":
                return None
            return self.failures[int(result.output.split()[1])]

        def cancelled() -> bool:
            if self.cancel_now:
                return True
            return self.cancel_after_builds is not None and len(self.build_calls) >= self.cancel_after_builds

        kwargs: dict[str, Any] = {
            "sha": SHA, "failure": self.failures[1], "workspace": self.workspace, "config": self.config,
            "registry": Registry(self.fixers), "build": build, "classify": classify,
            "clock": self.clock, "cancelled": cancelled, "emit": self.events.append,
        }  # fmt: skip
        if self.boot is not None:
            kwargs["boot"] = self.boot
        kwargs.update(overrides)
        return run_ritual(**kwargs)

    def types(self, *, logs: bool = False) -> list[str]:
        return [e.type for e in self.events if logs or not isinstance(e, BuildLog)]  # type: ignore[attr-defined]

    def of(self, cls: type) -> list[Any]:
        return [e for e in self.events if isinstance(e, cls)]

    def close(self) -> None:
        if self.workspace is not None:
            self.workspace.cleanup()


@pytest.fixture
def make(tmp_path: Path):  # type: ignore[no-untyped-def]
    created: list[Harness] = []

    def factory(**kwargs: Any) -> Harness:
        h = Harness(tmp=tmp_path, **kwargs)
        created.append(h)
        return h

    yield factory
    for h in created:
        h.close()


def snapshot(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            p = Path(current) / name
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def boot_ok(*args: Any) -> BootOutcome:
    return BootOutcome(ok=True)


# ---------------------------------------------------------------------------
# 5.1 Scenarios
# ---------------------------------------------------------------------------


def test_success_in_two_attempts(make) -> None:  # type: ignore[no-untyped-def]
    f_vcs = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "requirements.txt", "fixed\r\n"))
    f_pin = FakeFixer(
        "relax-pins",
        lambda f: file_patch("relax-pins", "unix.txt", "x\n", EnvChanges(pip_preinstall=("setuptools",),
                                                                         pip_flags=("--no-build-isolation",))),
    )
    h = make(
        failures={1: failure(1, ["replace-vcs-dep"]), 2: failure(2, ["relax-pins"])},
        fixers=[f_vcs, f_pin], outputs=["FAIL 2", "OK"], boot=boot_ok,
    )
    result = h.run()
    assert result.outcome is Outcome.SUCCEEDED and result.reason == "booted"
    assert [(a.number, a.fixer_id, a.progress) for a in result.attempts] == [
        (1, "replace-vcs-dep", True), (2, "relax-pins", True)
    ]
    assert result.recipe.pip_preinstall == ("setuptools",) and result.recipe.pip_flags == ("--no-build-isolation",)
    assert [r.pip_preinstall for r, _ in h.build_calls] == [(), ("setuptools",)]  # recipe accumulates per attempt
    assert h.types() == [
        "ritual.started",
        "fixer.selected", "attempt.started", "patch.applied", "build.result", "progress.changed",
        "fixer.selected", "attempt.started", "patch.applied", "build.result",
        "ritual.finished",
    ]  # fmt: skip
    assert h.of(RitualFinished)[0].result == result
    assert [p.fixer_id for p in h.of(PatchApplied)] == ["replace-vcs-dep", "relax-pins"]
    diff = h.workspace.diff()  # type: ignore[union-attr]
    assert "requirements.txt" in diff and "unix.txt" in diff
    assert h.workspace.history == ((1, "replace-vcs-dep"), (2, "relax-pins"))  # type: ignore[union-attr]


def test_noop_fixers_are_skipped_without_using_attempts(make) -> None:  # type: ignore[no-untyped-def]
    hints = ["relax-pins", "swap-binary-wheel", "py2to3", "modernize-packaging", "preinstall-build-dep",
             "replace-vcs-dep"]  # fmt: skip

    def raises(f: FailureContext) -> Patch | None:
        raise RuntimeError("boom")

    fixers = [
        FakeFixer("relax-pins", lambda f: None),
        FakeFixer("swap-binary-wheel", lambda f: Patch(fixer_id="swap-binary-wheel", description="d", evidence="e")),
        FakeFixer("py2to3", lambda f: file_patch("py2to3", "unix.txt", "a\nb\n")),  # same bytes: no change
        FakeFixer("modernize-packaging", lambda f: file_patch("modernize-packaging", "../escape.txt", "x")),
        FakeFixer("preinstall-build-dep", raises),
        FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "new.txt", "n")),
    ]
    h = make(failures={1: failure(1, hints)}, fixers=fixers, outputs=["OK"], boot=boot_ok)
    result = h.run()
    assert result.outcome is Outcome.SUCCEEDED
    assert len(result.attempts) == 1 and result.attempts[0].number == 1
    noops = h.of(PatchNoop)
    assert [(n.fixer_id, n.reason) for n in noops] == [
        ("relax-pins", "no-patch"), ("swap-binary-wheel", "no-change"), ("py2to3", "no-change"),
        ("modernize-packaging", "rejected"), ("preinstall-build-dep", "no-patch"),
    ]  # fmt: skip
    assert noops[4].detail == "fixer error: RuntimeError"
    assert len(h.build_calls) == 1
    assert h.workspace.history == ((1, "replace-vcs-dep"),)  # type: ignore[union-attr]
    assert {p.fixer_id for p in result.tried} == {f.id for f in fixers}


def test_invalid_env_flag_is_rejected_as_noop(make) -> None:  # type: ignore[no-untyped-def]
    bad = FakeFixer("relax-pins", lambda f: env_patch("relax-pins", flags=("--evil",)))
    h = make(failures={1: failure(1, ["relax-pins"])}, fixers=[bad], outputs=[])
    result = h.run()
    assert result.outcome is Outcome.FAILED and result.attempts == ()
    assert h.of(PatchNoop)[0].reason == "rejected" and "invalid environment" in h.of(PatchNoop)[0].detail


def test_env_only_patch_counts_once_then_is_a_noop_when_already_in_recipe(make) -> None:  # type: ignore[no-untyped-def]
    first = FakeFixer("preinstall-build-dep", lambda f: env_patch("preinstall-build-dep", pre=("setuptools",)))
    second = FakeFixer("relax-pins", lambda f: env_patch("relax-pins", pre=("setuptools",)))
    h = make(
        failures={1: failure(1, ["preinstall-build-dep"]), 2: failure(2, ["relax-pins"])},
        fixers=[first, second], outputs=["FAIL 2"],
    )
    result = h.run()
    assert [a.fixer_id for a in result.attempts] == ["preinstall-build-dep"]
    assert [(n.fixer_id, n.reason) for n in h.of(PatchNoop)] == [("relax-pins", "no-change")]
    assert result.outcome is Outcome.FAILED and "no fixer left" in result.reason


def test_ineffective_patch_is_reverted_and_never_retried(make) -> None:  # type: ignore[no-untyped-def]
    env = EnvChanges(pip_preinstall=("wheel",), pip_flags=("--prefer-binary",))
    bad = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "requirements.txt", "bad\n", env))
    good = FakeFixer("relax-pins", lambda f: file_patch("relax-pins", "unix.txt", "good\n"))
    h = make(
        failures={1: failure(1, ["replace-vcs-dep", "relax-pins"])},
        fixers=[bad, good], outputs=["FAIL 1", "OK"], boot=boot_ok,
    )
    result = h.run()
    assert [(a.fixer_id, a.progress) for a in result.attempts] == [("replace-vcs-dep", False), ("relax-pins", True)]
    assert bad.plan_calls == ["fp-1"]  # asked once, never again
    assert h.build_calls[0][0].pip_preinstall == ("wheel",)  # built with the patch's env...
    assert h.build_calls[1][0] == BuildRecipe()  # ...and the recipe change was removed
    assert result.recipe == BuildRecipe()
    ws = h.workspace
    assert ws.history == ((2, "relax-pins"),)  # type: ignore[union-attr]
    snap = snapshot(ws.path)  # type: ignore[union-attr]
    assert snap["requirements.txt"] == b"Django==1.5.1\r\nPIL==1.1.7\r\n"  # reverted exactly
    assert snap["unix.txt"] == b"good\n"
    progress = h.of(ProgressChanged)
    assert (progress[0].progress, progress[0].reverted) == (False, True)
    assert ("replace-vcs-dep", "fp-1") in {(p.fixer_id, p.failure_fingerprint) for p in result.tried}


def test_changed_fingerprint_with_same_cause_is_progress(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", f"f{fl.failure_fingerprint}.txt", "x"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"]), 2: failure(2, ["replace-vcs-dep"])},
             fixers=[f], outputs=["FAIL 2", "OK"], boot=boot_ok)  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.SUCCEEDED
    assert all(a.progress for a in result.attempts)
    assert f.plan_calls == ["fp-1", "fp-2"]  # same fixer, new failure: allowed


def test_budget_exhaustion(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", f"f{fl.failure_fingerprint}.txt", "x"))
    failures = {i: failure(i, ["replace-vcs-dep"]) for i in range(1, 9)}
    h = make(failures=failures, fixers=[f], outputs=[f"FAIL {i}" for i in range(2, 9)], build_seconds=400.0,
             config=RitualConfig(total_budget_s=600))  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.FAILED and result.reason == "budget exhausted"
    assert len(result.attempts) == 2 and len(h.build_calls) == 2
    assert [t for _, t in h.build_calls] == [240, 200]  # min(build_timeout_s, remaining budget)
    assert result.final_failure is not None and result.final_failure.fingerprint == "fp-3"
    assert result.duration_s == 800.0


def test_max_attempts(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", f"f{fl.failure_fingerprint}.txt", "x"))
    failures = {i: failure(i, ["replace-vcs-dep"]) for i in range(1, 9)}
    h = make(failures=failures, fixers=[f], outputs=[f"FAIL {i}" for i in range(2, 9)],
             config=RitualConfig(max_attempts=3))  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.FAILED and result.reason == "max attempts reached"
    assert len(result.attempts) == 3 and len(h.build_calls) == 3


def test_cancellation_between_attempts(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", f"f{fl.failure_fingerprint}.txt", "x"))
    failures = {i: failure(i, ["replace-vcs-dep"]) for i in range(1, 6)}
    h = make(failures=failures, fixers=[f], outputs=["FAIL 2", "FAIL 3", "FAIL 4"], cancel_after_builds=1)
    result = h.run()
    assert result.outcome is Outcome.FAILED and result.reason == "cancelled"
    assert len(result.attempts) == 1
    assert len(h.of(AttemptStarted)) == len(h.of(AttemptBuildResult)) == 1
    assert h.types()[-1] == "ritual.finished"


def test_cancellation_before_start(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", "x.txt", "x"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[f], outputs=[], cancel_now=True)
    result = h.run()
    assert result.reason == "cancelled" and result.attempts == () and f.plan_calls == []
    assert h.types() == ["ritual.started", "ritual.finished"]


def test_install_passes_boot_stub_gives_partial(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", "x.txt", "x"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[f], outputs=["OK"])
    result = h.run()  # default boot callable is the "not implemented" stub
    assert result.outcome is Outcome.PARTIAL
    assert "boot check not implemented" in result.reason
    assert result.final_failure is not None and result.final_failure.evidence == "boot check not implemented"
    assert len(result.attempts) == 1 and result.attempts[0].progress is True
    assert h.of(AttemptBuildResult)[0].primary_cause is None


def test_boot_failure_detail_is_reported_honestly(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", "x.txt", "x"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[f], outputs=["OK"],
             boot=lambda *a: BootOutcome(False, "connection refused"))  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.PARTIAL and "connection refused" in result.reason


def test_no_fixer_left_lists_tried_pairs(make) -> None:  # type: ignore[no-untyped-def]
    a = FakeFixer("replace-vcs-dep", lambda fl: None)
    b = FakeFixer("relax-pins", lambda fl: None)
    h = make(failures={1: failure(1, ["replace-vcs-dep", "bogus-hint", "relax-pins"])}, fixers=[a, b], outputs=[])
    result = h.run()
    assert result.outcome is Outcome.FAILED
    assert result.reason == "no fixer left (tried: replace-vcs-dep, relax-pins)"
    assert [(t.fixer_id, t.failure_fingerprint) for t in result.tried] == [
        ("replace-vcs-dep", "fp-1"), ("relax-pins", "fp-1")
    ]
    assert result.attempts == () and h.build_calls == []
    assert h.of(AttemptStarted) == []
    assert result.final_failure is not None and result.final_failure.primary_cause == "unknown"


def test_registry_returning_a_tried_pair_is_not_applied_twice(make) -> None:  # type: ignore[no-untyped-def]
    fixer = FakeFixer("replace-vcs-dep", lambda fl: None)

    class StubbornRegistry:
        def next_fixer(self, failure: FailureContext, tried: Any, llm_enabled: bool = False) -> Any:
            return type("Sel", (), {"fixer": fixer})()

    h = make(failures={1: failure(1, [])}, fixers=[], outputs=[])
    result = h.run(registry=StubbornRegistry())
    assert result.outcome is Outcome.FAILED and "no fixer left" in result.reason
    assert fixer.plan_calls == ["fp-1"]


def test_llm_fixer_is_not_used_when_disabled(make) -> None:  # type: ignore[no-untyped-def]
    llm = FakeFixer("llm-patch", lambda fl: file_patch("llm-patch", "x.txt", "x"))
    h = make(failures={1: failure(1, [])}, fixers=[llm], outputs=[])
    result = h.run()
    assert llm.plan_calls == [] and result.outcome is Outcome.FAILED


def test_build_log_lines_are_scrubbed_and_emitted_before_build_result(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", "x.txt", "x"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[f], outputs=["OK"], boot=boot_ok)
    h.run(scrub=lambda line: line.replace("OK", "[scrubbed]"))
    assert [e.line for e in h.of(BuildLog)] == ["[scrubbed]"]
    order = h.types(logs=True)
    assert order.index("build.log") < order.index("build.result")


def test_merge_recipe_dedupes_and_validates() -> None:
    r = merge_recipe(BuildRecipe(), EnvChanges(pip_preinstall=("a", "a", "b"), pip_flags=("--prefer-binary",)))
    assert r.pip_preinstall == ("a", "b")
    assert merge_recipe(r, EnvChanges(pip_preinstall=("b", "c"))).pip_preinstall == ("a", "b", "c")
    with pytest.raises(ValueError):
        merge_recipe(BuildRecipe(), EnvChanges(pip_flags=("--bad",)))


# ---------------------------------------------------------------------------
# 5.2 Properties
# ---------------------------------------------------------------------------

FIXER_IDS = ["replace-vcs-dep", "preinstall-build-dep", "swap-binary-wheel", "relax-pins"]
PATH_POOL = ["a.txt", "unix.txt", "requirements.txt", "dir/b.txt"]
CONTENTS = ["", "x\n", "a\nb\n", "y\r\n"]
PRE_POOL = ["setuptools", "wheel", "cython"]
FLAG_POOL = ["--no-build-isolation", "--prefer-binary"]
N_FAILURES = 3


@st.composite
def scripts(draw: st.DrawFn) -> dict[str, Any]:
    fixer_ids = draw(st.lists(st.sampled_from(FIXER_IDS), min_size=1, max_size=4, unique=True))
    hints = {
        fid: draw(st.lists(st.sampled_from(fixer_ids), min_size=1, max_size=len(fixer_ids), unique=True))
        for fid in range(1, N_FAILURES + 1)
    }
    kinds = st.one_of(
        st.just(("none",)),
        st.just(("empty",)),
        st.tuples(st.just("file"), st.sampled_from(PATH_POOL), st.sampled_from(CONTENTS)),
        st.tuples(st.just("file"), st.sampled_from(PATH_POOL), st.sampled_from(CONTENTS[1:])),
        st.tuples(st.just("env"), st.lists(st.sampled_from(PRE_POOL), max_size=2, unique=True),
                  st.lists(st.sampled_from(FLAG_POOL), max_size=2, unique=True)),
        st.tuples(st.just("both"), st.sampled_from(PATH_POOL), st.sampled_from(CONTENTS),
                  st.lists(st.sampled_from(PRE_POOL), max_size=2, unique=True)),
    )  # fmt: skip
    table = {
        (fx, fid): (draw(kinds), draw(st.sampled_from(["same", "same", 1, 2, 3, "ok"])))
        for fx in fixer_ids
        for fid in range(1, N_FAILURES + 1)
    }
    return {
        "fixer_ids": fixer_ids,
        "hints": hints,
        "table": table,
        "max_attempts": draw(st.integers(1, 6)),
        "budget": draw(st.integers(1, 2000)),
        "build_seconds": draw(st.sampled_from([0, 10, 150, 400])),
    }


def make_patch(fixer_id: str, kind: tuple[Any, ...]) -> Patch | None:
    tag = kind[0]
    if tag == "none":
        return None
    if tag == "empty":
        return Patch(fixer_id=fixer_id, description="empty", evidence="e")
    if tag == "file":
        return file_patch(fixer_id, kind[1], kind[2])
    if tag == "env":
        return env_patch(fixer_id, pre=tuple(kind[1]), flags=tuple(kind[2]))
    return file_patch(fixer_id, kind[1], kind[2], EnvChanges(pip_preinstall=tuple(kind[3])))


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(script=scripts())
def test_property_loop_invariants(script: dict[str, Any], tmp_path_factory: pytest.TempPathFactory) -> None:
    tmp = tmp_path_factory.mktemp("loop")
    table: dict[tuple[str, int], tuple[tuple[Any, ...], Any]] = script["table"]
    failures = {fid: failure(fid, script["hints"][fid]) for fid in range(1, N_FAILURES + 1)}
    returned: dict[str, Patch] = {}  # patch fingerprint -> patch, for recomputing the expected tree

    def behaviour_for(fx: str) -> Callable[[FailureContext], Patch | None]:
        def behave(f: FailureContext) -> Patch | None:
            patch = make_patch(fx, table[(fx, int(f.failure_fingerprint.split("-")[1]))][0])
            if patch is not None:
                returned[patch.fingerprint] = patch
            return patch

        return behave

    fixers = [FakeFixer(fx, behaviour_for(fx)) for fx in script["fixer_ids"]]
    clock = FakeClock()
    source = tmp / "source"
    source.mkdir()
    (source / "requirements.txt").write_bytes(b"Django==1.5.1\r\nPIL==1.1.7\r\n")
    (source / "unix.txt").write_bytes(b"a\nb\n")
    ws = Workspace.create(source, tmp / "ws", "w")
    state = {"current": 1, "builds": 0}
    events: list[BaseModel] = []

    def build(path: Path, recipe: BuildRecipe, timeout: int) -> BuildResult:
        state["builds"] += 1
        clock.advance(script["build_seconds"])
        fixer_id = ws.history[-1][1]
        nxt = table[(fixer_id, state["current"])][1]
        if nxt == "same":
            nxt = state["current"]
        if nxt != "ok":
            state["current"] = nxt
        return build_result("OK" if nxt == "ok" else f"FAIL {nxt}")

    def classify(result: BuildResult) -> FailureContext | None:
        return None if result.output == "OK" else failures[int(result.output.split()[1])]

    cfg = RitualConfig(max_attempts=script["max_attempts"], total_budget_s=script["budget"])
    try:
        result = run_ritual(
            sha=SHA, failure=failures[1], workspace=ws, config=cfg, registry=Registry(fixers),
            build=build, classify=classify, boot=boot_ok, clock=clock, emit=events.append,
        )  # fmt: skip

        event(result.outcome.value)
        event(f"reverted={sum(not a.progress for a in result.attempts)}")
        event(f"noops={sum(isinstance(e, PatchNoop) for e in events)}")
        # terminates within max_attempts
        assert len(result.attempts) <= cfg.max_attempts
        assert state["builds"] == len(result.attempts) <= cfg.max_attempts

        # no (fixer, failure) pair applied twice
        pairs: list[tuple[str, str]] = []
        last_selected: FixerSelected | None = None
        for e in events:
            if isinstance(e, FixerSelected):
                last_selected = e
            elif isinstance(e, AttemptStarted):
                assert last_selected is not None and last_selected.fixer_id == e.fixer_id
                pairs.append((e.fixer_id, last_selected.failure_fingerprint))
        assert len(pairs) == len(set(pairs))
        assert len(pairs) == len(result.attempts)

        # every attempt.started has its build.result, in order
        started = [e.attempt for e in events if isinstance(e, AttemptStarted)]
        built = [e.attempt for e in events if isinstance(e, AttemptBuildResult)]
        assert started == built == [a.number for a in result.attempts]
        assert isinstance(events[-1], RitualFinished) and events[-1].result == result

        # final workspace == composition of the patches that were not reverted
        kept = [a for a in result.attempts if a.progress]
        assert ws.history == tuple((a.number, a.fixer_id) for a in kept)
        expected_dir = tmp / "expected"
        shutil.copytree(source, expected_dir)
        expected_recipe = BuildRecipe()
        for a in kept:
            patch = returned[a.patch_fingerprint]
            apply_patch(expected_dir, patch)
            expected_recipe = merge_recipe(expected_recipe, patch.env)
        assert snapshot(ws.path) == snapshot(expected_dir)
        assert (ws.diff() == "") == (snapshot(ws.path) == snapshot(source))

        # the recipe holds the env of kept patches only
        assert result.recipe == expected_recipe
        reverted_only = {
            r for a in result.attempts if not a.progress for r in returned[a.patch_fingerprint].env.pip_preinstall
        } - set(expected_recipe.pip_preinstall)
        assert not reverted_only & set(result.recipe.pip_preinstall)
    finally:
        ws.cleanup()

# ---------------------------------------------------------------------------
# 7.4 Honest outcome wording: the reason names the smoke kind
# ---------------------------------------------------------------------------


def _boot_run(make, boot):  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: file_patch("replace-vcs-dep", "x.txt", "x"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[f], outputs=["OK"], boot=boot)
    return h.run(), h


def test_reason_exec_ok(make) -> None:  # type: ignore[no-untyped-def]
    result, h = _boot_run(make, lambda *a: BootOutcome(True, "", "exec"))
    assert result.outcome is Outcome.SUCCEEDED
    assert result.reason == "library smoke test (exec) passed" and result.smoke_kind == "exec"
    assert "booted" not in result.reason


def test_reason_exec_fail(make) -> None:  # type: ignore[no-untyped-def]
    result, _ = _boot_run(make, lambda *a: BootOutcome(False, "exit code 1", "exec"))
    assert result.outcome is Outcome.PARTIAL and result.smoke_kind == "exec"
    assert result.reason == "install and compile passed; exec smoke failed: exit code 1"


def test_reason_http_ok(make) -> None:  # type: ignore[no-untyped-def]
    result, _ = _boot_run(make, lambda *a: BootOutcome(True, "", "http"))
    assert result.outcome is Outcome.SUCCEEDED and result.reason == "booted" and result.smoke_kind == "http"


def test_reason_http_fail(make) -> None:  # type: ignore[no-untyped-def]
    result, _ = _boot_run(make, lambda *a: BootOutcome(False, "no answer", "http"))
    assert result.outcome is Outcome.PARTIAL and result.smoke_kind == "http"
    assert result.reason == "install and compile passed; http boot failed: no answer"


def test_smoke_kind_is_null_when_boot_did_not_run(make) -> None:  # type: ignore[no-untyped-def]
    result, _ = _boot_run(make, lambda *a: BootOutcome(False, "boot not configured"))
    assert result.smoke_kind is None and result.reason.startswith("install and compile passed; boot failed:")


def test_smoke_kind_is_null_when_no_fixer_is_left(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("replace-vcs-dep", lambda fl: None)
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[f], outputs=[], boot=boot_ok)
    result = h.run()
    assert result.outcome is Outcome.FAILED and result.smoke_kind is None


# ---------------------------------------------------------------------------
# Smoke-test failures go to the fixers (R7.4), LLM retries (R5.5), no repeated patch (R5.6),
# no stage regression (R6.3)
# ---------------------------------------------------------------------------

from app.ritual.loop import LLM_TRIES_PER_FAILURE

LLM_ON = RitualConfig(llm_enabled=True)


def boots(*outcomes: BootOutcome) -> Callable[..., BootOutcome]:
    queue = list(outcomes)
    calls: list[int] = []

    def boot(*args: Any) -> BootOutcome:
        calls.append(1)
        return queue.pop(0)

    boot.calls = calls  # type: ignore[attr-defined]
    return boot


def counter_patch(fixer_id: str) -> Callable[[FailureContext], Patch]:
    n = {"i": 0}

    def make_one(f: FailureContext) -> Patch:
        n["i"] += 1
        return file_patch(fixer_id, f"{fixer_id}-{n['i']}.txt", f"try {n['i']}\n")

    return make_one


IMPORT_ERR = BootOutcome(False, "exit code 1; last log lines: ImportError: cannot import name 'get_cache'", "exec",
                         log="Traceback\nImportError: cannot import name 'get_cache'")  # fmt: skip


def test_smoke_failure_is_offered_to_the_llm_which_fixes_it(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    seen: list[FailureContext] = []

    def llm_plan(f: FailureContext) -> Patch:
        seen.append(f)
        return file_patch("llm-patch", "manager.py", "from django.core.cache import caches\n")

    llm = FakeFixer("llm-patch", llm_plan)
    boot = boots(IMPORT_ERR, BootOutcome(True, "", "exec"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[det, llm], outputs=["OK", "OK"],
             boot=boot, config=LLM_ON)  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.SUCCEEDED and result.smoke_kind == "exec"
    assert [a.fixer_id for a in result.attempts] == ["replace-vcs-dep", "llm-patch"]
    assert all(a.progress for a in result.attempts)
    assert len(seen) == 1 and seen[0].primary_cause == "unknown" and seen[0].fixer_hints == ()
    assert "Smoke test failed" in seen[0].log_text and "get_cache" in seen[0].log_text
    assert det.plan_calls == ["fp-1"]  # deterministic fixers get no hints for smoke failures


def test_smoke_failure_without_llm_stays_partial_with_the_same_reason(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[det], outputs=["OK"], boot=boots(IMPORT_ERR))
    result = h.run()
    assert result.outcome is Outcome.PARTIAL
    assert result.reason == f"install and compile passed; exec smoke failed: {IMPORT_ERR.detail}"
    assert result.final_failure is not None and result.final_failure.primary_cause == "unknown"


def test_llm_patch_that_breaks_the_build_at_smoke_stage_is_reverted(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    llm = FakeFixer("llm-patch", counter_patch("llm-patch"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"]), 2: failure(2, [])}, fixers=[det, llm],
             outputs=["OK", "FAIL 2", "FAIL 2", "FAIL 2"], boot=boots(IMPORT_ERR), config=LLM_ON)  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.PARTIAL and result.reason.startswith("install and compile passed; exec smoke")
    assert [a.progress for a in result.attempts] == [True, False, False, False]
    assert h.workspace is not None and h.workspace.history == ((1, "replace-vcs-dep"),)
    assert [e.reverted for e in h.of(ProgressChanged)][1:] == [True, True, True]


def test_llm_gets_limited_retries_on_an_unchanged_smoke_failure(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    llm = FakeFixer("llm-patch", counter_patch("llm-patch"))
    same = [IMPORT_ERR] * (1 + LLM_TRIES_PER_FAILURE)
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[det, llm],
             outputs=["OK"] * (1 + LLM_TRIES_PER_FAILURE), boot=boots(*same), config=LLM_ON)  # fmt: skip
    result = h.run()
    assert len(llm.plan_calls) == LLM_TRIES_PER_FAILURE
    assert result.outcome is Outcome.PARTIAL
    assert result.reason == f"install and compile passed; exec smoke failed: {IMPORT_ERR.detail}"
    assert [a.progress for a in result.attempts] == [True] + [False] * LLM_TRIES_PER_FAILURE


def test_a_new_smoke_failure_is_progress(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    llm = FakeFixer("llm-patch", counter_patch("llm-patch"))
    other = BootOutcome(False, "exit code 1; last log lines: KeyError: 'x'", "exec")
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[det, llm], outputs=["OK", "OK", "OK"],
             boot=boots(IMPORT_ERR, other, BootOutcome(True, "", "exec")), config=LLM_ON)  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.SUCCEEDED
    assert [a.progress for a in result.attempts] == [True, True, True]


def test_stopping_at_smoke_stage_is_partial_and_says_why(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    llm = FakeFixer("llm-patch", counter_patch("llm-patch"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[det, llm], outputs=["OK", "OK"],
             boot=boots(IMPORT_ERR, IMPORT_ERR), config=RitualConfig(llm_enabled=True, max_attempts=2))  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.PARTIAL and result.smoke_kind == "exec"
    assert result.reason.endswith("; stopped: max attempts reached")


def test_boot_not_configured_is_not_offered_to_fixers(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("replace-vcs-dep", lambda f: file_patch("replace-vcs-dep", "a.txt", "a\n"))
    llm = FakeFixer("llm-patch", counter_patch("llm-patch"))
    h = make(failures={1: failure(1, ["replace-vcs-dep"])}, fixers=[det, llm], outputs=["OK"],
             boot=boots(BootOutcome(False, "boot not configured")), config=LLM_ON)  # fmt: skip
    result = h.run()
    assert result.outcome is Outcome.PARTIAL and llm.plan_calls == []


def test_llm_retries_an_unchanged_build_failure_but_deterministic_fixers_do_not(make) -> None:  # type: ignore[no-untyped-def]
    det = FakeFixer("relax-pins", counter_patch("relax-pins"))
    llm = FakeFixer("llm-patch", counter_patch("llm-patch"))
    h = make(failures={1: failure(1, ["relax-pins"])}, fixers=[det, llm],
             outputs=["FAIL 1"] * (1 + LLM_TRIES_PER_FAILURE), config=LLM_ON)  # fmt: skip
    result = h.run()
    assert det.plan_calls == ["fp-1"]
    assert len(llm.plan_calls) == LLM_TRIES_PER_FAILURE
    assert result.outcome is Outcome.FAILED
    assert result.reason == "no fixer left (tried: relax-pins, llm-patch)"
    assert [(t.fixer_id, t.failure_fingerprint) for t in result.tried] == [("relax-pins", "fp-1"), ("llm-patch", "fp-1")]


def test_the_same_patch_is_never_applied_twice_for_one_failure(make) -> None:  # type: ignore[no-untyped-def]
    llm = FakeFixer("llm-patch", lambda f: file_patch("llm-patch", "same.txt", "same\n"))
    h = make(failures={1: failure(1, [])}, fixers=[llm], outputs=["FAIL 1"], config=LLM_ON)
    result = h.run()
    assert len(result.attempts) == 1
    noops = h.of(PatchNoop)
    assert noops and noops[0].reason == "no-change" and noops[0].detail == "same patch as attempt 1 for this failure"
    assert len(llm.plan_calls) == LLM_TRIES_PER_FAILURE


def test_a_patch_that_moves_back_to_an_earlier_stage_is_reverted(make) -> None:  # type: ignore[no-untyped-def]
    """Compile failure -> a patch makes install fail: a new fingerprint, but a regression (R6.3)."""
    compile_fail = failure(1, ["py2to3", "relax-pins"])
    install_fail = failure(2, ["relax-pins"])
    a = FakeFixer("py2to3", lambda f: file_patch("py2to3", "a.txt", "a\n"))
    b = FakeFixer("relax-pins", lambda f: file_patch("relax-pins", "b.txt", "b\n"))
    results = iter([
        BuildResult(install_exit=0, compile_exit=1, syntax_errors=1, timed_out=False, tool_error=False, output="C1"),
        BuildResult(install_exit=1, compile_exit=None, syntax_errors=0, timed_out=False, tool_error=False, output="I2"),
    ])  # fmt: skip
    classes = {"C1": failure(3, ["relax-pins"]), "I2": install_fail}
    h = make(failures={1: compile_fail}, fixers=[a, b], outputs=[])
    result = h.run(build=lambda *args: next(results), classify=lambda r: classes[r.output])
    assert [a_.progress for a_ in result.attempts] == [True, False]
    assert h.workspace is not None and h.workspace.history == ((1, "py2to3"),)
    assert h.of(ProgressChanged)[1].reverted is True


def test_a_build_that_died_is_reverted_and_stops_the_ritual_honestly(make) -> None:  # type: ignore[no-untyped-def]
    """Seen on 2026-12-01: Docker stopped mid-build, the loop kept the patch as progress."""
    from app.ritual.loop import SANDBOX_ERROR_PREFIX

    f = FakeFixer("relax-pins", lambda fl: file_patch("relax-pins", "a.txt", "a\n"))
    died = BuildResult(install_exit=None, compile_exit=None, syntax_errors=0, timed_out=False, tool_error=False,
                       output="Building wheel for django-userena: still running...")  # fmt: skip
    h = make(failures={1: failure(1, ["relax-pins"])}, fixers=[f], outputs=[])
    result = h.run(build=lambda *a: died, classify=lambda r: failure(9, []))
    assert result.outcome is Outcome.FAILED and result.reason.startswith(SANDBOX_ERROR_PREFIX)
    assert [a.progress for a in result.attempts] == [False]
    assert h.workspace is not None and h.workspace.history == ()


def test_a_timeout_is_still_a_normal_failure(make) -> None:  # type: ignore[no-untyped-def]
    f = FakeFixer("relax-pins", lambda fl: file_patch("relax-pins", "a.txt", "a\n"))
    slow = BuildResult(install_exit=None, compile_exit=None, syntax_errors=0, timed_out=True, tool_error=False,
                       output="##TIMEOUT")  # fmt: skip
    h = make(failures={1: failure(1, ["relax-pins"])}, fixers=[f], outputs=[])
    result = h.run(build=lambda *a: slow, classify=lambda r: failure(2, []))
    assert not result.reason.startswith("sandbox error")
