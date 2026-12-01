"""modernize-packaging: make the project's own ``setup.py`` build on current setuptools.

* Removes the ``use_2to3`` and ``use_2to3_fixers`` keyword arguments from ``setup(...)``.
* Replaces ``from distutils.core import setup`` with ``from setuptools import setup``.

``setup.py`` is never executed or imported, and not parsed with ``ast`` (legacy files are
often Python 2). A small scanner walks the text, skipping strings and comments, to find
the top-level arguments of each ``setup(`` call, so every other character is preserved.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from app.fixers.base import FailureContext, FileEdit, Patch
from app.fixers.pins import normalize_name

PACKAGING_CAUSE = "packaging-breakage"
SETUP_FILE = "setup.py"
REMOVED_KWARGS = frozenset({"use_2to3", "use_2to3_fixers"})

_ERROR_IN_RE = re.compile(r"error in (\S+) setup command")
_OWN_NAME_RE = re.compile(r"\(from ([A-Za-z0-9][A-Za-z0-9._-]*)==")
_SETUP_CALL_RE = re.compile(r"(?<![\w.])(?:setuptools\.|distutils\.core\.)?setup\s*\(")
_KWARG_RE = re.compile(r"([A-Za-z_]\w*)\s*=(?!=)")
_NAME_ARG_RE = re.compile(r"""name\s*=\s*[uU]?(['"])([^'"\r\n]*)\1""")
_IMPORT_RE = re.compile(
    r"^([ \t]*)from[ \t]+distutils\.core[ \t]+import[ \t]+setup(?=[ \t]*(?:#[^\r\n]*)?\r?$)",
    re.MULTILINE,
)
_MAX_REMOVALS = 50


@dataclass(frozen=True)
class _Arg:
    first: int  # first significant char (outside whitespace/comments); -1 if the segment is empty
    last_end: int  # end of the last significant char
    delim: int  # index of the following top-level comma, or -1 when the call closes
    prev_delim: int  # index of the comma before this argument, or -1


def _skip_string(text: str, i: int) -> int:
    """Index just past the string literal starting at *i* (a quote char); -1 if unterminated."""
    quote = text[i]
    q = quote * 3 if text.startswith(quote * 3, i) else quote
    j = i + len(q)
    n = len(text)
    while j < n:
        if text[j] == "\\":
            j += 2
        elif text.startswith(q, j):
            return j + len(q)
        elif len(q) == 1 and text[j] == "\n":
            return -1
        else:
            j += 1
    return -1


def _scan_args(text: str, open_paren: int) -> list[_Arg] | None:
    """Top-level arguments of the call whose ``(`` is at *open_paren*; None if malformed."""
    args: list[_Arg] = []
    depth = 1
    first = -1
    last_end = -1
    prev_delim = -1
    i = open_paren + 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == "#":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if c in "'\"":
            j = _skip_string(text, i)
            if j < 0:
                return None
            if depth == 1 and first < 0:
                first = i
            last_end = j
            i = j
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append(_Arg(first, last_end, -1, prev_delim))
                return args
        elif c == "," and depth == 1:
            args.append(_Arg(first, last_end, i, prev_delim))
            first, last_end, prev_delim = -1, -1, i
            i += 1
            continue
        if not c.isspace():
            if depth == 1 and first < 0:
                first = i
            last_end = i + 1
        i += 1
    return None


def _eol_end(text: str, i: int) -> int | None:
    """If only blanks and a comment remain on the line from *i*, return the index after its newline."""
    n = len(text)
    while i < n and text[i] in " \t\r":
        i += 1
    if i < n and text[i] == "#":
        j = text.find("\n", i)
        i = n if j < 0 else j
    if i >= n:
        return n
    return i + 1 if text[i] == "\n" else None


def _remove_arg(text: str, arg: _Arg) -> str:
    """Delete one argument together with the comma that belongs to it."""
    if arg.delim >= 0:
        line_start = text.rfind("\n", 0, arg.first) + 1
        own_line = line_start > arg.prev_delim and not text[line_start : arg.first].strip()
        eol_end = _eol_end(text, arg.delim + 1)
        if own_line and eol_end is not None:
            return text[:line_start] + text[eol_end:]
        start, end = arg.first, arg.delim + 1
        after = end
        while after < len(text) and text[after] in " \t":
            after += 1
        if eol_end is not None or text[after : after + 1] == ")":  # nothing else follows
            while start > 0 and text[start - 1] in " \t":
                start -= 1
        else:
            while end < len(text) and text[end] in " \t":
                end += 1
        return text[:start] + text[end:]
    start = arg.prev_delim if arg.prev_delim >= 0 else arg.first
    return text[:start] + text[arg.last_end :]


def _non_code_spans(text: str) -> list[tuple[int, int]]:
    """Spans of comments and string literals, so lookalikes inside them are ignored."""
    spans: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "#" or c in "'\"":
            j = text.find("\n", i) if c == "#" else _skip_string(text, i)
            if j < 0:
                j = text.find("\n", i)
                j = n if j < 0 else j
            spans.append((i, j))
            i = j
        else:
            i += 1
    return spans


def _in_spans(spans: list[tuple[int, int]], pos: int) -> bool:
    k = bisect_right([s for s, _ in spans], pos) - 1
    return k >= 0 and spans[k][0] <= pos < spans[k][1]


def _strip_one(text: str) -> str | None:
    """Remove one removable keyword argument from any ``setup(`` call, or None if none left."""
    spans = _non_code_spans(text)
    for m in _SETUP_CALL_RE.finditer(text):
        if _in_spans(spans, m.start()):
            continue
        if text[: m.start()].rstrip().endswith("def"):
            continue
        args = _scan_args(text, m.end() - 1)
        if args is None:
            continue
        for arg in args:
            if arg.first < 0:
                continue
            kw = _KWARG_RE.match(text, arg.first)
            if kw and kw.group(1) in REMOVED_KWARGS:
                return _remove_arg(text, arg)
    return None


def remove_2to3_kwargs(source: str) -> str:
    """*source* without ``use_2to3``/``use_2to3_fixers`` arguments in ``setup(...)`` calls."""
    for _ in range(_MAX_REMOVALS):
        new = _strip_one(source)
        if new is None:
            break
        source = new
    return source


def replace_distutils_import(source: str) -> str:
    return _IMPORT_RE.sub(r"\1from setuptools import setup", source)


def modernize_setup(source: str) -> str:
    return replace_distutils_import(remove_2to3_kwargs(source))


def project_name(source: str) -> str | None:
    """Literal ``name='...'`` argument of the first ``setup(`` call, if any."""
    for m in _SETUP_CALL_RE.finditer(source):
        args = _scan_args(source, m.end() - 1)
        for arg in args or []:
            if arg.first >= 0:
                nm = _NAME_ARG_RE.match(source, arg.first)
                if nm:
                    return nm.group(2)
    return None


def _failure_origin(log: str) -> str:
    """'own', 'foreign', 'unknown' (decide with setup.py) or 'none' (log is unrelated)."""
    m = _ERROR_IN_RE.search(log)
    if m is None:
        return "own" if "use_2to3" in log else "none"
    own = _OWN_NAME_RE.search(log)
    if own is None:
        return "unknown"
    return "own" if normalize_name(m.group(1)) == normalize_name(own.group(1)) else "foreign"


class ModernizePackaging:
    id = "modernize-packaging"

    def matches(self, failure: FailureContext) -> bool:
        return failure.primary_cause == PACKAGING_CAUSE and _failure_origin(failure.log_text) in (
            "own",
            "unknown",
        )

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        if failure.primary_cause != PACKAGING_CAUSE:
            return None
        origin = _failure_origin(failure.log_text)
        if origin in ("foreign", "none"):
            return None
        try:
            text = (Path(workspace) / SETUP_FILE).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if origin == "unknown":
            named = _ERROR_IN_RE.search(failure.log_text)
            own_name = project_name(text)
            if named is None or own_name is None:
                return None
            if normalize_name(named.group(1)) != normalize_name(own_name):
                return None

        new_text = modernize_setup(text)
        if new_text == text:
            return None
        return Patch(
            fixer_id=self.id,
            description=(
                "Remove use_2to3/use_2to3_fixers from setup() and use setuptools instead of "
                f"distutils in {SETUP_FILE}"
            ),
            evidence=self._evidence(failure),
            file_edits=(FileEdit(kind="write_file", path=SETUP_FILE, content=new_text),),
        )

    @staticmethod
    def _evidence(failure: FailureContext) -> str:
        for signal in failure.signals:
            if signal.cause == failure.primary_cause and signal.evidence:
                return signal.evidence[0]
        for line in failure.log_text.splitlines():
            if "use_2to3" in line or _ERROR_IN_RE.search(line):
                return line.strip()
        return "use_2to3 in setup.py"
