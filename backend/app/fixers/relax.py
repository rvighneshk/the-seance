"""relax-pins: loosen the pin of the one package named by the failure.

* Stdlib backports (``wsgiref``, ``argparse``, ``ordereddict``, ``importlib``): the
  requirement line is deleted from requirements files. Existence on PyPI is not checked.
* Any other package: the exact pin and upper bound are removed (``>=``, ``>`` and ``!=``
  clauses stay), in requirements files and in ``setup.py`` ``install_requires`` literals.
* Cause ``native-build-failure``: only the package named by "Failed building wheel for X"
  is considered, and the same pin/upper-bound removal applies when X is pinned.
* If the injected PyPI client reports the project does not exist (False), return None.

Lines of other packages are never touched. ``plan`` returns None when nothing would
change, which makes it idempotent (R1.5).
"""
from __future__ import annotations

import re
from pathlib import Path

from app.fixers.base import FailureContext, FileEdit, Patch, is_strict_requirement
from app.fixers.pins import (
    find_setup_requirements,
    normalize_name,
    parse_requirements,
    remove_requirement,
    render_requirements,
    set_setup_specifier,
    set_specifier,
)
from app.fixers.pypi import PyPIClient

NATIVE_CAUSE = "native-build-failure"
RELAX_CAUSES = frozenset({"package-not-found", "packaging-breakage", NATIVE_CAUSE})
STDLIB_BACKPORTS = frozenset({"wsgiref", "argparse", "ordereddict", "importlib"})

_SETUP_ERROR_RE = re.compile(r"error in (\S+) setup command")
_FAILED_WHEEL_RE = re.compile(r"Failed building wheel for (\S+)")
_SATISFIES_RE = re.compile(r"satisfies the requirement (\S+?)(?:[=<>!~ ]|$)", re.MULTILINE)
_COLLECTING_RE = re.compile(r"Collecting (\S+)")
_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
_DEFAULT_FILES = ("requirements.txt", "setup.py")
_KEEP_PREFIXES = (">=", ">", "!=")


def _clean(token: str) -> str | None:
    m = _NAME_RE.match(token)
    if m is None or not is_strict_requirement(m.group(0)):
        return None
    return m.group(0)


def _extract(log: str) -> tuple[str, str] | None:
    """(package name, log line) using the documented order of patterns."""
    for pattern in (_SETUP_ERROR_RE, _FAILED_WHEEL_RE, _SATISFIES_RE):
        m = pattern.search(log)
        if m:
            name = _clean(m.group(1))
            if name:
                return name, _line_of(log, m.start())
    first_error = log.find("ERROR")
    region = log if first_error < 0 else log[:first_error]
    found = list(_COLLECTING_RE.finditer(region))
    if found:
        m = found[-1]
        name = _clean(m.group(1))
        if name:
            return name, _line_of(log, m.start())
    return None


def _line_of(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start : len(text) if end < 0 else end].strip()


def extract_failing_package(log_text: str) -> tuple[str, str] | None:
    """(package name, log line) named by the failure log, or None. Shared with rename-package."""
    return _extract(log_text)


def _extract_for(cause: str, log: str) -> tuple[str, str] | None:
    """Native build failures only trust the "Failed building wheel for X" line."""
    if cause != NATIVE_CAUSE:
        return _extract(log)
    m = _FAILED_WHEEL_RE.search(log)
    name = _clean(m.group(1)) if m else None
    return (name, _line_of(log, m.start())) if m and name else None


def failure_evidence(failure: FailureContext, fallback: str) -> str:
    """First evidence line of the primary-cause signal, else *fallback*."""
    for signal in failure.signals:
        if signal.cause == failure.primary_cause and signal.evidence:
            return signal.evidence[0]
    return fallback


def extract_package_name(log_text: str) -> str | None:
    """Package named by the failure log, or None."""
    found = _extract(log_text)
    return found[0] if found else None


def relaxed_specifier(specifier: str) -> str | None:
    """Drop exact pins and upper bounds; keep ``>=``, ``>`` and ``!=`` clauses."""
    keep = [c for c in specifier.split(",") if c.startswith(_KEEP_PREFIXES)]
    return ",".join(keep) or None


def _requirements_edit(text: str, name: str) -> str:
    lines = parse_requirements(text)
    targets = [ln for ln in lines if ln.kind == "requirement" and ln.normalized_name == normalize_name(name)]
    if not targets:
        return text
    if normalize_name(name) in STDLIB_BACKPORTS:
        return render_requirements(remove_requirement(lines, name))
    new_specs = {relaxed_specifier(ln.specifiers) for ln in targets if ln.vcs_url is None}
    if len(new_specs) != 1:
        return text
    return render_requirements(set_specifier(lines, name, new_specs.pop()))


def _setup_edit(source: str, name: str) -> str:
    if normalize_name(name) in STDLIB_BACKPORTS:
        return source  # deleting a literal could break the surrounding code; left alone
    want = normalize_name(name)
    literals = [lit for lit in find_setup_requirements(source) if lit.requirement.normalized_name == want]
    new_specs = {relaxed_specifier(lit.requirement.specifiers) for lit in literals if lit.requirement.vcs_url is None}
    if len(new_specs) != 1:
        return source
    return set_setup_specifier(source, name, new_specs.pop())


class RelaxPins:
    id = "relax-pins"

    def __init__(self, pypi: PyPIClient | None = None) -> None:
        self._pypi = pypi

    def matches(self, failure: FailureContext) -> bool:
        return failure.primary_cause in RELAX_CAUSES and _extract_for(failure.primary_cause, failure.log_text) is not None

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        if failure.primary_cause not in RELAX_CAUSES:
            return None
        found = _extract_for(failure.primary_cause, failure.log_text)
        if found is None:
            return None
        name, line = found

        candidates: list[str] = []
        for rel in (failure.install_manifest, *_DEFAULT_FILES):
            if rel and rel not in candidates:
                candidates.append(rel)

        edits: list[FileEdit] = []
        for rel in candidates:
            rel_path = Path(rel)
            if rel_path.is_absolute() or ".." in rel_path.parts:
                continue
            try:
                text = (Path(workspace) / rel_path).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            new_text = _setup_edit(text, name) if rel_path.suffix == ".py" else _requirements_edit(text, name)
            if new_text != text:
                edits.append(FileEdit(kind="write_file", path=rel_path.as_posix(), content=new_text))
        if not edits:
            return None

        backport = normalize_name(name) in STDLIB_BACKPORTS
        if not backport and self._pypi is not None and self._pypi.exists(name) is False:
            return None

        files = ", ".join(e.path for e in edits)
        action = "Delete stdlib backport requirement" if backport else "Remove upper bound/exact pin of"
        return Patch(
            fixer_id=self.id,
            description=f"{action} {name} in {files}",
            evidence=self._evidence(failure, line),
            file_edits=tuple(edits),
        )

    @staticmethod
    def _evidence(failure: FailureContext, fallback: str) -> str:
        for signal in failure.signals:
            if signal.cause == failure.primary_cause and signal.evidence:
                return signal.evidence[0]
        return fallback
