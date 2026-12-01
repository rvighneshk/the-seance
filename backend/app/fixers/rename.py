"""rename-package: fix requirements that use the old name of a renamed PyPI project.

Cause ``package-not-found`` with a failing package in the rename table:

* ``PIL`` -> ``Pillow``, ``sklearn`` -> ``scikit-learn``, ``pycrypto`` -> ``pycryptodome``:
  the requirement line is rewritten with the new name. The old pin is dropped because
  versions of the old project do not exist for the new one. Comments, markers, extras and
  line endings are kept.
* ``distribute``: the requirement line is deleted (setuptools replaces it). Literals in
  ``setup.py`` are left alone because deleting one could break the surrounding code.
* ``MySQL-python``: listed as unsupported (needs system libraries); never planned.

Files edited: the install manifest, ``requirements.txt`` and ``setup.py`` (``install_requires``
literals only). A file that already contains the new name is skipped to avoid duplicates.
``plan`` returns None when nothing would change, which makes it idempotent (R1.5).
"""
from __future__ import annotations

import re
from pathlib import Path

from app.fixers.base import FailureContext, FileEdit, Patch
from app.fixers.pins import (
    find_setup_requirements,
    normalize_name,
    parse_requirements,
    remove_requirement,
    render_requirements,
    set_setup_specifier,
    set_specifier,
)
from app.fixers.relax import extract_failing_package, failure_evidence

RENAME_CAUSE = "package-not-found"
_DELETE = ""  # table value meaning "delete the requirement"

# normalized old name -> new project name ("" = delete the line)
RENAMES: dict[str, str] = {
    "pil": "Pillow",
    "sklearn": "scikit-learn",
    "pycrypto": "pycryptodome",
    "distribute": _DELETE,
}
# Known renamed/dead projects that cannot be fixed by editing requirements.
UNSUPPORTED: frozenset[str] = frozenset({"mysql-python"})

_DEFAULT_FILES = ("requirements.txt", "setup.py")
_QUOTE_RE = re.compile(r"['\"]")


def _requirements_edit(text: str, old: str, new: str) -> str:
    lines = parse_requirements(text)
    want = normalize_name(old)
    targets = [ln for ln in lines if ln.kind == "requirement" and ln.normalized_name == want]
    if not targets:
        return text
    if new == _DELETE:
        return render_requirements(remove_requirement(lines, old))
    new_norm = normalize_name(new)
    if any(ln.kind == "requirement" and ln.normalized_name == new_norm for ln in lines):
        return text
    out: list[str] = []
    for ln in set_specifier(lines, old, None):  # drop the pin of the old project
        if ln.kind == "requirement" and ln.normalized_name == want and ln.vcs_url is None and ln.name:
            indent = len(ln.raw_line) - len(ln.raw_line.lstrip())
            if ln.editable:
                out.append(ln.text)
                continue
            raw = ln.raw_line[:indent] + new + ln.raw_line[indent + len(ln.name) :]
            out.append(raw + ln.eol)
        else:
            out.append(ln.text)
    return "".join(out)


def _setup_edit(source: str, old: str, new: str) -> str:
    if new == _DELETE:
        return source
    want, new_norm = normalize_name(old), normalize_name(new)
    literals = find_setup_requirements(source)
    if any(lit.requirement.normalized_name == new_norm for lit in literals):
        return source
    if not any(lit.requirement.normalized_name == want for lit in literals):
        return source
    out = set_setup_specifier(source, old, None)
    for lit in sorted(find_setup_requirements(out), key=lambda x: -x.start):
        name = lit.requirement.name
        if lit.requirement.normalized_name != want or not name:
            continue
        token = out[lit.start : lit.end]
        quote_at = _QUOTE_RE.search(token)
        if quote_at is None:
            continue
        at = token.find(name, quote_at.end())
        if at < 0:
            continue
        out = out[: lit.start + at] + new + out[lit.start + at + len(name) :]
    return out


class RenamePackage:
    id = "rename-package"

    def matches(self, failure: FailureContext) -> bool:
        found = extract_failing_package(failure.log_text)
        return (
            failure.primary_cause == RENAME_CAUSE
            and found is not None
            and normalize_name(found[0]) in RENAMES
        )

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        if failure.primary_cause != RENAME_CAUSE:
            return None
        found = extract_failing_package(failure.log_text)
        if found is None:
            return None
        name, line = found
        key = normalize_name(name)
        if key in UNSUPPORTED or key not in RENAMES:
            return None
        new = RENAMES[key]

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
            new_text = _setup_edit(text, key, new) if rel_path.suffix == ".py" else _requirements_edit(text, key, new)
            if new_text != text:
                edits.append(FileEdit(kind="write_file", path=rel_path.as_posix(), content=new_text))
        if not edits:
            return None

        files = ", ".join(e.path for e in edits)
        action = f"Delete obsolete requirement {name}" if new == _DELETE else f"Rename requirement {name} to {new}"
        return Patch(
            fixer_id=self.id,
            description=f"{action} in {files}",
            evidence=failure_evidence(failure, line),
            file_edits=tuple(edits),
        )
