"""Typed event models streamed during an autopsy run.

Events are emitted in the order the pipeline progresses:
  autopsy.started
  clone.progress  (0-N times)
  clone.done
  scan.done
  build.started
  build.log       (0-N times, one per log line)
  build.done
  classify.done
  report.ready    → carries the full AutopsyReport
  autopsy.complete (alias: same payload as report.ready, kept for API compat)

On any unrecoverable failure:
  autopsy.failed

All payloads are JSON-serialisable.  The ``type`` field acts as a discriminator so
consumers can dispatch with a single ``match``/``if`` on ``event.type``.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import AutopsyReport, Grade, Signal


# ---------------------------------------------------------------------------
# Individual event models
# ---------------------------------------------------------------------------


class AutopsyStarted(BaseModel):
    """Emitted immediately after a valid URL is accepted."""

    model_config = ConfigDict(frozen=True)

    type: Literal["autopsy.started"] = "autopsy.started"
    repo_url: str


class CloneProgress(BaseModel):
    """Incremental progress messages from the git clone."""

    model_config = ConfigDict(frozen=True)

    type: Literal["clone.progress"] = "clone.progress"
    message: str


class CloneDone(BaseModel):
    """Emitted once the shallow clone succeeds and the SHA is recorded."""

    model_config = ConfigDict(frozen=True)

    type: Literal["clone.done"] = "clone.done"
    sha: str = Field(min_length=40, max_length=40, pattern=r"^[0-9a-f]{40}$")
    last_commit_iso: str = Field(
        description="ISO-8601 UTC timestamp of the pinned commit."
    )
    days_dead: int = Field(ge=0)
    license_file: bool
    license_spdx: str | None = None


class ScanDone(BaseModel):
    """Emitted after the static scan completes (no code executed)."""

    model_config = ConfigDict(frozen=True)

    type: Literal["scan.done"] = "scan.done"
    py_files: int = Field(ge=0)
    frameworks: list[str]
    entrypoints: list[str]
    manifests: list[str]
    py2_total_hits: int = Field(ge=0)


class BuildStarted(BaseModel):
    """Emitted just before the sandbox container is launched."""

    model_config = ConfigDict(frozen=True)

    type: Literal["build.started"] = "build.started"
    install_manifest: str | None = None


class BuildLog(BaseModel):
    """One line of streaming build output (scrubbed)."""

    model_config = ConfigDict(frozen=True)

    type: Literal["build.log"] = "build.log"
    line: str


class BuildDone(BaseModel):
    """Emitted when the sandbox exits (or is killed on timeout)."""

    model_config = ConfigDict(frozen=True)

    type: Literal["build.done"] = "build.done"
    install_exit: int | None = None
    compile_exit: int | None = None
    timed_out: bool = False
    duration_s: float = Field(ge=0)


class ClassifyDone(BaseModel):
    """Emitted after the rule-table classification step."""

    model_config = ConfigDict(frozen=True)

    type: Literal["classify.done"] = "classify.done"
    primary_cause: str
    grade: Grade
    signals: list[Signal]
    fixer_hints: list[str]


class ReportReady(BaseModel):
    """Emitted with the complete AutopsyReport before the stream closes."""

    model_config = ConfigDict(frozen=True)

    type: Literal["report.ready"] = "report.ready"
    report: AutopsyReport


class AutopsyComplete(BaseModel):
    """Alias for report.ready kept for backwards API compatibility."""

    model_config = ConfigDict(frozen=True)

    type: Literal["autopsy.complete"] = "autopsy.complete"
    report: AutopsyReport


class AutopsyFailed(BaseModel):
    """Emitted on any unrecoverable error; always the last event in the stream."""

    model_config = ConfigDict(frozen=True)

    type: Literal["autopsy.failed"] = "autopsy.failed"
    reason: str
    detail: str | None = None  # optional technical context, scrubbed


# ---------------------------------------------------------------------------
# Discriminated union — use Annotated + Field(discriminator=…) for fast dispatch
# ---------------------------------------------------------------------------

AutopsyEvent = Annotated[
    AutopsyStarted
    | CloneProgress
    | CloneDone
    | ScanDone
    | BuildStarted
    | BuildLog
    | BuildDone
    | ClassifyDone
    | ReportReady
    | AutopsyComplete
    | AutopsyFailed,
    Field(discriminator="type"),
]

# Convenience tuple for isinstance checks in tests
ALL_EVENT_TYPES = (
    AutopsyStarted,
    CloneProgress,
    CloneDone,
    ScanDone,
    BuildStarted,
    BuildLog,
    BuildDone,
    ClassifyDone,
    ReportReady,
    AutopsyComplete,
    AutopsyFailed,
)
