"""Requirement-file and setup.py parsing helpers for the fixers.

Nothing here executes repository code. Requirements text is parsed line by line and
rendering is byte-exact: ``render_requirements(parse_requirements(t)) == t`` for any
text, including comments, blank lines, ``-r``/option lines, CRLF endings and a
missing final newline. Edit helpers rewrite only the matching line(s) and leave every
other line object (and so every other output byte) untouched.

setup.py is scanned with a small tokenizer-style scanner (not ``ast``) because the
legacy files fixers see are often Python 2 and do not parse under Python 3.
"""
from __future__ import annotations

import ast
import dataclasses
import re
from dataclasses import dataclass
from typing import Iterable, Literal

LineKind = Literal["requirement", "comment", "blank", "include", "option", "continuation", "other"]

_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")
_EOL_RE = re.compile(r"(\r\n|\r|\n)$")
_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
_COMMENT_RE = re.compile(r"(?:^|\s)#")  # pip: a comment starts at '#' preceded by whitespace
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_INCLUDE_PREFIXES = ("-r", "-c", "--requirement", "--constraint")
_EGG_RE = re.compile(r"[#&]egg=([^&\s]+)")
_BAD_SPEC_CHARS = re.compile(r"[\r\n#;'\"\\]")


def normalize_name(name: str) -> str:
    """PEP 503 normalization: lower-case, runs of ``-``, ``_``, ``.`` become ``-``."""
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class ReqLine:
    """One physical line of a requirements file.

    ``raw_line`` excludes the line ending, which is kept in ``eol`` so rendering is
    exact. Only ``kind == "requirement"`` lines carry parsed fields.
    """

    raw_line: str
    line_number: int  # 1-based
    kind: LineKind = "other"
    eol: str = ""
    name: str | None = None  # as written; use normalized_name for matching
    specifiers: str = ""  # e.g. "==1.0,<2"; "" when unpinned
    extras: tuple[str, ...] = ()
    markers: str | None = None
    vcs_url: str | None = None  # any URL requirement, including any #egg= fragment
    editable: bool = False
    # span of the specifier text inside raw_line (empty span = insertion point)
    spec_span: tuple[int, int] = (0, 0)

    @property
    def normalized_name(self) -> str | None:
        return normalize_name(self.name) if self.name else None

    @property
    def text(self) -> str:
        return self.raw_line + self.eol


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def vcs_repo_name(url: str) -> str | None:
    """Project name for a URL requirement: ``#egg=`` if present, else the repo name."""
    m = _EGG_RE.search(url)
    if m:
        return m.group(1)
    path = url.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    last = path.rsplit("/", 1)[-1]
    if last.endswith(".git"):
        last = last[:-4]
    return last or None


def _parse_requirement_body(raw: str, base: int = 0) -> dict:
    """Parse the requirement part of a line. Returns kwargs for ReqLine, or {} if unparsable."""
    # Cut off a trailing comment and line-continuation backslash for analysis only.
    m = _COMMENT_RE.search(raw)
    body = raw[: m.start()] if m else raw
    stripped_end = len(body.rstrip())
    if body[:stripped_end].endswith("\\"):
        stripped_end = len(body[: stripped_end - 1].rstrip())
    body = body[:stripped_end]
    start = len(body) - len(body.lstrip())
    text = body[start:]
    if not text:
        return {}

    editable = False
    for flag in ("--editable", "-e"):
        if text.startswith(flag) and (len(text) == len(flag) or text[len(flag)] in " \t="):
            rest = text[len(flag):]
            offset = len(rest) - len(rest.lstrip(" \t="))
            start += len(flag) + offset
            text = rest.lstrip(" \t=")
            editable = True
            break

    # Bare URL requirement (git+https://..., hg+https://..., https://...).
    if _SCHEME_RE.match(text):
        url = text.split(None, 1)[0]
        marker = None
        tail = text[len(url):].strip()
        if tail.startswith(";"):
            marker = tail[1:].strip() or None
        egg = _EGG_RE.search(url)
        return {
            "name": egg.group(1) if egg else None,
            "vcs_url": url,
            "markers": marker,
            "editable": editable,
            "spec_span": (stripped_end, stripped_end),
        }

    nm = _NAME_RE.match(text)
    if not nm:
        return {}
    pos = start + nm.end()
    name = nm.group(0)
    rest = body[pos:]

    extras: tuple[str, ...] = ()
    em = re.match(r"\s*\[([^\]]*)\]", rest)
    if em:
        extras = tuple(x.strip() for x in em.group(1).split(",") if x.strip())
        pos += em.end()
        rest = body[pos:]

    marker = None
    semi = rest.find(";")
    head = rest if semi == -1 else rest[:semi]
    if semi != -1:
        marker = rest[semi + 1 :].strip() or None

    if head.strip().startswith("@"):
        url = head.strip()[1:].strip()
        return {
            "name": name,
            "extras": extras,
            "vcs_url": url or None,
            "markers": marker,
            "editable": editable,
            "spec_span": (pos, pos),
        }

    lead = len(head) - len(head.lstrip())
    spec_text = head.strip()
    s0 = pos + lead
    s1 = s0 + len(spec_text)
    if not spec_text:
        s0 = s1 = pos
    if spec_text and not re.match(r"^\(?\s*[<>=!~]", spec_text):
        return {}  # not a version specifier (e.g. stray words): leave line alone
    specifiers = re.sub(r"[\s()]", "", spec_text)
    return {
        "name": name,
        "extras": extras,
        "specifiers": specifiers,
        "markers": marker,
        "editable": editable,
        "spec_span": (s0, s1),
    }


def _classify(raw: str, number: int, eol: str, continuing: bool) -> ReqLine:
    if continuing:
        return ReqLine(raw, number, "continuation", eol)
    s = raw.strip()
    if not s:
        return ReqLine(raw, number, "blank", eol)
    if s.startswith("#"):
        return ReqLine(raw, number, "comment", eol)
    if s.startswith("-"):
        head = s.split(None, 1)[0].split("=", 1)[0]
        if head in _INCLUDE_PREFIXES or (not s.startswith("--") and s[1:2] in ("r", "c")):
            return ReqLine(raw, number, "include", eol)
        if head in ("-e", "--editable"):
            fields = _parse_requirement_body(raw)
            if fields:
                return ReqLine(raw, number, "requirement", eol, **fields)
            return ReqLine(raw, number, "other", eol)
        return ReqLine(raw, number, "option", eol)
    fields = _parse_requirement_body(raw)
    if not fields:
        return ReqLine(raw, number, "other", eol)
    return ReqLine(raw, number, "requirement", eol, **fields)


def _ends_with_backslash(raw: str) -> bool:
    m = _COMMENT_RE.search(raw)
    body = raw[: m.start()] if m else raw
    return body.rstrip().endswith("\\") and bool(body.strip())


def parse_requirements(text: str) -> list[ReqLine]:
    """Parse requirements text into line objects, one per physical line."""
    lines: list[ReqLine] = []
    continuing = False
    for number, chunk in enumerate(_LINE_RE.findall(text), start=1):
        em = _EOL_RE.search(chunk)
        eol = em.group(1) if em else ""
        raw = chunk[: len(chunk) - len(eol)]
        line = _classify(raw, number, eol, continuing)
        lines.append(line)
        continuing = line.kind not in ("comment", "blank") and _ends_with_backslash(raw)
    return lines


def render_requirements(lines: Iterable[ReqLine]) -> str:
    """Join lines back into text; inverse of :func:`parse_requirements`."""
    return "".join(line.text for line in lines)


# ---------------------------------------------------------------------------
# Edits (touch only the target package's lines)
# ---------------------------------------------------------------------------


def find_lines(lines: Iterable[ReqLine], name: str) -> list[ReqLine]:
    """Requirement lines for *name* (matched after normalization)."""
    want = normalize_name(name)
    return [ln for ln in lines if ln.kind == "requirement" and ln.normalized_name == want]


def _is_target(line: ReqLine, want: str) -> bool:
    return line.kind == "requirement" and line.normalized_name == want


def _renumber(lines: list[ReqLine]) -> list[ReqLine]:
    return [dataclasses.replace(ln, line_number=i) for i, ln in enumerate(lines, start=1)]


def _with_specifier(line: ReqLine, specifier: str | None) -> ReqLine:
    """Return *line* with its specifier replaced (or removed when None)."""
    if line.vcs_url is not None:
        return line  # URL requirements carry no version specifier
    s0, s1 = line.spec_span
    raw = line.raw_line
    if specifier is None:
        if s0 == s1:
            return line
        while s0 > 0 and raw[s0 - 1] in " \t":
            s0 -= 1
        new_raw = raw[:s0] + raw[s1:]
    else:
        if _BAD_SPEC_CHARS.search(specifier) or not specifier.strip():
            raise ValueError(f"invalid specifier {specifier!r}")
        new_raw = raw[:s0] + specifier.strip() + raw[s1:]
    parsed = _classify(new_raw, line.line_number, line.eol, False)
    return parsed


def set_specifier(lines: Iterable[ReqLine], name: str, specifier: str | None) -> list[ReqLine]:
    """Replace (or, with ``None``, remove) the specifier on every line for *name*.

    All other lines are returned as the very same objects.
    """
    want = normalize_name(name)
    return [_with_specifier(ln, specifier) if _is_target(ln, want) else ln for ln in lines]


def remove_specifier(lines: Iterable[ReqLine], name: str) -> list[ReqLine]:
    """Drop the version pin of *name* (``foo==1.0 ; m  # c`` -> ``foo ; m  # c``)."""
    return set_specifier(lines, name, None)


def remove_requirement(lines: Iterable[ReqLine], name: str) -> list[ReqLine]:
    """Delete the line(s) for *name*; remaining lines are renumbered."""
    want = normalize_name(name)
    kept: list[ReqLine] = []
    drop_continuations = False
    for ln in lines:
        if drop_continuations and ln.kind == "continuation":
            continue
        drop_continuations = False
        if _is_target(ln, want):
            drop_continuations = _ends_with_backslash(ln.raw_line)
            continue
        kept.append(ln)
    return _renumber(kept)


# ---------------------------------------------------------------------------
# setup.py literals
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SetupLiteral:
    """A string literal found in a requirement list of a setup.py."""

    value: str
    start: int  # offset of the literal (including any string prefix and quotes)
    end: int  # offset just past the closing quote
    line_number: int
    keyword: str

    @property
    def requirement(self) -> ReqLine:
        return parse_requirements(self.value)[0] if self.value else ReqLine("", 1, "blank")

    @property
    def name(self) -> str | None:
        return self.requirement.name


_ASSIGN_RE = re.compile(r"\b(?P<kw>{kw})\s*=(?!=)\s*[\[(]")
_CALL_RE = re.compile(r"\b(?P<kw>{kw})\s*\.\s*(?:append|extend)\s*\(")
_DEFAULT_KEYWORDS = ("install_requires",)


def _scan_strings(src: str, i: int) -> list[tuple[int, int]]:
    """Spans of string literals from just after an opening bracket to its match."""
    depth = 1
    n = len(src)
    out: list[tuple[int, int]] = []
    while i < n:
        c = src[i]
        if c == "#":
            j = src.find("\n", i)
            i = n if j == -1 else j
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                break
        elif c in "'\"":
            p = i
            while p > 0 and i - p < 2 and src[p - 1] in "rRuUbBfF":
                p -= 1
            if p > 0 and (src[p - 1].isalnum() or src[p - 1] == "_"):
                p = i
            q = c * 3 if src.startswith(c * 3, i) else c
            j = i + len(q)
            while j < n and not src.startswith(q, j):
                j += 2 if src[j] == "\\" else 1
            if j >= n:
                break
            end = j + len(q)
            out.append((p, end))
            i = end
            continue
        i += 1
    return out


def find_setup_requirements(
    source: str, keywords: tuple[str, ...] = _DEFAULT_KEYWORDS
) -> list[SetupLiteral]:
    """Find requirement-string literals for the given keywords without executing *source*.

    Recognises ``kw = [...]``, ``kw=[...]`` (also tuples), ``kw.append('x')`` and
    ``kw.extend([...])``. Strings that do not look like requirements are skipped.
    """
    kws = "|".join(re.escape(k) for k in keywords)
    patterns = [
        re.compile(_ASSIGN_RE.pattern.replace("{kw}", kws)),
        re.compile(_CALL_RE.pattern.replace("{kw}", kws)),
    ]
    found: dict[int, SetupLiteral] = {}
    for pat in patterns:
        for m in pat.finditer(source):
            for start, end in _scan_strings(source, m.end()):
                token = source[start:end]
                if re.match(r"^[rRuU]*['\"]", token) is None:
                    continue  # bytes / f-strings are not requirement literals
                try:
                    value = ast.literal_eval(token)
                except (ValueError, SyntaxError):
                    continue
                if not isinstance(value, str) or not _NAME_RE.match(value.strip() or "-"):
                    continue
                found[start] = SetupLiteral(
                    value, start, end, source.count("\n", 0, start) + 1, m.group("kw")
                )
    return [found[k] for k in sorted(found)]


def set_setup_specifier(
    source: str,
    name: str,
    specifier: str | None,
    keywords: tuple[str, ...] = _DEFAULT_KEYWORDS,
) -> str:
    """Replace or remove the specifier of *name* inside setup.py requirement literals.

    Only the matching string literals change; every other character is preserved.
    """
    want = normalize_name(name)
    out = source
    for lit in sorted(find_setup_requirements(source, keywords), key=lambda x: -x.start):
        line = lit.requirement
        if not _is_target(line, want):
            continue
        new_line = _with_specifier(line, specifier)
        if new_line.raw_line == lit.value:
            continue
        token = source[lit.start : lit.end]
        quote_at = re.search(r"['\"]", token).start()  # type: ignore[union-attr]
        q = 3 if token[quote_at : quote_at + 3] in ('"""', "'''") else 1
        quote = token[quote_at : quote_at + q]
        prefix = token[:quote_at]
        if "r" in prefix.lower() and ("\\" in new_line.raw_line):
            continue
        out = out[: lit.start] + prefix + quote + new_line.raw_line + quote + out[lit.end :]
    return out
