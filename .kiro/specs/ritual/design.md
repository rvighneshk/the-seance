# Design: Ritual

## Location
```
backend/app/ritual/
├── models.py      # RitualConfig, Attempt, RitualResult, Outcome, event models
├── loop.py        # controller (the algorithm below)
├── workspace.py   # git baseline, commit per patch, diff, revert
├── progress.py    # failure fingerprint + normalization
├── boot.py        # boot check using SandboxRunner.start_service
├── artifacts.py   # patch.diff, changelog.md, recipe.json, RESURRECT.md, test_smoke.py
├── trace.py       # ritual.json writer/reader
└── replay.py      # replay from a trace
```
Depends on: Autopsy (`classify`, build stage, `AutopsyReport`), Fixers (registry, apply), Sandbox runner.

## Required extensions to existing modules
1. **Autopsy build stage** accepts a `BuildRecipe(pip_preinstall: tuple[str, ...], pip_flags: tuple[str, ...], base_image: str)`. The generated script runs `pip install <preinstall>` first (after creating the venv), then the install command with the flags. With an empty recipe the output is identical to today's, so Autopsy tests do not change.
2. **SandboxRunner** gets `start_service(workspace, command, container_port, limits, ttl_s) -> ServiceHandle` with `.url`, `.logs()`, `.stop()`. Same hardening as `run` (cap-drop, limits, no secrets); the port is published on `127.0.0.1` only; a TTL guarantees cleanup. `FakeRunner` gets a scriptable fake service.

## State machine
```
 start ─► [workspace baseline] ─► attempt loop ───────────────┐
                                   │                          │
                  select fixer ─► apply patch ─► rebuild ─► classify ─► progress check
                      ▲  (noop/None: mark tried, reselect,     │
                      │   no attempt used)                      ├─ install/compile fail ─► next attempt
                      │                                         └─ both pass ─► boot check ─► succeeded | partial
                      └── budget/attempts/no fixer ─► failed
```

## Loop (pseudo-code)
```python
def run(report, workspace, config, fixers, build, sandbox, llm, emit) -> RitualResult:
    ws = Workspace.baseline(workspace)                  # git init + commit
    recipe = BuildRecipe()
    failure = FailureContext.from_report(report)        # includes failure_fingerprint
    tried: set[tuple[str, str]] = set()
    attempts = 0
    deadline = now() + config.total_budget_s
    while attempts < config.max_attempts and now() < deadline:
        if cancelled(): return finish("failed", "cancelled")
        patch = None
        while patch is None:                            # no-op loop does not consume attempts
            fixer = fixers.next(failure, tried, llm_enabled=config.llm_enabled)
            if fixer is None: return finish("failed", "no fixer left", tried)
            patch = fixer.plan(ws.path, failure)
            if patch is None or not ws.would_change(patch):
                tried.add((fixer.id, failure.failure_fingerprint)); emit(PatchNoop(fixer.id)); patch = None
        attempts += 1
        emit(AttemptStarted(attempts, fixer.id))
        ws.apply(patch); recipe = recipe.merged(patch.env)       # commit per patch
        result = build(ws.path, recipe, timeout=min(config.build_timeout_s, remaining(deadline)))
        new_failure = classify(result)                           # None when install+compile succeed
        tried.add((fixer.id, failure.failure_fingerprint))
        if new_failure is None:
            return boot_stage(...)                               # succeeded | partial
        if new_failure.failure_fingerprint == failure.failure_fingerprint:
            ws.revert_last(); recipe = recipe.without(patch.env) # ineffective
            emit(ProgressChanged(False))
        else:
            emit(ProgressChanged(True)); failure = new_failure
    return finish("failed", "budget exhausted", tried)
```
Termination argument: each loop iteration either increases `attempts` (bounded by `max_attempts`) or adds a new
(fixer, fingerprint) pair to `tried` (the inner loop; bounded by the finite fixer list for a fixed fingerprint).
`llm-patch` is added to `tried` after `LLM_TRIES_PER_FAILURE` uses of the same fingerprint, so the bound still holds.

### Amendments (2026-12-01)
- **Smoke stage (R7.4).** When install and compile pass and the smoke test fails, the failure becomes
  `current` (cause `unknown`, no hints, the boot log tail as `log_text`, fingerprint from the boot detail)
  and the loop continues instead of returning. At that stage a rebuild that fails is a regression
  (reverted); a passing rebuild runs the smoke test again: pass -> `succeeded`, same fingerprint -> reverted,
  new fingerprint -> progress. Stopping at this stage for any reason gives `partial`; the reason keeps the
  original wording and adds `; stopped: <why>` unless no fixer was left.
- **Stage order (R6.3).** `_stage(build)` is install (0), compile (1) or smoke (2); a rebuild at a lower stage
  than the current failure is reverted.
- **LLM retries (R5.5) and repeated patches (R5.6).** `llm_tries[fingerprint]` counts llm-patch uses; the
  fixer keeps a per-fingerprint history of its patches and adds it to the next prompt. `applied` maps
  (patch fingerprint, failure fingerprint) to the attempt that used it; a repeat is `patch.noop` (`no-change`).
- **Boot logs.** `BootOutcome.log` carries the scrubbed log tail of a failed smoke test. Services run with an
  attached `docker run --rm` client whose output is read as it arrives, because with `--rm` a crashed
  container is removed before `docker logs` can read it (pyecharts-app reported only
  "No such container").

## Failure fingerprint (progress.py)
`fingerprint = sha256(primary_cause + "|" + normalize(first_evidence_line))`. As built (task 4), `normalize` applies, in
order: lowercase; temp paths (`/tmp/...`, `/var/tmp/...`, `/private/tmp/...`, and Windows `<drive>:\...\temp\...`)
become `<tmp>`; hex runs of 8+ characters that are whole tokens (and digit-only runs of 8+) become `<h>`; remaining digit
runs become `<n>`; whitespace is collapsed. Placeholders are lowercase on purpose: normalization lowercases first, so an
uppercase `N` placeholder would turn into a letter on a second pass and break idempotence. Package and module names stay
visible, so `No module named 'jupyterpip'` and `... 'foo'` fingerprint differently, while the same failure with a different
temp directory name or hash fingerprints identically. A temp-path match runs to the next whitespace, so a Python traceback
line with a quoted `/tmp/...` path also absorbs the closing quote and comma; this is stable across runs.

## Workspace (workspace.py)
- Copy of the clone's files at the pinned SHA into `.workspaces/<id>/`, **excluding the clone's own `.git`**, then a
  fresh `git init` and a "baseline" commit. A fresh repository has no hooks or filters from the target repo, so git on the
  host never runs repo-provided code. Pass `-c core.autocrlf=false -c core.safecrlf=false` so diffs are byte-exact on Windows.
- `apply(patch)`: use the Fixers applier; commit "ritual: attempt N <fixer>".
- `revert_last()`: `git reset --hard HEAD~1` plus removal of untracked files created by the patch.
- `diff()`: `git diff <baseline> HEAD` (the deliverable patch).

## Boot check (boot.py)
- Command source: tomb config `smoke_test.command` (fields: `command`, `container_port`, `url_path`, `expect_http_status`); fallback detection for non-curated repos is best-effort and labelled as such.
- Typical Django 1.x boot needs more than `runserver` (migrations, `ALLOWED_HOSTS`, a SQLite database). Those steps are part of the tomb's `command` (for example `python manage.py migrate --noinput && python manage.py runserver 0.0.0.0:8000`). Whether a deterministic boot fixer is feasible is decided after the hand-resurrection (Day 5); until then boot failures end as `partial`.
- **Smoke kinds** (added after the first real runs, where gargoyle and django-userena are libraries and not web apps): `kind: "exec"` runs the command once with `runner.run(...)` and the venv volume mounted, as `. /venv/bin/activate && <command>`; success is exit code 0 (and `expect_output`, when given, appears in the output); the same timeout and scrubbed log tail apply. `kind: "http"` (default) is the service flow below. Manifest fields: `smoke_test.kind`, `command`, `container_port` and `url_path` and `expect_http_status` for http, `expect_output` for exec.
- Poll with short HTTP GETs (`urllib`) from the host to the published port; success on the expected status; timeout otherwise; capture the last 80 log lines for the report.

## Virtualenv between build and boot (decision, task 7 finding)
Found when building the boot check: the build creates its virtualenv at `/tmp/venv` inside a `docker run --rm`
container that mounts only `/work`, so the venv disappears when the build ends, and the boot (service) container
starts fresh and cannot see the installed packages. Without a fix every tomb that needs dependencies would end as
`partial` with an ImportError.

Options considered: (1) venv inside the workspace at `/work/.seance-venv`; (2) reinstall at boot; (3) build a derived
image per run; (4) **a per-run Docker named volume mounted at `/venv` in both the build and the service container**.

**Chosen: (4).** Reasons: on Windows, bind-mounted folders are slow for the thousands of small files pip writes (a
venv inside the workspace could push builds past the 240 s timeout); a named volume lives in Docker's own storage;
the workspace stays clean (no exclusion from the git diff or from `compileall`); no second network phase and no
derived images. Fallback if volumes cause trouble: option 1.
Design details:
- The runner API gets optional named-volume mounts (`Mount(volume, container_path)`); volume names must match
  `^seance-venv-[a-z0-9-]{8,40}$`; host paths are never accepted.
- `build_script(..., venv_dir="/tmp/venv")` keeps today's output by default; for a Ritual it uses `/venv` and starts
  with a clean directory every attempt (`find /venv -mindepth 1 -delete`), so a reverted patch can never leave its
  packages behind.
- The boot command runs as `. /venv/bin/activate && <smoke command>` in the service container with the same volume.
- The orchestration creates the volume at the start of a Ritual and removes it in a `finally` block;
  `scripts/cleanup_sandbox.py` lists and removes leftover `seance-*` containers and `seance-venv-*` volumes.
- Replay uses a new volume every time.

## Outcomes
| Outcome | Meaning |
|---|---|
| succeeded | install, compile, and boot all passed |
| partial | install and compile pass, boot did not (honest, still useful: "installs and compiles on Python 3.12") |
| failed | budget exhausted, cancelled, or no fixer could proceed |

## Artifacts (artifacts.py)
- `patch.diff`: from workspace diff.
- `changelog.md`: attempt table (fixer, evidence line, files changed, progress yes/no) in plain text.
- `recipe.json` and `RESURRECT.md`: base image, preinstalls, flags, install and boot commands, how to apply `patch.diff`.
- `test_smoke.py`: a tiny pytest that GETs the smoke URL and asserts the status; run as part of replay.
- `ritual.json`: config, ordered patches (serialized), recipe, outcome, timings. No prompts or LLM responses.

## Replay (replay.py)
Fresh workspace from the pinned SHA, apply recorded patches in order (reject on any mismatch), build with the recorded recipe, run the boot check, compare with the recorded outcome. No LLM.

## Hosted mode
Allowlist from the manifest; LLM factory returns `NullLLMClient`; replay is the default for allowlisted tombs; live
Ritual runs are available locally. Concurrency cap with a simple queue.

## Error handling
| Situation | Behaviour |
|---|---|
| Docker unavailable | `ritual.finished(failed, "sandbox unavailable")` with an actionable message |
| Build timeout | Attempt ends; classified as `install-timeout`; no fixer for it, so the Ritual stops as failed unless another hint applies |
| Patch rejected by applier | Fixer recorded as tried; reselect without using an attempt |
| Boot port already in use | Choose another ephemeral port; retry once |
| Cancellation | Stop between steps; clean up; outcome failed with reason "cancelled" |
| Any unexpected exception | Clean up containers, services, workspace; emit `ritual.finished(failed)` with a scrubbed reason |

## Testing strategy
- **Fake-driven scenarios** (FakeRunner scripted build results, fake fixers, fake service): success in 2 attempts; no-op fixers skipped without using attempts; same-fingerprint ineffective patch reverted and never retried; budget exhaustion; max attempts; install passes but boot fails (`partial`); LLM disabled leads to "no fixer left"; cancellation; cleanup on every path; replay equals recording.
- **Property tests (Hypothesis):** for random scripted sequences of failures and fake fixers: the loop always terminates within `max_attempts`; no (fixer, fingerprint) pair is applied twice; the final workspace diff equals the composition of the patches not reverted; `revert_last` restores the previous tree exactly; fingerprint normalization is idempotent and masks digits/hashes but keeps names; events are well formed (every `attempt.started` has a `build.result`).
- **Integration (real Docker, skipped without it):** one tomb through the full Ritual; replay of the recorded trace.
