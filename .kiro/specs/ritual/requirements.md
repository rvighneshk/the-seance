# Requirements: Ritual

## Introduction
The Ritual is the fix-and-rebuild loop at the heart of The Séance. Given a failed Autopsy it repeatedly picks a
fixer, applies one patch, rebuilds in the sandbox, re-classifies, and stops when the app boots, the budget is
spent, or no fixer can make progress. It then delivers the artifacts: a patch, a changelog, a build recipe, and a
smoke test.

"Resurrected" means the app installs, compiles, boots in the sandbox, and answers an HTTP request on its smoke URL
with the expected status. It does not mean full feature parity. Old 2010 to 2017 apps often install and compile but
fail at boot; that is reported honestly as **partial**, not hidden.

## Requirements

### R1: Start
1. WHEN a Ritual is requested for an Autopsy report that is not alive THEN the system SHALL create an isolated workspace from the clone at the pinned SHA and start the loop.
2. IF the report is alive THEN the system SHALL refuse with "not a tomb".
3. The Ritual SHALL accept a configuration with defaults: `max_attempts=6`, `build_timeout_s=240`, `total_budget_s=600`, `boot_timeout_s=60`, `llm_enabled=false`. Defaults SHALL be overridable per tomb in `tombs/manifest.json`.
4. WHILE running in hosted mode THE system SHALL accept only allowlisted tombs and SHALL NOT enable the LLM.

### R2: Workspace and history
1. The workspace SHALL be a git repository with the baseline commit at the pinned SHA's content; each applied patch SHALL become its own commit labelled with the attempt number and fixer id.
2. The deliverable patch SHALL equal the diff from the baseline to the final commit.
3. Environment changes (preinstalls, flags) SHALL be accumulated in a build recipe and SHALL NOT be lost between attempts.

### R3: The loop
1. EACH attempt SHALL: select a fixer for the current failure, apply its patch, rebuild with the accumulated recipe, classify the new output, and compare it with the previous failure.
2. The loop SHALL stop with an outcome when: the app boots (`succeeded`); install and compile pass but the smoke test still fails when no fixer can make progress or the budget runs out (`partial`, see R7.4); or the budget is exhausted or no fixer can proceed before install and compile pass (`failed`).
3. The loop SHALL never exceed `max_attempts` or `total_budget_s`, and SHALL honor a cancellation request between steps.

### R4: Selection and escalation
1. The loop SHALL ask the fixer registry for the next fixer using the classification's `fixer_hints`.
2. IF a fixer returns no patch, or the patch is a no-op, THEN the loop SHALL record it as tried and select again WITHOUT consuming an attempt.
3. IF no deterministic fixer remains AND the LLM is enabled AND budget remains THEN the loop SHALL try the LLM fixer; OTHERWISE it SHALL stop (as `failed`, or `partial` at the smoke-test stage) with the list of fixers tried.

### R5: Progress and loop protection
1. After each rebuild the loop SHALL compute a failure fingerprint from the primary cause and the first evidence line, normalized (numbers, hex strings, and temporary paths replaced by placeholders).
2. IF the fingerprint is unchanged after a patch THEN the patch SHALL be recorded as ineffective and SHALL be reverted. A deterministic (fixer, fingerprint) pair SHALL NOT be tried again; `llm-patch` follows R5.5.
3. IF the fingerprint changed THEN the loop SHALL record "progress" even when the cause label is the same, because a new failure means the previous one was fixed.
4. The loop SHALL terminate for any sequence of fixers and failures (no infinite loops).
5. *(Amended 2026-12-01.)* The LLM fixer MAY be offered the same failure fingerprint up to 3 times (attempts and no-ops together), because unlike a deterministic fixer it can propose something different. Each repeat SHALL tell the model which earlier patches for that failure were undone. *Why:* on pyecharts-app the LLM's first idea for a failure was wrong and the single try ended the Ritual.
6. *(Amended 2026-12-01.)* The same patch (by patch fingerprint) SHALL NOT be applied twice for the same failure; a repeat is a `patch.noop` with reason `no-change`.

### R6: Stage progression
1. The loop SHALL treat install, compile, and boot as ordered stages. A failure in an earlier stage SHALL be fixed before a later stage is considered (consistent with Autopsy R5.7).
2. WHEN install and compile both succeed THEN the loop SHALL run the boot check.
3. *(Amended 2026-12-01.)* A patch that moves the build back to an earlier stage (for example compile failing becomes install failing) SHALL be reverted as ineffective even though the fingerprint changed. At the smoke-test stage a patch SHALL be kept only if install and compile still pass and the smoke failure changed or the smoke test passes.

### R7: Boot check
1. The boot check SHALL start the app inside the sandbox using the tomb's `smoke_test.command` (required for curated tombs) or, for other repos, a best-effort detected command (`manage.py runserver`, `python app.py`, `flask run`).
2. The app SHALL listen on a sandbox port mapped to an ephemeral host port; the boot check SHALL poll the smoke URL until it answers or `boot_timeout_s` elapses.
3. Success SHALL require the expected HTTP status (default 200).
4. IF the boot fails THEN the output SHALL be classified (boot-stage failures are `unknown` in v1) and the Ritual outcome SHALL be `partial` unless a fixer makes progress. The failed smoke test SHALL become the current failure (cause `unknown`, no hints, the boot log tail as its log) and the loop SHALL continue; in v1 only `llm-patch` can take it. A boot that did not run (no smoke test configured) is not offered to fixers. *(Clarified 2026-12-01: the loop had stopped at the first failed boot, so no fixer was ever offered it, as seen on gargoyle's `get_cache` ImportError.)*
5. A booted app SHALL remain available for a live preview for a limited time (default 10 minutes), then be stopped and cleaned up.
6. A tomb's `smoke_test` SHALL have a `kind`: `http` (default; the app is started as a service and must answer on its smoke URL) or `exec` (for libraries and command-line tools: a one-shot command run in the sandbox with the shared virtualenv, which must exit 0 and may require a substring in its output). The result and every report SHALL name the kind, so "resurrected" is never overstated: an `exec` success means the project installs, compiles and passes its import smoke test, not that an app serves pages.

### R8: Outcomes and artifacts
1. A finished Ritual SHALL produce: `patch.diff`, `changelog.md` (per attempt: fixer, reason, files, result), `recipe.json` and `RESURRECT.md` (how to reproduce the build, including base image and preinstalls), a generated `test_smoke.py`, and a `ritual.json` trace.
2. The result SHALL include data for the certificate (days dead, number of fixes, attempts, outcome, score) and SHALL be honest: `partial` and `failed` outcomes SHALL say what stopped them.
3. Artifacts SHALL be scrubbed of host paths, environment values, and secrets.

### R9: Replay
1. A successful Ritual's `ritual.json` SHALL contain enough to replay it: the ordered patches and the final recipe.
2. Replay SHALL apply the recorded patches to a fresh workspace, build with the recorded recipe, run the boot check, and SHALL NOT call any LLM. It SHALL report a mismatch if the result differs from the recording.
3. The hosted site SHALL use replay for allowlisted tombs so demonstrations are fast and deterministic.

### R10: Events
1. The Ritual SHALL emit typed, ordered, JSON-serializable events: `ritual.started`, `attempt.started`, `fixer.selected`, `patch.applied`, `patch.noop`, `build.log`, `build.result`, `progress.changed`, `llm.requested`, `llm.completed` (never including prompt or response text), `boot.started`, `boot.result`, `ritual.finished`.
2. Every `attempt.started` SHALL have a matching `build.result` unless the Ritual was cancelled.
3. Event payloads SHALL carry the real technical facts; any séance-style flavor text belongs to the UI, never replacing the real output.

### R11: Safety and cleanup
1. Repository code SHALL run only inside the sandbox (builds, tests, boot); fixers on the host only edit text files in the workspace.
2. Containers, services, temporary workspaces, and ports SHALL be released on success, failure, timeout, and cancellation.
3. The hosted site SHALL cap concurrent Rituals (default 2) and queue the rest.
4. *(Amended 2026-12-01.)* IF a rebuild ends without exit codes and did not time out (the container died) THEN the loop SHALL revert that attempt's patch and stop with a reason starting with "sandbox error", and the exporter SHALL NOT publish that run. *Why:* during one recording session Docker stopped mid-build in 6 of 10 runs, and the loop kept the patches as "progress", so django-userena was recorded as dead.
