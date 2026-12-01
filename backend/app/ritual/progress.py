"""Failure fingerprints: decide whether a rebuild changed the failure (R5.1).

``fingerprint(cause, line)`` is the sha256 of ``cause + "|" + normalize(line)``.
``normalize`` hides what changes between runs of the *same* failure (temporary
directory names, hashes, line numbers, versions) and keeps what identifies it
(package and module names, error text), so a different missing module gives a
different fingerprint.

Normalization steps, in order:

1. lower-case;
2. temporary paths become ``<tmp>``: ``/tmp/...``, ``/var/tmp/...``, ``/private/tmp/...``
   and Windows ``<drive>:\\...\\temp\\...``;
3. hex strings of 8 or more characters (``[0-9a-f]``, digits-only runs included) become
   ``<h>``;
4. every run of digits becomes ``<n>``;
5. whitespace is collapsed to single spaces and trimmed.

The placeholders are lower-case on purpose: step 1 would turn upper-case ``N``/``H``
into letters on a second pass, and ``normalize`` must be idempotent.
"""
from __future__ import annotations

import hashlib
import re

TMP_PLACEHOLDER = "<tmp>"
HEX_PLACEHOLDER = "<h>"
NUM_PLACEHOLDER = "<n>"

# After lower-casing. Not preceded by a word char, '/', '.' or '-' so that
# "work/tmp/x" or "foo/tmp/x" are not mistaken for a temp directory.
_POSIX_TMP_RE = re.compile(r"(?<![\w/.\-])/(?:private/)?(?:var/)?tmp/\S+")
_WINDOWS_TMP_RE = re.compile(r"(?<![\w])[a-z]:[\\/](?:[^\s\\/]+[\\/])*?temp[\\/]\S+")
_HEX_RE = re.compile(r"(?<![0-9a-z])[0-9a-f]{8,}(?![0-9a-z])")
_DIGITS_RE = re.compile(r"\d+")
_SPACE_RE = re.compile(r"\s+")


def normalize(line: str) -> str:
    """Normalize one log/evidence line for fingerprinting (idempotent)."""
    text = line.lower()
    text = _POSIX_TMP_RE.sub(TMP_PLACEHOLDER, text)
    text = _WINDOWS_TMP_RE.sub(TMP_PLACEHOLDER, text)
    text = _HEX_RE.sub(HEX_PLACEHOLDER, text)
    text = _DIGITS_RE.sub(NUM_PLACEHOLDER, text)
    return _SPACE_RE.sub(" ", text).strip()


def fingerprint(primary_cause: str, first_evidence_line: str | None) -> str:
    """sha256 hex of ``primary_cause|normalize(first_evidence_line)``."""
    payload = f"{primary_cause}|{normalize(first_evidence_line or '')}"
    return hashlib.sha256(payload.encode("utf-8", errors="surrogatepass")).hexdigest()
