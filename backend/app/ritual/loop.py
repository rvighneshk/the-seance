"""The Ritual loop: pick a fixer, apply one patch, rebuild, compare failures, repeat.

Follows the design pseudo-code. Everything with a side effect is injected so the loop
runs against fakes in tests: the fixer registry, the build and classify callables, the
boot check, the clock, the cancellation check and the event emitter. The loop never
edits files itself (it only applies ``Patch`` objects through the workspace) and never
calls an LLM; ``llm-patch`` could only be reached if a fixer with that id is registered
*and* ``config.llm_enabled`` is true.

Rules enforced here
-------------------
* A fixer that returns no patch, raises, or returns a no-op (no file change and nothing
  new for the recipe) is added to ``tried`` and the registry is asked again; no attempt
  is consumed (R4.2).
* After a patch and rebuild: an unchanged failure fingerprint means the patch is
  reverted, the recipe goes back to what it was, and the pair stays in ``tried`` (R5.2);
  a changed fingerprint is progress (R5.3).
* A deterministic (fixer id, failure fingerprint) pair is never applied twice (R5.2, R5.4).
  ``llm-patch`` may try the same failure up to ``LLM_TRIES_PER_FAILURE`` times (R5.5); the
  fixer is told that its earlier patches for that failure were undone.
* The same patch is never applied twice for the same failure (R5.6).
* Stages are ordered: install < compile < smoke test (R6.1). A patch that moves the build
  back to an earlier stage is reverted even though the fingerprint changed (R6.3).
* When install and compile pass the smoke test runs (R6.2). A failed smoke test becomes the
  current failure and is offered to the fixers (R7.4); in v1 its cause is ``unknown`` with no
  hints, so only ``llm-patch`` can take it. A patch at the smoke stage is kept only if the
  build still passes and the smoke failure changed. If nothing fixes it the outcome is
  ``partial``, never ``failed``.
* A rebuild that ended without exit codes (the container died: Docker stopped, out of
  memory, killed) says nothing about the repo. Its patch is reverted and the Ritual stops
  with a reason starting with ``SANDBOX_ERROR_PREFIX`` (R11.4), so it is never recorded as
  progress or as the repo's verdict.
* The loop stops at ``max_attempts``, at ``total_budget_s``, on cancellation, or when no
  fixer is left (R3.2, R3.3).
* Every ``attempt.started`` is followed by ``build.result``: cancellation is only
  checked before an attempt starts (R10.2).
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ValidationError

from app.autopsy.build import BuildRecipe, BuildResult
from app.autopsy.events import BuildLog
from app.autopsy.models import Signal
from app.fixers.apply import ApplyResult, PatchRejected
from app.fixers.base import EnvChanges, FailureContext, Fixer, Patch
from app.fixers.registry import LLM_FIXER_ID, Registry
from app.ritual.models import (
    Attempt,
    AttemptBuildResult,
    AttemptStarted,
    BuildSummary,
    FailureSummary,
    FixerSelected,
    Outcome,
    PatchApplied,
    PatchNoop,
    ProgressChanged,
    RitualConfig,
    RitualFinished,
    RitualResult,
    RitualStarted,
    TriedPair,
)
from app.ritual.progress import fingerprint

Emit = Callable[[BaseModel], None]
BuildFn = Callable[[Path, BuildRecipe, int], BuildResult]
ClassifyFn = Callable[[BuildResult], FailureContext | None]


class WorkspaceLike(Protocol):
    """The part of ``Workspace`` the loop uses."""

    @property
    def path(self) -> Path: ...

    def would_change(self, patch: Patch) -> bool: ...

    def apply(self, patch: Patch, attempt: int) -> ApplyResult: ...

    def revert_last(self) -> None: ...


@dataclass(frozen=True)
class BootOutcome:
    """Result of the boot check. ``detail`` is the plain reason when ``ok`` is False."""

    ok: bool
    detail: str = ""
    kind: Literal["http", "exec"] | None = None  # None: no smoke test ran
    log: str = ""  # scrubbed log tail of a failed smoke test, for the fixers


BootFn = Callable[[Path, BuildRecipe, RitualConfig, Emit], BootOutcome]

EXEC_PASSED_REASON = "library smoke test (exec) passed"
LLM_TRIES_PER_FAILURE = 3  # R5.5: llm-patch attempts (including no-ops) per failure fingerprint
STAGE_INSTALL, STAGE_COMPILE, STAGE_SMOKE = 0, 1, 2
SANDBOX_ERROR_PREFIX = "sandbox error"


def sandbox_broke(result: BuildResult) -> bool:
    """The build ended without reaching its exit markers and did not time out."""
    return result.tool_error or (result.install_exit is None and not result.timed_out)
_BOOT_FAILED_LABEL: dict[str | None, str] = {
    "http": "http boot failed",
    "exec": "exec smoke failed",
    None: "boot failed",
}


def boot_not_implemented(
    workspace: Path, recipe: BuildRecipe, config: RitualConfig, emit: Emit
) -> BootOutcome:
    """Stage-2 placeholder: never claims a boot, so the Ritual ends as ``partial``."""
    return BootOutcome(ok=False, detail="boot check not implemented")


def _identity(line: str) -> str:
    return line


# ---------------------------------------------------------------------------
# Recipe helpers
# ---------------------------------------------------------------------------


def merge_recipe(recipe: BuildRecipe, env: EnvChanges) -> BuildRecipe:
    """Recipe plus the env changes, without duplicates and keeping order.

    Raises ``ValueError`` (pydantic ``ValidationError``) when the result is not a valid
    recipe, for example a pip flag outside the allowlist.
    """
    preinstall = list(recipe.pip_preinstall)
    for req in env.pip_preinstall:
        if req not in preinstall:
            preinstall.append(req)
    flags = list(recipe.pip_flags)
    for flag in env.pip_flags:
        if flag not in flags:
            flags.append(flag)
    return BuildRecipe(
        pip_preinstall=tuple(preinstall), pip_flags=tuple(flags), base_image=recipe.base_image
    )


def _first_evidence(failure: FailureContext) -> str | None:
    for signal in failure.signals:
        if signal.cause == failure.primary_cause and signal.evidence:
            return signal.evidence[0]
    for signal in failure.signals:
        if signal.evidence:
            return signal.evidence[0]
    return None


def _stage(result: BuildResult) -> int:
    """Which stage a build reached: install failed, compile failed, or both passed."""
    if result.install_exit != 0 or result.timed_out or result.tool_error:
        return STAGE_INSTALL
    if result.compile_exit not in (0, None):
        return STAGE_COMPILE
    return STAGE_SMOKE


def _boot_reason(outcome: BootOutcome) -> str:
    detail = outcome.detail or "app did not answer"
    return f"install and compile passed; {_BOOT_FAILED_LABEL[outcome.kind]}: {detail}"


def _boot_failure(outcome: BootOutcome, install_manifest: str | None) -> FailureContext:
    """A failed smoke test as a FailureContext. Cause ``unknown`` and no hints in v1 (R7.4)."""
    detail = outcome.detail or "app did not answer"
    label = _BOOT_FAILED_LABEL[outcome.kind]
    log = f"Smoke test failed after install and compile passed ({label}): {detail}\n{outcome.log}"
    return FailureContext(
        primary_cause="unknown",
        signals=(Signal(cause="unknown", evidence=[detail[:500]]),),
        log_text=log,
        install_manifest=install_manifest,
        failure_fingerprint=fingerprint("unknown", detail),
        fixer_hints=(),
    )


def _summary(failure: FailureContext) -> FailureSummary:
    return FailureSummary(
        primary_cause=failure.primary_cause,
        evidence=_first_evidence(failure),
        fingerprint=failure.failure_fingerprint,
    )


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------


def run_ritual(
    *,
    sha: str,
    failure: FailureContext,
    workspace: WorkspaceLike,
    config: RitualConfig,
    registry: Registry,
    build: BuildFn,
    classify: ClassifyFn,
    boot: BootFn = boot_not_implemented,
    clock: Callable[[], float] = time.monotonic,
    cancelled: Callable[[], bool] = lambda: False,
    emit: Emit = lambda _event: None,
    scrub: Callable[[str], str] = _identity,
) -> RitualResult:
    """Run the Ritual to a ``RitualResult`` and emit its events.

    ``failure`` is the classified failure of the Autopsy build (with its fingerprint).
    ``classify`` must return a ``FailureContext`` with ``failure_fingerprint`` set, or
    ``None`` when install and compile both succeeded. ``scrub`` is applied to every
    build log line before it is emitted. Cleanup of the workspace is the caller's job.
    """
    start = clock()
    deadline = start + config.total_budget_s
    recipe = BuildRecipe()
    tried: set[tuple[str, str]] = set()  # pairs the registry must not offer again
    tried_order: list[tuple[str, str]] = []  # every pair used, for the result and the reason
    llm_tries: dict[str, int] = {}  # failure fingerprint -> llm-patch tries
    applied: dict[tuple[str, str], int] = {}  # (patch fingerprint, failure fingerprint) -> attempt
    attempts: list[Attempt] = []
    current = failure
    stage: int | None = None  # stage of ``current``; None until the first rebuild
    last_boot: BootOutcome | None = None  # set while the current failure is a failed smoke test

    def mark_tried(pair: tuple[str, str]) -> None:
        if pair not in tried_order:
            tried_order.append(pair)
        if pair[0] == LLM_FIXER_ID:
            llm_tries[pair[1]] = llm_tries.get(pair[1], 0) + 1
            if llm_tries[pair[1]] < LLM_TRIES_PER_FAILURE:
                return
        tried.add(pair)

    def finish(
        outcome: Outcome,
        reason: str,
        final_failure: FailureSummary | None = None,
        smoke_kind: Literal["http", "exec"] | None = None,
    ) -> RitualResult:
        result = RitualResult(
            outcome=outcome,
            reason=reason,
            smoke_kind=smoke_kind,
            attempts=tuple(attempts),
            tried=tuple(TriedPair(fixer_id=f, failure_fingerprint=fp) for f, fp in tried_order),
            recipe=recipe,
            final_failure=final_failure,
            duration_s=max(0.0, clock() - start),
        )
        emit(RitualFinished(result=result))
        return result

    def stuck(outcome_reason: str) -> RitualResult:
        if last_boot is not None:  # install and compile pass; only the smoke test fails
            reason = _boot_reason(last_boot)
            if not outcome_reason.startswith("no fixer left"):
                reason += f"; stopped: {outcome_reason}"
            return finish(Outcome.PARTIAL, reason, _summary(current), last_boot.kind)
        return finish(Outcome.FAILED, outcome_reason, _summary(current))

    def revert(number: int, fixer_id: str, patch: Patch, summary: BuildSummary,
               previous: FailureContext, new_fp: str) -> None:
        workspace.revert_last()
        attempts.append(
            Attempt(number=number, fixer_id=fixer_id, patch_fingerprint=patch.fingerprint,
                    build=summary, progress=False)
        )
        emit(
            ProgressChanged(
                attempt=number,
                progress=False,
                previous_fingerprint=previous.failure_fingerprint,
                failure_fingerprint=new_fp,
                reverted=True,
            )
        )

    emit(RitualStarted(sha=sha, primary_cause=failure.primary_cause, config=config))

    while len(attempts) < config.max_attempts and clock() < deadline:
        # ---- choose a fixer whose patch changes something (no attempt used) ----
        patch: Patch | None = None
        fixer: Fixer | None = None
        new_recipe = recipe
        while patch is None:
            if cancelled():
                return stuck("cancelled")
            if clock() >= deadline:
                return stuck("budget exhausted")
            fixer = registry.next_fixer(current, tried, llm_enabled=config.llm_enabled).fixer
            if fixer is None or (fixer.id, current.failure_fingerprint) in tried:
                ids = list(dict.fromkeys(f for f, _ in tried_order))
                listing = ", ".join(ids) if ids else "none"
                return stuck(f"no fixer left (tried: {listing})")
            pair = (fixer.id, current.failure_fingerprint)
            emit(FixerSelected(fixer_id=fixer.id, failure_fingerprint=current.failure_fingerprint))

            planned: Patch | None
            noop_reason: str | None = None
            detail: str | None = None
            try:
                planned = fixer.plan(workspace.path, current)
            except Exception as exc:  # noqa: BLE001 - a broken fixer must not stop the Ritual
                planned, noop_reason, detail = None, "no-patch", f"fixer error: {type(exc).__name__}"
            if planned is None and noop_reason is None:
                noop_reason = "no-patch"
            if planned is not None:
                try:
                    changes_files = workspace.would_change(planned)
                    new_recipe = merge_recipe(recipe, planned.env)
                    earlier = applied.get((planned.fingerprint, current.failure_fingerprint))
                    if earlier is not None:
                        noop_reason = "no-change"
                        detail = f"same patch as attempt {earlier} for this failure"
                    elif not changes_files and new_recipe == recipe:
                        noop_reason = "no-change"
                except PatchRejected as exc:
                    noop_reason, detail = "rejected", exc.reason
                except ValidationError as exc:
                    noop_reason, detail = "rejected", f"invalid environment change: {exc.error_count()} error(s)"
            if noop_reason is None and planned is not None:
                # Apply inside the selection loop so a late rejection is still a no-op.
                try:
                    workspace.apply(planned, len(attempts) + 1)
                except PatchRejected as exc:
                    noop_reason, detail = "rejected", exc.reason
            if noop_reason is not None:
                mark_tried(pair)
                emit(
                    PatchNoop(
                        fixer_id=fixer.id,
                        failure_fingerprint=current.failure_fingerprint,
                        reason=noop_reason,  # type: ignore[arg-type]
                        detail=detail,
                    )
                )
                continue
            patch = planned

        assert fixer is not None and patch is not None
        number = len(attempts) + 1
        previous = current
        recipe_before = recipe
        recipe = new_recipe
        mark_tried((fixer.id, previous.failure_fingerprint))
        applied[(patch.fingerprint, previous.failure_fingerprint)] = number

        # ---- the attempt: started -> applied -> rebuilt -> build.result ----
        emit(AttemptStarted(attempt=number, fixer_id=fixer.id))
        emit(
            PatchApplied(
                attempt=number,
                fixer_id=fixer.id,
                description=patch.description,
                evidence=patch.evidence,
                patch_fingerprint=patch.fingerprint,
                files=tuple(dict.fromkeys(e.path for e in patch.file_edits)),
                pip_preinstall=patch.env.pip_preinstall,
                pip_flags=patch.env.pip_flags,
            )
        )
        remaining = deadline - clock()
        timeout = max(1, min(config.build_timeout_s, math.ceil(remaining)))
        build_start = clock()
        result = build(workspace.path, recipe, timeout)
        build_duration = max(0.0, clock() - build_start)
        for line in result.output.splitlines():
            if line.strip():
                emit(BuildLog(line=scrub(line)))
        new_failure = classify(result)
        emit(
            AttemptBuildResult(
                attempt=number,
                install_exit=result.install_exit,
                compile_exit=result.compile_exit,
                timed_out=result.timed_out,
                duration_s=build_duration,
                primary_cause=None if new_failure is None else new_failure.primary_cause,
                failure_fingerprint=None if new_failure is None else new_failure.failure_fingerprint,
            )
        )
        summary = BuildSummary(
            install_exit=result.install_exit,
            compile_exit=result.compile_exit,
            timed_out=result.timed_out,
            duration_s=build_duration,
        )

        if sandbox_broke(result):  # R11.4: infrastructure failure, not a verdict
            recipe = recipe_before
            revert(number, fixer.id, patch, summary, previous, previous.failure_fingerprint)
            return stuck(
                f"{SANDBOX_ERROR_PREFIX} in attempt {number}: the build ended without exit codes "
                "(the container stopped: Docker restarted, ran out of memory, or was killed). "
                "This is not a result for the repository; re-run when Docker is healthy"
            )

        if new_failure is None:  # install and compile pass: smoke-test stage
            outcome = boot(workspace.path, recipe, config, emit)
            if outcome.ok:
                attempts.append(
                    Attempt(number=number, fixer_id=fixer.id, patch_fingerprint=patch.fingerprint,
                            build=summary, progress=True)
                )  # fmt: skip
                reason = EXEC_PASSED_REASON if outcome.kind == "exec" else "booted"
                return finish(Outcome.SUCCEEDED, reason, smoke_kind=outcome.kind)
            if outcome.kind is None:  # no smoke test ran (not configured): nothing to fix
                attempts.append(
                    Attempt(number=number, fixer_id=fixer.id, patch_fingerprint=patch.fingerprint,
                            build=summary, progress=True)
                )  # fmt: skip
                detail_text = outcome.detail or "app did not answer"
                return finish(
                    Outcome.PARTIAL,
                    _boot_reason(outcome),
                    FailureSummary(primary_cause="unknown", evidence=detail_text,
                                   fingerprint=fingerprint("unknown", detail_text)),
                )  # fmt: skip
            boot_failure = _boot_failure(outcome, previous.install_manifest)
            if last_boot is not None and boot_failure.failure_fingerprint == previous.failure_fingerprint:
                recipe = recipe_before  # smoke test fails the same way: not progress
                revert(number, fixer.id, patch, summary, previous, boot_failure.failure_fingerprint)
                continue
            attempts.append(
                Attempt(number=number, fixer_id=fixer.id, patch_fingerprint=patch.fingerprint,
                        build=summary, progress=True)
            )  # fmt: skip
            emit(
                ProgressChanged(
                    attempt=number,
                    progress=True,
                    previous_fingerprint=previous.failure_fingerprint,
                    failure_fingerprint=boot_failure.failure_fingerprint,
                )
            )
            current, stage, last_boot = boot_failure, STAGE_SMOKE, outcome
            continue

        new_stage = _stage(result)
        if stage is not None and new_stage < stage:  # R6.3: back to an earlier stage
            recipe = recipe_before
            revert(number, fixer.id, patch, summary, previous, new_failure.failure_fingerprint)
            continue

        if new_failure.failure_fingerprint == previous.failure_fingerprint:
            recipe = recipe_before
            revert(number, fixer.id, patch, summary, previous, new_failure.failure_fingerprint)
        else:
            attempts.append(
                Attempt(number=number, fixer_id=fixer.id, patch_fingerprint=patch.fingerprint,
                        build=summary, progress=True)
            )  # fmt: skip
            emit(
                ProgressChanged(
                    attempt=number,
                    progress=True,
                    previous_fingerprint=previous.failure_fingerprint,
                    failure_fingerprint=new_failure.failure_fingerprint,
                )
            )
            current, stage = new_failure, new_stage

    if len(attempts) >= config.max_attempts:
        return stuck("max attempts reached")
    return stuck("budget exhausted")
