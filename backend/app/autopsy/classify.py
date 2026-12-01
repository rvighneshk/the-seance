"""Apply rules from rules.py to build output and return a ClassifyResult.

Classifier behaviour
--------------------
* Input: the combined build output text, including ##STAGE / ##EXIT_ markers.
* Empty or whitespace-only output → primary "tool-error", no signals.
* The text is split at "##STAGE compile".  The primary cause is the first
  matching rule (table order) in the *install* part; if nothing matches there,
  the first match in the *compile* part.  If the split marker is absent,
  everything is treated as install text.
* Install-success gate: if the install part contains "##EXIT_INSTALL 0" that
  part is suppressed entirely — it yields no signals and is not searched for
  the primary cause.  Only the compile part is classified.  A missing exit
  marker counts as a failed install.
* Signals: every rule that matches in the gated text (install suppressed when
  succeeded, compile always included), in table order.  The primary is always
  one of the signals (placed first).
* Evidence: for each signal, up to 5 matching lines (non-empty, stripped,
  truncated to 200 chars).  An optional `scrub` callable (defaults to identity)
  is applied to each evidence line.
* If nothing matches: primary "unknown", signals empty.
"""
from __future__ import annotations

import re
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field

from app.autopsy.models import Grade, Signal
from app.autopsy.rules import RULES, Rule

# Marker that separates the install stage from the compile stage.
_COMPILE_MARKER = re.compile(r"##STAGE\s+compile", re.IGNORECASE)

# Marker indicating that the install stage exited successfully.
_EXIT_INSTALL_OK = re.compile(r"##EXIT_INSTALL\s+0", re.IGNORECASE)

# Sentinel grades for the two special non-rule outcomes.
_TOOL_ERROR_GRADE = Grade.SKIP
_UNKNOWN_GRADE = Grade.SKIP

# Default scrub function: identity.
_identity: Callable[[str], str] = lambda s: s  # noqa: E731


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


class ClassifyResult(BaseModel):
    """Frozen result of one classification run."""

    model_config = ConfigDict(frozen=True)

    primary_cause: str = Field(description="Primary cause identifier.")
    signals: list[Signal] = Field(
        default_factory=list,
        description="All matched causes in table order.",
    )
    grade: Grade = Field(description="Automation difficulty grade.")
    fixer_hints: list[str] = Field(
        default_factory=list,
        description="Fixer identifiers for the Ritual stage.",
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MAX_EVIDENCE = 5
_MAX_EVIDENCE_LINE_LEN = 200


def _evidence_lines(text: str, rule: Rule, scrub: Callable[[str], str]) -> list[str]:
    """Return up to 5 non-empty lines from *text* that match *rule*, scrubbed."""
    result: list[str] = []
    for raw_line in text.splitlines():
        if len(result) >= _MAX_EVIDENCE:
            break
        line = raw_line.strip()
        if not line:
            continue
        if rule.regex.search(line):
            scrubbed = scrub(line)[:_MAX_EVIDENCE_LINE_LEN]
            result.append(scrubbed)
    return result


def _last_nonempty_lines(text: str, n: int) -> list[str]:
    """Return up to *n* non-empty, stripped lines from the tail of *text*."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-n:]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def classify(
    output: str,
    *,
    scrub: Callable[[str], str] = _identity,
) -> ClassifyResult:
    """Classify *output* and return a :class:`ClassifyResult`.

    Parameters
    ----------
    output:
        The combined stdout+stderr from the sandbox build, including
        ``##STAGE`` and ``##EXIT_`` markers.
    scrub:
        Optional callable applied to each evidence line before it is stored.
        Defaults to the identity function; the real scrubber is injected in
        task 6.
    """
    # ------------------------------------------------------------------
    # 1. Empty / whitespace-only → tool-error
    # ------------------------------------------------------------------
    if not output or not output.strip():
        return ClassifyResult(
            primary_cause="tool-error",
            signals=[],
            grade=_TOOL_ERROR_GRADE,
            fixer_hints=[],
        )

    # ------------------------------------------------------------------
    # 2. Split at ##STAGE compile
    # ------------------------------------------------------------------
    match = _COMPILE_MARKER.search(output)
    if match:
        install_text = output[: match.start()]
        compile_text = output[match.start() :]
    else:
        install_text = output
        compile_text = ""

    # ------------------------------------------------------------------
    # 3. Install-success gate: if the install part contains ##EXIT_INSTALL 0
    #    treat it as producing no signals; classify only the compile part.
    # ------------------------------------------------------------------
    install_succeeded = bool(_EXIT_INSTALL_OK.search(install_text))
    if install_succeeded:
        # Suppress the install text from both primary selection and signals.
        install_text = ""

    # ------------------------------------------------------------------
    # 4. Find primary cause (install stage first, then compile)
    # ------------------------------------------------------------------
    primary_rule: Rule | None = None

    for rule in RULES:
        if rule.regex.search(install_text):
            primary_rule = rule
            break

    if primary_rule is None and compile_text:
        for rule in RULES:
            if rule.regex.search(compile_text):
                primary_rule = rule
                break

    # ------------------------------------------------------------------
    # 5. Collect all signals from the gated text, in table order.
    #    When the install succeeded, install_text is "" so only
    #    compile_text is searched.
    # ------------------------------------------------------------------
    gated_text = install_text + compile_text
    all_signals: list[Signal] = []
    primary_signal: Signal | None = None

    for rule in RULES:
        if rule.regex.search(gated_text):
            evidence = _evidence_lines(gated_text, rule, scrub)
            sig = Signal(cause=rule.cause, evidence=evidence)
            if primary_rule is not None and rule.cause == primary_rule.cause:
                primary_signal = sig
            else:
                all_signals.append(sig)

    # ------------------------------------------------------------------
    # 6. No match → unknown
    # ------------------------------------------------------------------
    if primary_rule is None:
        last_lines = _last_nonempty_lines(gated_text, _MAX_EVIDENCE)
        scrubbed = [scrub(ln)[:_MAX_EVIDENCE_LINE_LEN] for ln in last_lines]
        return ClassifyResult(
            primary_cause="unknown",
            signals=[],
            grade=_UNKNOWN_GRADE,
            fixer_hints=[],
        )

    # ------------------------------------------------------------------
    # 7. Build ordered signal list: primary first, rest in table order
    # ------------------------------------------------------------------
    assert primary_signal is not None
    ordered_signals = [primary_signal] + all_signals

    return ClassifyResult(
        primary_cause=primary_rule.cause,
        signals=ordered_signals,
        grade=primary_rule.grade,
        fixer_hints=list(primary_rule.fixer_hints),
    )
