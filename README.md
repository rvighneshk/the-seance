# The Séance

**Summon dead Python repos back to life.**

Old repositories rot: pinned packages get yanked, `setup.py` hooks stop working, Python 2 code stops compiling. The Séance takes a broken repo at a pinned commit, works out why it died, and runs a fix-and-rebuild loop inside a locked-down Docker container until it builds and passes a smoke test, or runs out of ideas. You get the patch, a changelog, and a label that says exactly what was verified.

Built solo for **Kiroween 2026**, category **Resurrection**.

- **Live viewer (recorded runs, no setup):** https://rvighneshk.github.io/the-seance/
- **Demo video (under 3 minutes):** https://www.youtube.com/watch?v=k_8h3yHdGzk
- **How Kiro was used:** [docs/kiro-journal.md](docs/kiro-journal.md) and the `.kiro/` folder (specs, steering, hook)

> **Status:** hackathon project. The backend (Autopsy, Ritual, deterministic fixers, optional LLM fixer, Docker sandbox) and the static viewer are done. The viewer shows **recorded runs on five curated tombs**, each with a side-by-side "Séance vs LLM" comparison. There is no hosted live-run service.

## The hero flow

1. **Summon.** Choose a curated repo (a "tomb"), pinned to an exact commit SHA.
2. **Autopsy.** Clone it, read the manifests, run the first build, and name the cause of death. The resurrectability score is an estimate made from that first failure only.
3. **Ritual.** Apply one small patch, rebuild, and repeat. A patch that does not change the failure, or breaks an earlier stage, is undone.
4. **Smoke test.** Boot the app (HTTP check) or import the library, inside the container. A failed smoke test goes back into the loop as the next failure.
5. **Artifacts.** Patch, changelog, recipe and a shareable certificate. The **Graveyard** lists every tomb.

## Honest outcomes

The tool never says "booted" when it only imported a module. Every result carries one of these labels:

| Label | What was verified |
| --- | --- |
| Resurrected (app answers HTTP) | The app started in the sandbox and answered an HTTP request. |
| Resurrected (library: install, compile, import smoke test) | A library installed, compiled and imported. It was not run as an app. |
| Partially resurrected (installs and compiles) | Dependencies install and the code compiles. The smoke test did not pass, or there is none. |
| Stayed dead | The loop stopped with the exact failure shown. |

## Results (recorded Dec 1, 2026)

Same pinned commits and attempt budget on both sides, one recorded run each:

| Tomb | Deterministic fixers | LLM only (Gemini) |
| --- | --- | --- |
| django-userena | Resurrected (library), 2 attempts | Resurrected (library), 1 attempt |
| gargoyle | Partial: stops on Django's removed `get_cache` | Partial: fixed `get_cache` and more, stopped on Django's app registry |
| pyecharts-app | Partial: app exits on a Flask/Jinja2 import | Partial: app exits on the old pyecharts API |
| channels-example | Stayed dead: Twisted fails to build | Partial: installs and compiles (no smoke command) |
| Open-Data-Catalog | Stayed dead | Stayed dead: ran out of attempts while still making progress |

The deterministic fixers are reproducible; model output varies between runs, so the LLM column is one sample, not a reliability figure. Every failure is shown with its real log.

## How it works

- **Deterministic fixers first.** Each fixer has `matches(failure)` and `plan(workspace, failure) -> Patch`, registered in `backend/app/fixers/registry.py`: `relax-pins`, `py2to3`, `swap-binary-wheel`, `replace-vcs-dep`, `rename-package`, `modernize-packaging`, `preinstall-build-dep`.
- **The loop never edits files directly.** It applies `Patch` objects through a workspace that commits each one, so every change is logged and reversible. Only the files a patch changed are committed, so build output never enters the published patch.
- **Stages are ordered:** install, compile, smoke test. A patch that moves the build back to an earlier stage is undone.
- **Infrastructure failures are not verdicts.** A build that ends without exit codes (Docker stopped, out of memory) stops the Ritual with "sandbox error", and the exporter refuses to publish that run.
- **The LLM is an optional last resort** (`backend/app/llm/`, `backend/app/fixers/llm_patch.py`). It is off by default, needs `LLM_ENABLED=true` and an explicit consent flag, and is never enabled in hosted mode. It may only propose file edits, which go through the same path and size checks as any patch; install requests, commands and URLs in a reply are ignored. It can retry a failure up to 6 times and is told which of its patches were undone. See [docs/llm-fixer.md](docs/llm-fixer.md).
- **Reproducible.** Every run starts from the SHA pinned in `tombs/manifest.json`.

## Safety

This project runs code from strangers' repositories, so:

- Install, build, test and boot happen **only in Docker**, never on the host. Every container uses `--rm`, CPU and memory limits, `--pids-limit`, `--cap-drop ALL`, `--security-opt no-new-privileges`, a timeout, and no secrets. Services publish only on loopback.
- The host only edits text files. **Git is never run inside a cloned repository** (a hostile `.git/config` can execute commands). Files are copied without `.git`, symlinks are skipped, and a fresh repository is started without hooks.
- Logs, events and reports are scrubbed of environment values, tokens and host paths. The patch is left as the real code change; the exported demo data was checked for host paths and tokens.
- The public site is static and shows allowlisted tombs only. Arbitrary URLs are for local use.
- Repository content is treated as untrusted data, including in LLM prompts.

## Repository layout

```
backend/app/
  autopsy/    clone, detect, parse manifests, first build, classify, score, scrub
  ritual/     loop, workspace, progress fingerprint, boot check, events
  fixers/     deterministic fixers, the LLM fixer, registry, patch applier
  sandbox/    Docker runner, services, limits, log capture
  llm/        LLMClient interface, null client, Gemini adapter, consent checks
backend/tests/   unit, property (Hypothesis) and golden-log tests
backend/scripts/ run_autopsy.py, run_ritual.py, scan_repo.py
frontend/        React 18 + TypeScript viewer (Graveyard, tomb pages, Under the hood)
tombs/manifest.json   curated tombs: URL, pinned SHA, license, smoke test, recorded runs
tomb-tools/      find_tombs.py, vet_tomb.py (candidate discovery and vetting)
scripts/         export_demo_data.py, project_stats.py, run_tests.py, cleanup_sandbox.py, fe.cmd
.kiro/           specs, steering, hooks
docs/            Kiro journal, LLM fixer guide, demo-data guide, JSON schemas
```

## Run it locally

Requirements: **Docker Desktop**, **Python 3.12**, **git**. Windows PowerShell is the primary shell. Node is **not** needed; the frontend runs in a Node container.

### Backend

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements-dev.txt
Copy-Item .env.example .env
```

Run the autopsy on a GitHub URL (the code runs only in the sandbox container):

```powershell
python backend\scripts\run_autopsy.py https://github.com/<owner>/<repo>
python backend\scripts\run_autopsy.py <url> --hosted     # allowlisted tombs only
```

Run the full Ritual on a curated tomb. Output goes to `out\<tomb-id>\` (`events.jsonl`, `result.json`, `patch.diff`, `changelog.md`, `recipe.json`):

```powershell
python backend\scripts\run_ritual.py django-userena
python backend\scripts\run_ritual.py gargoyle --llm --i-consent-to-send-code              # LLM as last resort
python backend\scripts\run_ritual.py gargoyle --llm-only --i-consent-to-send-code --out-dir out-llm
```

Run one Ritual at a time. Arbitrary repository URLs are supported locally only and are best-effort. Remove leftover containers and volumes with `python scripts\cleanup_sandbox.py --yes`.

### Frontend

All frontend commands go through a Node container:

```powershell
scripts\fe.cmd install
scripts\fe.cmd test
scripts\fe.cmd build
scripts\fe.cmd dev        # http://localhost:5173
scripts\fe.cmd preview    # build, then serve on http://localhost:4173
```

To refresh the viewer, record the runs and run `python scripts\export_demo_data.py`, then `python scripts\project_stats.py`. [docs/demo-data.md](docs/demo-data.md) has the full step-by-step for all five tombs, with and without the LLM.

### Tests

```powershell
python scripts\run_tests.py --fast     # skips slow property tests
python scripts\run_tests.py            # full suite
$env:RUN_DOCKER_TESTS = "1"; python scripts\run_tests.py   # includes tests that need Docker
```

### Configuration

Set in `.env` (see `.env.example`). Never commit it.

| Variable | Purpose |
| --- | --- |
| `LLM_ENABLED` | `false` by default. Required for `--llm` and `--llm-only`. |
| `GEMINI_API_KEY` | Key for the Gemini client. Read from the environment only, never logged. |
| `GEMINI_MODEL` | Model id from Google AI Studio. Not hard-coded. |
| `GITHUB_TOKEN` | Optional, for GitHub API rate limits during tomb discovery. |
| `HOSTED_MODE` | `true` restricts runs to allowlisted tombs and keeps the LLM off. |

Free-tier LLM prompts may be used by the provider to improve its products. The consent flag exists for that reason.

## Built with Kiro

The project is spec-driven. Specs, steering and a hook live in `.kiro/`:

- **Specs** for `autopsy`, `fixers` and `ritual` (requirements, design, tasks), executed task by task and amended when real data disagreed with them.
- **Steering** for product, structure, tech, safety and design. The safety rules caught a violation in AI-written code (the first LLM fixer accepted pip installs from the model).
- **A hook** that runs the fast test suite whenever the agent saves a Python file in `autopsy` or `tests`.
- **Property-based tests** (Hypothesis). One exposed a flaw in the spec itself: patch application is not idempotent, so fixers must be.

Approximate counts from `frontend/public/demo-data/stats.json` (test functions are counted before parametrization, so real pytest cases are more): 74 of 90 spec tasks done, 803 test functions, 1,030 passing pytest cases (across 803 test functions), 75 property tests, 13 golden log fixtures, 58 journal entries. The "Under the hood" page shows these numbers and eleven lessons from testing. The full log of how Kiro was used is in [docs/kiro-journal.md](docs/kiro-journal.md).

## Development process and tools

- **Kiro CLI** (on Windows, PowerShell) was used to implement every task in the `autopsy`, `fixers` and `ritual` specs, the sandbox, the LLM fixer and the viewer. The specs, steering documents and hook are in `.kiro/`.
- **Claude (chat)** was used outside Kiro for planning, reviewing Kiro's logs, drafting the specs and prompts, and writing first drafts of helper scripts: `tomb-tools/`, `scripts/parity_check.py`, `scripts/export_fixtures.py`, `scripts/snapshot_tomb_files.py`, `scripts/tick_tasks.py`, `scripts/cleanup_sandbox.py`, `scripts/fe.cmd` and `scripts/fe.ps1`. Some of those were later changed by Kiro.
- **Gemini** is used only by the optional LLM fixer at run time, never to write this repository.
- Not used: MCP servers, custom agents, Kiro powers, Kiro Crew, the Kiro IDE.

## Limits

- The viewer shows recorded runs, not live ones. Curated tombs only on the hosted site; arbitrary repos are local and best-effort.
- Python is the only ecosystem.
- The LLM comparison is one run per side; LLM results vary.
- pyecharts-app's smoke command is unconfirmed, and channels-example and Open-Data-Catalog have none, so their best outcome is partial.
- The resurrectability score is a heuristic computed before any fix; the outcome can differ.

## Credits

The tombs belong to their original authors, pinned at the SHA shown on each tomb page:

| Tomb | Repository | License |
| --- | --- | --- |
| django-userena | [bread-and-pepper/django-userena](https://github.com/bread-and-pepper/django-userena) | BSD |
| gargoyle | [disqus/gargoyle](https://github.com/disqus/gargoyle) | Apache-2.0 |
| pyecharts-app | [pyecharts/pyecharts-app](https://github.com/pyecharts/pyecharts-app) | MIT |
| channels-example | [jacobian/channels-example](https://github.com/jacobian/channels-example) | BSD |
| Open-Data-Catalog | [opendataphilly/Open-Data-Catalog](https://github.com/opendataphilly/Open-Data-Catalog) | MIT |

Check each tomb's LICENSE file upstream before reusing its code; this table was compiled for attribution only.

Fonts (Poppins, Inter, JetBrains Mono) are open-licensed (OFL) and loaded from Google Fonts. Icons are drawn inline in `frontend/src/components/icons.tsx`.

## License

[MIT](LICENSE).
