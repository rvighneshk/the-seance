#!/usr/bin/env python3
"""
export_fixtures.py - turn vet reports into golden-test fixtures for the Autopsy classifier.

What it does
  1. Finds your vet report files (searches the repo if a path is wrong).
  2. Writes each tomb's build log to backend/tests/fixtures/logs/<repo-name>.log
  3. Optionally writes synthetic logs (--synthetic) for causes you have no real log for.
  4. Writes backend/tests/fixtures/logs/expected.json, a DRAFT of the expected results,
     and prints the evidence lines so you can check each one by eye.

IMPORTANT: the draft comes from the classifier rules in tomb-tools/vet_tomb.py, so it only
proves the new classifier agrees with the old one. YOU decide whether each label is right:
read the evidence, fix anything wrong, then rename the file to expected.json.

Usage (from the repo root, any shell):
    python scripts/export_fixtures.py vet_fixtures.json vet_channels.json --synthetic
    python scripts/export_fixtures.py vet_*.json --only gargoyle,Open-Data-Catalog
"""
import argparse
import glob
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPOS = ["Open-Data-Catalog", "pyecharts-app", "django-userena", "channels-example", "gargoyle"]

SYNTHETIC = {
    "timeout_synthetic.log": (
        "##STAGE install\n"
        "Collecting django==1.4.22\n"
        "  Downloading Django-1.4.22.tar.gz (7.7 MB)\n"
        "Collecting numpy==1.8.0\n"
        "  Downloading numpy-1.8.0.tar.gz (3.9 MB)\n"
        "  Preparing metadata (setup.py): started\n"
        "\n__TIMEOUT__"
    ),
    "empty_output_synthetic.log": "\n",
    "removed_stdlib_synthetic.log": (
        "##STAGE install\n"
        "Collecting fabric==1.8.0\n"
        "  Downloading Fabric-1.8.0.tar.gz (234 kB)\n"
        "  Preparing metadata (setup.py): started\n"
        "  Preparing metadata (setup.py): finished with status 'error'\n"
        "  error: subprocess-exited-with-error\n"
        "\n"
        "  x python setup.py egg_info did not run successfully.\n"
        "  | exit code: 1\n"
        "  +-> [8 lines of output]\n"
        "      Traceback (most recent call last):\n"
        "        File \"<string>\", line 2, in <module>\n"
        "        File \"<pip-setuptools-caller>\", line 14, in <module>\n"
        "        File \"/tmp/pip-install-abc/fabric_abc/setup.py\", line 5, in <module>\n"
        "          from distutils.core import setup\n"
        "      ModuleNotFoundError: No module named 'distutils'\n"
        "      [end of output]\n"
        "##EXIT_INSTALL 1\n"
        "##STAGE compile\n"
        "##EXIT_COMPILE 0\n"
    ),
    "package_not_found_synthetic.log": (
        "##STAGE install\n"
        "Collecting flask==0.10.1\n"
        "  Using cached Flask-0.10.1.tar.gz (544 kB)\n"
        "Collecting vanished-package==0.3\n"
        "ERROR: Could not find a version that satisfies the requirement vanished-package==0.3 (from versions: none)\n"
        "ERROR: No matching distribution found for vanished-package==0.3\n"
        "##EXIT_INSTALL 1\n"
        "##STAGE compile\n"
        "##EXIT_COMPILE 0\n"
    ),
    "unknown_synthetic.log": (
        "##STAGE install\n"
        "Collecting flask==0.10.1\n"
        "  Using cached Flask-0.10.1.tar.gz (544 kB)\n"
        "WARNING: Retrying (Retry(total=4)) after connection broken by 'ConnectionResetError(104)'\n"
        "ERROR: Operation cancelled by the index server\n"
        "##EXIT_INSTALL 1\n"
        "##STAGE compile\n"
        "##EXIT_COMPILE 0\n"
    ),
}


def load_vet(path: Path):
    spec = importlib.util.spec_from_file_location("vet_tomb", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def find_report_files(patterns):
    found = []
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if not hits:  # wrong folder? look for the file name anywhere under the repo
            name = Path(pat).name
            hits = sorted(str(p) for p in ROOT.rglob(name)
                          if ".venv" not in p.parts and "node_modules" not in p.parts)
            if hits:
                print(f"  '{pat}' not in the current folder; using: {hits[0]}")
                hits = hits[:1]
        found.extend(hits)
    if not found:
        print("\nNo report files found. JSON files named vet_*.json near you:")
        for base in (Path.cwd(), ROOT, ROOT.parent):
            for p in sorted(base.glob("vet_*.json")):
                print("   ", p)
        print("\nIf the list is empty, the vet run never wrote its output: check that Docker was")
        print("running and that the run printed verdicts, then run it again and wait for it to finish.")
        sys.exit(1)
    return found


def evidence_lines(vet, text, limit=2):
    """First matching line per rule, for the human check."""
    out = {}
    for cause, pattern in vet.DEATH_RULES:
        for line in text.splitlines():
            if re.search(pattern, line, re.I):
                out[cause] = line.strip()[:150]
                break
    return out


def draft_expected(vet, text):
    if not text.strip():
        return {"primary": "tool-error", "signals": []}
    primary, signals = vet.classify(text)
    return {"primary": primary or "unknown", "signals": signals}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reports", nargs="+", help="vet report JSON files (globs ok)")
    ap.add_argument("--only", default=",".join(DEFAULT_REPOS), help="comma list of repo names")
    ap.add_argument("--synthetic", action="store_true", help="also write synthetic logs")
    ap.add_argument("--out-dir", default=str(ROOT / "backend" / "tests" / "fixtures" / "logs"))
    ap.add_argument("--vet-script", default=str(ROOT / "tomb-tools" / "vet_tomb.py"))
    args = ap.parse_args()

    vet = load_vet(Path(args.vet_script))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    wanted = [x.strip() for x in args.only.split(",") if x.strip()]
    files = find_report_files(args.reports)

    entries = {}
    for f in files:
        for r in json.load(open(f, encoding="utf-8")):
            name = r["repo"].rstrip("/").split("/")[-1]
            if name in wanted and r.get("log_tail"):
                entries[name] = (f, r)  # later files win

    draft = {}
    print()
    for name in wanted:
        if name not in entries:
            print(f"--- {name}: NOT FOUND in the report files (skipped)")
            continue
        f, r = entries[name]
        text = r["log_tail"]
        log_name = f"{name}.log"
        (out_dir / log_name).write_text(text, encoding="utf-8")
        draft[log_name] = draft_expected(vet, text)
        print(f"--- {log_name}   (from {Path(f).name}; install_exit={r.get('install_exit')}, "
              f"compile_exit={r.get('compile_exit')})")
        print(f"    draft primary: {draft[log_name]['primary']}   signals: {draft[log_name]['signals']}")
        for cause, line in evidence_lines(vet, text).items():
            print(f"      [{cause}] {line}")

    if args.synthetic:
        print("\n--- synthetic logs")
        for log_name, text in SYNTHETIC.items():
            (out_dir / log_name).write_text(text, encoding="utf-8")
            draft[log_name] = draft_expected(vet, text)
            print(f"    {log_name:<36} -> {draft[log_name]['primary']}  {draft[log_name]['signals']}")

    draft_path = out_dir / "expected.draft.json"
    json.dump(draft, open(draft_path, "w", encoding="utf-8"), indent=2)
    print(f"\nWrote {len(draft)} entries to {draft_path}")
    print("NEXT: open each .log, check the evidence above is the real failure, fix any wrong label,")
    print("then rename expected.json to expected.json.")


if __name__ == "__main__":
    main()