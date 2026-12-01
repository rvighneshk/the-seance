#!/usr/bin/env python3
"""
parity_check.py - compare the Autopsy static scan with the original vet_tomb.py results.

For each tomb in tombs/manifest.json it:
  1. clones the repo and checks out the pinned SHA (needs git and network),
  2. runs  backend/scripts/scan_repo.py <folder>  (the CLI Kiro wrote in task 4),
  3. compares the counters with the matching entry in your vet reports.

Usage (run from the repo root, venv active):
    python scripts/parity_check.py --reports vet_*.json
    python scripts/parity_check.py --reports vet_*.json --only gargoyle,django-userena
    python scripts/parity_check.py --reports vet_*.json --all     # include tier B tombs

Notes
- Quoted globs are expanded by this script, so it works in PowerShell too.
- The old script only skipped .git/node_modules/venv/.venv; the new scan also skips build/dist,
  so py_files can legitimately differ if a repo has those folders.
- Key names in the scan JSON are matched loosely; if a key cannot be found it prints the raw
  JSON so you can check by eye instead of trusting a silent mismatch.
"""
import argparse
import glob
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPARE_COUNTERS = ["print_statement", "except_comma", "py2_imports", "py_files"]
NEW_COUNTERS = ["raise_comma", "octal_literal"]


def find_key(obj, key):
    """Return the first value for `key` found anywhere in a nested dict/list, else None."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            found = find_key(value, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = find_key(item, key)
            if found is not None:
                return found
    return None


def as_set(value):
    return set(value) if isinstance(value, (list, tuple, set)) else set()


def compare(vet: dict, scan: dict) -> list[tuple[str, object, object, str]]:
    """Return rows of (name, vet_value, scan_value, status)."""
    rows = []
    vet_markers = vet.get("py2_markers") or {}
    for key in COMPARE_COUNTERS:
        old = vet_markers.get(key, 0)
        new = find_key(scan, key)
        if new is None:
            rows.append((key, old, None, "KEY NOT FOUND"))
        else:
            rows.append((key, old, new, "match" if old == new else "DIFF"))
    for key in NEW_COUNTERS:
        rows.append((key, "(not tracked)", find_key(scan, key), "new counter"))
    for name, vet_key, scan_keys in (
        ("frameworks", "web_frameworks", ("frameworks", "web_frameworks")),
        ("entrypoints", "entrypoints", ("entrypoints",)),
        ("manifests", "manifests", ("manifests",)),
    ):
        old = as_set(vet.get(vet_key))
        new_val = next((find_key(scan, k) for k in scan_keys if find_key(scan, k) is not None), None)
        if new_val is None:
            rows.append((name, sorted(old), None, "KEY NOT FOUND"))
        else:
            new = as_set(new_val)
            rows.append((name, sorted(old), sorted(new), "match" if old == new else "DIFF"))
    return rows


def load_reports(patterns):
    """Map 'owner/repo' -> latest report entry that has py2_markers."""
    out = {}
    for pattern in patterns:
        for path in sorted(glob.glob(pattern)):
            for entry in json.load(open(path, encoding="utf-8")):
                if entry.get("py2_markers") is None:
                    continue
                out[entry["repo"].split("github.com/")[-1]] = entry
    return out


def run(cmd, **kw):
    return subprocess.run(cmd, text=True, encoding="utf-8", errors="replace", capture_output=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", nargs="+", required=True, help="vet report JSON files (globs ok)")
    ap.add_argument("--manifest", default=str(ROOT / "tombs" / "manifest.json"))
    ap.add_argument("--only", default="", help="comma list of tomb ids")
    ap.add_argument("--all", action="store_true", help="include tier B tombs")
    args = ap.parse_args()

    manifest = json.load(open(args.manifest, encoding="utf-8"))
    reports = load_reports(args.reports)
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    tombs = [t for t in manifest["tombs"]
             if (not only or t["id"] in only) and (args.all or only or t.get("tier") == "A")]
    if not tombs:
        sys.exit("No tombs selected.")

    work = Path(tempfile.mkdtemp(prefix="seance-parity-"))
    problems = 0
    try:
        for t in tombs:
            print(f"\n=== {t['id']}  ({t['repo']} @ {t['sha'][:10]})")
            vet = reports.get(t["repo"])
            if vet is None:
                print("  no vet report entry found for this repo; skipping")
                continue
            dest = work / t["id"]
            if run(["git", "clone", "--quiet", t["url"], str(dest)]).returncode != 0:
                print("  clone failed; skipping")
                continue
            run(["git", "-C", str(dest), "checkout", "--quiet", t["sha"]])
            proc = run([sys.executable, str(ROOT / "backend" / "scripts" / "scan_repo.py"), str(dest)])
            try:
                scan = json.loads(proc.stdout)
            except json.JSONDecodeError:
                print("  scan_repo.py did not print JSON:\n", (proc.stdout + proc.stderr)[-600:])
                problems += 1
                continue
            rows = compare(vet, scan)
            for name, old, new, status in rows:
                print(f"  {name:<16} vet={old!s:<28} scan={new!s:<28} {status}")
            if any(r[3] in ("DIFF", "KEY NOT FOUND") for r in rows):
                problems += 1
                if any(r[3] == "KEY NOT FOUND" for r in rows):
                    print("  raw scan JSON:", json.dumps(scan)[:600])
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print(f"\nDone. Tombs with differences or missing keys: {problems}")
    print("A DIFF is not automatically a bug (see the notes at the top of this file), but each one")
    print("needs an explanation in the journal.")


if __name__ == "__main__":
    main()
