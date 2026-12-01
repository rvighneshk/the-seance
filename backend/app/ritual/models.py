"""Data models and typed events for the Ritual (fix-and-rebuild loop).

Config, outcome and result models are frozen Pydantic v2 models. Events carry a ``type``
discriminator (see ``RitualEvent``) and are JSON-serializable. ``build.log`` is reused
from the autopsy events (same ``line`` payload; consumers attribute it to the latest
``attempt.started``).

Event order for one attempt::

    fixer.selected -> attempt.started -> patch.applied -> build.log* -> build.result
    -> progress.changed        (or boot.started -> boot.result when install+compile pass)

``patch.noop`` may appear any number of times before ``fixer.selected`` of the next
attempt; it never consumes an attempt. LLM events never carry prompt or response text,
only sizes and counts (Requirement R10.1).
"""
from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from app.autopsy.build import BuildRecipe
from app.autopsy.events import BuildLog

SHA256_PATTERN = r"^[0-9a-f]{64}$"
MANIFEST_OVERRIDE_KEY = "ritual"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class RitualConfig(BaseModel):
    """Loop limits. Defaults are overridable per tomb (see ``config_from_manifest_entry``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_attempts: StrictInt = Field(default=6, gt=0, description="Maximum fixer attempts.")
    build_timeout_s: StrictInt = Field(default=240, gt=0, description="Per-build timeout.")
    total_budget_s: StrictInt = Field(default=600, gt=0, description="Wall-clock budget for the Ritual.")
    boot_timeout_s: StrictInt = Field(default=60, gt=0, description="Time allowed for the app to answer.")
    llm_enabled: StrictBool = Field(default=False, description="Offer the LLM fixer as a last resort.")


def config_from_manifest_entry(
    entry: Mapping[str, Any],
    base: RitualConfig | None = None,
    *,
    hosted: bool = False,
) -> RitualConfig:
    """Merge the optional ``"ritual"`` object of a tomb's manifest entry into *base*.

    Only the five config fields are accepted; unknown keys or invalid values raise
    ``ValueError`` (pydantic's ``ValidationError``). In hosted mode the LLM stays off
    whatever the manifest says (R1.4).
    """
    base = base or RitualConfig()
    overrides = entry.get(MANIFEST_OVERRIDE_KEY)
    if overrides is None:
        merged = base
    elif isinstance(overrides, Mapping):
        merged = RitualConfig.model_validate({**base.model_dump(), **overrides})
    else:
        raise ValueError(f"manifest {MANIFEST_OVERRIDE_KEY!r} override must be an object")
    if hosted and merged.llm_enabled:
        merged = merged.model_copy(update={"llm_enabled": False})
    return merged


# ---------------------------------------------------------------------------
# Outcome, attempts, result
# ---------------------------------------------------------------------------


class Outcome(str, Enum):
    """How a Ritual ended."""

    SUCCEEDED = "succeeded"  # install, compile and boot passed
    PARTIAL = "partial"  # install and compile passed, boot did not
    FAILED = "failed"  # budget exhausted, cancelled, or no fixer could proceed


class BuildSummary(BaseModel):
    """What one rebuild did, without the log."""

    model_config = ConfigDict(frozen=True)

    install_exit: int | None = None
    compile_exit: int | None = None
    timed_out: bool = False
    duration_s: float = Field(default=0.0, ge=0)


class FailureSummary(BaseModel):
    """The failure the Ritual ended on (or last saw)."""

    model_config = ConfigDict(frozen=True)

    primary_cause: str
    evidence: str | None = Field(default=None, description="First scrubbed evidence line.")
    fingerprint: str


class TriedPair(BaseModel):
    """A (fixer, failure fingerprint) pair that must not be tried again."""

    model_config = ConfigDict(frozen=True)

    fixer_id: str
    failure_fingerprint: str


class Attempt(BaseModel):
    """One applied patch and what the rebuild showed."""

    model_config = ConfigDict(frozen=True)

    number: int = Field(ge=1)
    fixer_id: str = Field(min_length=1)
    patch_fingerprint: str = Field(pattern=SHA256_PATTERN)
    build: BuildSummary
    progress: bool = Field(description="True when the failure fingerprint changed (or the build passed).")


class RitualResult(BaseModel):
    """Final record of a Ritual, honest about what stopped it."""

    model_config = ConfigDict(frozen=True)

    outcome: Outcome
    reason: str = Field(
        description="Plain-text reason, for example 'booted', 'library smoke test (exec) passed' "
        "or 'no fixer left'."
    )
    smoke_kind: Literal["http", "exec"] | None = Field(
        default=None,
        description="Kind of the boot-stage smoke test that ran; null when it did not run or is not configured.",
    )
    attempts: tuple[Attempt, ...] = ()
    tried: tuple[TriedPair, ...] = ()
    recipe: BuildRecipe = Field(default_factory=BuildRecipe)
    final_failure: FailureSummary | None = None
    duration_s: float = Field(ge=0)

    @model_validator(mode="after")
    def _attempts_numbered_in_order(self) -> RitualResult:
        for expected, attempt in enumerate(self.attempts, start=1):
            if attempt.number != expected:
                raise ValueError("attempts must be numbered 1..n in order")
        return self


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True)


class RitualStarted(_Event):
    type: Literal["ritual.started"] = "ritual.started"
    sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    primary_cause: str
    config: RitualConfig


class AttemptStarted(_Event):
    type: Literal["attempt.started"] = "attempt.started"
    attempt: int = Field(ge=1)
    fixer_id: str


class FixerSelected(_Event):
    type: Literal["fixer.selected"] = "fixer.selected"
    fixer_id: str
    failure_fingerprint: str


class PatchApplied(_Event):
    type: Literal["patch.applied"] = "patch.applied"
    attempt: int = Field(ge=1)
    fixer_id: str
    description: str
    evidence: str
    patch_fingerprint: str = Field(pattern=SHA256_PATTERN)
    files: tuple[str, ...] = ()
    pip_preinstall: tuple[str, ...] = ()
    pip_flags: tuple[str, ...] = ()


class PatchNoop(_Event):
    type: Literal["patch.noop"] = "patch.noop"
    fixer_id: str
    failure_fingerprint: str
    reason: Literal["no-patch", "no-change", "rejected"]
    detail: str | None = None


class AttemptBuildResult(_Event):
    """``build.result``: the rebuild after an attempt, with the new classification."""

    type: Literal["build.result"] = "build.result"
    attempt: int = Field(ge=1)
    install_exit: int | None = None
    compile_exit: int | None = None
    timed_out: bool = False
    duration_s: float = Field(ge=0)
    primary_cause: str | None = Field(default=None, description="None when install and compile passed.")
    failure_fingerprint: str | None = None


class ProgressChanged(_Event):
    type: Literal["progress.changed"] = "progress.changed"
    attempt: int = Field(ge=1)
    progress: bool
    previous_fingerprint: str
    failure_fingerprint: str
    reverted: bool = Field(default=False, description="True when an ineffective patch was reverted.")


class LLMRequested(_Event):
    """Sizes only; the prompt text is never part of an event."""

    type: Literal["llm.requested"] = "llm.requested"
    call: int = Field(ge=1, description="1-based call number within this Ritual.")
    input_chars: int = Field(ge=0)


class LLMCompleted(_Event):
    """Sizes and status only; the response text is never part of an event."""

    type: Literal["llm.completed"] = "llm.completed"
    call: int = Field(ge=1)
    ok: bool
    output_chars: int = Field(default=0, ge=0)
    edits: int = Field(default=0, ge=0)
    error: str | None = Field(default=None, description="Short scrubbed error class/message, if any.")


class BootStarted(_Event):
    type: Literal["boot.started"] = "boot.started"
    kind: Literal["http", "exec"] = "http"
    command: str
    url_path: str
    boot_timeout_s: int = Field(gt=0)


class BootResult(_Event):
    type: Literal["boot.result"] = "boot.result"
    kind: Literal["http", "exec"] = "http"
    ok: bool
    http_status: int | None = None
    timed_out: bool = False
    duration_s: float = Field(ge=0)
    log_tail: tuple[str, ...] = Field(default=(), max_length=80)


class RitualFinished(_Event):
    type: Literal["ritual.finished"] = "ritual.finished"
    result: RitualResult


RitualEvent = Annotated[
    RitualStarted
    | AttemptStarted
    | FixerSelected
    | PatchApplied
    | PatchNoop
    | BuildLog
    | AttemptBuildResult
    | ProgressChanged
    | LLMRequested
    | LLMCompleted
    | BootStarted
    | BootResult
    | RitualFinished,
    Field(discriminator="type"),
]

ALL_EVENT_TYPES = (
    RitualStarted,
    AttemptStarted,
    FixerSelected,
    PatchApplied,
    PatchNoop,
    BuildLog,
    AttemptBuildResult,
    ProgressChanged,
    LLMRequested,
    LLMCompleted,
    BootStarted,
    BootResult,
    RitualFinished,
)
