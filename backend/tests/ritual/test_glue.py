"""Tests for ritual/glue.py (Ritual task 5.3)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.build import BuildResult
from app.autopsy.classify import ClassifyResult, classify
from app.autopsy.models import Grade, Signal
from app.fixers.registry import LLM_FIXER_ID
from app.ritual.glue import (
    classify_build,
    default_registry,
    failure_from_classification,
)
from app.sandbox.runner import FakeRunner

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"


def read_log(name: str) -> str:
    return (LOGS / name).read_text(encoding="utf-8")


def build(output: str, install: int | None = 1, compile_: int | None = 0, **kw: object) -> BuildResult:
    fields: dict[str, object] = {
        "install_exit": install,
        "compile_exit": compile_,
        "syntax_errors": 0,
        "timed_out": False,
        "tool_error": False,
        "output": output,
    }
    fields.update(kw)
    return BuildResult(**fields)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# default_registry
# ---------------------------------------------------------------------------


def test_registry_without_runner_has_no_py2to3_or_llm() -> None:
    reg = default_registry()
    assert set(reg.ids) == {
        "replace-vcs-dep",
        "preinstall-build-dep",
        "swap-binary-wheel",
        "relax-pins",
        "rename-package",
        "modernize-packaging",
    }
    assert LLM_FIXER_ID not in reg


def test_registry_with_runner_adds_py2to3_only() -> None:
    reg = default_registry(FakeRunner([]))
    assert "py2to3" in reg
    assert len(reg) == 7
    assert LLM_FIXER_ID not in reg


# ---------------------------------------------------------------------------
# First fixer chosen on the real logs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("log", "install", "expected"),
    [
        ("Open-Data-Catalog.log", 1, "replace-vcs-dep"),
        ("pyecharts-app.log", 1, "preinstall-build-dep"),
        ("channels-example.log", 1, "swap-binary-wheel"),
        ("django-userena.log", 1, "relax-pins"),
        ("gargoyle.log", 0, "py2to3"),
    ],
)
def test_first_fixer_on_real_logs(log: str, install: int, expected: str) -> None:
    raw = read_log(log)
    failure = classify_build(build(raw, install=install, compile_=1), "requirements.txt")
    assert failure is not None
    selection = default_registry(FakeRunner([])).next_fixer(failure, set())
    assert selection.fixer is not None
    assert selection.fixer.id == expected


def test_userena_modernize_packaging_does_not_match() -> None:
    raw = read_log("django-userena.log")
    failure = classify_build(build(raw), "requirements.txt")
    assert failure is not None
    reg = default_registry(FakeRunner([]))
    packaging = reg.get("modernize-packaging")
    assert packaging is not None
    assert not packaging.matches(failure)


# ---------------------------------------------------------------------------
# classify_build
# ---------------------------------------------------------------------------


def test_success_returns_none() -> None:
    assert classify_build(build("ok", install=0, compile_=0), "requirements.txt") is None


def test_failure_context_fields_on_real_log() -> None:
    raw = read_log("Open-Data-Catalog.log")
    failure = classify_build(build(raw), "requirements.txt")
    assert failure is not None
    assert failure.primary_cause == "dead-vcs-dependency"
    assert failure.log_text == raw  # raw, unscrubbed
    assert failure.install_manifest == "requirements.txt"
    assert failure.signals and failure.signals[0].evidence
    assert failure.fixer_hints
    assert len(failure.failure_fingerprint) == 64


@pytest.mark.parametrize(
    "result",
    [
        build("x", install=1, compile_=None),
        build("x", install=0, compile_=1),
        build("x", install=None, compile_=None),
    ],
)
def test_each_failure_kind_gives_context(result: BuildResult) -> None:
    assert classify_build(result, None) is not None


def test_tool_error_case() -> None:
    result = build("", install=None, compile_=None, tool_error=True)
    failure = classify_build(result, None)
    assert failure is not None
    assert failure.primary_cause == "tool-error"
    assert failure.fixer_hints == ()


def test_tool_error_with_zero_exits_is_still_failure() -> None:
    assert classify_build(build("", install=0, compile_=0, tool_error=True), None) is not None


def test_timeout_case() -> None:
    raw = read_log("timeout_synthetic.log")
    result = build(raw, install=None, compile_=None, timed_out=True)
    failure = classify_build(result, "requirements.txt")
    assert failure is not None
    assert failure.primary_cause == "install-timeout"


def test_timeout_with_zero_exits_is_still_failure() -> None:
    assert classify_build(build("x", install=0, compile_=0, timed_out=True), None) is not None


def test_fingerprint_stable_across_temp_dir_names() -> None:
    raw1 = read_log("pyecharts-app.log")
    raw2 = raw1.replace("/tmp/", "/tmp/pip-abc123def456-").replace("pip-install-", "pip-install-9f8e7d6c")
    f1 = classify_build(build(raw1), "requirements.txt")
    f2 = classify_build(build(raw2), "requirements.txt")
    assert f1 and f2
    assert f1.failure_fingerprint == f2.failure_fingerprint


def test_fingerprint_with_tmp_path_in_evidence() -> None:
    a = "##STAGE install\nERROR: Could not open /tmp/pip-install-aaaa1111/x/setup.py\n##EXIT_INSTALL 1\n"
    b = a.replace("aaaa1111", "bbbb2222")
    sig = [Signal(cause="unknown-x", evidence=[a.splitlines()[1]])]
    sig_b = [Signal(cause="unknown-x", evidence=[b.splitlines()[1]])]
    ca = ClassifyResult(primary_cause="unknown-x", signals=sig, grade=Grade.OK, fixer_hints=[])
    cb = ClassifyResult(primary_cause="unknown-x", signals=sig_b, grade=Grade.OK, fixer_hints=[])
    fa = failure_from_classification(ca, a, None)
    fb = failure_from_classification(cb, b, None)
    assert fa.failure_fingerprint == fb.failure_fingerprint


def test_different_failures_have_different_fingerprints() -> None:
    f1 = classify_build(build(read_log("pyecharts-app.log")), None)
    f2 = classify_build(build(read_log("Open-Data-Catalog.log")), None)
    assert f1 and f2
    assert f1.failure_fingerprint != f2.failure_fingerprint


# ---------------------------------------------------------------------------
# Property: raw output is never modified
# ---------------------------------------------------------------------------


@settings(max_examples=100, deadline=None)
@given(raw=st.text(max_size=2000), manifest=st.one_of(st.none(), st.just("requirements.txt")))
def test_raw_output_never_modified(raw: str, manifest: str | None) -> None:
    classification = classify(raw)
    failure = failure_from_classification(classification, raw, manifest)
    assert failure.log_text == raw
    assert failure.install_manifest == manifest
    assert failure.primary_cause == classification.primary_cause
