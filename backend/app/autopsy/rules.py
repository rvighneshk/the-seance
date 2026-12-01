"""Ordered cause rules: (cause, regex_pattern, grade, fixer_hints).

Adding a new cause is a one-line change here plus a golden fixture.

Each entry is a tuple:
    (cause: str, pattern: str, grade: Grade, fixer_hints: list[str])

Patterns are matched case-insensitively against the build output text.
Order matters: the first match in the install stage is the primary cause.
"""
from __future__ import annotations

import re

from app.autopsy.models import Grade

# ---------------------------------------------------------------------------
# Rule table
# (cause, raw_pattern, grade, fixer_hints)
# ---------------------------------------------------------------------------

_RAW_RULES: list[tuple[str, str, Grade, list[str]]] = [
    (
        "install-timeout",
        r"__TIMEOUT__",
        Grade.SKIP,
        [],
    ),
    (
        "removed-stdlib",
        r"No module named '(?:distutils|imp|asyncore|asynchat|smtpd|cgi)'",
        Grade.GOOD,
        ["shim-distutils", "bump-setuptools"],
    ),
    (
        "native-build-failure",
        (
            r"Failed building wheel"
            r"|pg_config executable not found"
            r"|error: command '.*(?:gcc|cc)' failed"
            r"|fatal error: .*\.h: No such file"
            r"|Microsoft Visual C\+\+"
            r"|pkg-config --exists"
            r"|mysql_config"
        ),
        Grade.HARD,
        ["swap-binary-wheel", "relax-pins", "apt-deps"],
    ),
    (
        "python2-syntax",
        (
            r"Missing parentheses in call to"
            r"|SyntaxError: (?:invalid syntax|multiple exception types|leading zeros)"
            r"|Python 2"
            r"|print statement"
        ),
        Grade.GOOD,
        ["py2to3", "fix-octal"],
    ),
    (
        "dead-vcs-dependency",
        (
            r"Cannot find command '(?:hg|svn|bzr)'"
            r"|bitbucket\.org/.+(?:hg|mercurial)"
            r"|git://github\.com"
            r"|The unauthenticated git protocol"
        ),
        Grade.GOOD,
        ["replace-vcs-dep"],
    ),
    (
        "package-not-found",
        (
            r"No matching distribution found"
            r"|Could not find a version that satisfies"
            r"|ResolutionImpossible"
            r"|Could not find a version"
        ),
        Grade.GOOD,
        ["relax-pins", "rename-package"],
    ),
    (
        "packaging-breakage",
        (
            r"pkg_resources"
            r"|Invalid version"
            r"|invalid requirement"
            r"|InvalidVersion"
            r"|InvalidSpecifier"
            r"|use_2to3"
            r"|error in .* setup command"
        ),
        Grade.OK,
        ["modernize-packaging", "drop-invalid-spec"],
    ),
    (
        "undeclared-build-dependency",
        r"ModuleNotFoundError: No module named '[^']+'",
        Grade.OK,
        ["preinstall-build-dep", "bump-dependency"],
    ),
]

# ---------------------------------------------------------------------------
# Compiled rule objects
# ---------------------------------------------------------------------------


class Rule:
    """A single compiled classification rule."""

    __slots__ = ("cause", "pattern", "regex", "grade", "fixer_hints")

    def __init__(
        self,
        cause: str,
        pattern: str,
        grade: Grade,
        fixer_hints: list[str],
    ) -> None:
        self.cause = cause
        self.pattern = pattern
        self.regex = re.compile(pattern, re.IGNORECASE)
        self.grade = grade
        self.fixer_hints = fixer_hints

    def __repr__(self) -> str:
        return f"Rule(cause={self.cause!r}, grade={self.grade!r})"


# Compiled once at import time; treat as read-only.
RULES: list[Rule] = [
    Rule(cause, pattern, grade, fixer_hints)
    for cause, pattern, grade, fixer_hints in _RAW_RULES
]
