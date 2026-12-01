# The Séance

**Summon dead Python repos back to life.**

Old repositories rot: pinned packages get yanked, `setup.py` hooks stop working, Python 2 code stops compiling. The Séance takes a broken repo at a pinned commit, works out why it died, and runs a fix-and-rebuild loop inside a locked-down Docker container until it builds again or runs out of ideas. You get the patch, a changelog, and a label that says exactly what was verified.

Built solo for **Kiroween 2026**, category **Resurrection**.

> **Status:** hackathon project. The backend pipeline (Autopsy, Ritual, fixers, sandbox) and the static viewer are done. The viewer shows **recorded runs on curated tombs**. There is no hosted live-run service yet.

## The hero flow

1. **Summon.** Choose a curated repo (a "tomb"), pinned to an exact commit SHA.
2. **Autopsy.** Clone it, read the manifests, run the first build, and name the cause of death with a resurrectability score.
3. **Ritual.** Apply one small patch, rebuild, and repeat. The loop stops when nothing improves or the attempt budget is spent.
4. **Smoke test.** Boot the app (HTTP check) or import the library, inside the container.
5. **Artifacts.** Patch, changelog and a shareable certificate. The **Graveyard** lists every past run.

## Honest outcomes

The tool never says "booted" when it only imported a module. Every result carries one of these labels:

| Label | What was verified |
| --- | --- |
| Resurrected (app answers HTTP) | The app started in the sandbox and answered an HTTP request. |
| Resurrected (library: install, compile, import smoke test) | A library installed, compiled and imported. It was not run as an app. |
| Partially resurrected (installs and compiles) | Dependencies install and the code compiles. The smoke test did not pass. |
| Stayed dead | The loop stopped with the exact failure shown. |

Current recorded runs: 1 resurrected as a library (`django-userena`), 2 partially resurrected (`gargoyle`, `pyecharts-app`), 2 stayed dead (`channels-example`, `Open-Data-Catalog`). Failures are shown with their real logs.

## How it works

- **Deterministic fixers first.** Each fixer is a class with `matches(failure)` and `apply(workspace) -> Patch`, registered in `backend/app/fixers/registry.py`. The current set: `relax-pins`, `py2to3`, `swap-binary-wheel`, `replace-vcs-dep`, `rename-package`, `modernize-packaging`, `preinstall-build-dep`.
- **The loop never edits files directly.** It only applies `Patch` objects, so every change is logged and reversible. A change that does not improve the failure is reverted.
- **An LLM is an optional fallback**, behind an `LLMClient` interface (Gemini). It is off by default and never enabled on the hosted site.
- **Reproducible.** Every run starts from the SHA pinned in `tombs/manifest.json`.

## Safety

This project runs code from strangers' repositories, so:

- Install, build, test and boot happen **only in Docker**, never on the host. Every container uses `--rm`, CPU and memory limits, `--pids-limit`, `--cap-drop ALL`, `--security-opt no-new-privileges`, a timeout and no secrets.
- The host only edits text files. **Git is never run inside a cloned repository** (a hostile `.git/config` can execute commands). Files are copied without `.git`, symlinks are skipped, and a fresh repository is started without hooks.
- Logs shown to users are scrubbed of environment values and host paths.
- The public site is meant to run allowlisted tombs only. Arbitrary URLs are for local use.
- Repository content is treated as untrusted data. Model output can only propose file edits that pass the same path and size checks as any patch.

## Repository layout

```
backend/app/
  autopsy/    clone, detect, parse manifests, first build, report, score
  ritual/     loop controller, attempt budget, progress check, boot check, events
  fixers/     pluggable fixers and the registry
  sandbox/    Docker lifecycle, limits, log capture
backend/tests/   unit, property (Hypothesis), golden-log fixtures
backend/scripts/ run_autopsy.py, run_ritual.py, scan_repo.py
frontend/        React 18 + TypeScript viewer (Graveyard, tomb pages, Under the hood)
tombs/manifest.json   curated tombs: URL, pinned SHA, cause of death
tomb-tools/      find_tombs.py, vet_tomb.py (candidate discovery and vetting)
scripts/         export_demo_data.py, run_tests.py, cleanup_sandbox.py, fe.cmd
.kiro/           specs, steering, hooks
docs/            Kiro journal, JSON schemas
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
python backend\scripts\run_ritual.py gargoyle --max-attempts 6
```

Arbitrary repository URLs are supported locally only and are best-effort. Remove leftover containers and volumes with `python scripts\cleanup_sandbox.py --yes`.

### Frontend

All frontend commands go through a Node container:

```powershell
scripts\fe.cmd install
scripts\fe.cmd test
scripts\fe.cmd build
scripts\fe.cmd dev        # http://localhost:5173
scripts\fe.cmd preview    # build, then serve on http://localhost:4173
```

To refresh the viewer with new recorded runs, run the Ritual, then `python scripts\export_demo_data.py`. It writes `frontend\public\demo-data\`.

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
| `LLM_ENABLED` | `false` by default. Enables the optional LLM fallback fixer. |
| `GEMINI_API_KEY` | Key for the LLM client. Required only when `LLM_ENABLED=true`. |
| `GEMINI_MODEL` | Model name. Not hard-coded. |
| `GITHUB_TOKEN` | Optional, for GitHub API rate limits during tomb discovery. |
| `HOSTED_MODE` | `true` restricts runs to allowlisted tombs and disables the LLM. |

Free-tier LLM prompts may be used by the provider to improve its products. Do not enable the LLM on code you are not willing to send.

## Built with Kiro

The project is spec-driven. Specs, steering and a hook live in `.kiro/`:

- **Specs** for `autopsy`, `fixers` and `ritual` (requirements, design, tasks).
- **Steering** docs for product, structure, tech, safety and design.
- **A hook** that runs the fast test suite whenever the agent saves a Python file in `autopsy` or `tests`.
- **Property-based tests** (Hypothesis) on version-range resolution and patch apply/revert idempotence. One of them exposed a flaw in the spec itself.

Approximate counts (from `frontend/public/demo-data/stats.json`; test functions are counted before parametrization, so real pytest cases are more): 67 of 88 spec tasks done, 745 test functions, 75 property tests, 13 golden log fixtures. The "Under the hood" page in the viewer shows these numbers and the lessons testing taught. The running log of how Kiro was used is in `docs/kiro-journal.md`.

## Limits

- Curated tombs only on the hosted site; arbitrary repos are local and best-effort.
- Python is the primary ecosystem. Node/TypeScript is a stretch goal.
- The viewer shows recorded runs, not live ones.
- Some tombs stay partially resurrected or dead. That is reported, not hidden.
- Tomb license identifiers (`license_spdx`) in the manifest are not yet checked. Confirm each license and credit the original authors before public use.

## Credits

Each tomb belongs to its original authors and is linked with its pinned SHA in `tombs/manifest.json` and on its tomb page. Fonts (Poppins, Inter, JetBrains Mono) are open-licensed (OFL) and loaded from Google Fonts. Icons are drawn inline in `frontend/src/components/icons.tsx`.

## License

No license file has been added yet. Add a `LICENSE` before making the repository public.
