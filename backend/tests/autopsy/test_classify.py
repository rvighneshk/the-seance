"""Tests for backend/app/autopsy/classify.py — task 5.

Covers
------
5.1  Golden test: every .log in fixtures/logs/ is classified and compared
     with expected.json.  Primary cause must match exactly; signals as a set.
5.2  Hypothesis property tests:
     (1) deterministic — same text always gives same result.
     (2) rule-order invariance — two rules in install part → earlier is primary,
         both appear in signals.
     (3) stage priority — later rule in install part, earlier rule in compile
         part → install-stage rule is primary, both appear in signals.
     (4) noise lines appended to matching text never change the primary cause.
     (5) evidence never exceeds 5 lines per signal.
5.4  Install-success gate and false-positive removal:
     (a) successful install (##EXIT_INSTALL 0) with use_2to3 text → no signals.
     (b) same text with ##EXIT_INSTALL 1 → packaging-breakage.
     (c) pip warning text with "Please use pip<24.1" / "has invalid metadata"
         → no packaging-breakage signal.
     (d) Hypothesis property: install part with ##EXIT_INSTALL 0 and empty
         compile → unknown with no signals.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

# Put the backend/ directory on the path so imports resolve.
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.classify import classify
from app.autopsy.rules import RULES

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

FIXTURES = Path(__file__).parent.parent / "fixtures" / "logs"
EXPECTED_JSON = FIXTURES / "expected.json"


# ---------------------------------------------------------------------------
# 5.1  Golden tests
# ---------------------------------------------------------------------------


def _load_expected() -> dict[str, dict[str, object]]:
    return json.loads(EXPECTED_JSON.read_text(encoding="utf-8"))


def _all_log_names() -> list[str]:
    return [p.name for p in sorted(FIXTURES.glob("*.log"))]


class TestGolden:
    """Every .log in fixtures/logs/ must match expected.json exactly."""

    expected = _load_expected()
    log_names = _all_log_names()

    def test_every_log_has_entry(self) -> None:
        """Fail loudly if a .log has no entry in expected.json."""
        missing = [n for n in self.log_names if n not in self.expected]
        assert not missing, (
            f"The following .log files have no entry in expected.json:\n"
            + "\n".join(f"  {n}" for n in missing)
        )

    def test_every_entry_has_log(self) -> None:
        """Fail loudly if expected.json references a .log that does not exist."""
        log_set = set(self.log_names)
        phantom = [k for k in self.expected if k not in log_set]
        assert not phantom, (
            f"The following expected.json entries have no matching .log file:\n"
            + "\n".join(f"  {k}" for k in phantom)
        )

    @pytest.mark.parametrize("log_name", _all_log_names())
    def test_primary_cause(self, log_name: str) -> None:
        """Primary cause must match expected.json exactly."""
        exp = self.expected.get(log_name)
        if exp is None:
            pytest.fail(f"{log_name} has no entry in expected.json")

        text = (FIXTURES / log_name).read_text(encoding="utf-8")
        result = classify(text)

        assert result.primary_cause == exp["primary"], (
            f"{log_name}: expected primary={exp['primary']!r}, "
            f"got {result.primary_cause!r}"
        )

    @pytest.mark.parametrize("log_name", _all_log_names())
    def test_signals_as_set(self, log_name: str) -> None:
        """Signals (as a set of causes) must match expected.json."""
        exp = self.expected.get(log_name)
        if exp is None:
            pytest.fail(f"{log_name} has no entry in expected.json")

        text = (FIXTURES / log_name).read_text(encoding="utf-8")
        result = classify(text)

        got_set = {s.cause for s in result.signals}
        expected_set = set(exp["signals"])  # type: ignore[arg-type]
        assert got_set == expected_set, (
            f"{log_name}: expected signals={expected_set!r}, got {got_set!r}"
        )


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# A snippet for each rule that is guaranteed to match it and no earlier rule.
# (We build snippets that are as simple as possible to avoid accidental
# cross-matching.)
_RULE_SNIPPETS: dict[str, str] = {
    "install-timeout":           "__TIMEOUT__",
    "removed-stdlib":            "No module named 'distutils'",
    "native-build-failure":      "pg_config executable not found",
    "python2-syntax":            "Missing parentheses in call to 'print'",
    "dead-vcs-dependency":       "Cannot find command 'hg'",
    "package-not-found":         "No matching distribution found",
    "packaging-breakage":        "use_2to3 is invalid",
    "undeclared-build-dependency": "ModuleNotFoundError: No module named 'jupyterpip'",
}

# Lines that match no rule and do not affect the install-success gate (safe noise
# for property tests).
_NOISE_LINES = [
    "Downloading some-package-3.1.4-py3-none-any.whl",
    "Successfully installed some-package-3.1.4",
    "Looking in indexes: https://pypi.org/simple",
    "Requirement already satisfied: setuptools in /tmp/venv",
    "Using cached some_thing-1.0-py3-none-any.whl.metadata",
    "Building wheels for collected packages: xyz",
    "Created wheel for xyz",
    "##STAGE install",
    "##EXIT_COMPILE 0",
]


def _snippet(cause: str) -> str:
    return _RULE_SNIPPETS[cause]


def _cause_strategy(exclude: list[str] | None = None) -> st.SearchStrategy[str]:
    causes = [r.cause for r in RULES]
    if exclude:
        causes = [c for c in causes if c not in exclude]
    return st.sampled_from(causes)


def _noise_strategy() -> st.SearchStrategy[str]:
    """Lines that match no classification rule."""
    return st.lists(
        st.sampled_from(_NOISE_LINES),
        min_size=0,
        max_size=10,
    ).map(lambda lines: "\n".join(lines))


# ---------------------------------------------------------------------------
# 5.2  Hypothesis property tests
# ---------------------------------------------------------------------------


@given(
    cause=_cause_strategy(),
    noise=_noise_strategy(),
)
@settings(max_examples=200)
def test_classify_is_deterministic(cause: str, noise: str) -> None:
    """(1) Same text always produces the same result."""
    text = _snippet(cause) + "\n" + noise
    r1 = classify(text)
    r2 = classify(text)
    assert r1 == r2


@given(
    cause_a=_cause_strategy(),
    cause_b=_cause_strategy(),
)
@settings(max_examples=300)
def test_rule_order_invariance(cause_a: str, cause_b: str) -> None:
    """(2) With two rule snippets in the install part, the earlier table rule
    is primary and both appear in signals.
    """
    assume(cause_a != cause_b)

    # Determine which rule comes first in the table.
    order = {r.cause: i for i, r in enumerate(RULES)}
    first, second = (
        (cause_a, cause_b) if order[cause_a] < order[cause_b] else (cause_b, cause_a)
    )

    # Both snippets in the install section (no ##STAGE compile marker).
    text = _snippet(first) + "\n" + _snippet(second) + "\n"

    result = classify(text)

    assert result.primary_cause == first, (
        f"Expected primary={first!r} (earlier rule), got {result.primary_cause!r}"
    )
    signal_causes = {s.cause for s in result.signals}
    assert first in signal_causes, f"Signal {first!r} missing from {signal_causes}"
    assert second in signal_causes, f"Signal {second!r} missing from {signal_causes}"


@given(
    cause_install=_cause_strategy(),
    cause_compile=_cause_strategy(),
)
@settings(max_examples=300)
def test_stage_priority(cause_install: str, cause_compile: str) -> None:
    """(3) A snippet in the install part and a different earlier-rule snippet in
    the compile part → the install-stage cause is primary (even if the compile
    cause would rank higher in the table), and both appear in signals.
    """
    assume(cause_install != cause_compile)

    order = {r.cause: i for i, r in enumerate(RULES)}
    # For this property to be interesting we need the compile snippet to be an
    # *earlier* rule than the install snippet so we can verify stage priority
    # beats table order.
    assume(order[cause_compile] < order[cause_install])

    text = (
        _snippet(cause_install)
        + "\n"
        + "##STAGE compile\n"
        + _snippet(cause_compile)
        + "\n"
    )

    result = classify(text)

    assert result.primary_cause == cause_install, (
        f"Expected primary={cause_install!r} (install stage), "
        f"got {result.primary_cause!r}"
    )
    signal_causes = {s.cause for s in result.signals}
    assert cause_install in signal_causes, (
        f"Signal {cause_install!r} missing from {signal_causes}"
    )
    assert cause_compile in signal_causes, (
        f"Signal {cause_compile!r} missing from {signal_causes}"
    )


@given(
    cause=_cause_strategy(),
    noise=_noise_strategy(),
)
@settings(max_examples=200)
def test_noise_does_not_change_primary(cause: str, noise: str) -> None:
    """(4) Appending irrelevant noise lines never changes the primary cause."""
    base_text = _snippet(cause) + "\n"
    result_base = classify(base_text)
    primary_base = result_base.primary_cause

    noisy_text = base_text + noise + "\n"
    result_noisy = classify(noisy_text)

    assert result_noisy.primary_cause == primary_base, (
        f"Primary changed from {primary_base!r} to {result_noisy.primary_cause!r} "
        f"after appending noise"
    )


@given(
    cause=_cause_strategy(),
    noise=_noise_strategy(),
)
@settings(max_examples=200)
def test_evidence_never_exceeds_five_lines(cause: str, noise: str) -> None:
    """(5) Evidence lists in every signal must never contain more than 5 items."""
    # Repeat the matching snippet many times to give the classifier plenty of
    # candidate lines.
    text = ("\n".join([_snippet(cause)] * 20)) + "\n" + noise
    result = classify(text)
    for signal in result.signals:
        assert len(signal.evidence) <= 5, (
            f"Signal {signal.cause!r} has {len(signal.evidence)} evidence lines "
            f"(max is 5)"
        )


# ---------------------------------------------------------------------------
# 5.4  Install-success gate and false-positive removal
# ---------------------------------------------------------------------------

# Text that would trigger packaging-breakage if the install stage were not
# suppressed by ##EXIT_INSTALL 0.
_USE_2TO3_LINE = "error in django-guardian setup command: use_2to3 is invalid."

# Pip warning lines that the old pattern wrongly matched but must NOT match.
_PIP_WARNING_LINES = (
    "WARNING: Ignoring version 3.1.15 of celery since it has invalid metadata:\n"
    "Please use pip<24.1 if you need a version with this metadata.\n"
)


def test_install_success_gate_suppresses_signals() -> None:
    """(a) A successful install (##EXIT_INSTALL 0) suppresses all signals from
    the install part even when the text would otherwise match packaging-breakage.
    """
    text = (
        "##STAGE install\n"
        + _USE_2TO3_LINE + "\n"
        + "##EXIT_INSTALL 0\n"
        + "##STAGE compile\n"
        + "Compiling...\n"
    )
    result = classify(text)
    assert result.signals == [], (
        f"Expected no signals for a successful install, got {result.signals!r}"
    )
    assert result.primary_cause == "unknown", (
        f"Expected primary='unknown', got {result.primary_cause!r}"
    )


def test_install_failure_still_yields_signals() -> None:
    """(b) The same text with ##EXIT_INSTALL 1 (failed install) yields
    packaging-breakage because the gate is not triggered.
    """
    text = (
        "##STAGE install\n"
        + _USE_2TO3_LINE + "\n"
        + "##EXIT_INSTALL 1\n"
        + "##STAGE compile\n"
        + "Compiling...\n"
    )
    result = classify(text)
    signal_causes = {s.cause for s in result.signals}
    assert "packaging-breakage" in signal_causes, (
        f"Expected 'packaging-breakage' in signals, got {signal_causes!r}"
    )
    assert result.primary_cause == "packaging-breakage", (
        f"Expected primary='packaging-breakage', got {result.primary_cause!r}"
    )


def test_pip_warning_does_not_trigger_packaging_breakage() -> None:
    """(c) pip warning lines containing 'Please use pip<24.1' and
    'has invalid metadata' must not produce a packaging-breakage signal.

    These were false positives from the old pattern that included
    'Please use pip<' and 'invalid.*specifier'.
    """
    text = (
        "##STAGE install\n"
        + _PIP_WARNING_LINES
        + "##EXIT_INSTALL 0\n"
    )
    result = classify(text)
    signal_causes = {s.cause for s in result.signals}
    assert "packaging-breakage" not in signal_causes, (
        f"pip warning text should not trigger packaging-breakage; "
        f"got signals={signal_causes!r}"
    )


@given(
    install_noise=st.lists(
        st.sampled_from(_NOISE_LINES),
        min_size=0,
        max_size=10,
    ),
)
@settings(max_examples=200, deadline=None)
def test_install_success_gate_property(install_noise: list[str]) -> None:
    """(d) For any text whose install part contains ##EXIT_INSTALL 0 and whose
    compile part is empty, the classifier returns unknown with no signals.
    """
    install_body = "\n".join(install_noise)
    text = "##STAGE install\n" + install_body + "\n##EXIT_INSTALL 0\n"
    result = classify(text)
    assert result.primary_cause == "unknown", (
        f"Expected primary='unknown' for successful install with no compile, "
        f"got {result.primary_cause!r}"
    )
    assert result.signals == [], (
        f"Expected no signals for successful install with no compile, "
        f"got {result.signals!r}"
    )
