"""Scrub host paths, env variable values, and token patterns from log strings.

Three categories are removed:

1. Host filesystem paths
   - Windows absolute paths: ``C:\\Users\\name\\...`` → ``<workspace>``
   - POSIX home paths: ``/home/name/...`` or ``/Users/name/...`` → ``<home>``
   - POSIX tmp paths: ``/tmp/...`` → ``<workspace>``

2. Environment-variable values
   When an *env* mapping is supplied, any value whose key contains KEY, TOKEN,
   SECRET, or PASSWORD (case-insensitive) is replaced with ``<redacted>``.
   Matching is literal substring search, not regex, so values containing regex
   special characters are still found.

3. Token-like strings in the text itself
   - GitHub classic tokens:   ``ghp_`` + 36 alphanumeric/underscore chars
   - GitHub fine-grained PATs: ``github_pat_`` + 59+ alphanumeric/underscore chars
   - AWS access key IDs:       ``AKIA`` + 16 uppercase letters/digits
   - Google API keys:          ``AIza`` + 35 alphanumeric/underscore chars
   - Bearer tokens in headers: ``Bearer <token>`` (20–512 non-whitespace chars)
   - NAME=value pairs where NAME contains KEY, TOKEN, SECRET, or PASSWORD

All replacements use fixed placeholder strings so the function is idempotent:
running ``scrub`` twice produces the same result as running it once.
"""
from __future__ import annotations

import os
import re
from typing import Mapping

# ---------------------------------------------------------------------------
# Sensitive key name fragment (applied to both env-var names and inline NAME=value)
# ---------------------------------------------------------------------------

_SENSITIVE_NAME_RE = re.compile(
    r"KEY|TOKEN|SECRET|PASSWORD",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Compiled token patterns (each paired with its replacement placeholder)
# ---------------------------------------------------------------------------

# Order matters: more-specific patterns must precede more-general ones.
_TOKEN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # GitHub fine-grained PAT  (longer prefix, so must precede the classic ghp_ pattern)
    (
        re.compile(r"github_pat_[A-Za-z0-9_]{59,}", re.ASCII),
        "<github-token>",
    ),
    # GitHub classic PAT
    (
        re.compile(r"ghp_[A-Za-z0-9_]{36}", re.ASCII),
        "<github-token>",
    ),
    # AWS access key ID
    (
        re.compile(r"AKIA[A-Z0-9]{16}", re.ASCII),
        "<aws-key>",
    ),
    # Google API key
    (
        re.compile(r"AIza[A-Za-z0-9_\-]{35}", re.ASCII),
        "<google-key>",
    ),
    # Bearer token in an HTTP header or log line
    (
        re.compile(r"Bearer\s+(\S{20,512})", re.ASCII),
        "Bearer <redacted>",
    ),
    # NAME=value where NAME contains KEY, TOKEN, SECRET, or PASSWORD
    # Matches: NAME=value (up to the first whitespace or end of line)
    (
        re.compile(
            r"(?<![A-Za-z0-9_])([A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Za-z0-9_]*)=(\S+)",
            re.IGNORECASE,
        ),
        None,  # replacement is dynamic; handled below
    ),
]

# ---------------------------------------------------------------------------
# Host-path patterns
# ---------------------------------------------------------------------------

# Windows absolute path: a drive letter followed by :\ and at least one more character
_WIN_PATH_RE = re.compile(
    r"[A-Za-z]:\\(?:[^\s\"\',;|&<>]+)",
    re.IGNORECASE,
)

# POSIX /home/<name>/... or /Users/<name>/...
_POSIX_HOME_RE = re.compile(
    r"/(?:home|Users)/[^/\s\"\',;|&<>][^\s\"\',;|&<>]*",
)

# POSIX /tmp/...
_POSIX_TMP_RE = re.compile(
    r"/tmp/[^\s\"\',;|&<>]+",
)

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def scrub(text: str, env: Mapping[str, str] | None = None) -> str:
    """Return *text* with secrets and host-specific strings replaced.

    Parameters
    ----------
    text:
        The log string to sanitise.
    env:
        Optional mapping of environment variable names to values (e.g.
        ``os.environ``).  Values whose keys match KEY, TOKEN, SECRET, or
        PASSWORD are replaced with ``<redacted>``.  Pass ``None`` (the
        default) to skip env-value scrubbing.

    Returns
    -------
    str
        A new string with all identified secrets replaced.  The function is
        idempotent: ``scrub(scrub(text, env), env) == scrub(text, env)``.
    """
    result = text

    # 1. Env-variable values ------------------------------------------------
    if env:
        for name, value in env.items():
            if value and _SENSITIVE_NAME_RE.search(name):
                result = result.replace(value, "<redacted>")

    # 2. Token patterns in text ---------------------------------------------
    for pattern, placeholder in _TOKEN_PATTERNS:
        if placeholder is not None:
            result = pattern.sub(placeholder, result)
        else:
            # Dynamic replacement: keep the name, replace the value
            result = pattern.sub(
                lambda m: m.group(1) + "=<redacted>",
                result,
            )

    # 3. Host filesystem paths ----------------------------------------------
    result = _WIN_PATH_RE.sub("<workspace>", result)
    result = _POSIX_HOME_RE.sub("<home>", result)
    result = _POSIX_TMP_RE.sub("<workspace>", result)

    return result
