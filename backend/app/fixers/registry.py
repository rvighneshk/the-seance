"""Fixer registry: hint alias table, selection order, tried-set handling.

Autopsy rules emit hint names (``FailureContext.fixer_hints``, in priority order).
The registry maps each hint to a fixer id through ``HINT_ALIASES``, skips hints that
cannot be resolved (reporting why), and returns the first fixer that

* matches the failure, and
* whose ``(fixer_id, failure_fingerprint)`` pair is not in the ``tried`` set.

``llm-patch`` is never reached through hints. It is offered last, and only when the
caller enables it and an LLM fixer is registered.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Literal

from app.fixers.base import FailureContext, Fixer

LLM_FIXER_ID = "llm-patch"

# hint -> fixer id (design: "Hint aliases")
HINT_ALIASES: dict[str, str] = {
    "replace-vcs-dep": "replace-vcs-dep",
    "preinstall-build-dep": "preinstall-build-dep",
    "shim-distutils": "preinstall-build-dep",
    "bump-setuptools": "preinstall-build-dep",
    "swap-binary-wheel": "swap-binary-wheel",
    "relax-pins": "relax-pins",
    "rename-package": "rename-package",
    "drop-invalid-spec": "relax-pins",
    "bump-dependency": "relax-pins",
    "py2to3": "py2to3",
    "fix-octal": "py2to3",
    "modernize-packaging": "modernize-packaging",
}

# Known hints that never resolve to a fixer.
UNSUPPORTED_HINTS: frozenset[str] = frozenset({"apt-deps"})  # unsupported in v1, reported
HELPER_HINTS: frozenset[str] = frozenset({"registry-lookup"})  # used by relax-pins, not a fixer

SkipReason = Literal["unknown", "unsupported", "helper", "unregistered"]


@dataclass(frozen=True)
class SkippedHint:
    hint: str
    reason: SkipReason


@dataclass(frozen=True)
class Selection:
    """Result of :meth:`Registry.next_fixer`."""

    fixer: Fixer | None
    skipped_hints: tuple[SkippedHint, ...] = ()

    @property
    def unknown_hints(self) -> tuple[str, ...]:
        return tuple(s.hint for s in self.skipped_hints if s.reason == "unknown")


class Registry:
    """Holds fixers by id and chooses the next one to try."""

    def __init__(self, fixers: Iterable[Fixer] = ()) -> None:
        self._fixers: dict[str, Fixer] = {}
        for fixer in fixers:
            self.register(fixer)

    def register(self, fixer: Fixer) -> None:
        if fixer.id in self._fixers:
            raise ValueError(f"fixer id already registered: {fixer.id!r}")
        self._fixers[fixer.id] = fixer

    def get(self, fixer_id: str) -> Fixer | None:
        return self._fixers.get(fixer_id)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(self._fixers)

    def __len__(self) -> int:
        return len(self._fixers)

    def __contains__(self, fixer_id: object) -> bool:
        return fixer_id in self._fixers

    def resolve_hints(
        self, hints: Iterable[str]
    ) -> tuple[list[Fixer], tuple[SkippedHint, ...]]:
        """Map hints, in order, to distinct registered fixers; report the rest."""
        resolved: list[Fixer] = []
        seen_ids: set[str] = set()
        skipped: list[SkippedHint] = []
        seen_skipped: set[str] = set()

        def skip(hint: str, reason: SkipReason) -> None:
            if hint not in seen_skipped:
                seen_skipped.add(hint)
                skipped.append(SkippedHint(hint, reason))

        for hint in hints:
            if hint in HINT_ALIASES:
                fixer_id = HINT_ALIASES[hint]
                fixer = self._fixers.get(fixer_id)
                if fixer is None:
                    skip(hint, "unregistered")
                elif fixer_id not in seen_ids:
                    seen_ids.add(fixer_id)
                    resolved.append(fixer)
            elif hint in UNSUPPORTED_HINTS:
                skip(hint, "unsupported")
            elif hint in HELPER_HINTS:
                skip(hint, "helper")
            else:
                skip(hint, "unknown")
        return resolved, tuple(skipped)

    def next_fixer(
        self,
        failure: FailureContext,
        tried: Collection[tuple[str, str]],
        llm_enabled: bool = False,
    ) -> Selection:
        """Pick the next fixer for *failure*, or ``Selection(None, ...)`` if none remain.

        ``tried`` holds ``(fixer_id, failure_fingerprint)`` pairs. Deterministic fixers
        come first, in hint order; ``llm-patch`` is considered last and only when
        ``llm_enabled`` is true and a fixer with that id is registered.
        """
        fp = failure.failure_fingerprint
        candidates, skipped = self.resolve_hints(failure.fixer_hints)

        for fixer in candidates:
            if (fixer.id, fp) not in tried and fixer.matches(failure):
                return Selection(fixer, skipped)

        if llm_enabled:
            llm = self._fixers.get(LLM_FIXER_ID)
            if llm is not None and (LLM_FIXER_ID, fp) not in tried and llm.matches(failure):
                return Selection(llm, skipped)

        return Selection(None, skipped)
