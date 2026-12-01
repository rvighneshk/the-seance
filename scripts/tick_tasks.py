#!/usr/bin/env python3
"""
tick_tasks.py - mark tasks as done in a Kiro spec's tasks.md, so Kiro does not think they are still open.

Usage (repo root):
    python scripts/tick_tasks.py autopsy 2.2 4.2 4.3 4.4 5.3 5.4 6.2
    python scripts/tick_tasks.py fixers 1 1.1 --dry-run

Matches lines like "- [ ] 4.2 Fix ..." or "- [ ] 5. Rule table"; a task id such as 5 does not match 5.3.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def tick(text: str, ids):
    changed, missing = [], []
    for tid in ids:
        pat = re.compile(rf"^(\s*- \[) (\] {re.escape(tid)}\.?\s)", re.M)
        new, n = pat.subn(r"\1x\2", text)
        if n:
            changed.append(tid)
            text = new
        elif re.search(rf"^\s*- \[x\] {re.escape(tid)}\.?\s", text, re.M):
            changed.append(tid + " (already done)")
        else:
            missing.append(tid)
    return text, changed, missing


def main():
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    dry = "--dry-run" in sys.argv[1:]
    if len(args) < 2:
        sys.exit(__doc__)
    spec, ids = args[0], args[1:]
    path = ROOT / ".kiro" / "specs" / spec / "tasks.md"
    if not path.exists():
        sys.exit(f"Not found: {path}")
    text = path.read_text(encoding="utf-8")
    new_text, changed, missing = tick(text, ids)
    print("ticked:", ", ".join(changed) or "(none)")
    if missing:
        print("NOT FOUND:", ", ".join(missing))
    if not dry and new_text != text:
        path.write_text(new_text, encoding="utf-8")
        print(f"updated {path}")


if __name__ == "__main__":
    main()