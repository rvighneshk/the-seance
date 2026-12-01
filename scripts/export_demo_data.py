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
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY = ["events.jsonl", "result.json", "patch.diff", "changelog.md", "recipe.json"]


def read_text_any(path: Path) -> str:
    """Decode UTF-8, UTF-8 with BOM, or UTF-16 (what Windows PowerShell 5's `>` writes)."""
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def read_jsonl(path: Path):
    rows = []
    if path.exists():
        for line in read_text_any(path).splitlines():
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


def copy_patch(src: Path, dest: Path, label: str) -> None:
    if not src.exists():
        return
    text, dropped = clean_patch(read_text_any(src))
    dest.write_text(text, encoding="utf-8", newline="")
    if dropped:
        print(f"  {label}: dropped {len(dropped)} build-output file(s) from patch.diff (e.g. {dropped[0]})")


def sandbox_error(run_dir: Path) -> bool:
    """The Ritual stopped because the container died (loop R11.4): not a result to publish."""
    doc = json.loads(read_text_any(run_dir / "result.json"))
    reason = (doc.get("result", doc).get("reason") or "")
    if reason.startswith("sandbox error"):
        return True
    # Recordings made before the loop detected it: a rebuild that died has no exit code and no timeout.
    return any(
        e.get("type") == "build.result" and e.get("install_exit") is None and not e.get("timed_out")
        for e in read_jsonl(run_dir / "events.jsonl")
    )


BUILD_OUTPUT = re.compile(r"(^|/)(build|dist|__pycache__)/|\.egg-info/|\.pyc$")


def clean_patch(patch_text: str):
    """Drop diff sections for build output. Recordings made before the workspace fix (2026-12-02)
    committed what the sandbox build wrote into the workspace; those files were never fixer edits."""
    kept, dropped = [], []
    for chunk in re.split(r"(?m)^(?=diff --git )", patch_text):
        m = re.match(r"diff --git a/(\S+) b/(\S+)", chunk)
        if m and BUILD_OUTPUT.search(m.group(2)):
            dropped.append(m.group(2))
        else:
            kept.append(chunk)
    return "".join(kept), dropped


def files_changed(patch_text: str) -> int:
    return sum(1 for line in patch_text.splitlines() if line.startswith("+++ "))


def llm_stats(events):
    requested = sum(1 for e in events if e.get("type") == "llm.requested")
    ok = sum(1 for e in events if e.get("type") == "llm.completed" and e.get("ok"))
    return requested, ok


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
    patch_path = run_dir / "patch.diff"
    changed = files_changed(clean_patch(read_text_any(patch_path))[0]) if patch_path.exists() else 0
    calls, calls_ok = llm_stats(events)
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
        "mode": result_doc.get("mode", "deterministic"),
        "files_changed": changed,
        "llm_calls": calls,
        "llm_calls_ok": calls_ok,
    }, autopsy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(ROOT / "out"))
    ap.add_argument("--dest", default=str(ROOT / "frontend" / "public" / "demo-data"))
    ap.add_argument("--manifest", default=str(ROOT / "tombs" / "manifest.json"))
    ap.add_argument("--autopsy-dir", default=str(ROOT / "scratch"))
    ap.add_argument("--llm-dir", default=str(ROOT / "out-llm"),
                    help="outputs of run_ritual.py --llm-only --out-dir <this>; adds the LLM side of the comparison")
    args = ap.parse_args()

    manifest = json.load(open(args.manifest, encoding="utf-8"))
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    index = []
    broken = []
    for tomb in manifest["tombs"]:
        run_dir = Path(args.out_dir) / tomb["id"]
        if not (run_dir / "result.json").exists():
            print(f"skip {tomb['id']}: no result.json in {run_dir}")
            continue
        if sandbox_error(run_dir):
            print(f"skip {tomb['id']}: the run in {run_dir} stopped on a sandbox error; re-run it")
            broken.append(tomb["id"])
            continue
        autopsy_path = Path(args.autopsy_dir) / f"autopsy-{tomb['name']}.jsonl"
        entry, autopsy = summarize(tomb, run_dir, autopsy_path)
        target = dest / tomb["id"]
        target.mkdir(parents=True, exist_ok=True)
        for name in COPY:
            if (run_dir / name).exists():
                shutil.copyfile(run_dir / name, target / name)
        copy_patch(run_dir / "patch.diff", target / "patch.diff", tomb["id"])
        llm_run = Path(args.llm_dir) / tomb["id"]
        entry["has_llm"] = False
        if (llm_run / "result.json").exists() and sandbox_error(llm_run):
            print(f"skip LLM side of {tomb['id']}: the run stopped on a sandbox error; re-run it")
            broken.append(f"{tomb['id']} (LLM side)")
        elif (llm_run / "result.json").exists():
            llm_entry, _ = summarize(tomb, llm_run, autopsy_path)
            if llm_entry["mode"] != "llm-only":
                print(f"skip LLM side of {tomb['id']}: run mode is {llm_entry['mode']!r}, expected 'llm-only'")
            else:
                llm_target = target / "llm"
                llm_target.mkdir(parents=True, exist_ok=True)
                copy_patch(llm_run / "patch.diff", llm_target / "patch.diff", f"{tomb['id']} (LLM side)")
                (llm_target / "summary.json").write_text(json.dumps(llm_entry, indent=2), encoding="utf-8")
                entry["has_llm"] = True
                print(f"  + LLM side: {llm_entry['label']} ({llm_entry['attempts']} attempts)")
        if autopsy is not None:
            (target / "autopsy.json").write_text(json.dumps(autopsy, indent=2), encoding="utf-8")
        (target / "summary.json").write_text(json.dumps(entry, indent=2), encoding="utf-8")
        index.append(entry)
        print(f"exported {tomb['id']}: {entry['label']} ({entry['attempts']} attempts)")
    if broken:
        sys.exit(
            "\nindex.json was NOT updated: these runs hit a sandbox error (a build died without exit codes): "
            + ", ".join(broken)
            + ".\nRe-run them one at a time with Docker healthy, then export again."
        )
    (dest / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    print(f"\nWrote {len(index)} tomb(s) to {dest}")
    if not index:
        sys.exit("Nothing exported: run scripts/run_ritual.py first.")


if __name__ == "__main__":
    main()