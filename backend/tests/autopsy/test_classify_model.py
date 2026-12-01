"""Model-based Hypothesis test for the classifier — task 5.3.

Strategy
--------
Inputs are built from real material: lines sampled from every .log fixture in
backend/tests/fixtures/logs/, shuffled and repeated, with an optional
"##STAGE compile" line inserted at a random position, and optional random
Unicode text lines added to the mix.

A reference implementation lives here, written from scratch against the
patterns in design.md using only ``re``.  It does NOT import rules.py or
classify.py so the test is a true independent check.

Assertions for every generated text
------------------------------------
1. classifier.primary_cause  == reference.primary
2. {s.cause for s in classifier.signals} == reference.signals  (as a set)
3. classifier.primary_cause in {s.cause for s in classifier.signals}
   (unless both are "unknown" or "tool-error", which have no signals list)
4. every evidence line in every signal matches the regex of that signal
5. len(signal.evidence) <= 5  for every signal

Disagreement policy
-------------------
If the classifier and the reference ever disagree the test fails with a
minimal falsifying example, noting which one appears correct.  Neither
implementation is changed inside this file.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import given, note, settings
from hypothesis import strategies as st

# ---------------------------------------------------------------------------
# Path setup
# ---------------------------------------------------------------------------

# Put backend/ on sys.path so ``app.*`` imports work.
_BACKEND = Path(__file__).parent.parent.parent
sys.path.insert(0, str(_BACKEND))

from app.autopsy.classify import classify  # noqa: E402

# ---------------------------------------------------------------------------
# Fixture lines corpus
# ---------------------------------------------------------------------------

_FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "logs"


def _load_corpus() -> list[str]:
    """Return every non-empty line from every .log fixture, deduplicated."""
    seen: set[str] = set()
    lines: list[str] = []
    for path in sorted(_FIXTURES_DIR.glob("*.log")):
        for raw in path.read_text(encoding="utf-8").splitlines():
            stripped = raw.strip()
            if stripped and stripped not in seen:
                seen.add(stripped)
                lines.append(stripped)
    return lines


_CORPUS: list[str] = _load_corpus()

# Sanity check: corpus must be non-empty for the strategy to work.
assert _CORPUS, "No lines found in fixture logs — check the fixtures directory."


# ---------------------------------------------------------------------------
# Reference implementation
# ---------------------------------------------------------------------------
# Patterns copied verbatim from design.md "Exact patterns", compiled once.
# Case-insensitive throughout.  Order matches the rule table.

_REF_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "install-timeout",
        re.compile(r"__TIMEOUT__", re.IGNORECASE),
    ),
    (
        "removed-stdlib",
        re.compile(
            r"No module named '(?:distutils|imp|asyncore|asynchat|smtpd|cgi)'",
            re.IGNORECASE,
        ),
    ),
    (
        "native-build-failure",
        re.compile(
            r"Failed building wheel"
            r"|pg_config executable not found"
            r"|error: command '.*(?:gcc|cc)' failed"
            r"|fatal error: .*\.h: No such file"
            r"|Microsoft Visual C\+\+"
            r"|pkg-config --exists"
            r"|mysql_config",
            re.IGNORECASE,
        ),
    ),
    (
        "python2-syntax",
        re.compile(
            r"Missing parentheses in call to"
            r"|SyntaxError: (?:invalid syntax|multiple exception types|leading zeros)"
            r"|Python 2"
            r"|print statement",
            re.IGNORECASE,
        ),
    ),
    (
        "dead-vcs-dependency",
        re.compile(
            r"Cannot find command '(?:hg|svn|bzr)'"
            r"|bitbucket\.org/.+(?:hg|mercurial)"
            r"|git://github\.com"
            r"|The unauthenticated git protocol",
            re.IGNORECASE,
        ),
    ),
    (
        "package-not-found",
        re.compile(
            r"No matching distribution found"
            r"|Could not find a version that satisfies"
            r"|ResolutionImpossible"
            r"|Could not find a version",
            re.IGNORECASE,
        ),
    ),
    (
        "packaging-breakage",
        re.compile(
            r"pkg_resources"
            r"|Invalid version"
            r"|invalid requirement"
            r"|InvalidVersion"
            r"|InvalidSpecifier"
            r"|use_2to3"
            r"|error in .* setup command",
            re.IGNORECASE,
        ),
    ),
    (
        "undeclared-build-dependency",
        re.compile(
            r"ModuleNotFoundError: No module named '[^']+'",
            re.IGNORECASE,
        ),
    ),
]

_COMPILE_MARKER_RE = re.compile(r"##STAGE\s+compile", re.IGNORECASE)
_EXIT_INSTALL_OK_RE = re.compile(r"##EXIT_INSTALL\s+0", re.IGNORECASE)

_MAX_EVIDENCE = 5


class _RefResult(NamedTuple):
    primary: str       # cause string or "unknown" or "tool-error"
    signals: set[str]  # all matching causes, in any order


def _ref_classify(text: str) -> _RefResult:
    """Reference classifier.  Implements stage-aware primary selection and
    signal collection using only ``re`` against the patterns in design.md.

    Mirrors the logic described in the design:
    - Empty / whitespace-only → "tool-error", no signals.
    - Split at "##STAGE compile".  Install-success gate: if the install part
      contains "##EXIT_INSTALL 0", suppress it (treat as empty); only the
      compile part is classified.
    - First matching rule in the (gated) install part is primary; if nothing
      matches there, first match in the compile part.
    - Every rule that matches in the gated text is a signal.
    - If nothing matches → "unknown", no signals.
    """
    if not text or not text.strip():
        return _RefResult(primary="tool-error", signals=set())

    # Split at the compile stage marker.
    m = _COMPILE_MARKER_RE.search(text)
    if m:
        install_text = text[: m.start()]
        compile_text = text[m.start() :]
    else:
        install_text = text
        compile_text = ""

    # Install-success gate.
    if _EXIT_INSTALL_OK_RE.search(install_text):
        install_text = ""

    gated_text = install_text + compile_text

    # Primary: first matching rule in install, then compile.
    primary: str | None = None
    for cause, regex in _REF_RULES:
        if regex.search(install_text):
            primary = cause
            break

    if primary is None and compile_text:
        for cause, regex in _REF_RULES:
            if regex.search(compile_text):
                primary = cause
                break

    # Signals: every rule that matches in the gated text.
    signals: set[str] = {
        cause for cause, regex in _REF_RULES if regex.search(gated_text)
    }

    if primary is None:
        return _RefResult(primary="unknown", signals=set())

    return _RefResult(primary=primary, signals=signals)


def _ref_regex_for(cause: str) -> re.Pattern[str]:
    """Return the reference regex for a given cause name."""
    for c, rx in _REF_RULES:
        if c == cause:
            return rx
    raise KeyError(cause)


# ---------------------------------------------------------------------------
# Hypothesis strategy
# ---------------------------------------------------------------------------

# Lines that ##STAGE markers / exit markers so the strategy can optionally
# embed them without confusion.
_STAGE_MARKER = "##STAGE compile"


def _build_input_strategy() -> st.SearchStrategy[str]:
    """Build a text strategy from real fixture lines plus optional Unicode noise.

    - Sample 1–40 lines from the corpus (with replacement, so lines repeat).
    - Optionally insert ``##STAGE compile`` at a random position.
    - Optionally mix in random Unicode text() lines (1–5 of them).
    - Join with newlines.
    """
    # Lines sampled from the real corpus
    corpus_lines: st.SearchStrategy[list[str]] = st.lists(
        st.sampled_from(_CORPUS),
        min_size=1,
        max_size=40,
    )

    # Random Unicode lines that are unlikely to match any rule (but might —
    # that's fine; the reference will handle them the same way).
    unicode_lines: st.SearchStrategy[list[str]] = st.lists(
        st.text(min_size=0, max_size=80),
        min_size=0,
        max_size=5,
    )

    # Whether to insert ##STAGE compile at all, and where.
    insert_stage: st.SearchStrategy[bool] = st.booleans()

    @st.composite
    def _strategy(draw: st.DrawFn) -> str:
        base = draw(corpus_lines)
        extra = draw(unicode_lines)
        do_insert = draw(insert_stage)

        all_lines: list[str] = list(base) + extra

        if do_insert and all_lines:
            pos = draw(st.integers(min_value=0, max_value=len(all_lines)))
            all_lines.insert(pos, _STAGE_MARKER)

        return "\n".join(all_lines)

    return _strategy()


_INPUT_STRATEGY: st.SearchStrategy[str] = _build_input_strategy()


# ---------------------------------------------------------------------------
# Model-based property test
# ---------------------------------------------------------------------------


@given(text=_INPUT_STRATEGY)
@settings(max_examples=500)
def test_classifier_matches_reference(text: str) -> None:
    """For every generated text the classifier must agree with the reference on
    primary cause and signal set.

    Additional invariants checked on every example:
    - primary_cause is in the signal set (unless it is "unknown" or "tool-error").
    - each evidence line in every signal matches that signal's regex.
    - each signal has at most 5 evidence lines.

    If the classifier and the reference ever disagree, the test fails and prints
    the minimal falsifying example together with a note about which result looks
    correct.
    """
    ref = _ref_classify(text)
    got = classify(text)

    # --- agreement checks ---------------------------------------------------

    signal_causes = {s.cause for s in got.signals}

    # 1. primary cause must match the reference.
    if got.primary_cause != ref.primary:
        # Provide a diagnosis before asserting so Hypothesis prints it.
        note(f"Input text:\n{text!r}")
        note(f"Reference result: primary={ref.primary!r}, signals={ref.signals!r}")
        note(f"Classifier result: primary={got.primary_cause!r}, signals={signal_causes!r}")

        # Heuristic: whichever agrees with the stage-aware split description in
        # design.md is likely correct.  We report rather than change either.
        m = _COMPILE_MARKER_RE.search(text)
        if m:
            install_part = text[: m.start()]
            install_match = next(
                (c for c, rx in _REF_RULES if rx.search(install_part)), None
            )
            note(
                f"Stage split present.  First match in install part: {install_match!r}."
                f"  Design.md says install-stage match wins → reference looks correct."
            )
        else:
            note("No ##STAGE compile marker.  Entire text is install part.")

        assert got.primary_cause == ref.primary, (
            f"Primary mismatch: classifier={got.primary_cause!r}, "
            f"reference={ref.primary!r}"
        )

    # 2. signal set must match the reference.
    if signal_causes != ref.signals:
        note(f"Input text:\n{text!r}")
        note(f"Reference signals: {ref.signals!r}")
        note(f"Classifier signals: {signal_causes!r}")
        note(f"Classifier primary: {got.primary_cause!r}")
        note(f"Reference primary: {ref.primary!r}")
        assert signal_causes == ref.signals, (
            f"Signal set mismatch: classifier={signal_causes!r}, "
            f"reference={ref.signals!r}"
        )

    # --- invariant checks (independent of reference) ------------------------

    # 3. primary is in signals (for rule-based outcomes).
    if got.primary_cause not in ("unknown", "tool-error"):
        assert got.primary_cause in signal_causes, (
            f"primary_cause={got.primary_cause!r} is not in signals={signal_causes!r}"
        )

    # 4. every evidence line matches its signal's regex and 5. max 5 lines.
    for signal in got.signals:
        assert len(signal.evidence) <= _MAX_EVIDENCE, (
            f"Signal {signal.cause!r} has {len(signal.evidence)} evidence lines "
            f"(max is {_MAX_EVIDENCE})"
        )
        try:
            rule_rx = _ref_regex_for(signal.cause)
        except KeyError:
            # cause is a special value like "unknown" or "tool-error"; skip regex check.
            continue
        for line in signal.evidence:
            assert rule_rx.search(line), (
                f"Evidence line {line!r} does not match the regex for "
                f"signal {signal.cause!r}"
            )
