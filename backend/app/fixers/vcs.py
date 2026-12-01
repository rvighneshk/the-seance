"""replace-vcs-dep: repair dead VCS requirements in the install manifest.

* ``git://github.com/...`` (and ``git+git://github.com/...``) is rewritten to
  ``git+https://github.com/...``.
* A Mercurial (``hg+...``) or Bitbucket requirement is replaced by the PyPI project
  named by ``#egg=`` or, if absent, the repository name, unpinned.

Only the matching lines change; comments, markers and line endings are kept. ``plan``
returns None when no such line exists, which also makes it idempotent (R1.5).
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from app.fixers.base import FailureContext, FileEdit, Patch, is_strict_requirement
from app.fixers.pins import (
    ReqLine,
    parse_requirements,
    render_requirements,
    vcs_repo_name,
)

DEAD_VCS_CAUSE = "dead-vcs-dependency"
_DEFAULT_MANIFEST = "requirements.txt"
_EDITABLE_PREFIX_RE = re.compile(r"^(\s*)(?:--editable|-e)[\s=]+")
_GIT_SCHEME_RE = re.compile(r"^(?:git\+git|git)://", re.IGNORECASE)


def _hostname(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _is_hg_or_bitbucket(url: str) -> bool:
    host = _hostname(url)
    return url.lower().startswith("hg+") or host == "bitbucket.org" or host.endswith(".bitbucket.org")


def _is_plain_git_github(url: str) -> bool:
    return bool(_GIT_SCHEME_RE.match(url)) and _hostname(url) == "github.com"


def _strip_editable(raw: str) -> str:
    return _EDITABLE_PREFIX_RE.sub(r"\1", raw)


def _rewrite_line(line: ReqLine) -> str | None:
    """New ``raw_line`` for a dead VCS requirement, or None to leave it alone."""
    url = line.vcs_url
    if not url:
        return None
    raw = line.raw_line
    start = raw.find(url)
    if start < 0:
        return None
    end = start + len(url)

    if _is_hg_or_bitbucket(url):
        name = vcs_repo_name(url)
        if not name or not is_strict_requirement(name):
            return None
        before = raw[:start]
        if line.name and before.rstrip().endswith("@"):  # "name @ hg+https://..."
            before = before.rstrip()[:-1].rstrip()
            return _strip_editable(before + raw[end:])
        return _strip_editable(before + name + raw[end:])

    if _is_plain_git_github(url):
        new_url = "git+https://" + _GIT_SCHEME_RE.sub("", url, count=1)
        return raw[:start] + new_url + raw[end:]
    return None


def _first_evidence(failure: FailureContext, fallback: str) -> str:
    for signal in failure.signals:
        if signal.cause == DEAD_VCS_CAUSE and signal.evidence:
            return signal.evidence[0]
    return fallback


class ReplaceVcsDep:
    id = "replace-vcs-dep"

    def matches(self, failure: FailureContext) -> bool:
        return failure.primary_cause == DEAD_VCS_CAUSE

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        rel = failure.install_manifest or _DEFAULT_MANIFEST
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            return None
        target = Path(workspace) / rel_path
        try:
            text = target.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None

        lines = parse_requirements(text)
        new_lines: list[ReqLine] = []
        changes: list[tuple[str, str]] = []
        for line in lines:
            new_raw = _rewrite_line(line) if line.kind == "requirement" else None
            if new_raw is None or new_raw == line.raw_line:
                new_lines.append(line)
                continue
            changes.append((line.raw_line.strip(), new_raw.strip()))
            new_lines.append(ReqLine(new_raw, line.line_number, "other", line.eol))
        if not changes:
            return None

        new_text = render_requirements(new_lines)
        summary = "; ".join(f"{old} -> {new}" for old, new in changes)
        return Patch(
            fixer_id=self.id,
            description=f"Replace dead VCS requirement(s) in {rel}: {summary}",
            evidence=_first_evidence(failure, changes[0][0]),
            file_edits=(FileEdit(kind="write_file", path=rel_path.as_posix(), content=new_text),),
        )
