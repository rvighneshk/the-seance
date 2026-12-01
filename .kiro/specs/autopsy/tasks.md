# Implementation Plan: Autopsy Module

Status key: [x] done, [ ] to do. Run one task per Kiro session ("Execute task N. Do only task N.").

- [x] 1. Scaffold the module
  - Create `backend/app/autopsy/` with the files listed in the design, plus `backend/tests/autopsy/` and `backend/tests/property/`.
  - Add Hypothesis and pytest to dev dependencies (`backend/requirements-dev.txt`).
  - _Requirements: all_

- [x] 2. Models and events
  - Implement Pydantic models (`AutopsyReport`, `Signal`, `Py2Markers`, `Grade`, `RunResult`, `Limits`) and the event models.
  - Export the JSON schema for `AutopsyReport` to `docs/schemas/`.
    - _Requirements: R6.4, R8_
  - [x] 2.1 Add pytest tests for the models
    - Convert the checks in `backend/scripts/smoke_models.py` into `backend/tests/autopsy/test_models.py`; delete the script afterward.
    - Cover: a valid report builds; `score=150` is rejected; `runnable` must equal `bool(frameworks) and bool(entrypoints)`; `install_manifest` must be in `manifests`; `RunResult` rejects an exit code when `timed_out=True`; evidence is capped at 5 items; models are immutable (frozen); JSON round-trip works.
      - _Requirements: R6.4_ 
  - [x] 2.2 Tighten model test assertions
    - Replace `pytest.raises(Exception)` in the frozen-model tests with the specific exception Pydantic actually raises (`ValidationError`).
      - _Requirements: R6.4_

- [x] 3. URL validation and clone
  - Implement strict GitHub URL validation and shallow clone with SHA pinning and license detection.
  - Typed errors for invalid URL, not found, and network failure; allowlist check for hosted mode.
  - [x] 3.1 Property tests for URL validation (accepts valid, rejects injection and other hosts).
    - Extended after Hypothesis found `https://github.com/0/.git`: strategy no longer generates `.`, `..`, or names ending in `.git`; regression `@example` pinned; repo names `.` and `..` now rejected in the validator.
    - _Requirements: R1_
  - [x] 3.2 URL normalization
    - Add `normalize_github_url()`: trim outer whitespace, strip one trailing `/`, then strip one trailing `.git`, then call the strict validator and return the canonical URL.
    - Keep `validate_github_url` strict and unchanged (still rejects `.git` and a trailing slash). **Keep** the consecutive-hyphen owner rule.
    - Move `repo.git` and `repo/` from the known-bad list into a normalization test that expects the canonical URL. `https://github.com/0/.git`, `.../a/.`, `.../a/..`, and `.../a/b.git.git` must still be rejected after normalization.
    - Hypothesis properties: normalizing `valid_url + ".git"` or `valid_url + "/"` returns `valid_url`; normalization is idempotent on valid URLs; injection characters are still rejected.
    - Use the normalizer at the entry point of `clone_repo`.
      - _Requirements: R1.1_
  - [x] 3.3 Clone and allowlist tests
    - Load the hosted-mode allowlist from `tombs/manifest.json`, read at call time (not at import time), so tests can change it.
    - Add a test seam so the clone logic can be tested against a local temporary git repository (no network).
    - Tests: not-found and network failures give typed errors; a pinned SHA is checked out; license detection returns the expected id for a sample LICENSE; `days_dead` is computed from a fixed run date; hosted mode rejects a URL that is not in the manifest and accepts one that is.
      - _Requirements: R1.2, R1.3, R1.4, R1.5_

- [x] 4. Static scan
  - Port Python-2 marker detection, framework detection, entry-point detection, and manifest discovery from `tomb-tools/vet_tomb.py`.
  - Add `raise X, "msg"` and legacy octal literal patterns; exclude `build`, `dist`, `.git`, venvs.
  - Parity check: counts for repos both tools analyze should match the vet reports (for example gargoyle: 1 print statement, 5 `except X, e`, 35 Python files).
  - [x] 4.1 Unit tests with small sample repos; property test that marker counts are monotonic.
    - _Requirements: R2, R3_
  - [x] 4.2 Fix the print-statement counter and verify parity
      - Count only Python-2 print statements (`print "x"`, `print foo`); `print(x)` and `print (x)` must not count.
      - Run `scripts/parity_check.py` against the Tier A tombs and record any differences with an explanation.
      - _Requirements: R3.1_
  - [x] 4.3 Tighten the octal literal counter
    - Do not count decimals (`0.05`) or dates (`2017-01-05`); keep counting real legacy literals (`0755`, `[007, 012]`, `umask(022)`).
    - Re-run `scripts/parity_check.py` and note how the octal counts change.
    - _Requirements: R3.1_
  - [x] 4.4 Fix the flaky file-system property tests
    - Reproduce the `DeadlineExceeded` failure in `test_scan.py`, then set `deadline=None` on the file-system property tests only.
    - _Requirements: R3_

- [x] 5. Rule table and classifier
  - Implement `rules.py` as ordered data with grades and fixer hints, using the exact patterns in design.md ("Exact patterns"); implement `classify.py`.
  - Primary cause is stage-aware (requirement R5.7): split at `##STAGE compile`; the first matching rule in the install text wins, otherwise the first match in the compile text. All matches anywhere are signals.
  - Causes: `removed-stdlib`, `native-build-failure`, `python2-syntax`, `dead-vcs-dependency`, `package-not-found`, `packaging-breakage`, `undeclared-build-dependency`, plus `install-timeout`, `tool-error`, `unknown`. (`no-installable-manifest` comes from the scan, not from log text.)
  - Support `unknown` and `tool-error`; return evidence lines (max 5 per signal).
  - [x] 5.1 Golden tests from real captured logs, one per cause (see `docs/build-guide.md`, step 6.0; keep fixtures in `backend/tests/fixtures/logs/`, label hand-written ones `*_synthetic.log`).
  - [x] 5.2 Property tests: determinism, rule-order invariant, noise-insensitivity.
    - _Requirements: R5_
  - [x] 5.3 Model-based property test for the classifier
    - Independent reference implementation of the stage-aware choice inside the test file (patterns copied from design.md, not from rules.py).
    - Inputs: shuffled lines sampled from all real fixtures, an optional `##STAGE compile` marker line, and random Unicode text lines.
    - _Requirements: R5_
  - [x] 5.4 Install-success gate and real ALIVE fixtures
    - Remove `Please use pip<` and `invalid.*specifier` from the packaging-breakage pattern (they fire on pip warnings in successful installs).
    - Apply requirement R5.8: if the install part contains `##EXIT_INSTALL 0`, it yields no signals; signals list starts with the primary.
    - Update the reference model in `test_classify_model.py` to match; add ALIVE fixtures (expected: `unknown`, no signals).
    - _Requirements: R5.7, R5.8_

- [x] 6. Log scrubbing
  - Implement `scrub.py` (host paths, env values, token patterns).
  - [x] 6.1 Property tests: idempotence and no leakage.
  - _Requirements: R7.3_
  - [x] 6.2 Scrubber realistic token shapes
    - Google/Gemini API keys (AIza + 35 chars including - and _) and fine-grained GitHub tokens (github_pat_ + 22 chars + _ + 59 chars) must be fully redacted.
    - _Requirements: R7.3_

- [x] 7. Sandbox runner interface and Docker implementation
  - Define the `SandboxRunner` protocol in `backend/app/sandbox/`.
  - Docker implementation via the CLI: argument lists only, resource limits, `--cap-drop ALL`, `no-new-privileges`, non-root where supported (skip `--user` on Windows), per-run timeout plus `docker kill`, cleanup in `finally`.
  - Decode output as UTF-8 with `errors="replace"` and merge stderr into stdout inside the container (`exec 2>&1`) so logs are in order and never lost on Windows.
  - Provide a `FakeRunner` for tests.
  - _Requirements: R4.2, R4.3, R4.5, R7.2, R7.4_

- [x] 8. Build stage
  - Generate the marker-delimited build script (compile step skips `build`, `dist`, `tests`, `templates`, `docs`), run it through the runner, parse exit codes and syntax-error counts, detect no-output `tool-error`.
  - Keep at least the last 8,000 characters of the log so the root-cause error is not cut off.
  - Stream log lines as `build.log` events.
  - [x] 8.1 Pipeline tests with `FakeRunner`: success, install failure, compile failure, empty output, timeout, non-UTF-8 bytes.
  - _Requirements: R4_

- [x] 9. Score
  - Implement the heuristic with weights in a config object and a human-readable explanation string.
  - [x] 9.1 Property tests: range 0..100, monotonic in grade.
  - _Requirements: R6.1, R6.2_

- [x] 10. Pipeline orchestration
  - Wire clone → scan → build → classify → score → report; emit all events in order.
  - Ensure cleanup of containers and temp dirs on every path; handle the "alive" outcome.
  - _Requirements: R6.3, R7, R8_

- [ ] 11. API surface
  - FastAPI endpoint to start an autopsy and a WebSocket/SSE stream of events; return the final report JSON.
  - _Requirements: R8_

- [ ] 12. Integration and calibration
  - Run the pipeline on every curated tomb with real Docker; compare each result with `expected_cause_of_death` in `tombs/manifest.json` and update the manifest (and add the log as a fixture) when reality differs.
  - Compare scores against actual Ritual outcomes and adjust the weights.
  - "Resurrected" means the app boots and answers an HTTP request on its smoke URL, not full feature parity.
  - _Requirements: R5, R6_

- [ ] 13. Kiro hooks and docs
  - [x] 13.1 Hook: run the backend tests after the agent saves Python files (`.kiro/hooks/autopsy-tests-on-agent-save.json`, runner `scripts/run_tests.py`, log in `backend/hook-last-run.log`).
  - [ ] 13.2 Hook: when `rules.py` changes, remind to add a golden log fixture for any new cause.
  - [ ] 13.3 Add a short README in the module and record notes for the Kiro usage write-up (`docs/kiro-journal.md`).