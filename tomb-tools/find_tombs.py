#!/usr/bin/env python3
"""
find_tombs.py - find candidate "tombs" (abandoned Python repos) via the GitHub search API.

Standard library only. Set GITHUB_TOKEN for higher rate limits (strongly recommended).

Examples:
    export GITHUB_TOKEN=ghp_xxx
    python find_tombs.py                       # defaults: 3+ years dead, permissive licenses
    python find_tombs.py --years 4 --pages 3 --pin --top 40
    python find_tombs.py --extra-query "flask"  # narrow to a keyword

Output: candidates.json (ranked) + a printed table.
Next step: python vet_tomb.py --candidates candidates.json --top 15
"""
import argparse
import datetime as dt
from dotenv import load_dotenv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
LICENSES = ["mit", "apache-2.0", "bsd-3-clause", "bsd-2-clause", "unlicense"]
WEB_HINTS = {
    "flask", "django", "web", "webapp", "website", "dashboard", "tornado",
    "bottle", "fastapi", "pyramid", "blog", "api", "server", "app",
}
DEFAULT_EXCLUDE = (
    "pygame,tkinter,kivy,opencv,tensorflow,pytorch,cuda,selenium,"
    "scrapy,discord,telegram,ros,arduino,raspberry"
)

load_dotenv()

def gh(path, token, params=None):
    """GET from the GitHub API with simple rate-limit handling."""
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "seance-tomb-finder",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code in (403, 429):
                retry = err.headers.get("Retry-After")
                reset = err.headers.get("X-RateLimit-Reset")
                if retry:
                    wait = int(retry)
                elif reset:
                    wait = max(5, int(reset) - int(time.time()) + 2)
                else:
                    wait = 30
                wait = min(wait, 90)
                print(f"  rate limited; sleeping {wait}s ...", file=sys.stderr)
                time.sleep(wait)
                continue
            if err.code == 422:
                print(f"  query rejected (422): {url}", file=sys.stderr)
                return None
            print(f"  HTTP {err.code} for {url}", file=sys.stderr)
            return None
        except (urllib.error.URLError, TimeoutError) as err:
            print(f"  network error: {err}", file=sys.stderr)
            time.sleep(3)
    return None


def score(repo, exclude_terms):
    """Heuristic: how good a tomb does this look like? Returns (score, reasons) or (None, reason) if excluded."""
    name = repo.get("full_name", "").lower()
    desc = (repo.get("description") or "").lower()
    topics = [t.lower() for t in repo.get("topics", [])]
    haystack = " ".join([name, desc] + topics)

    for term in exclude_terms:
        if term and term in haystack:
            return None, f"excluded by '{term}'"

    pts, why = 0, []
    web = [h for h in WEB_HINTS if h in haystack]
    if web:
        pts += 3
        why.append("web-ish: " + ",".join(sorted(web)[:3]))
    if repo.get("archived"):
        pts += 2
        why.append("archived")
    if any(k in haystack for k in ("unmaintained", "deprecated", "no longer maintained", "abandoned")):
        pts += 2
        why.append("self-declared dead")
    if not desc:
        pts -= 1
        why.append("no description")
    stars = repo.get("stargazers_count", 0)
    if 100 <= stars <= 1500:
        pts += 1
        why.append("moderate stars")
    if repo.get("size", 0) > 20000:  # KB
        pts -= 1
        why.append("large repo")
    return pts, ", ".join(why)


def main():
    ap = argparse.ArgumentParser(description="Find candidate tombs on GitHub.")
    ap.add_argument("--years", type=float, default=3.0, help="min years since last push (default 3)")
    ap.add_argument("--min-stars", type=int, default=50)
    ap.add_argument("--max-stars", type=int, default=2000)
    ap.add_argument("--max-size-kb", type=int, default=50000)
    ap.add_argument("--pages", type=int, default=2, help="result pages per license (50 repos each)")
    ap.add_argument("--extra-query", default="", help="extra search terms, e.g. 'flask'")
    ap.add_argument("--exclude", default=DEFAULT_EXCLUDE, help="comma list of terms to exclude")
    ap.add_argument("--licenses", default=",".join(LICENSES))
    ap.add_argument("--pin", action="store_true", help="also fetch the latest commit SHA for each of the top results")
    ap.add_argument("--top", type=int, default=30, help="how many ranked candidates to keep")
    ap.add_argument("--out", default="candidates.json")
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("WARNING: no GITHUB_TOKEN set; search is limited to ~10 requests/min.", file=sys.stderr)

    cutoff = (dt.date.today() - dt.timedelta(days=int(args.years * 365))).isoformat()
    exclude_terms = [t.strip().lower() for t in args.exclude.split(",") if t.strip()]
    seen, ranked = set(), []

    for lic in [l.strip() for l in args.licenses.split(",") if l.strip()]:
        q = (
            f"language:Python license:{lic} pushed:<{cutoff} "
            f"stars:{args.min_stars}..{args.max_stars} size:<{args.max_size_kb} fork:false"
        )
        if args.extra_query:
            q += " " + args.extra_query
        print(f"[search] {lic} ...", file=sys.stderr)
        for page in range(1, args.pages + 1):
            data = gh(
                "/search/repositories", token,
                {"q": q, "sort": "stars", "order": "desc", "per_page": 50, "page": page},
            )
            time.sleep(2.5 if token else 7)  # stay under search rate limits
            if not data or not data.get("items"):
                break
            for repo in data["items"]:
                full = repo["full_name"]
                if full in seen:
                    continue
                seen.add(full)
                pts, why = score(repo, exclude_terms)
                if pts is None:
                    continue
                lic_obj = repo.get("license") or {}
                ranked.append({
                    "repo": full,
                    "url": repo["html_url"],
                    "score": pts,
                    "why": why,
                    "stars": repo.get("stargazers_count"),
                    "last_push": repo.get("pushed_at"),
                    "archived": repo.get("archived"),
                    "license": lic_obj.get("spdx_id"),
                    "size_kb": repo.get("size"),
                    "default_branch": repo.get("default_branch"),
                    "description": repo.get("description"),
                    "topics": repo.get("topics", []),
                    "sha": None,
                })

    ranked.sort(key=lambda r: (r["score"], r["stars"] or 0), reverse=True)
    ranked = ranked[: args.top]

    if args.pin:
        print("[pin] fetching latest commit SHAs ...", file=sys.stderr)
        for r in ranked:
            c = gh(f"/repos/{r['repo']}/commits/{r['default_branch']}", token)
            if c:
                r["sha"] = c.get("sha")
            time.sleep(0.3)

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(ranked, fh, indent=2)

    print(f"\n{len(ranked)} candidates written to {args.out}\n")
    print(f"{'SCORE':<6}{'STARS':<7}{'LICENSE':<13}{'LAST PUSH':<12}REPO")
    for r in ranked:
        print(
            f"{r['score']:<6}{r['stars']:<7}{(r['license'] or '?'):<13}"
            f"{(r['last_push'] or '')[:10]:<12}{r['repo']}"
        )
    print("\nNext: python vet_tomb.py --candidates", args.out, "--top 15")


if __name__ == "__main__":
    main()
