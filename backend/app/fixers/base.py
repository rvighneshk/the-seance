"""Core data models and Fixer protocol for the fixers subsystem.

Models
------
FileEdit      - one file operation: replace_text, delete_lines, write_file, delete_file
EnvChanges    - pip-level environment changes (preinstall packages, pip flags)
Patch         - a named, fingerprinted bundle of edits + env changes produced by one fixer
FailureContext - everything the fixer needs to decide and plan (uses Signal from autopsy)

Fixer Protocol
--------------
Every fixer implements:
  id: str                                              - stable identifier
  matches(failure: FailureContext) -> bool             - quick eligibility check
  plan(workspace: Path, failure: FailureContext)
      -> Patch | None                                  - deterministic, side-effect free

Fingerprint
-----------
``patch_fingerprint(file_edits, env)`` returns a hex sha256 of the canonical JSON
of both arguments. Keys are sorted at every level so field order never affects the
result; re-constructing the same edits always produces the same fingerprint.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.autopsy.models import Signal


# ---------------------------------------------------------------------------
# FileEdit
# ---------------------------------------------------------------------------


class FileEdit(BaseModel):
    """One file operation inside a Patch.

    Validation rules (R3 from requirements):
    - ``replace_text``: ``old`` and ``new`` required; ``count`` >= 1.
    - ``delete_lines``:  ``start`` and ``end`` required, both >= 1, start <= end.
    - ``write_file``:    ``content`` required.
    - ``delete_file``:   no extra fields required (old/new/content/start/end must be absent).
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["replace_text", "delete_lines", "write_file", "delete_file"]
    path: str = Field(description="Path relative to the workspace root.")

    # replace_text
    old: str | None = Field(default=None, description="Exact text to find (replace_text).")
    new: str | None = Field(default=None, description="Replacement text (replace_text).")
    count: int = Field(
        default=1,
        description="Number of occurrences to replace; must be >= 1 (replace_text).",
    )

    # delete_lines
    start: int | None = Field(default=None, description="First line to delete, 1-based inclusive.")
    end: int | None = Field(default=None, description="Last line to delete, 1-based inclusive.")

    # write_file
    content: str | None = Field(default=None, description="Full file content (write_file).")

    @model_validator(mode="after")
    def _validate_kind_fields(self) -> "FileEdit":
        kind = self.kind

        if kind == "replace_text":
            if self.old is None:
                raise ValueError("replace_text requires 'old'")
            if self.new is None:
                raise ValueError("replace_text requires 'new'")
            if self.count < 1:
                raise ValueError("replace_text 'count' must be >= 1")

        elif kind == "delete_lines":
            if self.start is None:
                raise ValueError("delete_lines requires 'start'")
            if self.end is None:
                raise ValueError("delete_lines requires 'end'")
            if self.start < 1:
                raise ValueError("delete_lines 'start' must be >= 1")
            if self.end < 1:
                raise ValueError("delete_lines 'end' must be >= 1")
            if self.start > self.end:
                raise ValueError(
                    f"delete_lines 'start' ({self.start}) must be <= 'end' ({self.end})"
                )

        elif kind == "write_file":
            if self.content is None:
                raise ValueError("write_file requires 'content'")

        # delete_file: no extra fields required

        return self


# ---------------------------------------------------------------------------
# Strict requirement string (R4.2)
# ---------------------------------------------------------------------------

_SPEC = r"(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9][A-Za-z0-9.*+!_-]*"
STRICT_REQUIREMENT_RE = re.compile(
    rf"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?(?:\s*{_SPEC}(?:\s*,\s*{_SPEC})*)?"
)


def is_strict_requirement(text: str) -> bool:
    """True if *text* is a plain name with optional version specifiers (no URLs, extras, markers)."""
    return STRICT_REQUIREMENT_RE.fullmatch(text) is not None

# ---------------------------------------------------------------------------
# EnvChanges
# ---------------------------------------------------------------------------


class EnvChanges(BaseModel):
    """Pip-level environment modifications a fixer may request.

    Both fields use tuples so the model is hashable and frozen.
    """

    model_config = ConfigDict(frozen=True)

    pip_preinstall: tuple[str, ...] = Field(
        default=(),
        description="Requirement strings to install before the main install step.",
    )
    pip_flags: tuple[str, ...] = Field(
        default=(),
        description="Extra pip flags from the allowlist.",
    )


# ---------------------------------------------------------------------------
# Fingerprint helper
# ---------------------------------------------------------------------------


def _edit_to_dict(edit: FileEdit) -> dict:
    """Convert a FileEdit to a plain dict with sorted keys for canonical JSON."""
    return {k: v for k, v in sorted(edit.model_dump().items()) if v is not None}


def patch_fingerprint(
    file_edits: tuple[FileEdit, ...],
    env: EnvChanges,
) -> str:
    """Return a stable hex sha256 fingerprint of a set of edits and env changes.

    Key ordering is normalised so the same logical content always hashes
    identically, regardless of field declaration order or construction order.
    """
    canonical = {
        "edits": [_edit_to_dict(e) for e in file_edits],
        "env": {
            "pip_flags": sorted(env.pip_flags),
            "pip_preinstall": sorted(env.pip_preinstall),
        },
    }
    serialised = json.dumps(canonical, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serialised.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Patch
# ---------------------------------------------------------------------------


class Patch(BaseModel):
    """An immutable, named, fingerprinted bundle of changes from one fixer.

    ``fingerprint`` is computed automatically from ``file_edits`` and ``env``
    if not supplied; it is validated when supplied to ensure consistency.
    """

    model_config = ConfigDict(frozen=True)

    fixer_id: str = Field(description="The id of the fixer that produced this patch.")
    description: str = Field(description="Human-readable summary of what the patch does.")
    evidence: str = Field(description="The scrubbed log line that justified this patch.")
    file_edits: tuple[FileEdit, ...] = Field(default=(), description="Ordered file operations.")
    env: EnvChanges = Field(default_factory=EnvChanges)
    fingerprint: str = Field(
        default="",
        description="sha256 of canonical JSON of file_edits + env (auto-computed).",
    )

    @model_validator(mode="after")
    def _ensure_fingerprint(self) -> "Patch":
        computed = patch_fingerprint(self.file_edits, self.env)
        if not self.fingerprint:
            # Pydantic frozen models don't allow attribute assignment after init,
            # but model_validator(mode="after") runs before the object is frozen.
            object.__setattr__(self, "fingerprint", computed)
        elif self.fingerprint != computed:
            raise ValueError(
                f"Supplied fingerprint {self.fingerprint!r} does not match "
                f"computed fingerprint {computed!r}"
            )
        return self


# ---------------------------------------------------------------------------
# FailureContext
# ---------------------------------------------------------------------------


class FailureContext(BaseModel):
    """Everything a fixer needs to decide and plan.

    ``signals`` uses the same ``Signal`` model as the autopsy module so the
    fixer layer does not duplicate cause/evidence modelling.
    ``failure_fingerprint`` is set by the Ritual loop to track (fixer, failure)
    pairs that have already been tried.
    """

    model_config = ConfigDict(frozen=True)

    primary_cause: str = Field(description="Primary cause identifier from the classifier.")
    signals: tuple[Signal, ...] = Field(
        default=(),
        description="All matched signals with evidence.",
    )
    log_text: str = Field(description="Scrubbed log text (last ~8 000 characters).")
    install_manifest: str | None = Field(
        default=None,
        description="Filename of the manifest that was installed.",
    )
    failure_fingerprint: str = Field(
        description="Fingerprint assigned by the Ritual loop to identify this failure."
    )
    fixer_hints: tuple[str, ...] = Field(
        default=(),
        description="Ordered hint names from the classification; resolved by the registry.",
    )


# ---------------------------------------------------------------------------
# Fixer protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class Fixer(Protocol):
    """Protocol that every concrete fixer must satisfy.

    ``id`` is a stable string identifier that also acts as the registry key.
    ``matches`` is a quick eligibility check and must not perform I/O.
    ``plan`` is deterministic and side-effect free: it must not modify files,
    execute repository code, or use the network (except through an injected
    PyPI client).  It returns None when the fixer has no applicable change.
    """

    @property
    def id(self) -> str:  # noqa: A003
        """Stable identifier, e.g. 'replace-vcs-dep'."""
        ...

    def matches(self, failure: FailureContext) -> bool:
        """Return True if this fixer is a candidate for the given failure."""
        ...

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        """Produce a Patch, or return None if there is nothing to change."""
        ...
