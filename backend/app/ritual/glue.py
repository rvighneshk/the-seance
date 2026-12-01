"""Glue between Autopsy and the Ritual loop.

* ``default_registry`` registers the deterministic fixers (never an LLM fixer).
* ``failure_from_classification`` turns a ``ClassifyResult`` into the loop's
  ``FailureContext``.
* ``classify_build`` is the loop's ``classify`` callable once the install manifest is
  bound: ``functools.partial(classify_build, install_manifest=...)``.

Classification always runs on the RAW build output. Scrubbing happens later, where logs
are shown to users; scrubbing first could remove the text the rules and fixers match.
"""
from __future__ import annotations

from app.autopsy.build import BuildResult
from app.autopsy.classify import ClassifyResult, classify
from app.fixers.base import FailureContext
from app.fixers.build_deps import PreinstallBuildDep
from app.fixers.packaging import ModernizePackaging
from app.fixers.py2to3 import Py2To3Fixer
from app.fixers.pypi import PyPIClient
from app.fixers.registry import Registry
from app.fixers.relax import RelaxPins
from app.fixers.rename import RenamePackage
from app.fixers.vcs import ReplaceVcsDep
from app.fixers.wheels import SwapBinaryWheel
from app.ritual.progress import fingerprint
from app.sandbox.runner import SandboxRunner


def default_registry(
    runner: SandboxRunner | None = None, pypi: PyPIClient | None = None
) -> Registry:
    """Registry with the deterministic fixers. ``py2to3`` needs a runner; no LLM fixer."""
    registry = Registry()
    registry.register(ReplaceVcsDep())
    registry.register(PreinstallBuildDep())
    registry.register(SwapBinaryWheel())
    registry.register(RelaxPins(pypi))
    registry.register(RenamePackage())
    registry.register(ModernizePackaging())
    if runner is not None:
        registry.register(Py2To3Fixer(runner))
    return registry


def _first_evidence(classification: ClassifyResult, raw_output: str) -> str | None:
    for signal in classification.signals:
        if signal.evidence:
            return signal.evidence[0]
    # No signal (unknown, tool-error): fall back to the last non-empty output line.
    for line in reversed(raw_output.splitlines()):
        if line.strip():
            return line
    return None


def failure_from_classification(
    classification: ClassifyResult, raw_output: str, install_manifest: str | None
) -> FailureContext:
    """Build a ``FailureContext``; ``log_text`` is the raw, unmodified output."""
    primary = classification.primary_cause
    return FailureContext(
        primary_cause=primary,
        signals=tuple(classification.signals),
        log_text=raw_output,
        install_manifest=install_manifest,
        failure_fingerprint=fingerprint(primary, _first_evidence(classification, raw_output)),
        fixer_hints=tuple(classification.fixer_hints),
    )


def classify_build(
    build_result: BuildResult, install_manifest: str | None
) -> FailureContext | None:
    """``None`` when the build succeeded, otherwise the classified failure."""
    if (
        build_result.install_exit == 0
        and build_result.compile_exit == 0
        and not build_result.tool_error
        and not build_result.timed_out
    ):
        return None
    raw = build_result.output
    return failure_from_classification(classify(raw), raw, install_manifest)
