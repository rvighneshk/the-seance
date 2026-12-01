# Implementation Plan: Ritual

Prerequisites: Autopsy tasks 6 to 10 (scrub, sandbox runner, build stage, score, pipeline) and Fixers tasks 1 to 8.
Run one task per Kiro session.

- [x] 1. Models and events
  - Implement `RitualConfig`, `Attempt`, `RitualResult`, `Outcome`, and the event models; export their JSON schemas to `docs/schemas/`.
  - [x] 1.1 Unit tests for validation and defaults (including per-tomb overrides read from the manifest).
    - _Requirements: R1.3, R10_

- [x] 2. Extend the Autopsy build stage with `BuildRecipe`
  - Add `BuildRecipe` and make the build script apply preinstalls and flags; with an empty recipe the output must equal today's.
  - [x] 2.1 Tests: unchanged output for an empty recipe; correct script for preinstalls and `--no-build-isolation`.
    - _Requirements: R2.3_

- [x] 3. Workspace
  - Implement `workspace.py`: copy at pinned SHA, git baseline, commit per patch, `revert_last`, `diff`, `would_change`; git hooks disabled.
  - [x] 3.1 Property tests: revert restores the previous tree; diff equals the composition of applied patches.
    - _Requirements: R2_

- [x] 4. Failure fingerprint
  - Implement `progress.py` (`normalize`, `fingerprint`).
  - [x] 4.1 Property tests: idempotent normalization; same failure gives the same fingerprint; different package names give different fingerprints; digits and hashes are masked.
    - _Requirements: R5.1_

- [x] 5. The loop
  - Implement `loop.py` exactly as in the design pseudo-code, with dependency injection for fixers, build, sandbox, LLM, clock, and emitter.
  - [x] 5.1 Scenario tests with fakes (success in 2 attempts, no-ops, ineffective patch reverted, budget, max attempts, cancellation, LLM disabled).
  - [x] 5.2 Property tests: termination within `max_attempts`; no repeated (fixer, fingerprint); event well-formedness.
    - _Requirements: R3, R4, R5, R6.1, R10_
  - [x] 5.3 Glue: default registry and failure adapter
    - `default_registry()` registers all six deterministic fixers; `failure_from_classification()` and `classify_build()` turn Autopsy output into the loop's `FailureContext` and `classify` callable.
    - _Requirements: R3, R4_

- [x] 6. Sandbox service support
  - Add `start_service` to the runner protocol, the Docker implementation (loopback-only port, TTL, hardening, cleanup), and `FakeRunner`.
  - [x] 6.1 Tests with the fake; one real-Docker integration test (skipped without Docker).
    - _Requirements: R7.2, R7.5, R11_

- [x] 7. Boot check
  - Implement `boot.py`: tomb `smoke_test` config, start service, poll the smoke URL, status check, log capture, outcome mapping to `succeeded` or `partial`.
  - [x] 7.1 Tests with the fake service: success, wrong status, timeout, process exits early.
    - _Requirements: R7_
  - [x] 7.2 Shared virtualenv volume between build and boot
  - Per-run Docker named volume mounted at /venv in the build container and the service container; recreated clean every attempt; removed in a finally block.
    - _Requirements: R6, R7_
  - [x] 7.3 Exec smoke tests for libraries
  - `smoke_test.kind: "exec"`: one-shot command with the shared venv, exit 0 (and optional expected output); the CLI gets `--smoke-kind exec`; reports name the kind.
    - _Requirements: R7.6_
  - [x] 7.4 Honest outcome wording and smoke kind in the result
    - result.reason for a passed exec smoke says "library smoke test (exec) passed", never "booted"; RitualResult records smoke_kind.
    - _Requirements: R7.6, R8.2_

- [ ] 8. Artifacts
  - Implement `artifacts.py` and `trace.py`: `patch.diff`, `changelog.md`, `recipe.json`, `RESURRECT.md`, `test_smoke.py`, `ritual.json`; scrubbed.
  - [ ] 8.1 Tests: contents of each artifact for a scripted run; scrubbing leaves no host path or env value; trace round trip.
    - _Requirements: R8_

- [ ] 9. Replay
  - Implement `replay.py` and the mismatch report.
  - [ ] 9.1 Test: record a scripted successful run, replay it, get the same outcome and diff; tamper with a patch and get a mismatch.
    - _Requirements: R9_

- [ ] 10. Orchestration and API
  - Wire Autopsy -> Ritual in the pipeline; FastAPI endpoints to start, stream events (WebSocket/SSE), cancel, fetch artifacts; hosted-mode allowlist, LLM off, concurrency cap with a queue.
  - [x] 10a. CLI: run one tomb end to end
  - `backend/scripts/run_ritual.py <tomb-id>`: Autopsy, then the Ritual with the default registry, the build/boot callables and the tomb's smoke test; writes events.jsonl, result.json, patch.diff, changelog.md and recipe.json; always cleans up the volume and workspace.
        - _Requirements: R7_
  - [x] 10b. CLI boot overrides
  - `--smoke-command`, `--smoke-port`, `--smoke-path`, `--smoke-status`, `--boot-timeout` override the manifest's smoke_test for one run; the boot log tail is printed and stored.
    - _Requirements: R1, R3, R8, R10, R11_
  - [ ] 10.1 Tests: hosted mode rejects a non-allowlisted URL and never constructs the LLM client; queue limits concurrency.
    - _Requirements: R1.4, R10, R11.3_

- [ ] 11. Integration and Gate 2
  - Run the full Ritual on the Tier A tombs with real Docker; record outcome, attempts, credits, and time per tomb in the journal; fill each tomb's `smoke_test` in `tombs/manifest.json`.
  - Gate 2: at least one tomb reaches `succeeded` (or a clearly documented `partial` plus a plan). Update the fixer hypotheses in the Fixers design with what actually happened.
    - _Requirements: R3, R7, R9_

- [ ] 12. Kiro hooks and docs
  - Hook: when a file in `backend/app/fixers/` changes, run the fixer tests only.
  - Hook: when `tombs/manifest.json` changes, validate it against its schema.
  - Journal notes for the write-up.

- [x] 13. Loop gaps found in the first LLM runs (2026-12-01)
  - Smoke-test failures go to the fixers (R7.4), stage regressions are reverted (R6.3), llm-patch may retry a failure up to 3 times with the history of undone patches (R5.5), the same patch is never re-applied to a failure (R5.6), and service output survives `--rm` so crash logs reach the report and the fixers.
  - [x] 13.1 Tests: smoke failure fixed by the LLM; partial without it; build-breaking smoke patch reverted; bounded LLM retries; new smoke failure is progress; stopping at smoke stage is partial; unconfigured boot not offered; deterministic one-try rule kept; repeated patch is a no-op; stage regression reverted; crash output kept (fake and real Docker).
    - _Requirements: R3.2, R5.2, R5.5, R5.6, R6.3, R7.4_
