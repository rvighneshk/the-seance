#!/usr/bin/env python3
"""
project_stats.py - count what was built, for the viewer's "Under the hood" page.

Writes frontend/public/demo-data/stats.json. Everything is counted from files, so the numbers are honest but approximate:
test functions are counted before parametrization (the real pytest count is higher), and lines of code ignore blank lines.

Usage (repo root):
    python scripts/project_stats.py
    python scripts/project_stats.py --out frontend/public/demo-data/stats.json
"""
import argparse
import datetime
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "venv", "node_modules", "__pycache__", ".hypothesis", ".pytest_cache", ".workspaces", "scratch", "out", "dist"}


def py_files(base: Path):
    if not base.exists():
        return []
    return [p for p in base.rglob("*.py") if not (set(p.parts) & SKIP_DIRS)]


def loc(files):
    total = 0
    for p in files:
        try:
            total += sum(1 for line in p.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
        except OSError:
            pass
    return total


def count_regex(files, pattern):
    rx = re.compile(pattern, re.M)
    n = 0
    for p in files:
        try:
            n += len(rx.findall(p.read_text(encoding="utf-8", errors="ignore")))
        except OSError:
            pass
    return n


def task_counts(tasks_md: Path):
    if not tasks_md.exists():
        return {"done": 0, "total": 0}
    text = tasks_md.read_text(encoding="utf-8", errors="ignore")
    done = len(re.findall(r"^\s*- \[x\] ", text, re.M))
    todo = len(re.findall(r"^\s*- \[ \] ", text, re.M))
    return {"done": done, "total": done + todo}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    root = Path(args.root)
    out = Path(args.out) if args.out else root / "frontend" / "public" / "demo-data" / "stats.json"

    app_files = py_files(root / "backend" / "app")
    test_files = py_files(root / "backend" / "tests")
    modules = {}
    app_dir = root / "backend" / "app"
    if app_dir.exists():
        for d in sorted(p for p in app_dir.iterdir() if p.is_dir() and p.name not in SKIP_DIRS):
            modules[d.name] = {"files": len(py_files(d)), "lines": loc(py_files(d))}

    specs = {}
    specs_dir = root / ".kiro" / "specs"
    if specs_dir.exists():
        for d in sorted(p for p in specs_dir.iterdir() if p.is_dir()):
            specs[d.name] = task_counts(d / "tasks.md")

    hooks_dir = root / ".kiro" / "hooks"
    hooks = len([p for p in hooks_dir.glob("*.json")]) if hooks_dir.exists() else 0
    steering_dir = root / ".kiro" / "steering"
    steering = len(list(steering_dir.glob("*.md"))) if steering_dir.exists() else 0

    journal = root / "docs" / "kiro-journal.md"
    journal_entries, credits = 0, None
    if journal.exists():
        jt = journal.read_text(encoding="utf-8", errors="ignore")
        journal_entries = len(re.findall(r"^### ", jt, re.M))
        m = re.search(r"Total so far: \*\*([\d.]+) credits recorded\*\*", jt)
        credits = float(m.group(1)) if m else None

    fixtures_logs = len(list((root / "backend" / "tests" / "fixtures" / "logs").glob("*.log"))) \
        if (root / "backend" / "tests" / "fixtures" / "logs").exists() else 0
    tombs = 0
    mf = root / "tombs" / "manifest.json"
    if mf.exists():
        tombs = len(json.loads(mf.read_text(encoding="utf-8")).get("tombs", []))

    stats = {
        "generated": datetime.date.today().isoformat(),
        "note": "Counted from files. Test functions are counted before parametrization, so the real number of pytest cases is higher.",
        "backend": {
            "source_files": len(app_files), "source_lines": loc(app_files),
            "test_files": len(test_files), "test_lines": loc(test_files),
            "test_functions": count_regex(test_files, r"^\s*(?:async )?def test_"),
            "property_tests": count_regex(test_files, r"^\s*@given\("),
            "modules": modules,
            "golden_log_fixtures": fixtures_logs,
        },
        "kiro": {
            "specs": specs,
            "spec_tasks_done": sum(s["done"] for s in specs.values()),
            "spec_tasks_total": sum(s["total"] for s in specs.values()),
            "steering_docs": steering,
            "hooks": hooks,
            "journal_entries": journal_entries,
            "credits_recorded": credits,
        },
        "tombs_curated": tombs,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()