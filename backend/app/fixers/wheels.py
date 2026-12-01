"""swap-binary-wheel: replace a source-only native package with its binary distribution.

The swap table is extensible; today it only knows ``psycopg2`` -> ``psycopg2-binary``.
Other native failures (for example ``mysqlclient``) match no entry and so return None.
"""
from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from pathlib import Path

from app.fixers.base import FailureContext, FileEdit, Patch
from app.fixers.pins import (
    ReqLine,
    find_lines,
    parse_requirements,
    remove_specifier,
    render_requirements,
)

NATIVE_BUILD_CAUSE = "native-build-failure"
_DEFAULT_MANIFEST = "requirements.txt"
_LEADING_NAME_RE = re.compile(r"^(\s*)[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")


@dataclass(frozen=True)
class BinarySwap:
    """One table entry: swap *source* for *replacement* when the log mentions a trigger."""

    source: str
    replacement: str
    triggers: tuple[str, ...]


SWAP_TABLE: tuple[BinarySwap, ...] = (
    BinarySwap("psycopg2", "psycopg2-binary", ("pg_config", "psycopg2")),
)


def _triggered(failure: FailureContext, table: tuple[BinarySwap, ...]) -> list[BinarySwap]:
    log = failure.log_text.lower()
    return [s for s in table if any(t.lower() in log for t in s.triggers)]


def _evidence(failure: FailureContext, swap: BinarySwap) -> str:
    for signal in failure.signals:
        if signal.cause == failure.primary_cause and signal.evidence:
            return signal.evidence[0]
    for line in failure.log_text.splitlines():
        if any(t.lower() in line.lower() for t in swap.triggers):
            return line.strip()
    return swap.source


class SwapBinaryWheel:
    id = "swap-binary-wheel"

    def __init__(self, table: tuple[BinarySwap, ...] = SWAP_TABLE) -> None:
        self._table = table

    def matches(self, failure: FailureContext) -> bool:
        return failure.primary_cause == NATIVE_BUILD_CAUSE and bool(
            _triggered(failure, self._table)
        )

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        rel = failure.install_manifest or _DEFAULT_MANIFEST
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            return None
        try:
            text = (Path(workspace) / rel_path).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None

        lines = parse_requirements(text)
        swaps: list[BinarySwap] = []
        for swap in _triggered(failure, self._table):
            if find_lines(lines, swap.replacement):
                continue  # target state already present
            targets = [ln for ln in find_lines(lines, swap.source) if ln.vcs_url is None]
            if not targets:
                continue
            target_numbers = {ln.line_number for ln in targets}
            new_lines = []
            for ln in lines:
                if ln.line_number in target_numbers:
                    ln = self._swap_line(ln, swap)
                new_lines.append(ln)
            lines = new_lines
            swaps.append(swap)

        if not swaps:
            return None
        new_text = render_requirements(lines)
        if new_text == text:
            return None
        names = ", ".join(f"{s.source} -> {s.replacement}" for s in swaps)
        return Patch(
            fixer_id=self.id,
            description=f"Swap to binary wheel in {rel}: {names} (unpinned)",
            evidence=_evidence(failure, swaps[0]),
            file_edits=(FileEdit(kind="write_file", path=rel_path.as_posix(), content=new_text),),
        )

    @staticmethod
    def _swap_line(line: ReqLine, swap: BinarySwap) -> ReqLine:
        raw = line.raw_line
        m = _LEADING_NAME_RE.match(raw)
        if m is None:
            return line
        renamed = m.group(1) + swap.replacement + raw[m.end():]
        parsed = parse_requirements(renamed + line.eol)[0]
        parsed = dataclasses.replace(parsed, line_number=line.line_number)
        return remove_specifier([parsed], swap.replacement)[0]
