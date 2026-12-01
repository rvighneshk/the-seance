"""Tests for backend/app/ritual/models.py (Ritual task 1 and 1.1)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.build import BuildRecipe
from app.autopsy.events import BuildLog
from app.ritual.models import (
    ALL_EVENT_TYPES,
    Attempt,
    AttemptBuildResult,
    AttemptStarted,
    BootResult,
    BootStarted,
    BuildSummary,
    FailureSummary,
    FixerSelected,
    LLMCompleted,
    LLMRequested,
    Outcome,
    PatchApplied,
    PatchNoop,
    ProgressChanged,
    RitualConfig,
    RitualEvent,
    RitualFinished,
    RitualResult,
    RitualStarted,
    TriedPair,
    config_from_manifest_entry,
)

ROOT = Path(__file__).parent.parent.parent.parent
SCHEMAS = ROOT / "docs" / "schemas"
FP = "a" * 64
SHA = "b" * 40
EVENT_ADAPTER: TypeAdapter[Any] = TypeAdapter(RitualEvent)


def make_attempt(n: int = 1) -> Attempt:
    return Attempt(
        number=n,
        fixer_id="replace-vcs-dep",
        patch_fingerprint=FP,
        build=BuildSummary(install_exit=1, compile_exit=0, duration_s=12.5),
        progress=True,
    )


def make_result(**kw: Any) -> RitualResult:
    base: dict[str, Any] = {
        "outcome": Outcome.PARTIAL,
        "reason": "boot failed: connection refused",
        "attempts": (make_attempt(1), make_attempt(2)),
        "tried": (TriedPair(fixer_id="replace-vcs-dep", failure_fingerprint=FP),),
        "recipe": BuildRecipe(pip_preinstall=("setuptools", "wheel"), pip_flags=("--no-build-isolation",)),
        "final_failure": FailureSummary(primary_cause="unknown", evidence="Traceback", fingerprint=FP),
        "duration_s": 93.4,
    }
    base.update(kw)
    return RitualResult(**base)


# ---------------------------------------------------------------------------
# RitualConfig
# ---------------------------------------------------------------------------


def test_defaults() -> None:
    cfg = RitualConfig()
    assert (cfg.max_attempts, cfg.build_timeout_s, cfg.total_budget_s, cfg.boot_timeout_s) == (6, 240, 600, 60)
    assert cfg.llm_enabled is False


@pytest.mark.parametrize("field", ["max_attempts", "build_timeout_s", "total_budget_s", "boot_timeout_s"])
@pytest.mark.parametrize("value", [0, -1, -600])
def test_non_positive_values_rejected(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        RitualConfig(**{field: value})


def test_strict_types_and_unknown_fields_rejected() -> None:
    for bad in ({"max_attempts": True}, {"max_attempts": "3"}, {"max_attempts": 2.5}, {"llm_enabled": 1}):
        with pytest.raises(ValidationError):
            RitualConfig(**bad)
    with pytest.raises(ValidationError):
        RitualConfig(max_attemps=3)  # type: ignore[call-arg]


def test_config_is_frozen() -> None:
    with pytest.raises(ValidationError):
        RitualConfig().max_attempts = 9  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Per-tomb overrides
# ---------------------------------------------------------------------------


def test_override_merges_only_given_fields() -> None:
    entry = {"id": "t", "ritual": {"max_attempts": 3, "boot_timeout_s": 120}}
    cfg = config_from_manifest_entry(entry)
    assert cfg == RitualConfig(max_attempts=3, boot_timeout_s=120)
    assert cfg.build_timeout_s == 240 and cfg.total_budget_s == 600


def test_no_override_returns_base() -> None:
    assert config_from_manifest_entry({"id": "t"}) == RitualConfig()
    base = RitualConfig(max_attempts=4)
    assert config_from_manifest_entry({"ritual": None}, base) == base
    assert config_from_manifest_entry({"ritual": {}}, base) == base


def test_override_on_custom_base() -> None:
    base = RitualConfig(max_attempts=4, total_budget_s=300)
    cfg = config_from_manifest_entry({"ritual": {"total_budget_s": 900}}, base)
    assert (cfg.max_attempts, cfg.total_budget_s) == (4, 900)


def test_invalid_overrides_rejected() -> None:
    for bad in (
        {"ritual": {"max_attempts": 0}},
        {"ritual": {"unknown_key": 1}},
        {"ritual": {"build_timeout_s": "fast"}},
        {"ritual": [1, 2]},
    ):
        with pytest.raises(ValueError):
            config_from_manifest_entry(bad)


def test_hosted_mode_never_enables_llm() -> None:
    entry = {"ritual": {"llm_enabled": True}}
    assert config_from_manifest_entry(entry).llm_enabled is True
    assert config_from_manifest_entry(entry, hosted=True).llm_enabled is False


def test_overrides_from_real_manifest_entries() -> None:
    manifest = json.loads((ROOT / "tombs" / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["tombs"]:
        assert isinstance(config_from_manifest_entry(entry), RitualConfig)


# ---------------------------------------------------------------------------
# Outcome, Attempt, RitualResult
# ---------------------------------------------------------------------------


def test_outcome_is_str_enum() -> None:
    assert [o.value for o in Outcome] == ["succeeded", "partial", "failed"]
    assert Outcome("partial") is Outcome.PARTIAL
    assert Outcome.FAILED == "failed"


def test_attempt_validation() -> None:
    with pytest.raises(ValidationError):
        Attempt(number=0, fixer_id="x", patch_fingerprint=FP, build=BuildSummary(), progress=True)
    with pytest.raises(ValidationError):
        Attempt(number=1, fixer_id="", patch_fingerprint=FP, build=BuildSummary(), progress=True)
    with pytest.raises(ValidationError):
        Attempt(number=1, fixer_id="x", patch_fingerprint="xyz", build=BuildSummary(), progress=True)
    with pytest.raises(ValidationError):
        BuildSummary(duration_s=-1)


def test_result_requires_ordered_attempt_numbers() -> None:
    with pytest.raises(ValidationError):
        make_result(attempts=(make_attempt(2),))
    with pytest.raises(ValidationError):
        make_result(attempts=(make_attempt(1), make_attempt(1)))
    with pytest.raises(ValidationError):
        make_result(duration_s=-0.1)


def test_result_defaults_and_json_round_trip() -> None:
    minimal = RitualResult(outcome=Outcome.FAILED, reason="no fixer left", duration_s=1.0)
    assert minimal.attempts == () and minimal.tried == () and minimal.final_failure is None
    assert minimal.recipe == BuildRecipe()
    for result in (minimal, make_result()):
        assert RitualResult.model_validate_json(result.model_dump_json()) == result
        assert json.loads(result.model_dump_json())["outcome"] == result.outcome.value


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

ALL_EVENTS = [
    RitualStarted(sha=SHA, primary_cause="dead-vcs-dependency", config=RitualConfig()),
    FixerSelected(fixer_id="replace-vcs-dep", failure_fingerprint=FP),
    AttemptStarted(attempt=1, fixer_id="replace-vcs-dep"),
    PatchApplied(
        attempt=1,
        fixer_id="replace-vcs-dep",
        description="Replace dead VCS requirement",
        evidence="hg clone failed",
        patch_fingerprint=FP,
        files=("requirements.txt",),
        pip_preinstall=("setuptools",),
        pip_flags=("--no-build-isolation",),
    ),
    PatchNoop(fixer_id="relax-pins", failure_fingerprint=FP, reason="no-patch"),
    BuildLog(line="Collecting django"),
    AttemptBuildResult(attempt=1, install_exit=1, compile_exit=0, duration_s=3.2, primary_cause="unknown",
                       failure_fingerprint=FP),
    ProgressChanged(attempt=1, progress=True, previous_fingerprint=FP, failure_fingerprint="c" * 64),
    LLMRequested(call=1, input_chars=1200),
    LLMCompleted(call=1, ok=True, output_chars=300, edits=1),
    BootStarted(command="python manage.py runserver", url_path="/", boot_timeout_s=60),
    BootResult(ok=False, http_status=500, duration_s=4.0, log_tail=("Traceback",)),
    RitualFinished(result=make_result()),
]


def test_every_listed_event_type_is_covered() -> None:
    assert {e.type for e in ALL_EVENTS} == {
        "ritual.started", "attempt.started", "fixer.selected", "patch.applied", "patch.noop", "build.log",
        "build.result", "progress.changed", "llm.requested", "llm.completed", "boot.started", "boot.result",
        "ritual.finished",
    }
    assert len(ALL_EVENT_TYPES) == len(ALL_EVENTS)
    assert BuildLog in ALL_EVENT_TYPES  # reused from autopsy


@pytest.mark.parametrize("event", ALL_EVENTS, ids=lambda e: e.type)
def test_event_json_round_trip_via_discriminated_union(event: Any) -> None:
    payload = event.model_dump_json()
    assert json.loads(payload)["type"] == event.type
    assert EVENT_ADAPTER.validate_json(payload) == event


def test_unknown_event_type_rejected() -> None:
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_json('{"type": "ritual.exploded"}')


def test_event_field_validation() -> None:
    with pytest.raises(ValidationError):
        AttemptStarted(attempt=0, fixer_id="x")
    with pytest.raises(ValidationError):
        RitualStarted(sha="short", primary_cause="x", config=RitualConfig())
    with pytest.raises(ValidationError):
        PatchNoop(fixer_id="x", failure_fingerprint=FP, reason="whatever")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        BootResult(ok=True, duration_s=1.0, log_tail=tuple(str(i) for i in range(81)))


@pytest.mark.parametrize("model", [LLMRequested, LLMCompleted])
def test_llm_events_have_no_content_fields(model: type) -> None:
    forbidden = ("prompt", "response", "content", "text", "message", "completion", "output", "input")
    for name in model.model_fields:  # type: ignore[attr-defined]
        assert name not in forbidden, name
        assert not any(name.startswith(w) and name not in ("input_chars", "output_chars") for w in forbidden), name
    assert set(LLMCompleted.model_fields) == {"type", "call", "ok", "output_chars", "edits", "error"}
    assert set(LLMRequested.model_fields) == {"type", "call", "input_chars"}


def test_llm_events_ignore_smuggled_content_in_serialization() -> None:
    event = LLMCompleted.model_validate({"call": 1, "ok": True, "response": "secret", "prompt": "p"})
    dumped = event.model_dump_json()
    assert "secret" not in dumped and "prompt" not in dumped and "response" not in dumped


def test_events_are_frozen() -> None:
    with pytest.raises(ValidationError):
        ALL_EVENTS[2].attempt = 5  # type: ignore[attr-defined]


@settings(max_examples=100, deadline=None)
@given(
    max_attempts=st.integers(1, 50),
    build=st.integers(1, 3600),
    total=st.integers(1, 7200),
    boot=st.integers(1, 600),
    llm=st.booleans(),
)
def test_property_config_round_trip(max_attempts: int, build: int, total: int, boot: int, llm: bool) -> None:
    cfg = RitualConfig(max_attempts=max_attempts, build_timeout_s=build, total_budget_s=total,
                       boot_timeout_s=boot, llm_enabled=llm)
    assert RitualConfig.model_validate_json(cfg.model_dump_json()) == cfg
    assert config_from_manifest_entry({"ritual": cfg.model_dump()}) == cfg


# ---------------------------------------------------------------------------
# Exported schemas stay in sync with the models
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("ritual_config.json", RitualConfig.model_json_schema()),
        ("ritual_result.json", RitualResult.model_json_schema()),
        ("ritual_event.json", EVENT_ADAPTER.json_schema()),
    ],
)
def test_exported_schema_matches_models(filename: str, expected: dict[str, Any]) -> None:
    on_disk = json.loads((SCHEMAS / filename).read_text(encoding="utf-8"))
    assert on_disk == expected, "run: python backend/scripts/export_schemas.py"
