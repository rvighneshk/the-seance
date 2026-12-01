#!/usr/bin/env python3
"""
snapshot_tomb_files.py - copy the small packaging/config files of each curated tomb (at its pinned SHA)
into backend/tests/fixtures/repos/<tomb-id>/ so fixer tests run on REAL file formats.

Copies only: requirements*.txt, requirements/*.txt, setup.py, setup.cfg, pyproject.toml, Pipfile, Procfile,
runtime.txt (each under 100 KB, at the repo root or one folder deep for requirements). It does not copy source
code unless you ask with --include (use sparingly; these are third-party files).

Each tomb folder also gets SOURCE.txt (repo URL, pinned SHA, files) so attribution is clear.
Check each project's license before committing excerpts to your public repo (license_spdx in the
manifest is still null).

Usage (repo root, git and network needed):
    python scripts/snapshot_tomb_files.py                      # tier A tombs
    python scripts/snapshot_tomb_files.py --only gargoyle
    python scripts/snapshot_tomb_files.py --include gargoyle:gargoyle/conditions.py
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = ["requirements*.txt", "requirements/*.txt", "setup.py", "setup.cfg", "pyproject.toml",
            "Pipfile", "Procfile", "runtime.txt"]
MAX_BYTES = 100_000


def run(cmd):
    return subprocess.run(cmd, text=True, encoding="utf-8", errors="replace", capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "tombs" / "manifest.json"))
    ap.add_argument("--out-dir", default=str(ROOT / "backend" / "tests" / "fixtures" / "repos"))
    ap.add_argument("--only", default="", help="comma list of tomb ids")
    ap.add_argument("--all", action="store_true", help="include tier B tombs")
    ap.add_argument("--include", action="append", default=[], help="tomb-id:relative/path (repeatable)")
    args = ap.parse_args()

    manifest = json.load(open(args.manifest, encoding="utf-8"))
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    extra = {}
    for item in args.include:
        tid, _, rel = item.partition(":")
        extra.setdefault(tid, []).append(rel)
    tombs = [t for t in manifest["tombs"]
             if (not only or t["id"] in only) and (args.all or only or t.get("tier") == "A")]
    if not tombs:
        sys.exit("No tombs selected.")

    out_root = Path(args.out_dir)
    work = Path(tempfile.mkdtemp(prefix="seance-snapshot-"))
    try:
        for t in tombs:
            print(f"\n=== {t['id']} @ {t['sha'][:10]}")
            dest = work / t["id"]
            if run(["git", "clone", "--quiet", t["url"], str(dest)]).returncode != 0:
                print("  clone failed; skipping")
                continue
            if run(["git", "-C", str(dest), "checkout", "--quiet", t["sha"]]).returncode != 0:
                print("  checkout of pinned SHA failed; skipping")
                continue
            files = []
            for pat in PATTERNS:
                files.extend(p for p in dest.glob(pat) if p.is_file())
            for rel in extra.get(t["id"], []):
                p = dest / rel
                if p.is_file():
                    files.append(p)
                else:
                    print(f"  --include not found: {rel}")
            target = out_root / t["id"]
            if target.exists():
                shutil.rmtree(target)
            target.mkdir(parents=True)
            copied = []
            for p in sorted(set(files)):
                if p.stat().st_size > MAX_BYTES:
                    print(f"  skipped (over {MAX_BYTES} bytes): {p.relative_to(dest)}")
                    continue
                rel = p.relative_to(dest)
                (target / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, target / rel)
                copied.append(str(rel).replace("\\", "/"))
            (target / "SOURCE.txt").write_text(
                f"Repository: {t['url']}\nPinned commit: {t['sha']}\n"
                f"Files copied for testing only (see the upstream project for its license):\n"
                + "\n".join(f"  {c}" for c in copied) + "\n", encoding="utf-8")
            print(f"  copied {len(copied)} file(s): {', '.join(copied) or '(none)'}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"\nWrote fixtures under {out_root}")
    print("Next: open each requirements.txt/setup.py and note the exact lines the fixers must change;")
    print("check each project's license before committing.")


if __name__ == "__main__":
    main()
