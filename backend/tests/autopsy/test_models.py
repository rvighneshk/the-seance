"""Tests for backend/app/autopsy/models.py.

Converted from backend/scripts/smoke_models.py (which is now deleted).

Coverage
--------
- A fully-specified AutopsyReport builds without error.
- score=150 is rejected (field constraint ge=0, le=100).
- runnable must equal bool(frameworks) and bool(entrypoints).
- install_manifest must be in manifests (or None).
- RunResult rejects an exit_code when timed_out=True.
- Signal evidence is silently capped at 5 items.
- All models are frozen (assignment raises).
- AutopsyReport survives a JSON round-trip via model_dump_json /
  model_validate_json.
"""
from __future__ import annotations

import datetime
import json

import pytest
from pydantic import ValidationError

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.models import (
    AutopsyReport,
    Grade,
    Limits,
    Py2Markers,
    RunResult,
    Signal,
)


# ---------------------------------------------------------------------------
# Shared fixture: a fully-valid AutopsyReport
# ---------------------------------------------------------------------------

_VALID_SHA = "a" * 40
_VALID_COMMIT = datetime.datetime(2019, 1, 1, tzinfo=datetime.timezone.utc)


def _valid_report(**overrides: object) -> AutopsyReport:
    """Return a valid AutopsyReport, applying any keyword overrides."""
    base: dict[str, object] = dict(
        repo_url="https://github.com/example/dead-repo",
        sha=_VALID_SHA,
        last_commit=_VALID_COMMIT,
        days_dead=2882,
        license_file=True,
        license_spdx="MIT",
        manifests=["requirements.txt"],
        install_manifest="requirements.txt",
        frameworks=["Flask"],
        entrypoints=["app.py"],
        runnable=True,
        py2_markers=Py2Markers(print_statement=3, py_files=12),
        install_exit=1,
        compile_exit=None,
        syntax_errors=0,
        primary_cause="python2-syntax",
        signals=[Signal(cause="python2-syntax", evidence=["print hello"])],
        grade=Grade.GOOD,
        fixer_hints=["py2to3"],
        alive=False,
        score=80,
        score_explanation="base=80 (GOOD)",
        log_tail="SyntaxError: Missing parentheses in call to print",
    )
    base.update(overrides)
    return AutopsyReport(**base)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 1. Valid report builds
# ---------------------------------------------------------------------------


def test_valid_report_builds() -> None:
    report = _valid_report()
    assert report.score == 80
    assert report.grade is Grade.GOOD
    assert report.repo_url == "https://github.com/example/dead-repo"


# ---------------------------------------------------------------------------
# 2. score=150 is rejected
# ---------------------------------------------------------------------------


def test_score_above_100_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _valid_report(score=150)
    errors = exc_info.value.errors()
    assert any(e["loc"] == ("score",) for e in errors)


def test_score_negative_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _valid_report(score=-1)
    errors = exc_info.value.errors()
    assert any(e["loc"] == ("score",) for e in errors)


def test_score_boundary_values_accepted() -> None:
    assert _valid_report(score=0).score == 0
    assert _valid_report(score=100).score == 100


# ---------------------------------------------------------------------------
# 3. runnable must equal bool(frameworks) and bool(entrypoints)
# ---------------------------------------------------------------------------


def test_runnable_false_with_frameworks_and_entrypoints_rejected() -> None:
    """runnable=False is inconsistent when both frameworks and entrypoints are set."""
    with pytest.raises(ValidationError) as exc_info:
        _valid_report(runnable=False)
    assert "runnable" in str(exc_info.value)


def test_runnable_true_with_no_frameworks_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _valid_report(frameworks=[], runnable=True)
    assert "runnable" in str(exc_info.value)


def test_runnable_true_with_no_entrypoints_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _valid_report(entrypoints=[], runnable=True)
    assert "runnable" in str(exc_info.value)


def test_runnable_false_with_empty_frameworks_and_entrypoints_accepted() -> None:
    report = _valid_report(
        frameworks=[],
        entrypoints=[],
        runnable=False,
    )
    assert report.runnable is False


def test_runnable_true_with_both_non_empty_accepted() -> None:
    report = _valid_report(frameworks=["Django"], entrypoints=["manage.py"], runnable=True)
    assert report.runnable is True


# ---------------------------------------------------------------------------
# 4. install_manifest must be in manifests (or None)
# ---------------------------------------------------------------------------


def test_install_manifest_not_in_manifests_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _valid_report(install_manifest="setup.py")
    assert "install_manifest" in str(exc_info.value)


def test_install_manifest_none_always_accepted() -> None:
    report = _valid_report(install_manifest=None)
    assert report.install_manifest is None


def test_install_manifest_in_manifests_accepted() -> None:
    report = _valid_report(
        manifests=["requirements.txt", "setup.py"],
        install_manifest="setup.py",
    )
    assert report.install_manifest == "setup.py"


# ---------------------------------------------------------------------------
# 5. RunResult rejects an exit_code when timed_out=True
# ---------------------------------------------------------------------------


def test_run_result_exit_code_with_timed_out_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        RunResult(stdout="", exit_code=0, timed_out=True, duration_s=120.0)
    assert "exit_code" in str(exc_info.value)


def test_run_result_exit_code_none_with_timed_out_accepted() -> None:
    r = RunResult(stdout="log output", exit_code=None, timed_out=True, duration_s=120.0)
    assert r.timed_out is True
    assert r.exit_code is None


def test_run_result_exit_code_set_when_not_timed_out_accepted() -> None:
    r = RunResult(stdout="ok", exit_code=0, timed_out=False, duration_s=5.3)
    assert r.exit_code == 0


# ---------------------------------------------------------------------------
# 6. Signal evidence is capped at 5 items
# ---------------------------------------------------------------------------


def test_signal_evidence_capped_at_five() -> None:
    sig = Signal(cause="test", evidence=["a", "b", "c", "d", "e", "f", "g"])
    assert len(sig.evidence) == 5
    assert sig.evidence == ["a", "b", "c", "d", "e"]


def test_signal_evidence_under_five_unchanged() -> None:
    sig = Signal(cause="test", evidence=["x", "y"])
    assert sig.evidence == ["x", "y"]


def test_signal_evidence_exactly_five_unchanged() -> None:
    sig = Signal(cause="test", evidence=["1", "2", "3", "4", "5"])
    assert len(sig.evidence) == 5


# ---------------------------------------------------------------------------
# 7. Models are frozen (assignment raises)
# ---------------------------------------------------------------------------


def test_report_is_frozen() -> None:
    report = _valid_report()
    with pytest.raises(ValidationError):
        report.score = 99  # type: ignore[misc]


def test_signal_is_frozen() -> None:
    sig = Signal(cause="test")
    with pytest.raises(ValidationError):
        sig.cause = "other"  # type: ignore[misc]


def test_py2_markers_is_frozen() -> None:
    m = Py2Markers(print_statement=1)
    with pytest.raises(ValidationError):
        m.print_statement = 99  # type: ignore[misc]


def test_run_result_is_frozen() -> None:
    r = RunResult(stdout="", exit_code=0, timed_out=False, duration_s=1.0)
    with pytest.raises(ValidationError):
        r.exit_code = 1  # type: ignore[misc]


def test_limits_is_frozen() -> None:
    lim = Limits()
    with pytest.raises(ValidationError):
        lim.memory_mb = 9999  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 8. JSON round-trip
# ---------------------------------------------------------------------------


def test_autopsy_report_json_round_trip() -> None:
    report = _valid_report()
    raw_json = report.model_dump_json()
    reloaded = AutopsyReport.model_validate_json(raw_json)
    assert reloaded == report


def test_autopsy_report_json_is_valid_json() -> None:
    report = _valid_report()
    raw_json = report.model_dump_json()
    parsed = json.loads(raw_json)
    assert parsed["score"] == 80
    assert parsed["sha"] == _VALID_SHA


def test_signal_json_round_trip() -> None:
    sig = Signal(cause="python2-syntax", evidence=["line1", "line2"])
    reloaded = Signal.model_validate_json(sig.model_dump_json())
    assert reloaded == sig


def test_run_result_json_round_trip() -> None:
    r = RunResult(stdout="hello", exit_code=1, timed_out=False, duration_s=2.5)
    reloaded = RunResult.model_validate_json(r.model_dump_json())
    assert reloaded == r


# ---------------------------------------------------------------------------
# Bonus: Py2Markers.total_hits property (was tested in smoke script)
# ---------------------------------------------------------------------------


def test_py2_markers_total_hits() -> None:
    m = Py2Markers(print_statement=2, py2_imports=3)
    assert m.total_hits == 5


def test_py2_markers_total_hits_all_zero() -> None:
    assert Py2Markers().total_hits == 0
