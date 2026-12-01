# Implementation Plan: Fixers

Run one task per Kiro session ("Execute task N. Do only task N."). Tasks 1 to 7 need no sandbox and can start now;
task 8 needs the sandbox runner (Autopsy task 7).

- [x] 0. Snapshot real tomb files (manual, no Kiro)
  - Run `python scripts/snapshot_tomb_files.py` to copy manifests and key files of the Tier A tombs, at their pinned SHAs, into `backend/tests/fixtures/repos/<tomb-id>/`.
  - Read the copied `requirements.txt` files and note the exact lines the fixers must change.
    - _Requirements: R5.7_

- [x] 1. Models and fixer contract
  - Implement `base.py` (`FileEdit`, `EnvChanges`, `Patch`, `FailureContext`, `Fixer` protocol) as frozen Pydantic models with the canonical fingerprint.
  - [x] 1.1 Unit tests plus a property test: the fingerprint is stable and changes when any edit changes.
    - _Requirements: R1_

- [x] 2. Patch applier
  - Implement `apply.py`: path safety, size limits, atomic apply, revert, no-op detection, unified diff.
  - [x] 2.1 Property tests: apply/revert round trip, idempotence, unsafe-path rejection.
    - _Requirements: R3, R8.1_

- [x] 3. Requirement parsing helpers
  - Implement `pins.py` (requirements lines, `setup.py` `install_requires` literals, name normalization) preserving comments and blank lines.
  - [x] 3.1 Property tests: parse/render round trip; edits touch only target lines.
    - _Requirements: R5.4, R8.2_

- [x] 4. Registry and selection
  - Implement `registry.py`: alias table, unknown-hint reporting, tried-set keyed by (fixer id, failure fingerprint), selection order, LLM offered last.
  - [x] 4.1 Unit tests for every alias and for selection skipping tried pairs.
    - _Requirements: R2_

- [x] 5. Fixers: replace-vcs-dep and preinstall-build-dep
  - Implement `vcs.py` and `build_deps.py`, with the import-name to PyPI-name table.
  - [x] 5.1 Tests on real fixtures (open-data-catalog, pyecharts-app) plus idempotence.
    - _Requirements: R5.1, R5.2, R4_

- [x] 6. Fixers: swap-binary-wheel and relax-pins
  - Implement `wheels.py`, `relax.py`, and `pypi.py` (interface, HTTP client with timeout, fake).
  - [x] 6.1 Tests on real fixtures (channels-example, django-userena) plus the stdlib-backport delete case with the fake PyPI client.
    - _Requirements: R5.3, R5.4_
  - [x] 6.2 rename-package fixer; relax-pins on native build failures
  - New fixer for renamed packages (PIL -> Pillow and a few more); relax-pins also acts on native-build-failure when the failing package is pinned; hint lists updated.
    - _Requirements: R5.4_

- [x] 7. Fixer: modernize-packaging
  - Implement `packaging.py`.
  - [x] 7.1 Unit tests with small sample `setup.py` files.
    - _Requirements: R5.6_

- [x] 8. Fixer: py2to3 (needs sandbox runner)
  - Implement `py2to3.py`: parse compile-error file list, run `2to3 -w -n` through `SandboxRunner`, cap at 200 files.
  - [x] 8.1 Tests with `FakeRunner`; one integration test on gargoyle's files (skipped without Docker).
    - _Requirements: R5.5_

- [x] 9. LLM interface and null client
  - Implement `backend/app/llm/base.py`, `null.py`, and `LimitedLLMClient` (call and size limits, bounded retries).
  - [x] 9.1 Tests with a fake client: limit enforcement, retry bounds, error mapping.
    - _Requirements: R6.2, R6.7_

- [x] 10. LLM fixer
  - Implement `llm_fixer.py`: prompt assembly (scrubbed tail, up to 3 truncated files), schema validation, reuse of the patch applier checks, consent flag handling.
  - [x] 10.1 Tests with fake responses: valid edit, invalid JSON, `../` path, oversized edit, instruction-injection text inside a file (must not change behavior).
    - _Requirements: R6.1, R6.3 to R6.6, R6.8_

- [x] 11. Gemini adapter
  - Read the current Gemini API docs first. Implement `gemini.py` with `GEMINI_API_KEY` and `GEMINI_MODEL` from the environment, 429 and 5xx mapping, `Retry-After` handling, and structured JSON output. Add `.env.example` entries.
  - [ ] 11.1 Tests with an HTTP fake only; a manual smoke test script that is not part of CI. (SDK-fake tests done; the manual smoke script is not written yet.)
    - _Requirements: R6.2, R6.7, R6.9_

- [ ] 12. Changelog entries
  - Implement the per-patch changelog text (fixer id, reason, files, diff), scrubbed.
    - _Requirements: R7_

- [ ] 13. Integration and calibration
  - Run each fixer through the real Ritual on its tomb (after the Ritual spec is built); record which hypotheses held, update `fixer_hints` and the fixer details in this design.
    - _Requirements: R5_
