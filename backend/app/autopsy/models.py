"""Pydantic v2 data models for the autopsy pipeline.

All models are immutable after construction (``model_config = frozen``).
``AutopsyReport`` is the top-level output; it validates against the JSON schema
published at ``docs/schemas/autopsy_report.json``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class Grade(str, Enum):
    """How automatable a fix is — drives the resurrectability score base value."""

    GOOD = "GOOD"  # straightforward; deterministic fixer likely exists
    OK = "OK"  # moderate effort; may need an LLM patch
    HARD = "HARD"  # native / binary dependencies; manual work probable
    SKIP = "SKIP"  # not worth attempting (timeout, no manifest)


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class Signal(BaseModel):
    """One matched cause with the scrubbed log lines that triggered it."""

    model_config = ConfigDict(frozen=True)

    cause: str = Field(
        description="Machine-readable cause identifier, e.g. 'python2-syntax'."
    )
    evidence: list[str] = Field(
        default_factory=list,
        description="Scrubbed log lines that matched this cause (at most 5). "
                    "Truncated to 5 items automatically.",
    )

    @field_validator("cause")
    @classmethod
    def cause_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("cause must not be blank")
        return v

    @field_validator("evidence")
    @classmethod
    def evidence_at_most_five(cls, v: list[str]) -> list[str]:
        return v[:5]


class Py2Markers(BaseModel):
    """Counts of Python-2-only constructs found during static scan."""

    model_config = ConfigDict(frozen=True)

    print_statement: int = Field(default=0, ge=0)
    except_comma: int = Field(default=0, ge=0)   # ``except E, e:``
    raise_comma: int = Field(default=0, ge=0)    # ``raise E, "msg"``
    octal_literal: int = Field(default=0, ge=0)  # ``0755``
    py2_imports: int = Field(default=0, ge=0)    # urllib2, urlparse, etc.
    py_files: int = Field(default=0, ge=0)        # total .py files scanned

    @property
    def total_hits(self) -> int:
        """Sum of all Python-2 construct occurrences."""
        return (
            self.print_statement
            + self.except_comma
            + self.raise_comma
            + self.octal_literal
            + self.py2_imports
        )


class Limits(BaseModel):
    """Resource limits applied to the sandbox container."""

    model_config = ConfigDict(frozen=True)

    cpu_count: float = Field(
        default=1.0,
        gt=0,
        le=4,
        description="Number of CPUs available to the container.",
    )
    memory_mb: int = Field(
        default=512,
        gt=0,
        le=4096,
        description="Memory cap in megabytes.",
    )
    pids_limit: int = Field(
        default=64,
        gt=0,
        le=512,
        description="Maximum number of processes/threads inside the container.",
    )
    timeout_s: int = Field(
        default=120,
        gt=0,
        le=600,
        description="Wall-clock timeout in seconds before the container is killed.",
    )


class RunResult(BaseModel):
    """Raw output from a single sandbox run."""

    model_config = ConfigDict(frozen=True)

    stdout: str = Field(description="Combined stdout+stderr, UTF-8 with replacements.")
    stderr: str = Field(
        default="",
        description="Kept separate only when the runner captures it independently.",
    )
    exit_code: int | None = Field(
        description="Container exit code, or None when the run timed out."
    )
    timed_out: bool = Field(description="True when the wall-clock limit was exceeded.")
    duration_s: float = Field(ge=0, description="Elapsed wall time in seconds.")

    @model_validator(mode="after")
    def exit_code_absent_on_timeout(self) -> "RunResult":
        if self.timed_out and self.exit_code is not None:
            raise ValueError("exit_code must be None when timed_out is True")
        return self


# ---------------------------------------------------------------------------
# Top-level report
# ---------------------------------------------------------------------------


class AutopsyReport(BaseModel):
    """Complete autopsy result for one repository.

    Serialises to JSON and validates against ``docs/schemas/autopsy_report.json``.
    """

    model_config = ConfigDict(frozen=True)

    # --- provenance ---
    repo_url: str = Field(description="HTTPS GitHub URL that was examined.")
    sha: str = Field(
        min_length=40,
        max_length=40,
        pattern=r"^[0-9a-f]{40}$",
        description="Full 40-hex-character commit SHA.",
    )
    last_commit: datetime = Field(
        description="Timestamp of the pinned commit (UTC)."
    )
    days_dead: int = Field(
        ge=0,
        description="Days since last_commit, relative to the run date.",
    )

    # --- licensing ---
    license_file: bool = Field(
        description="True when a LICENSE / COPYING file was found."
    )
    license_spdx: str | None = Field(
        default=None,
        description="SPDX identifier if detected, e.g. 'MIT', 'Apache-2.0'.",
    )

    # --- manifest ---
    manifests: list[str] = Field(
        default_factory=list,
        description="All installable manifest filenames found.",
    )
    install_manifest: str | None = Field(
        default=None,
        description="The manifest the install step actually used.",
    )

    # --- structure ---
    frameworks: list[str] = Field(
        default_factory=list,
        description="Detected web frameworks (Flask, Django, …).",
    )
    entrypoints: list[str] = Field(
        default_factory=list,
        description="Runnable entry-point filenames found.",
    )
    runnable: bool = Field(
        description="True when both frameworks and entrypoints are non-empty.",
    )

    # --- static analysis ---
    py2_markers: Py2Markers = Field(
        default_factory=Py2Markers,
        description="Python-2 construct counts from the static scan.",
    )

    # --- build results ---
    install_exit: int | None = Field(
        default=None,
        description="Exit code of the install stage, None if not reached.",
    )
    compile_exit: int | None = Field(
        default=None,
        description="Exit code of the compile stage, None if not reached.",
    )
    syntax_errors: int = Field(
        default=0,
        ge=0,
        description="Number of files that failed to byte-compile.",
    )

    # --- classification ---
    primary_cause: str = Field(
        description="Primary cause identifier, e.g. 'python2-syntax'.",
    )
    signals: list[Signal] = Field(
        default_factory=list,
        description="All matched causes with evidence.",
    )
    grade: Grade = Field(description="Automation difficulty grade.")
    fixer_hints: list[str] = Field(
        default_factory=list,
        description="Fixer identifiers suggested for the Ritual stage.",
    )

    # --- outcome ---
    alive: bool = Field(
        description="True when the repo installs and compiles without errors.",
    )

    # --- score ---
    score: int = Field(
        ge=0,
        le=100,
        description="Resurrectability estimate 0–100.",
    )
    score_explanation: str = Field(
        description="One-line breakdown of score adjustments.",
    )

    # --- logs ---
    log_tail: str = Field(
        description="Last ≤8 000 characters of the scrubbed build log.",
    )

    # --- cross-field validators ---

    @field_validator("last_commit", mode="before")
    @classmethod
    def ensure_utc(cls, v: object) -> datetime:
        if isinstance(v, datetime):
            if v.tzinfo is None:
                return v.replace(tzinfo=timezone.utc)
        return v  # type: ignore[return-value]

    @model_validator(mode="after")
    def runnable_consistent(self) -> "AutopsyReport":
        expected = bool(self.frameworks) and bool(self.entrypoints)
        if self.runnable != expected:
            raise ValueError(
                f"runnable={self.runnable!r} but frameworks={self.frameworks!r} "
                f"and entrypoints={self.entrypoints!r}"
            )
        return self

    @model_validator(mode="after")
    def install_manifest_in_manifests(self) -> "AutopsyReport":
        if self.install_manifest is not None and self.install_manifest not in self.manifests:
            raise ValueError(
                f"install_manifest={self.install_manifest!r} not in manifests={self.manifests!r}"
            )
        return self

    @model_validator(mode="after")
    def primary_cause_in_signals(self) -> "AutopsyReport":
        """primary_cause must correspond to the first signal (or signals is empty for 'alive')."""
        if self.alive:
            return self
        if self.signals and self.signals[0].cause != self.primary_cause:
            raise ValueError(
                f"primary_cause={self.primary_cause!r} does not match "
                f"first signal cause={self.signals[0].cause!r}"
            )
        return self
