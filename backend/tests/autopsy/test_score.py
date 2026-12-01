"""Tests for backend/app/autopsy/score.py (task 9)."""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.models import Grade, Py2Markers, Signal
from app.autopsy.score import DEFAULT_CONFIG, ScoreConfig, score

_GRADES_BEST_FIRST = [Grade.GOOD, Grade.OK, Grade.HARD, Grade.SKIP]


def _fields(grade: Grade = Grade.GOOD, *, runnable: bool = False, n: int = 1,
            py_files: int = 10, days_dead: int = 100) -> dict[str, Any]:
    return {
        "grade": grade,
        "runnable": runnable,
        "signals": [Signal(cause=f"cause-{i}") for i in range(n)],
        "py2_markers": Py2Markers(py_files=py_files),
        "days_dead": days_dead,
    }


def _score(grade: Grade = Grade.GOOD, **kw: Any) -> tuple[int, str]:
    return score(_fields(grade, **kw))


def test_config_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_CONFIG.base_good = 1  # type: ignore[misc]


@pytest.mark.parametrize("grade, base", [(Grade.GOOD, 80), (Grade.OK, 60),
                                         (Grade.HARD, 30), (Grade.SKIP, 5)])
def test_base_per_grade(grade: Grade, base: int) -> None:
    s, expl = _score(grade)
    assert s == base
    assert f"base={base} ({grade.value})" in expl


def test_runnable_bonus() -> None:
    assert _score(runnable=True)[0] == 90
    assert _score(runnable=False)[0] == 80


@pytest.mark.parametrize("n, penalty", [(0, 0), (1, 0), (2, 5), (4, 15), (5, 20), (8, 20)])
def test_extra_signal_penalty(n: int, penalty: int) -> None:
    assert _score(n=n)[0] == 80 - penalty


def test_duplicate_causes_count_once() -> None:
    f = _fields()
    f["signals"] = [Signal(cause="a"), Signal(cause="a"), Signal(cause="b")]
    assert score(f)[0] == 75


@pytest.mark.parametrize("files, penalty", [(299, 0), (300, 0), (301, 10)])
def test_large_repo_penalty(files: int, penalty: int) -> None:
    assert _score(py_files=files)[0] == 80 - penalty


@pytest.mark.parametrize("days, penalty", [(3650, 0), (3651, 10)])
def test_stale_penalty(days: int, penalty: int) -> None:
    assert _score(days_dead=days)[0] == 80 - penalty


def test_clamped_at_zero() -> None:
    s, expl = _score(Grade.SKIP, n=8, py_files=500, days_dead=5000)
    assert s == 0
    assert "clamped to 0" in expl


def test_clamped_at_hundred() -> None:
    cfg = ScoreConfig(base_good=100)
    s, expl = score(_fields(Grade.GOOD, runnable=True), cfg)
    assert s == 100
    assert "clamped to 100" in expl


def test_explanation_lists_adjustments_in_order() -> None:
    _, expl = _score(runnable=True, n=3, py_files=400, days_dead=4000)
    positions = [expl.index(w) for w in ("base=", "runnable", "extra signals", "large", "stale")]
    assert positions == sorted(positions)


_inputs = {
    "grade": st.sampled_from(_GRADES_BEST_FIRST),
    "runnable": st.booleans(),
    "n": st.integers(0, 12),
    "py_files": st.integers(0, 2000),
    "days": st.integers(0, 10000),
}


@given(**_inputs)
@settings(max_examples=200)
def test_score_in_range(grade: Grade, runnable: bool, n: int, py_files: int, days: int) -> None:
    s, _ = _score(grade, runnable=runnable, n=n, py_files=py_files, days_dead=days)
    assert 0 <= s <= 100


@given(**_inputs)
@settings(max_examples=200)
def test_deterministic(grade: Grade, runnable: bool, n: int, py_files: int, days: int) -> None:
    kw: dict[str, Any] = {"runnable": runnable, "n": n, "py_files": py_files, "days_dead": days}
    assert _score(grade, **kw) == _score(grade, **kw)


@given(runnable=st.booleans(), n=st.integers(0, 12),
       py_files=st.integers(0, 2000), days=st.integers(0, 10000))
@settings(max_examples=200)
def test_monotonic_in_grade(runnable: bool, n: int, py_files: int, days: int) -> None:
    scores = [_score(g, runnable=runnable, n=n, py_files=py_files, days_dead=days)[0]
              for g in _GRADES_BEST_FIRST]
    assert scores == sorted(scores, reverse=True)


@given(grade=st.sampled_from(_GRADES_BEST_FIRST), n=st.integers(0, 12),
       py_files=st.integers(0, 2000), days=st.integers(0, 10000))
@settings(max_examples=200)
def test_runnable_never_lowers(grade: Grade, n: int, py_files: int, days: int) -> None:
    kw: dict[str, Any] = {"n": n, "py_files": py_files, "days_dead": days}
    assert _score(grade, runnable=True, **kw)[0] >= _score(grade, runnable=False, **kw)[0]


@given(**_inputs)
@settings(max_examples=200)
def test_explanation_mentions_every_adjustment(
    grade: Grade, runnable: bool, n: int, py_files: int, days: int
) -> None:
    _s, expl = _score(grade, runnable=runnable, n=n, py_files=py_files, days_dead=days)
    assert expl
    assert f"base={DEFAULT_CONFIG.base_for(grade)}" in expl
    assert ("runnable" in expl) == runnable
    assert ("extra signal" in expl) == (n > 1)
    assert ("large" in expl) == (py_files > DEFAULT_CONFIG.large_repo_threshold)
    assert ("stale" in expl) == (days > DEFAULT_CONFIG.stale_days_threshold)
