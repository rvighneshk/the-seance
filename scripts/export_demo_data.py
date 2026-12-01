#!/usr/bin/env python3
"""
export_demo_data.py - collect the recorded runs for the viewer UI.

Reads  out/<tomb-id>/  (events.jsonl, result.json, patch.diff, changelog.md, recipe.json) written by run_ritual.py,
the optional autopsy report from scratch/autopsy-<name>.jsonl (its last line), and tombs/manifest.json, and writes
frontend/public/demo-data/<tomb-id>/ plus frontend/public/demo-data/index.json for the static viewer.

Usage (repo root):
    python scripts/export_demo_data.py
    python scripts/export_demo_data.py --out-dir out --dest frontend/public/demo-data

The outcome label always names what was verified:
    succeeded + exec  -> "Resurrected (library: install, compile, import smoke test)"
    succeeded + http  -> "Resurrected (app answers HTTP)"
    partial           -> "Partially resurrected (installs and compiles)"
    failed            -> "Stayed dead"
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY = ["events.jsonl", "result.json", "patch.diff", "changelog.md", "recipe.json"]


def read_jsonl(path: Path):
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows


def find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = find_key(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_key(v, key)
            if found is not None:
                return found
    return None


def boot_kind(events):
    for e in events:
        if e.get("type") == "boot.started":
            return e.get("kind") or "http"
    return None  # boot never ran or was not configured


def label(outcome, kind):
    if outcome == "succeeded":
        return ("Resurrected (library: install, compile, import smoke test)" if kind == "exec"
                else "Resurrected (app answers HTTP)")
    if outcome == "partial":
        return "Partially resurrected (installs and compiles)"
    return "Stayed dead"


def summarize(tomb, run_dir: Path, autopsy_path: Path):
    result_doc = {}
    rp = run_dir / "result.json"
    if rp.exists():
        result_doc = json.loads(rp.read_text(encoding="utf-8"))
    result = result_doc.get("result", result_doc)  # tolerate both shapes
    events = read_jsonl(run_dir / "events.jsonl")
    kind = boot_kind(events)
    outcome = result.get("outcome", "failed")
    attempts = result.get("attempts", [])
    autopsy = None
    rows = read_jsonl(autopsy_path)
    if rows:
        autopsy = rows[-1]
    return {
        "id": tomb["id"],
        "name": tomb["name"],
        "repo": tomb["repo"],
        "url": tomb["url"],
        "sha": tomb["sha"],
        "last_commit": tomb.get("last_commit"),
        "outcome": outcome,
        "kind": kind,
        "label": label(outcome, kind),
        "reason": result.get("reason"),
        "attempts": len(attempts),
        "fixers": [a.get("fixer_id") for a in attempts],
        "duration_s": result.get("duration_s"),
        "cause_of_death": find_key(autopsy, "primary_cause") if autopsy else tomb.get("expected_cause_of_death"),
        "score": find_key(autopsy, "score") if autopsy else None,
        "final_failure": result.get("final_failure"),
        "has_autopsy": autopsy is not None,
    }, autopsy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(ROOT / "out"))
    ap.add_argument("--dest", default=str(ROOT / "frontend" / "public" / "demo-data"))
    ap.add_argument("--manifest", default=str(ROOT / "tombs" / "manifest.json"))
    ap.add_argument("--autopsy-dir", default=str(ROOT / "scratch"))
    args = ap.parse_args()

    manifest = json.load(open(args.manifest, encoding="utf-8"))
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    index = []
    for tomb in manifest["tombs"]:
        run_dir = Path(args.out_dir) / tomb["id"]
        if not (run_dir / "result.json").exists():
            print(f"skip {tomb['id']}: no result.json in {run_dir}")
            continue
        autopsy_path = Path(args.autopsy_dir) / f"autopsy-{tomb['name']}.jsonl"
        entry, autopsy = summarize(tomb, run_dir, autopsy_path)
        target = dest / tomb["id"]
        target.mkdir(parents=True, exist_ok=True)
        for name in COPY:
            if (run_dir / name).exists():
                shutil.copyfile(run_dir / name, target / name)
        if autopsy is not None:
            (target / "autopsy.json").write_text(json.dumps(autopsy, indent=2), encoding="utf-8")
        (target / "summary.json").write_text(json.dumps(entry, indent=2), encoding="utf-8")
        index.append(entry)
        print(f"exported {tomb['id']}: {entry['label']} ({entry['attempts']} attempts)")
    (dest / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    print(f"\nWrote {len(index)} tomb(s) to {dest}")
    if not index:
        sys.exit("Nothing exported: run scripts/run_ritual.py first.")


if __name__ == "__main__":
    main()