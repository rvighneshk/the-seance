#!/usr/bin/env python3
"""
vet_tomb.py - test whether a repo is really "dead" by trying to install it in a fresh Docker container.

Requires: git and Docker on the host. Standard library only.

For each repo it:
  1. shallow-clones it (recording the commit SHA),
  2. runs a locked-down python container: create venv -> install deps -> byte-compile all code,
  3. classifies the "cause of death" from the output,
  4. writes a JSON report + prints a verdict table.

SAFETY: this executes untrusted code (setup.py, install hooks). The container is limited
(cpu, memory, pids, no extra capabilities, non-root user on Linux/macOS) but run this on a
throwaway machine or VM if you can, and never mount secrets.

Examples:
    python vet_tomb.py --repo https://github.com/someone/old-flask-app
    python vet_tomb.py --candidates candidates.json --top 15
    python vet_tomb.py --repo URL --image python:3.12-slim --timeout 400
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from pathlib import Path

MANIFESTS = ["requirements.txt", "setup.py", "pyproject.toml", "Pipfile"]

WEB_RE = re.compile(r"\b(flask|django|fastapi|bottle|tornado|pyramid|aiohttp|streamlit)\b", re.I)

PY2_PATTERNS = {
    "print_statement": re.compile(r"^\s*print\s+[\"'\w]", re.M),
    "except_comma": re.compile(r"except\s+[\w.]+\s*,\s*\w+\s*:"),
    "py2_imports": re.compile(
        r"^\s*(?:import|from)\s+(?:urllib2|urlparse|ConfigParser|StringIO|cPickle|Queue|httplib)\b", re.M
    ),
}

# First match wins as the "primary" cause; every match is recorded as a signal.
DEATH_RULES = [
    ("install-timeout", r"__TIMEOUT__"),
    ("removed-stdlib", r"No module named '(?:distutils|imp|asyncore|asynchat|smtpd|cgi)'"),
    ("native-build-failure", r"Failed building wheel|pg_config executable not found|"
                             r"error: command '.*(?:gcc|cc)' failed|fatal error: .*\.h: No such file|"
                             r"Microsoft Visual C\+\+|pkg-config --exists|mysql_config"),
    ("python2-syntax", r"Missing parentheses in call to|SyntaxError: (?:invalid syntax|multiple exception types|leading zeros)|"
                       r"Python 2|print statement"),
    ("dead-vcs-dependency", r"Cannot find command '(?:hg|svn|bzr)'|bitbucket\.org/.+(?:hg|mercurial)|"
                            r"git://github\.com|The unauthenticated git protocol"),
    ("package-not-found", r"No matching distribution found|Could not find a version that satisfies|"
                          r"ResolutionImpossible|Could not find a version"),
    ("packaging-breakage", r"pkg_resources|Invalid version|invalid requirement|InvalidVersion|"
                           r"InvalidSpecifier|use_2to3|"
                           r"error in .* setup command"),
    ("undeclared-build-dependency", r"ModuleNotFoundError: No module named '[^']+'"),
]

# How attractive each cause is as a demo tomb (deterministic fixers = easier = better).
CAUSE_GRADE = {
    "python2-syntax": "GOOD",
    "package-not-found": "GOOD",
    "removed-stdlib": "GOOD",
    "packaging-breakage": "OK",
    "dead-vcs-dependency": "GOOD",
    "undeclared-build-dependency": "OK",
    "native-build-failure": "HARD",   # needs system libs / compilers
    "install-timeout": "SKIP",
}

CONTAINER_SCRIPT = r"""
set -u
exec 2>&1
python -m venv /tmp/venv
. /tmp/venv/bin/activate
echo "##STAGE install"
if [ -f requirements.txt ]; then
  pip install --no-input --disable-pip-version-check -r requirements.txt
elif [ -f pyproject.toml ] || [ -f setup.py ]; then
  pip install --no-input --disable-pip-version-check .
else
  echo "##NO_INSTALLABLE_MANIFEST"
  false
fi
echo "##EXIT_INSTALL $?"
echo "##STAGE compile"
python -m compileall -q -x '/(build|dist|\.git|node_modules|tests?|templates|docs?)/' . 2>&1 | head -n 200
echo "##EXIT_COMPILE ${PIPESTATUS[0]}"
"""


def run(cmd, **kw):
    return subprocess.run(cmd, text=True, encoding="utf-8", errors="replace",
                          capture_output=True, **kw)


def classify(output: str):
    """Return (primary_cause, signals) following design.md: stage-aware, install-success gated.

    - Split at '##STAGE compile'. The primary cause is the first matching rule (table order) in the
      install text, else the first in the compile text.
    - If the install stage succeeded ('##EXIT_INSTALL 0'), its text yields no signals: warnings in a
      successful install are not a cause of death.
    - signals = primary first, then the other matching causes in table order.
    """
    head, _, tail = output.partition("##STAGE compile")
    install_ok = "##EXIT_INSTALL 0" in head

    def matches(text):
        return [name for name, pat in DEATH_RULES if re.search(pat, text, re.I)]

    h = [] if install_ok else matches(head)
    t = matches(tail)
    primary = h[0] if h else (t[0] if t else None)
    if primary is None:
        return None, []
    rest = [name for name, _ in DEATH_RULES if name in (set(h) | set(t)) and name != primary]
    return primary, [primary] + rest


def py2_markers(repo_dir: Path):
    """Count Python-2-only constructs across .py files (heuristic)."""
    counts = {k: 0 for k in PY2_PATTERNS}
    files = 0
    for path in repo_dir.rglob("*.py"):
        if any(part in {".git", "node_modules", "venv", ".venv"} for part in path.parts):
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        files += 1
        for key, pat in PY2_PATTERNS.items():
            counts[key] += len(pat.findall(text))
    counts["py_files"] = files
    return counts


def detect_web(repo_dir: Path):
    """Does the repo look like a web app? Check manifests and a few source files."""
    chunks = []
    for name in MANIFESTS:
        p = repo_dir / name
        if p.exists():
            chunks.append(p.read_text(errors="ignore"))
    for i, path in enumerate(repo_dir.rglob("*.py")):
        if i > 40:
            break
        chunks.append(path.read_text(errors="ignore")[:4000])
    found = set(m.lower() for m in WEB_RE.findall("\n".join(chunks)))
    return sorted(found)


def detect_entrypoints(repo_dir: Path):
    """Look for signs this is a runnable app rather than a library."""
    names = ["manage.py", "app.py", "wsgi.py", "main.py", "run.py", "server.py",
             "Procfile", "docker-compose.yml"]
    found = []
    for n in names:
        if (repo_dir / n).exists() or any(repo_dir.glob(f"*/{n}")):
            found.append(n)
    return found


def verdict(report):
    if report.get("no_output"):
        return "ERROR", "no container output (tool issue) - re-run with --rerun"
    if not report["manifests"]:
        return "SKIP", "no installable manifest"
    if report["install_exit"] == 0 and report["syntax_errors"] == 0:
        return "ALIVE", "installs and compiles on modern Python (not a tomb)"
    if report["install_exit"] == 0 and report["syntax_errors"] > 0:
        return "GOOD", "installs, but code does not parse (python2-syntax)"
    cause = report["cause"] or "unknown"
    grade = CAUSE_GRADE.get(cause, "MAYBE")
    return grade, cause


def vet(repo_url, sha, args, workdir):
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", repo_url.rstrip("/").split("github.com/")[-1])
    dest = workdir / name
    report = {"repo": repo_url, "name": name, "requested_sha": sha}

    print(f"\n=== {repo_url}")
    clone = run(["git", "clone", "--quiet", "--depth", "1", repo_url, str(dest)])
    if clone.returncode != 0:
        report.update(verdict="SKIP", reason="clone failed", detail=clone.stderr[-500:])
        return report
    if sha:
        # best effort to pin; shallow clones may not contain old SHAs
        run(["git", "-C", str(dest), "fetch", "--quiet", "--depth", "1", "origin", sha])
        run(["git", "-C", str(dest), "checkout", "--quiet", sha])

    report["sha"] = run(["git", "-C", str(dest), "rev-parse", "HEAD"]).stdout.strip()
    report["last_commit"] = run(["git", "-C", str(dest), "log", "-1", "--format=%cI"]).stdout.strip()
    report["license_file"] = any(
        (dest / n).exists() for n in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING")
    )
    report["manifests"] = [m for m in MANIFESTS if (dest / m).exists()]
    report["web_frameworks"] = detect_web(dest)
    report["entrypoints"] = detect_entrypoints(dest)
    report["py2_markers"] = py2_markers(dest)

    container = f"seance-vet-{uuid.uuid4().hex[:8]}"
    cmd = [
        "docker", "run", "--rm", "--name", container,
        "--cpus", "1", "--memory", "1g", "--pids-limit", "256",
        "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
        "-e", "HOME=/tmp", "-e", "PIP_CACHE_DIR=/tmp/pipcache", "-e", "PYTHONIOENCODING=utf-8",
        "-v", f"{dest.resolve()}:/work", "-w", "/work",
    ]
    if hasattr(os, "getuid"):
        cmd += ["--user", f"{os.getuid()}:{os.getgid()}"]
    cmd += [args.image, "bash", "-c", CONTAINER_SCRIPT]

    start = time.time()
    try:
        proc = run(cmd, timeout=args.timeout)
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        run(["docker", "kill", container])
        out = ((exc.stdout or "") if isinstance(exc.stdout, str) else "") + "\n__TIMEOUT__"
    except FileNotFoundError:
        sys.exit("docker not found. Install Docker and make sure it is running.")
    report["seconds"] = round(time.time() - start, 1)
    report["no_output"] = ("##STAGE install" not in out) and ("__TIMEOUT__" not in out)

    m_install = re.search(r"##EXIT_INSTALL (\d+)", out)
    m_compile = re.search(r"##EXIT_COMPILE (\d+)", out)
    report["install_exit"] = int(m_install.group(1)) if m_install else None
    report["compile_exit"] = int(m_compile.group(1)) if m_compile else None
    report["syntax_errors"] = len(re.findall(r"SyntaxError|Sorry: ", out.split("##STAGE compile")[-1])) \
        if "##STAGE compile" in out else 0
    if report["install_exit"] is None:
        report["install_exit"] = 1  # never reached the end => treat as failed

    cause, signals = classify(out)
    report["cause"] = cause
    report["signals"] = signals
    report["log_tail"] = out[-8000:]

    v, why = verdict(report)
    report["verdict"], report["reason"] = v, why
    return report


def main():
    ap = argparse.ArgumentParser(description="Vet repos as resurrection 'tombs'.")
    ap.add_argument("--repo", action="append", default=[], help="repo URL (repeatable)")
    ap.add_argument("--candidates", help="candidates.json from find_tombs.py")
    ap.add_argument("--top", type=int, default=15, help="vet only the top N candidates")
    ap.add_argument("--image", default="python:3.12-slim")
    ap.add_argument("--timeout", type=int, default=300, help="seconds per repo")
    ap.add_argument("--rerun", help="previous vet report JSON; re-vet its MAYBE/ERROR/crashed rows")
    ap.add_argument("--out", default="vet_reports.json")
    ap.add_argument("--keep", action="store_true", help="keep cloned repos in ./vet_workdir")
    args = ap.parse_args()

    if not shutil.which("git") or not shutil.which("docker"):
        sys.exit("Need both git and docker on PATH.")

    jobs = [(u, None) for u in args.repo]
    if args.candidates:
        for c in json.load(open(args.candidates, encoding="utf-8"))[: args.top]:
            jobs.append((c["url"], c.get("sha")))
    if args.rerun:
        for r in json.load(open(args.rerun, encoding="utf-8")):
            if r.get("verdict") in ("MAYBE", "ERROR") or "crashed" in str(r.get("reason")):
                jobs.append((r["repo"], None))
    if not jobs:
        sys.exit("Nothing to vet. Use --repo URL or --candidates candidates.json")

    workdir = Path("vet_workdir") if args.keep else Path(tempfile.mkdtemp(prefix="seance-vet-"))
    workdir.mkdir(exist_ok=True)

    reports = []
    for url, sha in jobs:
        try:
            rep = vet(url, sha, args, workdir)
        except Exception as exc:  # keep going if one repo explodes
            traceback.print_exc()
            rep = {"repo": url, "verdict": "SKIP", "reason": f"vet crashed: {exc}",
                   "trace": traceback.format_exc()[-1500:]}
        reports.append(rep)
        print(f"-> {rep['verdict']}: {rep.get('reason')}")
        json.dump(reports, open(args.out, "w", encoding="utf-8"), indent=2)

    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)

    order = {"GOOD": 0, "OK": 1, "HARD": 2, "MAYBE": 3, "ERROR": 4, "ALIVE": 5, "SKIP": 6}
    reports.sort(key=lambda r: (order.get(r["verdict"], 9),
                                0 if r.get("web_frameworks") and r.get("entrypoints") else (1 if r.get("web_frameworks") else 2)))
    print("\n" + "=" * 78)
    print(f"{'VERDICT':<9}{'WEB':<10}{'RUNS?':<7}{'LICENSE':<9}{'CAUSE / REASON':<34}REPO")
    for r in reports:
        web = ",".join(r.get("web_frameworks", [])[:1]) or "-"
        lic = "yes" if r.get("license_file") else "NO?"
        runs = "yes" if r.get("entrypoints") else "-"
        print(f"{r['verdict']:<9}{web:<10}{runs:<7}{lic:<9}{str(r.get('reason'))[:32]:<34}{r['repo']}")
    print(f"\nFull reports: {args.out}")
    print("Tomb picks: GOOD/OK/HARD verdicts with a web framework, RUNS? = yes, and a license file.")
    print("Still do the 30-minute manual fix on your finalists, and note every fix you make.")


if __name__ == "__main__":
    main()