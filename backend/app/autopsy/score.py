"""Resurrectability score heuristic with a human-readable explanation."""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from app.autopsy.models import Grade, Py2Markers, Signal


@dataclasses.dataclass(frozen=True)
class ScoreConfig:
    """Tunable weights for the heuristic (see design.md)."""

    base_good: int = 80
    base_ok: int = 60
    base_hard: int = 30
    base_skip: int = 5
    runnable_bonus: int = 10
    extra_signal_penalty: int = 5
    max_signal_penalty: int = 20
    large_repo_threshold: int = 300
    large_repo_penalty: int = 10
    stale_days_threshold: int = 3650
    stale_penalty: int = 10

    def base_for(self, grade: Grade) -> int:
        return {
            Grade.GOOD: self.base_good,
            Grade.OK: self.base_ok,
            Grade.HARD: self.base_hard,
            Grade.SKIP: self.base_skip,
        }[grade]


DEFAULT_CONFIG = ScoreConfig()


def score(
    report_fields: Mapping[str, Any],
    config: ScoreConfig = DEFAULT_CONFIG,
) -> tuple[int, str]:
    """Return ``(score, explanation)`` with score clamped to 0..100.

    ``report_fields`` uses the ``AutopsyReport`` field names: ``grade`` (Grade),
    ``runnable`` (bool), ``signals`` (list[Signal]), ``py2_markers`` (Py2Markers,
    supplies ``py_files``) and ``days_dead`` (int).
    """
    grade: Grade = Grade(report_fields["grade"])
    runnable = bool(report_fields["runnable"])
    signals: list[Signal] = list(report_fields["signals"])
    markers: Py2Markers = report_fields["py2_markers"]
    py_files = markers.py_files
    days_dead = int(report_fields["days_dead"])

    base = config.base_for(grade)
    total = base
    parts = [f"base={base} ({grade.value})"]

    if runnable:
        total += config.runnable_bonus
        parts.append(f"+{config.runnable_bonus} (runnable)")

    extra = max(0, len({s.cause for s in signals}) - 1)
    if extra:
        penalty = min(extra * config.extra_signal_penalty, config.max_signal_penalty)
        if penalty:
            total -= penalty
            parts.append(f"-{penalty} ({extra} extra signal{'s' if extra != 1 else ''})")

    if py_files > config.large_repo_threshold:
        total -= config.large_repo_penalty
        parts.append(f"-{config.large_repo_penalty} (large: {py_files} files)")

    if days_dead > config.stale_days_threshold:
        total -= config.stale_penalty
        parts.append(f"-{config.stale_penalty} (stale: {days_dead} days)")

    result = max(0, min(100, total))
    if result != total:
        parts.append(f"clamped to {result}")
    return result, " ".join(parts)
