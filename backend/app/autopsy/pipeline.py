"""Autopsy pipeline: URL -> clone -> scan -> build -> classify -> score -> AutopsyReport.

Event order (R8):

    autopsy.started, clone.done, scan.done,
    build.started, build.log*, build.done,      (skipped when there is nothing to install)
    classify.done, report.ready

A run that cannot finish ends with exactly one ``autopsy.failed`` instead of
``report.ready``. Nothing is emitted after the terminal event, and ``run_autopsy``
raises :class:`AutopsyError` after emitting ``autopsy.failed`` so callers that do not
stream still see the failure.

Scrubbing rule (R7.3): classification reads the RAW build output, because scrubbing
rewrites paths and could hide the very text a rule matches. Scrubbing is applied only to
text that leaves the pipeline: ``log_tail``, signal evidence, ``build.log`` event lines
and failure details.

The temporary clone is removed on every path, including exceptions. Containers are
cleaned up by the runner (``DockerRunner`` kills and removes its container in a
``finally`` block).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.sandbox.runner import SandboxRunner

from .build import BuildRecipe, BuildResult, run_build
from .classify import ClassifyResult, classify
from .clone import (
    _DEFAULT_MANIFEST_PATH,
    CloneError,
    CloneResult,
    GitRunner,
    clone_repo,
    load_allowlist,
    normalize_github_url,
)
from .events import (
    AutopsyFailed,
    AutopsyStarted,
    BuildLog,
    ClassifyDone,
    CloneDone,
    ReportReady,
    ScanDone,
)
from .models import AutopsyReport, Grade, Limits, Py2Markers, Signal
from .scan import ScanResult, scan_repo
from .score import score as compute_score
from .scrub import scrub

ALIVE_CAUSE = "alive"
NO_MANIFEST_CAUSE = "no-installable-manifest"
ALIVE_SCORE = 100
ALIVE_EXPLANATION = "Already alive: installs and compiles, nothing to resurrect."

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_MAX_STARTED_URL = 200

Emit = Callable[[BaseModel], None]


class AutopsyConfig(BaseModel):
    """Settings for one autopsy run."""

    model_config = ConfigDict(frozen=True)

    hosted: bool = Field(
        default=False,
        description="Hosted mode: only URLs listed in the tomb manifest are accepted.",
    )
    manifest_path: Path | None = Field(
        default=None,
        description="Tomb manifest for the allowlist and SHA pins (default: tombs/manifest.json).",
    )
    pinned_sha: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{40}$",
        description="Commit to check out. Overrides the SHA pinned in the manifest.",
    )
    limits: Limits = Field(default_factory=Limits)
    recipe: BuildRecipe = Field(default_factory=BuildRecipe)
    work_root: Path | None = Field(
        default=None, description="Parent directory for the temporary clone."
    )
    run_date: datetime | None = Field(
        default=None, description="Date used for days_dead (default: now, UTC)."
    )


class AutopsyError(Exception):
    """The run ended with ``autopsy.failed``. ``reason`` is the typed failure kind."""

    def __init__(self, reason: str, detail: str | None = None) -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _scrub(text: str) -> str:
    return scrub(text, os.environ)


class _Stream:
    """Emit wrapper: scrubs build log lines and drops anything after the terminal event."""

    def __init__(self, emit: Emit | None) -> None:
        self._emit = emit
        self.terminal = False

    def __call__(self, event: BaseModel) -> None:
        if self._emit is None or self.terminal:
            return
        if isinstance(event, BuildLog):
            event = BuildLog(line=_scrub(event.line))
        if isinstance(event, ReportReady | AutopsyFailed):
            self.terminal = True
        self._emit(event)


def _rmtree(path: Path) -> None:
    """Remove *path*, clearing read-only bits (git object files on Windows)."""

    def _onexc(func: Callable[..., Any], target: str, _exc: BaseException) -> None:
        os.chmod(target, stat.S_IWRITE)
        func(target)

    shutil.rmtree(path, onexc=_onexc)


def _cleanup(path: Path) -> None:
    try:
        _rmtree(path)
    except OSError:
        shutil.rmtree(path, ignore_errors=True)


def _manifest_sha(url: str, manifest_path: Path | None) -> str | None:
    """SHA pinned for *url* in the tomb manifest (R1.3), or None."""
    path = manifest_path or _DEFAULT_MANIFEST_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for tomb in data.get("tombs", []):
            sha = tomb.get("sha")
            if tomb.get("url") == url and isinstance(sha, str) and _SHA_RE.fullmatch(sha):
                return sha
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return None


def _is_alive(build: BuildResult) -> bool:
    """Alive means install exited 0 and compile exited 0 (R6.3)."""
    return build.install_exit == 0 and build.compile_exit == 0 and not build.timed_out


def _no_manifest_verdict(scan: ScanResult) -> ClassifyResult:
    found = ", ".join(scan.manifests) if scan.manifests else "none"
    return ClassifyResult(
        primary_cause=NO_MANIFEST_CAUSE,
        signals=[
            Signal(
                cause=NO_MANIFEST_CAUSE,
                evidence=[
                    (
                        "No requirements.txt, pyproject.toml or setup.py at the repository root "
                        f"(manifests found: {found})."
                    )
                ],
            )
        ],
        grade=Grade.SKIP,
        fixer_hints=[],
    )


def _alive_verdict() -> ClassifyResult:
    return ClassifyResult(primary_cause=ALIVE_CAUSE, signals=[], grade=Grade.SKIP, fixer_hints=[])


def _build_report(
    clone: CloneResult,
    scan: ScanResult,
    build: BuildResult | None,
    verdict: ClassifyResult,
    alive: bool,
) -> AutopsyReport:
    markers = Py2Markers(
        print_statement=scan.print_statement,
        except_comma=scan.except_comma,
        raise_comma=scan.raise_comma,
        octal_literal=scan.octal_literal,
        py2_imports=scan.py2_imports,
        py_files=scan.py_files,
    )
    if alive:
        value, explanation = ALIVE_SCORE, ALIVE_EXPLANATION
    else:
        value, explanation = compute_score(
            {
                "grade": verdict.grade,
                "runnable": scan.runnable,
                "signals": verdict.signals,
                "py2_markers": markers,
                "days_dead": clone.days_dead,
            }
        )
    return AutopsyReport(
        repo_url=clone.repo_url,
        sha=clone.sha,
        last_commit=clone.last_commit,
        days_dead=clone.days_dead,
        license_file=clone.license_file,
        license_spdx=clone.license_spdx,
        manifests=scan.manifests,
        install_manifest=scan.install_manifest,
        frameworks=scan.frameworks,
        entrypoints=scan.entrypoints,
        runnable=scan.runnable,
        py2_markers=markers,
        install_exit=build.install_exit if build else None,
        compile_exit=build.compile_exit if build else None,
        syntax_errors=build.syntax_errors if build else 0,
        primary_cause=verdict.primary_cause,
        signals=verdict.signals,
        grade=verdict.grade,
        fixer_hints=verdict.fixer_hints,
        alive=alive,
        score=value,
        score_explanation=explanation,
        log_tail=_scrub(build.tail()) if build else "",
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_autopsy(
    url_or_source: str,
    config: AutopsyConfig,
    runner: SandboxRunner,
    emit: Emit | None = None,
    *,
    git_runner: GitRunner | None = None,
) -> AutopsyReport:
    """Run the autopsy for *url_or_source* and return the report.

    Parameters
    ----------
    url_or_source:
        A GitHub HTTPS URL (normalized and validated here).
    config:
        Hosted mode, pinned SHA, limits, build recipe, work directory.
    runner:
        Sandbox runner used for the build; the only place repo code runs.
    emit:
        Receives each event as it happens.
    git_runner:
        Test seam passed to :func:`clone_repo` as ``_runner``. A runner that maps the
        URL to a local repository lets the whole pipeline run without network access.

    Raises
    ------
    AutopsyError
        After emitting ``autopsy.failed``: invalid URL, not allowlisted, clone failure,
        sandbox unavailable, or an unexpected internal error.
    """
    stream = _Stream(emit)
    tmp: Path | None = None
    try:
        try:
            url = normalize_github_url(url_or_source)
        except CloneError as exc:
            stream(AutopsyStarted(repo_url=_scrub(str(url_or_source))[:_MAX_STARTED_URL]))
            raise AutopsyError(exc.kind, exc.message) from None
        stream(AutopsyStarted(repo_url=url))

        if config.hosted and url not in load_allowlist(config.manifest_path):
            raise AutopsyError(
                "not-allowlisted", "Hosted mode only runs the curated tombs."
            )

        pinned = config.pinned_sha or _manifest_sha(url, config.manifest_path)
        tmp = Path(tempfile.mkdtemp(prefix="seance-autopsy-", dir=config.work_root))

        try:
            clone = clone_repo(
                url,
                tmp / "repo",
                pinned_sha=pinned,
                run_date=config.run_date,
                manifest_path=config.manifest_path,
                _runner=git_runner,
            )
        except CloneError as exc:
            raise AutopsyError(exc.kind, exc.message) from None
        stream(
            CloneDone(
                sha=clone.sha,
                last_commit_iso=clone.last_commit.isoformat(),
                days_dead=clone.days_dead,
                license_file=clone.license_file,
                license_spdx=clone.license_spdx,
            )
        )

        scan = scan_repo(clone.dest)
        stream(
            ScanDone(
                py_files=scan.py_files,
                frameworks=scan.frameworks,
                entrypoints=scan.entrypoints,
                manifests=scan.manifests,
                py2_total_hits=scan.py2_total_hits,
            )
        )

        build: BuildResult | None = None
        if scan.install_manifest is None:
            # R2.2: nothing pip can install, so there is nothing to build.
            verdict = _no_manifest_verdict(scan)
        else:
            try:
                build = run_build(
                    clone.dest, scan.install_manifest, config.recipe, runner, config.limits,
                    emit=stream,
                )
            except FileNotFoundError:
                raise AutopsyError(
                    "sandbox-unavailable", "The sandbox runner could not be started (is Docker installed?)."
                ) from None
            verdict = _alive_verdict() if _is_alive(build) else classify(build.output, scrub=_scrub)

        stream(
            ClassifyDone(
                primary_cause=verdict.primary_cause,
                grade=verdict.grade,
                signals=verdict.signals,
                fixer_hints=verdict.fixer_hints,
            )
        )
        report = _build_report(clone, scan, build, verdict, alive=verdict.primary_cause == ALIVE_CAUSE)
        stream(ReportReady(report=report))
        return report
    except AutopsyError as err:
        stream(AutopsyFailed(reason=err.reason, detail=_scrub(err.detail) if err.detail else None))
        raise
    except Exception as exc:
        stream(AutopsyFailed(reason="internal-error", detail=type(exc).__name__))
        raise AutopsyError("internal-error", type(exc).__name__) from exc
    finally:
        if tmp is not None:
            _cleanup(tmp)
