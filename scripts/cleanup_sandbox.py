#!/usr/bin/env python3
"""
cleanup_sandbox.py - list (and optionally remove) leftover Docker containers and volumes created by The Seance.

Containers whose names start with "seance-" and volumes whose names start with "seance-venv-" are the only
things it touches. Without --yes it only lists them.

Usage:
    python scripts/cleanup_sandbox.py          # list
    python scripts/cleanup_sandbox.py --yes    # remove
"""
import shutil
import subprocess
import sys


def docker(*args):
    return subprocess.run(["docker", *args], text=True, encoding="utf-8", errors="replace", capture_output=True)


def names(proc):
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def main():
    if not shutil.which("docker"):
        sys.exit("docker not found on PATH.")
    remove = "--yes" in sys.argv[1:]
    containers = names(docker("ps", "-a", "--filter", "name=seance-", "--format", "{{.Names}}"))
    volumes = names(docker("volume", "ls", "--filter", "name=seance-venv-", "--format", "{{.Name}}"))
    # docker's name filter is a substring match; keep only exact prefixes
    containers = [c for c in containers if c.startswith("seance-")]
    volumes = [v for v in volumes if v.startswith("seance-venv-")]
    print(f"containers: {len(containers)}  volumes: {len(volumes)}")
    for c in containers:
        print("  container", c)
    for v in volumes:
        print("  volume   ", v)
    if not (containers or volumes):
        return
    if not remove:
        print("\nRun again with --yes to remove them.")
        return
    for c in containers:
        r = docker("rm", "-f", c)
        print("removed container" if r.returncode == 0 else "FAILED container", c)
    for v in volumes:
        r = docker("volume", "rm", "-f", v)
        print("removed volume" if r.returncode == 0 else "FAILED volume", v)


if __name__ == "__main__":
    main()