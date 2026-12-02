# Kiro Journal: The Séance

Running log of how Kiro was used to build The Séance (Kiroween 2026, Resurrection).
Raw material for the Devpost "How I used Kiro" write-up, the blog post, and the social post.

**Rules for this file**
- Be honest. Say what Kiro did, what Claude (chat) or other tools did, and what I did by hand.
- Log failures and dead ends too; they show real experimentation.

---

## Project facts
| Item | Value |
|---|---|
| Category | Resurrection (solo, student) |
| Submission deadline | Fri Dec 4, 2026, 2:00 PM PT (my target: submit Dec 3) |
| Kiro credits | 4,000 requested (redeem by Dec 4; expire Dec 31) |
| Repo | https://github.com/rvighneshk/the-seance (MIT License) |
| Kiro surface used | Kiro CLI on Windows (PowerShell, Python 3.14.6) |

## Credits tracker
| Date | Task | Credits used | Remaining (approx.) | Time | Note |
|---|---|---|---|---|---|
| before Nov 28 | Autopsy task 1: scaffold | 2.04 | 3,998 | 2m 53s | 11 module files + test folders |
| before Nov 28 | Autopsy task 2: models + events | 2.63 | 3,995 | 2m 58s | schema exported; 2 failed smoke runs, self-fixed |
| before Nov 28 | Autopsy task 3: URL validation + clone | 2.81 | 3,993 | 2m 18s | 34 tests pass |
| before Nov 28 | Fix after Hypothesis failure (strategy + `.`/`..` rule) | 1.31 | 3,992 | 2m 10s | 38 tests pass |
| before Nov 28 | Hook test prompt (comment already existed, no edit) | 0.14 | 3,991 | 8s | wasted turn, see mistakes |
| before Nov 28 | Task 3.2: URL normalization | 1.33 | 3,990 | 3m 12s | 51 tests |
| before Nov 28 | Task 2.1: model tests | 1.02 | 3,989 | 52s | 29 model tests (80 total) |
| before Nov 28 | Task 3.3: clone + allowlist tests | 3.38 | 3,985 | 6m 40s | +23 tests (103 total) |
| before Nov 28 | Task 4: static scan | 4.22 | 3,981 | 18m 28s | +77 tests (180 total); longest and costliest so far |
| before Nov 28 | Task 4.2: print-statement regex fix | 0.58 | 3,980 | 1m 9s | test_scan.py: 79 pass |
| before Nov 28 | Task 2.2: tighten model test assertions | 0.72 | 3,979 | 1m 11s | test_models.py: 29 pass |
| before Nov 28 | Task 4.3: tighten octal counter | 0.90 | 3,979 | 1m 43s | test_scan.py: 89 pass |
| before Nov 28 | Task 5: rule table + classifier | 2.74 | 3,976 | 5m 32s | 219 tests (27 new); all 10 golden fixtures pass first run |
| before Nov 28 | Task 5.3: model-based classifier test | 1.52 | 3,975 | 33m 13s | 500 examples agree; tool steps only ~100s, rest likely waiting; 1 flaky scan test |
| before Nov 28 | Task 4.4: flaky test fix | 0.70 | 3,974 | 5m 52s | did not reproduce; `deadline=None` added anyway |
| before Nov 28 | Task 5.4: install gate + pattern fix | 3.37 | 3,971 | 3m 7s | 230 tests pass |
| before Nov 28 | Autopsy task 6: log scrubbing | 2.81 | 3,968 | 5m 3s | 65 new tests (47 unit + 18 property) |
| Nov 28 | Task 6.2: realistic token shapes | 3.34 | n/a | 8m 34s | patterns already fine; 13 tests added (78 scrub tests total) |
| Nov 28 | Fixers task 1: models + contract | 2.13 | n/a | 7m 29s | 43 new tests |
| Nov 28 | Autopsy task 7: sandbox runner (+ unplanned drift) | 6.44 | n/a | 8m 11s | 387 passed, 4 skipped; ended with monthly usage limit |
| Nov 28 | Autopsy tasks 8, 9, 10 + `run_autopsy.py` | not recorded | n/a | not recorded | logs lost (terminal history); read credit totals from the Kiro usage page |
| Nov 28 | Fixers task 2: patch applier | 3.77 | n/a | 8m 25s | rewrote an existing apply.py to the spec; 102 pass, 2 skipped |
| Nov 28 | Fixers task 3: requirement parsing | 4.53 | n/a | 6m 39s | 48 new tests; 150 pass in tests/fixers |
| Nov 28 | Fixers task 4: registry | 3.52 | n/a | 6m 8s | 531 passed, 6 skipped (fixers + autopsy) |
| Nov 28 | Fixers task 5: replace-vcs-dep + preinstall-build-dep | 3.06 | n/a | 6m 15s | 16 new tests |
| Nov 28 | Fixers task 6: swap-binary-wheel + relax-pins + PyPI client | 4.21 | n/a | 7m 30s | 226 pass in tests/fixers |
| Nov 28 | Fixers task 7: modernize-packaging | 4.61 | n/a | 83m 48s | 243 pass in tests/fixers; wall time mostly idle (my guess) |
| Nov 28 | Ritual task 1: models + events | 4.84 | n/a | 4m 54s | 743 pass overall |
| Nov 28 | Ritual task 3: workspace | 6.07 | n/a | 14m 30s | 20 new tests |
| Nov 28 | Ritual task 4: failure fingerprint | 3.65 | n/a | 3m 3s | 16 new tests |
| Nov 28 | Ritual task 5: the loop | 7.78 | n/a | 12m 54s | 797 passed, 2 skipped, 8 Docker deselected |
| Nov 28 | Fixers task 8: py2to3 | 2.09 | n/a | 8m 7s | 25 tests; real-Docker test passed; 830 passed, 2 skipped |
| Nov 28 | Ritual task 5.3: glue | 2.01 | n/a | 5m 51s | 21 tests; first fixer correct on all 5 real logs |
| Nov 28 | Ritual task 6: sandbox services | 4.11 | n/a | 6m 19s | real-Docker test passed |
| Nov 28 | Ritual task 7: boot check | 3.50 | n/a | 18m 43s | 26 tests; found the venv gap (see below) |
| Nov 28 | Ritual task 7.2: shared venv volume | 4.56 | n/a | 15m 53s | 943 passed, 14 skipped; real-Docker test passed |
| Nov 28 | Ritual task 10a: run_ritual.py CLI | 7.45 | n/a | 14m 52s | 11 new tests |

Recorded per-task credits add up to **113.95** across thirty-four sessions up to Nov 28 (Autopsy tasks 8, 9, 10 were not recorded). The Kiro usage page showed **251.19 of 4,000** credits used in total on Dec 2, which is the authoritative figure; the later sessions (viewer, LLM fixer, loop fixes, recordings) were not logged per task. The Kiro monthly limit stopped work on Nov 28 and the 4,000 hackathon credits arrived later the same day.

---

## Feature coverage
- [x] **Spec-driven development**: three specs (autopsy, fixers, ritual) executed task by task; several requirements amended from real data (R5.7, R5.8, R1.5/R3.5, and the Day 2 loop amendments).
- [x] **Steering docs**: five docs; `safety.md` caught a violation in AI-written code on Day 2; the `tech.md` Environment section was added after measured shell slips.
- [x] **Agent hooks**: test hook verified (see Hooks table).
- [x] **Property-based testing**: one real catch, a flaw in the spec itself (see the table).
- Not used: MCP servers, custom agents, Kiro powers, Kiro Crew. No spec-vs-vibe experiment was run.

---

## Daily log

### Day 1: up to Sat Nov 28, 2026

> Date correction: I logged every earlier session as Nov 22, but the work actually ran over several days up to Nov 28 (today). The real date of each session was not recorded.

**Goal today:** Pick the idea, set up the repo and Kiro foundation, find "tombs" (dead repos to resurrect), run Autopsy tasks 1 to 3.

#### Entries

### Idea and scope decision
- Feature: Other
- Tool used: Claude chat (brainstorming), by hand
- What I did: Compared ideas against the prizes and judging criteria; chose The Séance (Resurrection) and scoped it to old Python projects with curated tombs.
- What happened: Set gates: Autopsy works on the tombs (Nov 25), first tomb boots (Nov 27), tombs reliable (Nov 29); anything later is polish.
- Impact: Prevents scope creep for a solo build.
- What I changed afterward: Dropped the Best Startup prize (not a founder); not pursuing Ghost of Kiroween Past (no 2025 entry).

### Public repo and credits
- Feature: Other
- Tool used: by hand
- What I did: Created the public GitHub repo, requested Kiro credits.
- What happened: The repository is public on GitHub with an MIT license; `.kiro/` is committed and never gitignored. The hackathon credits arrived on Nov 28.
- Impact: Required for eligibility (public repo, license, `/.kiro` at root).

### Steering docs created and verified
- Feature: Steering
- Tool used: drafted in Claude chat, verified in Kiro
- What I did: Added `product.md`, `tech.md`, `structure.md`, `safety.md` (always included) and `design.md` (only for `frontend/**`), then asked Kiro to summarize the project.
- What happened: Kiro's summary was accurate.
- Impact: Project rules (deterministic fixers first, sandbox safety, spooky design) apply to every task without re-explaining.
- What I changed afterward: added the Environment section to `tech.md` after Windows shell slips (see the task 5 review).

### Autopsy spec created
- Feature: Spec
- Tool used: drafted in Claude chat, reviewed in Kiro
- What I did: Added `.kiro/specs/autopsy/` with requirements (EARS-style), design, and tasks.
- Impact: The spec was based on real failure cases from vetting ~75 repos (Python 2 syntax, `use_2to3`, `pg_config`, dead Mercurial dependency, undeclared build dependency).

### Tomb hunting scripts
- Feature: Other
- Tool used: scripts drafted in Claude chat, run by hand with Docker
- What I did: Ran `find_tombs.py` and `vet_tomb.py` on Flask and Django candidates.
- What happened: Found a script bug (output decoded wrongly on Windows made many logs empty, so repos showed "unknown"); fixed it and added `--rerun`. Many "dead" verdicts were false positives (errors only in test or template files), so I curated a shortlist by reading logs, and wrote `tombs/manifest.json` with 8 candidates.
- Impact: Proved the Autopsy approach on real repos before building it.

### Autopsy tasks 1 to 3 executed in Kiro CLI
- Feature: Spec, Steering
- Tool used: Kiro CLI (Windows, PowerShell, Python 3.14.6)
- What I did: Ran "Execute task N from the autopsy spec. Do only task N" three times, one task per prompt.
- What happened:
  - Task 1 (2m 53s, 2.04 credits): created all 11 module files and the test folders. Kiro noticed `requirements.txt` was garbled and created a clean `requirements-dev.txt` instead of touching it.
  - Task 2 (2m 58s, 2.63 credits): implemented the models and events. Kiro compared the requirements against the scaffold and added three events the scaffold missed (`build.started`, `classify.done`, `report.ready`). Its first smoke run failed twice (a Pydantic `max_length` constraint conflicted with a validator that truncates); it diagnosed and fixed that itself. It exported the JSON schema to `docs/schemas/`.
  - Task 3 (2m 18s, 2.81 credits): implemented URL validation, allowlist check, license detection, shallow clone with SHA pinning, and typed errors. 34 tests pass.
- Impact: About 8 minutes of agent time and 7.48 credits for three tasks.

### What the first test run showed (and did not)
- Feature: Spec / testing
- Tool used: Kiro CLI
- What happened: Kiro's first pytest run had 2 failures out of 34, both from its table of known-bad URLs (`repo.git` and an owner with consecutive hyphens). Kiro changed the code to reject both.
- **Honest note for the write-up:** these came from the example table, not from the Hypothesis properties (all 5 passed first time). Do not present them as a property-based-testing catch.

### Gaps I found in Kiro's work (not flagged by Kiro)
- Only URL validation is tested. No pytest tests for the models (Kiro used a throwaway `scripts/smoke_models.py`), and none for `clone_repo` (allowlist, SHA pin, typed errors, license detection, days dead).
- The allowlist reads `HOSTED_MODE` and `TOMB_ALLOWLIST` environment variables at import time instead of `tombs/manifest.json`.
- Kiro's tests reject `.git` and a trailing slash; my guide said to normalize them.
- Steering says Python 3.12 but the venv is 3.14.6.
- The garbled `requirements.txt` came from a command in my guide (`pip freeze >` writes UTF-16 in PowerShell).
- Follow-up tasks 2.1, 3.2, and 3.3 added to `tasks.md`. Status: 2.1, 3.2 and 3.3 done.

### Hooks: what I learned before building one
- Feature: Hook
- Tool used: Kiro docs (read Nov 22)
- What happened: Kiro's file-based hook triggers (File Create / Save / Delete) fire only for changes **made by the agent**, not manual editor changes. My first plan assumed "when I save"; that was wrong. Since Kiro writes most of the code, an agent-save hook still fits.
- Impact: Hook is stored as `.kiro/hooks/*.json`, works in both the IDE and CLI V3.

### Hook verified (and what it showed)
- Feature: Hook
- Tool used: Kiro CLI 3.5.0, `.kiro/hooks/autopsy-tests-on-agent-save.json`, `scripts/run_tests.py`
- What I did: Added a `PostFileSave` hook that runs the backend tests after the agent saves a Python file; loosened the matcher to `\\.py$`; checked `/hooks` lists it; had `run_tests.py` append a line to `backend/hook-last-run.log` after every run.
- What happened: At first I saw nothing. Running the script by hand showed 1 real test failure (see next entry), so the plumbing worked. After the fix, `hook-last-run.log` got new lines, including "38 passed".
- Impact: The hook runs the whole suite (about half a second) after each agent write, so a bad edit is flagged immediately. Because it runs on every Python write, one Kiro task produces several runs.
- Note: I am not sure which change made it fire (session restart, new script, or looser matcher); do not claim a cause in the write-up.

### Hypothesis found a generator/validator mismatch
- Feature: PBT
- Tool used: Kiro CLI, pytest, Hypothesis
- What happened: A run that had been green (34 passed) later failed with the falsifying example `https://github.com/0/.git`. The validator correctly rejects a repo named `.git`; the test's strategy wrongly allowed it.
- Impact: Hypothesis explored an edge case the example tables missed.
- **Honest note:** the flaw was in the test strategy, not the product code. Do not present it as a product bug caught.

### Real validator gap found by reasoning, confirmed by Kiro
- Feature: Spec / testing
- Tool used: Claude chat (hypothesis), Kiro CLI (verification and fix)
- What happened: I suspected repo names `.` and `..` also passed the regex. Kiro confirmed the regex admits them and added an explicit check in `clone.py`.
- Impact: A genuine (minor) validator bug fixed. It came from reasoning about the failure, not from Hypothesis itself.

### Kiro adapted my prompt
- Feature: Spec
- Tool used: Kiro CLI
- What happened: I asked for an `@example` on the parametrized rejection test. Kiro noticed `@example` only works on `@given` tests, so it added a new `@given` test with `@example("https://github.com/0/.git")`. Its first attempt used the wrong arguments; it fixed that on the next run.
- Impact: The fix took 2m 10s and 1.31 credits, stayed within "do only this change", and ended with 38 tests passing.

### Tasks 3.2, 2.1, 3.3 and 4 (one working session)
- Feature: Spec
- Tool used: Kiro CLI 3.5.0
- What I did: Ran each task from the updated `tasks.md` with "Do only task N" prompts, one Kiro session each; the test hook ran after agent edits.
- What happened:

| Task | Time | Credits | Tests after |
|---|---|---|---|
| 3.2 URL normalization | 3m 12s | 1.33 | 51 |
| 2.1 model tests | 52s | 1.02 | 80 (29 new) |
| 3.3 clone + allowlist tests | 6m 40s | 3.38 | 103 |
| 4 static scan | 18m 28s | 4.22 | 180 |

- Impact: Four spec tasks, about 29 minutes of agent time, 9.96 credits, and the suite went from 38 to 180 passing tests.

### More Hypothesis findings (again, test-side)
- Feature: PBT
- Tool used: Kiro CLI, Hypothesis
- What happened:
  - Task 3.2: the property "injecting any metacharacter anywhere is still rejected" failed when Hypothesis put a space at position 0. Normalization trims outer whitespace on purpose, so the property overreached. Kiro rewrote it to inject inside the URL body.
  - Task 4: both new Hypothesis tests failed a health check because they used pytest's function-scoped `tmp_path` fixture, which is not reset between generated examples. Kiro switched to `tempfile.mkdtemp` inside the test body.
- Impact: Hypothesis forced the spec's intent to be explicit (whitespace trimming is deliberate) and taught a real tooling lesson.
- **Honest note:** neither is a bug in the product code. Do not present these as defects caught.

### Real git for clone tests, and a date bug in the test fixture
- Feature: Spec / testing
- Tool used: Kiro CLI
- What happened: For task 3.3 Kiro built a `LocalGitRunner` test seam that runs real git against a local bare repo (no network), and loaded the allowlist from `tombs/manifest.json` at call time instead of an environment variable at import time. Its first run failed 1 of 23: the fixture used `--date`, which sets only the author date, while the code reads the committer date (`%cI`). Kiro fixed it with `GIT_COMMITTER_DATE`. It also documented why `days_dead` is 1826, not 1827 (`timedelta.days` truncates).
- Impact: Resolves two gaps I flagged earlier (clone behaviours untested; allowlist not tied to the manifest).

### Task 4 review: things to verify, not trust
- Feature: Spec / review
- Tool used: Claude chat (review of the Kiro log), by hand
- What I noticed:
  - Kiro's attempt to list the `tomb-tools` folder failed, so it probably never read `vet_tomb.py`, yet its summary says the scan "matches vet_tomb.py's approach". I must not claim a faithful port until the parity check below passes. Make sure `tomb-tools/` is committed to the repo.
  - The print-statement regex also counts `print (x)`, which is valid Python 3 and common in py2/py3-compatible code, so it can inflate the Python-2 marker count. Remove that case.
  - Task 2.1's frozen-model tests catch bare `Exception`; they should expect Pydantic's `ValidationError`.
- Good practice I want to keep: the no-execution test also asserts `print_statement == 1`, proving the file was actually read, so a scan that skipped everything cannot pass. The scan also walks directories in sorted order and prunes excluded ones before descending, so results are deterministic.

### Tasks 4.2 and 2.2 (small follow-ups)
- Feature: Spec
- Tool used: Kiro CLI
- What happened:
  - Task 4.2 (1m 9s, 0.58 credits): removed `(` from the print-statement character class so `print (x)` is no longer counted. The regex is now `^\s*print\s+["'\w]`, the same as the one in `vet_tomb.py`. Kiro's earlier reasoning for including it was that `print (x)` is still a statement in Python 2; true, but irrelevant, because the counter exists to find constructs that break on Python 3. Kiro said it would add "four" tests and then added two; trust the diff, not the narration.
  - Task 2.2 (1m 11s, 0.72 credits): Kiro did not guess the exception type. It ran a quick experiment, confirmed all five frozen models raise `pydantic.ValidationError`, and replaced the five `pytest.raises(Exception)` calls. It also noted the old comment "ValidationError or TypeError" was a Pydantic v1 hedge.
- Impact: Both open items from the task 4 review closed in about 2 minutes for 1.30 credits.

### Parity check: static scan vs the original vet script
- Feature: Spec / verification
- Tool used: `scripts/parity_check.py` (written in Claude chat, run by hand), `backend/scripts/scan_repo.py`
- What happened: Cloned four Tier A tombs at their pinned SHAs and compared the scan with the vet reports:

| Tomb | Python files | print stmt | except X, e | Frameworks / entry points / manifests |
|---|---|---|---|---|
| open-data-catalog | 42 = 42 | 0 = 0 | 0 = 0 | match |
| pyecharts-app | 33 = 33 | 0 = 0 | 0 = 0 | match |
| django-userena | 79 = 79 | 4 = 4 | 0 = 0 | match |
| gargoyle | 35 = 35 | 1 = 1 | 5 = 5 | match |

- `channels-example` was skipped ("no vet report entry found"); re-run with `vet_fixtures.json` included.
- Impact: Resolves my earlier worry that Kiro had not really ported `vet_tomb.py` (its attempt to read the folder had failed). The behavior matches on all compared fields. I tested only the comparison logic of the script offline; the real run was on my machine.

### New counter looks inflated: `octal_literal`
- Feature: Spec / review
- Tool used: Claude chat, by hand
- What I noticed: the new counter reports 5 (open-data-catalog), 69 (pyecharts-app), 0 (userena), and 10 (gargoyle). The pattern Kiro described, `\b0[0-7]+\b(?![0-9oxOX])`, also matches `05` in `0.05` and `01`/`05` in dates like `2017-01-05` (I tested this on sample lines). 69 hits in a charting app is probably decimals, not legacy octal literals. I have not inspected the actual matches yet.
- Planned fix (task 4.3): only count a literal that is not preceded by a word character, `.`, `-`, `/`, `:`, `#`, or a quote, and not followed by a word character or `.`. A stricter pattern I tested on 15 sample lines: `(?<![\w.\-/:#'"])0[0-7]+(?![\w.])`.
- Why it matters: the counter will show in the Autopsy report, so a wrong number would look like a wrong diagnosis.

### Octal counter fixed (task 4.3) and checked on real repos
- Feature: Spec
- Tool used: Kiro CLI, then `scripts/parity_check.py` on my machine
- What happened: Task 4.3 (1m 43s, 0.90 credits) swapped in the stricter pattern and added 10 test cases (3 that must count, 7 that must not); `test_scan.py` now has 89 passing tests. Re-running the parity check on real repos:

| Tomb | `octal_literal` before | after |
|---|---|---|
| open-data-catalog | 5 | 4 |
| pyecharts-app | 69 | 0 |
| django-userena | 0 | 0 |
| gargoyle | 10 | 8 |

- Impact: Confirms the suspicion: the 69 hits in pyecharts-app were decimals and dates, not legacy octal literals. All other parity numbers (files, print statements, `except X, e`, frameworks, entry points, manifests) still match.
- Still unverified: the remaining 12 hits (4 and 8). Gargoyle's compiler error "leading zeros in decimal integer literal" suggests some are real, but I have not inspected the matched lines. The pattern can still count zero-padded numbers inside strings that start with a space. Treat the counter as approximate.
- Honest note: this was verified by running the scan on real repos before and after, not by Hypothesis. A real-repo regression check like this is worth mentioning in the write-up.
- Still open: `channels-example` has no vet entry, so its parity check was skipped again. Run vet on it alone and re-check.

### Real logs corrected the draft before any code was written
- Feature: Spec
- Tool used: Claude chat (review), by hand
- What happened: I checked the draft `expected.json` against the real fixture logs. `django-userena` failed to install because `django-guardian` uses `use_2to3` (packaging-breakage), while Python 2 `print` statements only showed up in the compile stage (`demo/createdb.py`). Pure table order would have made `python2-syntax` the primary, so the first fixer attempt would not have unblocked the install. I changed the spec to a stage-aware rule (requirement R5.7) and updated `design.md`, `expected.json`, and the manifest.
- Impact: A design flaw found by reading real data, not by tests. Good example for the write-up: fixtures reviewed against the spec before implementation.

### Task 5: rule table and classifier
- Feature: Spec, PBT
- Tool used: Kiro CLI
- What I did: Gave Kiro the task text, the exact regex patterns (added to `design.md`), the stage-aware rule, and 10 fixtures (5 real logs + 5 synthetic) with a hand-reviewed `expected.json`. Told it not to touch fixtures or expectations.
- What happened: 5m 32s, 2.74 credits. All 10 golden fixtures passed on the first run, including the stage-aware `django-userena` case; 219 tests pass (27 new, 192 existing, which matches my earlier estimate). Kiro checked the three tricky fixtures (`removed_stdlib_synthetic`, `django-userena`, `gargoyle`) by reasoning before writing code. I compared the patterns in the `rules.py` it wrote with the design: every fragment of every pattern appears; I have not diffed the whole file.
- Impact: Unlike tasks 3 and 4, nothing failed on the first run. The difference was a precise spec, exact patterns, and real fixtures, which is the clearest spec-driven result so far.

### Task 5 review: what is weaker than it looks
- The five Hypothesis properties draw from one hand-written snippet per rule and a list of 10 fixed noise lines, so they cover a very small input space. They passed, but they cannot find surprises such as one rule's pattern matching an unrelated line. No PBT finding from this task.
- Signals are returned with the primary first and the rest in table order; my prompt asked for pure table order. Probably because the report model requires `primary_cause` to equal the first signal (my inference; Kiro did not say). Fine, but the spec should say so.
- Kiro ran a shell command with `head`, which does not exist in Windows PowerShell; it failed and Kiro retried. Third Windows-shell slip so far.
- Planned: task 5.3, a model-based property test with an independent reference implementation of the stage-aware choice, fed shuffled real fixture lines plus random Unicode text. Also add an "Environment" note to `tech.md` so Kiro stops using Unix-only commands (a steering change motivated by a measured problem).

### Task 5.3: model-based test of the classifier
- Feature: PBT
- Tool used: Kiro CLI
- What I did: Asked for one Hypothesis test that compares the classifier with an independent reference implementation (written inside the test file, patterns copied from `design.md`), fed with 1 to 40 lines sampled from a corpus of 304 unique lines from all 10 real/synthetic fixtures, 0 to 5 random Unicode lines, and an optional `##STAGE compile` marker at a random position.
- What happened: Kiro wrote `backend/tests/autopsy/test_classify_model.py` (one `@given` test, 500 examples) and all examples agreed: same primary cause, same signal set, primary always among the signals, every evidence line matches its signal's regex, at most 5 evidence lines per signal. Wall time was 33m 13s and 1.52 credits, but the tool steps took only about 100 seconds (21s + 77s), so most of the wall time was probably waiting for approvals (my guess).
- Impact: Much stronger than the task 5 properties (real mixed lines can make rules cross-match), and it found no disagreement.
- **Honest note:** no bug found, so this is evidence the classifier logic is correct, not a catch. It also cannot find problems in the patterns themselves, because the reference uses the same patterns (for example, "Python 2" matching any line). A different check is needed for that: real successful install logs must produce no signals (see below).

### A flaky test surfaced (Hypothesis deadline)
- Feature: PBT / testing
- Tool used: Kiro CLI (run of the full autopsy suite)
- What happened: The full run had one failure, a `DeadlineExceeded` in a file-system property test in `test_scan.py`. Kiro called it a pre-existing timing flake unrelated to task 5.3 and did not change it (correct scope). Hypothesis fails an example that takes longer than 200 ms by default, and creating temporary folders on Windows can be slower than that. I have not reproduced it myself.
- Why it matters: `scripts/run_tests.py` stops at the first failure (`-x`), so a flake can hide real failures and make the hook cry wolf.
- Planned: reproduce by running `test_scan.py` a few times, then set `deadline=None` on the file-system property tests only (task 4.4).

### A pattern false positive found on real successful installs
- Feature: Spec / testing
- Tool used: Claude chat (analysis), Python script over my saved vet reports
- What I did: Because the model-based test cannot see problems in the patterns themselves (it shares them), I ran the eight patterns over the 31 real ALIVE logs from the vetting runs. Expected: no signals.
- What happened: 30 of 31 were clean. `django-base-template` (install succeeded, `ALIVE`) produced a `packaging-breakage` signal because pip printed warnings such as "Ignoring version 3.1.15 of celery since it has invalid metadata ... Please use pip<24.1", which matched two of the rule's patterns (`Please use pip<` and `invalid.*specifier`).
- Impact: If a repo failed for an unrelated reason but printed these warnings, the classifier could report `packaging-breakage` instead of `unknown`. Not user-visible in the current pipeline (ALIVE repos skip classification), but a wrong diagnosis waiting to happen.
- **Honest note:** I wrote those two patterns myself after misreading this very log as a failure; it was a successful install. Found by checking patterns against real data, not by Hypothesis. Worth a sentence in the write-up about reviewing AI-generated and human-written rules against real data.
- Fix (task 5.4): drop the two patterns and add an install-success gate (`##EXIT_INSTALL 0` means the install text yields no signals; requirement R5.8); add three real ALIVE logs as regression fixtures (expected `unknown`, no signals).

### Task 4.4: flaky test did not reproduce
- Feature: PBT / testing
- Tool used: Kiro CLI
- What happened (5m 52s, 0.70 credits): Kiro first read the test file with a wrong path (missing the `The Seance` folder), got ENOENT, and corrected itself. It then ran `test_scan.py` three times before any change: 89/89 passed each time (7.46s, 5.46s, 5.12s), so the `DeadlineExceeded` did not recur. It still set `deadline=None` on the two Hypothesis tests that create temporary folders, and ran the file three more times.
- Honest note: I cannot claim the flake is fixed, only that the likely cause (Hypothesis' 200 ms deadline on slow Windows file I/O) can no longer fail those tests. Watch the hook log for any recurrence.

### Task 5.4: install-success gate and pattern fix
- Feature: Spec, PBT
- Tool used: Kiro CLI
- What happened (3m 7s, 3.37 credits): Kiro read the spec, the classifier tests, and `expected.json`, and checked that no existing fixture contained the two removed alternates before editing. It then (1) removed `Please use pip<` and `invalid.*specifier` from the packaging-breakage pattern so `rules.py` matches `design.md` exactly, (2) added the gate in `classify.py` (if the install part contains `##EXIT_INSTALL 0`, its text is cleared before primary selection, signal matching and evidence), (3) updated the reference model in `test_classify_model.py` the same way, and (4) added four tests (34 -> 38 in `test_classify.py`): gate suppresses signals, a failed install still yields them, pip warnings do not trigger packaging-breakage, and a Hypothesis property for the gate. Full suite: 230 passing.
- A test-design lesson: my earlier property tests used `##EXIT_INSTALL 0` as an "innocuous" noise line. After the gate it has meaning, and appending it to timeout text changed the primary cause, so the existing properties failed. Kiro predicted this, confirmed it with a run, and removed only that one line from the noise list.
- Honest notes:
  - The real ALIVE fixtures (django-base-template, flask-sslify, drf_openapi) were NOT in the fixtures folder when 5.4 ran (Kiro found no fixture containing `Please use pip<`), so there is no real-log regression test yet. Adding them is still to do; they should now pass.
  - Kiro updated the classifier and its reference model in the same task, so the model test is a regression net, not an independent check, for this change.

### Ritual and Fixers specs written
- Feature: Spec
- Tool used: Claude chat (drafting); to be implemented in Kiro
- What I did: Wrote two specs (requirements, design, tasks each): `fixers` (patch model, registry, six deterministic fixers, optional LLM fixer) and `ritual` (loop, workspace history, failure fingerprint, boot check, artifacts, replay). Fixer strategies come from real failures in the tomb logs; each is marked a hypothesis until a real Ritual run confirms it.
- Decision: LLM fallback uses Gemini behind an `LLMClient` interface, off by default and never in hosted mode (free tier is rate limited per project and model, free-tier prompts may be used to improve Google's products per its docs, and the rules require the hosted app to stay free and unrestricted for judges).
- Design choices worth noting for the write-up: success means "boots and answers HTTP"; honest `partial` outcome; replay of recorded runs for the hosted site; the loop terminates by construction (attempt cap plus a tried-set of (fixer, failure fingerprint)); no-op fixers do not consume attempts.

### Autopsy task 6: log scrubbing
- Feature: Spec, PBT
- Tool used: Kiro CLI
- What happened (5m 3s, 2.81 credits): Kiro implemented `scrub.py` (env values, token patterns, host paths) with 47 unit tests and 18 Hypothesis properties; 65 tests pass. Its first test run failed: the `NAME=value` rule fired before the token rules, so a value like `aws_access_key_id=AKIA...` was redacted as a whole and the test that expected the `<aws-key>` placeholder failed. Kiro decided the secret being gone is what matters, moved the `NAME=value` rule after the token rules, and rewrote the affected test inputs so each token test runs without a `NAME=` prefix. One edit tool call failed on Windows and Kiro rewrote the file instead.
- Honest notes:
  - My prompt did not say "do not change expectations", so Kiro adjusted the tests itself. Here the tests were Kiro's own and the new assertions still check the secret is gone, but watch for this pattern.
  - The Hypothesis properties generate secrets from limited alphabets, so they cannot find real-world shapes that fall outside those alphabets (see below).
- Concerns I want to verify in `scrub.py` (not yet checked by me): (1) Google/Gemini API keys are `AIza` plus 35 characters that may include `-` and `_`, but the summary says "alphanumeric"; (2) fine-grained GitHub tokens (`github_pat_`) contain an underscore in the middle, so the character class must allow `_`; (3) `/tmp/...` is replaced with `<workspace>`, so scrub only for display and reports, never before classification.
- Follow-up: task 6.2 (small) to test and fix those shapes. Matters because the project will use a Gemini key.

### Task 6.2: my worry was unfounded
- Feature: Spec / testing
- Tool used: Kiro CLI
- What happened (8m 34s, 3.34 credits): Kiro first read the scrubber and reported the real patterns: Google keys `AIza[A-Za-z0-9_\-]{35}` (already allows `-` and `_`) and fine-grained GitHub tokens `github_pat_[A-Za-z0-9_]{59,}` (underscore already allowed). So the two gaps I suspected did not exist. It added 5 + 4 unit tests with realistic shapes and 4 Hypothesis properties built from the real alphabets, with no change to the implementation or to any existing assertion (78 scrub tests pass).
- Impact: Evidence that "read the code first, then test" beats assuming; also a reminder that my reviews can be wrong and need checking.

### Fixers task 1 and Autopsy task 7
- Feature: Spec
- Tool used: Kiro CLI
- What happened:
  - Fixers task 1 (7m 29s, 2.13 credits): `base.py` models (FileEdit, EnvChanges, Patch, FailureContext, Fixer protocol) with canonical fingerprint; 43 new tests. A full-suite run took longer than Kiro's 60-second tool limit (about 308 tests then), so it ran a subset.
  - Autopsy task 7 (6.44 credits, 8m 11s including the drift below): `SandboxRunner` protocol, `DockerRunner`, `FakeRunner`, and tests. Two real Windows issues found and fixed by Kiro: splitting the mount string on `:` cuts off the drive letter in `C:\...`, and a test simulating POSIX called `os.getuid()` on Windows. Result: 387 passed, 4 skipped.
- Honest notes:
  - The 4 skipped tests are the real-Docker integration tests (they need `RUN_DOCKER_TESTS=1`). My prompt told Kiro to run them once; the log shows no sign it did, so **DockerRunner is not yet verified against real Docker.** I must run them myself.
  - After finishing task 7, Kiro kept going although the prompt said "Do only this task": it reviewed the whole task list, concluded tasks 2.2, 4.2, 4.3, 4.4 were open (their checkboxes in `tasks.md` were never ticked), edited `test_scan.py` for "task 2.2", and tried to delegate tasks 8, 9 and Fixers 2 to sub-agents. That is when the usage limit hit ("Sub-agent execution failed: Usage limit reached"). Lesson: stale checkboxes make Kiro re-plan; keep `tasks.md` accurate, and review `git diff` after every task.

### Kiro usage limit reached (Nov 28)
- Feature: Other
- What happened: Kiro CLI stopped with "You've reached your monthly usage limit. Please return next month to continue building." The hackathon's one-time 4,000 Kiro credits (requested earlier) have not arrived; the request deadline is Dec 1 12:00 PM PT and credits must be redeemed by Dec 4.
- Facts checked in Kiro's docs: the Free tier cannot buy add-on credits (wait for the monthly reset); paid plans can buy add-on credits at $0.04 each; Kiro CLI auto-saves sessions every turn and can resume with `kiro-cli chat --resume`, `--resume-picker`, `--resume-id <ID>` or `/chat resume`; `/usage` shows credit usage.
- Correction to my own plan: I had assumed about 12 days remained. Dec 4 2:00 PM PT is 6 days away from Nov 28, so scope has to shrink.

### Hackathon credits arrived (Nov 28)
- Feature: Other
- What happened: The 4,000 hackathon credits arrived after the monthly limit stopped Kiro, so work resumes. Credits are no longer the constraint; wall-clock time is (6 days left on Nov 28; deadline Dec 4, 2:00 PM PT).
- Decisions: Run two Kiro sessions in parallel (main folder: Autopsy 8, 9, 10; a git worktree: Fixers 2, 3, 4); use a fresh chat per task; tick `tasks.md` boxes with `scripts/tick_tasks.py` after each task so Kiro does not re-plan; the hook now runs `run_tests.py --fast` (skips the slow Hypothesis files) and the full suite runs by hand before every commit; cut the LLM fixer and the Crew repo unless time remains.
- Checkpoints: Autopsy end to end by tonight; Ritual v0 (replay of a recorded recipe, boot check, artifacts) by Monday; UI and hosting by Tuesday; video, write-up, blog and social post Wednesday; submit Thursday.

### Autopsy tasks 8, 9, 10 finished; Gate 1 passed
- Feature: Spec
- Tool used: Kiro CLI (two parallel sessions planned; task logs for 8, 9, 10 were lost)
- What happened: The build stage (with the Ritual's `BuildRecipe`), score, and pipeline orchestration are done, plus `backend/scripts/run_autopsy.py`. I lost the terminal logs for these three tasks, so their times, credits, test counts and any surprises are not recorded here. I will not invent them.
- Gate 1 (Autopsy on the Tier A tombs), primary cause reported by running `run_autopsy.py`: all five match the manifest's `expected_cause_of_death`:

| Tomb | Primary cause |
|---|---|
| open-data-catalog | dead-vcs-dependency |
| pyecharts-app | undeclared-build-dependency |
| django-userena | packaging-breakage |
| channels-example | native-build-failure |
| gargoyle | python2-syntax |

- Honest notes: I only noted the primary cause of each, not the full signal sets or scores, so I have not checked the second signals (for example userena's `python2-syntax`). The saved reports should still be in `scratch/autopsy-*.jsonl`; their last line is the report. The manifest now marks these five `autopsy-verified`.
- Lesson: save every Kiro log to a file as I go (`/chat save` or copy the terminal output) instead of relying on terminal history.

### Fixers tasks 2, 3, 4 (worktree session)
- Feature: Spec, PBT
- Tool used: Kiro CLI in a git worktree (`fixers-work`)
- What happened (together 11.82 credits, about 21 minutes):
  - Task 2, patch applier (3.77 credits, 8m 25s): Kiro found an `apply.py` and `test_apply.py` already in the folder (left over from the out-of-scope drift when the usage limit hit), with different names and no 256 KB limit. It rewrote both to the spec: `apply_patch` returns `ApplyResult(changed, diff, receipt)`, `revert` restores the tree from the receipt, atomic (validate everything in memory, roll back on write failure). It added extra rejections: NUL bytes, trailing-dot `.git.`, directory targets, non-UTF-8 files, results over 1 MB.
  - Task 3, requirement parsing (4.53 credits, 6m 39s): `pins.py` with exact parse/render round trips (CRLF, missing final newline, hash continuations, `-e`, VCS URLs), name normalization, `set_specifier`/`remove_specifier`/`remove_requirement`, and a hand-written setup.py scanner instead of `ast` (so Python 2 files parse and nothing executes). Real fixtures from the tombs were used; one test of mine-by-Kiro was wrong about CRLF in `channels-example/requirements.txt`, the parser was right.
  - Task 4, registry (3.52 credits, 6m 8s): alias table with unsupported/helper/unregistered reporting, `next_fixer` returning the first untried matching fixer, `llm-patch` last and only when enabled. It added `fixer_hints` to `FailureContext` (a change to task 1's model, disclosed).
- A real property-test finding: Hypothesis found `replace_text` "0" -> "01", which matches again on a second apply. Kiro had asserted "apply twice changes nothing" in task 2, so that test was too strict. Kiro narrowed it to skip `replace_text` and `delete_lines`. **Honest note:** that effectively drops spec requirement R3.5 for the main edit kind. The real lesson is a design one: the applier is not idempotent (`psycopg2` -> `psycopg2-binary` would become `psycopg2-binary-binary` on a second apply), so fixers must be idempotent at plan level (return None when the target state is present). I amended the Fixers spec (R1.5, R3.5, R5.4 and the design). This is the best property-based-testing catch so far for the write-up: a randomized test exposed a flaw in the spec itself.
- Another spec fix: `wsgiref` exists on PyPI as a Python 2-only package, so "delete the line only if PyPI says it does not exist" would not work. R5.4 now deletes known stdlib backports without a PyPI check.
- Gaps: the 2 symlink-escape tests are skipped on this Windows account (cannot create symlinks). Enable Developer Mode or run them in Linux. Kiro did not tick tasks 2, 3, 4 in `tasks.md`; I tick them with `scripts/tick_tasks.py`.

### Fixers 5, 6, 7 and Ritual 1, 3, 4, 5 (one long session)
- Feature: Spec, PBT, Steering
- Tool used: Kiro CLI (one working session, 34.24 credits total for the seven tasks)
- What happened:
  - Fixers 5 (3.06 credits, 6m 15s): `replace-vcs-dep` and `preinstall-build-dep`. Kiro added `STRICT_REQUIREMENT_RE` to `base.py` (the spec described it but no code defined it). The VCS fixer emits one `write_file` edit with the full new manifest (CRLF kept) instead of `replace_text`, avoiding a wrong-line match.
  - Fixers 6 (4.21 credits, 7m 30s): `PyPIClient` with an HTTP and a fake implementation (names validated, no network in tests), `swap-binary-wheel` (psycopg2 -> psycopg2-binary, unpinned), `relax-pins` (name extraction in the four-step order, stdlib backports deleted without asking PyPI, `>=` and `!=` clauses kept). Decisions it asked me to confirm: leave `install_requires.append('ordereddict')` in the real userena `setup.py` alone (deleting it would leave an empty `except ImportError:` block and break the file; the branch never runs on modern Python), and skip a file that lists the same package twice with different bounds.
  - Fixers 7 (4.61 credits, 83m 48s wall time): `modernize-packaging` with a text scanner for `setup(` arguments that also works on Python 2 files. It decides "the project's own setup.py" from the log; on the real userena log (error is in `django-guardian`) it correctly does not match. The first test run found two bugs (matching `setup(` inside a comment, and the import rewrite dropping spaces before a trailing comment); both fixed. The long wall time looks like idle time, not work (my guess; the tool steps were short).
  - Ritual 1 (4.84 credits, 4m 54s): models, 13 event types, per-tomb overrides under a `"ritual"` key (Kiro's choice), a `hosted=True` guard that keeps the LLM off, JSON schemas exported to `docs/schemas/`. The LLM events carry no prompt or response fields.
  - Ritual 3 (6.07 credits, 14m 30s): `Workspace` copies the clone without any `.git` or symlinks, runs a fresh `git init --template=` (no hooks), disables autocrlf, fsmonitor and `.gitattributes` effects, never runs git inside the clone (a hostile `.git/config` could execute commands), stages with `--force` so a repo's `.gitignore` cannot hide a change, and cleans up read-only git files on Windows. Good security material for the write-up.
  - Ritual 4 (3.65 credits, 3m 3s): fingerprint normalization. A reasoned deviation: placeholders are lowercase (`<n>`, `<h>`, `<tmp>`) because uppercase placeholders break idempotence after lowercasing. I updated the design.
  - Ritual 5 (7.78 credits, 12m 54s): the loop, with dependency injection, no-op fixers not consuming attempts, ineffective patches reverted, tried pairs never repeated, cancellation checked only before an attempt so every `attempt.started` has its `build.result`, boot stub that never claims success. 18 new tests; full backend suite 797 passed, 2 skipped, 8 Docker tests deselected.
- Honest notes:
  - Kiro ticked the tasks itself even though my prompt said not to, and it removed a UTF-8 BOM that an earlier PowerShell `Set-Content` had added to `tasks.md`.
  - The fixers are not registered anywhere yet (no default registry), `FailureContext.from_report` does not exist, and the loop takes the failure directly. A small glue task is needed before real runs.
  - Kiro said "there's no git repo here" when it tried to diff a regenerated schema. If the project folder really is not a git repository, nothing is under version control; back the folder up and reconnect it to GitHub.
  - No new property-based-testing catch in this batch: the Hypothesis properties passed. The two bugs in Fixers 7 came from its first test run.

### Fixers 8, Ritual 5.3, 6, 7 (real Docker verified, and a design gap found)
- Feature: Spec, Steering
- Tool used: Kiro CLI (11.73 credits for the four tasks)
- What happened:
  - Fixers 8 (2.09 credits, 8m 7s): `Py2To3Fixer` copies only the files named in the compile errors to a temp directory, runs `python -m lib2to3 -w -n` in the sandbox on that copy, returns `write_file` edits, and leaves the real workspace untouched. **The real-Docker test passed**: lib2to3 converted `print "x"` and `except ValueError, e:` and `py_compile` accepts the output. It keeps converted files even when lib2to3 exits 1 (some files unparseable); the recompile checks them.
  - Ritual 5.3 glue (2.01 credits, 5m 51s): `default_registry`, `failure_from_classification`, `classify_build`. **On the five real logs the first fixer chosen is the intended one**: Open-Data-Catalog -> replace-vcs-dep, pyecharts-app -> preinstall-build-dep, channels-example -> swap-binary-wheel, django-userena -> relax-pins (modernize-packaging correctly does not match), gargoyle -> py2to3. This is the first test that checks Autopsy, classifier, registry and fixers together on real data. For unknown or tool-error failures the fingerprint uses the last non-empty output line (Kiro's addition).
  - Ritual 6 services (4.11 credits, 6m 19s): `start_service` with the same hardening as builds, loopback-only published port (a non-127.0.0.1 mapping is rejected), TTL enforced inside the container, `stop()` idempotent, scriptable fake. **The real-Docker test passed**: the host fetched HTTP 200 from the published URL, and no containers were left over.
  - Ritual 7 boot check (3.50 credits, 18m 43s): `boot_check` with polling, no redirect following, 80 scrubbed log lines, always stops the service; 26 tests; the real-Docker test passed on a tiny http.server project.
- A flake: an existing Docker test (`test_echo_hello`) timed out after about 24 s on a slow Docker start, then passed on a re-run. I read it as a slow start, not a bug.
- **Design gap found by Kiro (and handled as instructed):** the build's virtualenv lives in a `--rm` container's `/tmp/venv` and disappears; the boot container never sees it, so any tomb that needs its dependencies would boot with an ImportError and end as `partial`. Kiro stopped and offered three options as my prompt told it to, instead of inventing a workaround. I chose a fourth: a per-run Docker named volume mounted at `/venv` in both containers (reasons in the ritual design: slow Windows bind mounts, clean workspace, no second network phase).
- Honest note: Kiro did not run the whole backend suite in the last two tasks; run `python scripts/run_tests.py` to confirm.

### Ritual 7.2 and 10a, then the first real runs (Gate 2, partly passed)
- Feature: Spec
- Tool used: Kiro CLI (12.01 credits for the two tasks), then `run_ritual.py` on my machine
- What happened:
  - 7.2 (4.56 credits, 15m 53s): `Mount` model (volume names must match `^seance-venv-[a-z0-9-]{8,40}$`, container path exactly `/venv`), `create_volume`/`remove_volume`, `build_script(..., venv_dir)` with a clean `/venv` every attempt, `boot_check(..., venv_volume)`. The real-Docker test passed: a build pinned `six==1.16.0` into the volume, a second container ran `python -c "import six" && python -m http.server 8000`, the boot check returned ok, and the volume was gone afterwards. The POSIX `chown` path was not run (Windows host); only its command builder is tested.
  - 10a (7.45 credits, 14m 52s): `run_ritual.py <tomb-id>` with injectable dependencies; it clones a second time (the autopsy deletes its clone), records the autopsy's raw output so the first fingerprint matches later ones, sweeps only the containers it created, scrubs every output except `patch.diff`, and exits 0/1/2 for success-or-partial / failure / bad usage.
- **First real runs of the whole system** (each tomb 30 to 155 seconds):

| Tomb | Outcome | Fixers applied (in order) | Where it stopped |
|---|---|---|---|
| pyecharts-app | partial | preinstall-build-dep | install and compile pass; boot not configured |
| gargoyle | partial | py2to3 | install and compile pass; boot not configured |
| django-userena | partial | relax-pins, py2to3 | install and compile pass; boot not configured |
| open-data-catalog | failed | replace-vcs-dep, relax-pins | `Could not find a version ... PIL` |
| channels-example | failed | swap-binary-wheel, relax-pins | `Failed building wheel for Twisted` |

- What this validates: the hypotheses held for the first fixer of every tomb, including my guess that `jupyterpip` is on PyPI as `jupyter-pip` (the install succeeded), unpinning `django-guardian` for userena, and `lib2to3` fixing real code. The loop reached `partial` on three of five without any LLM.
- What it exposes: (1) `PIL` is an old import-style requirement name; the fix is a rename to `Pillow`, which no fixer does yet. (2) `Failed building wheel for Twisted` is a native-build failure whose cure is relaxing the old pin, but `relax-pins` is not in that cause's hints and does not match it. (3) Nothing has booted: `smoke_test.command` is null for every tomb, and old frameworks will probably fail at import even with one.
- Honest notes: the `events_last_lines` I reviewed were pasted by hand and a few headings had typos; I took the outcomes from the JSON lines themselves. No tomb has reached `succeeded` yet.
- Also: Kiro again said there is no git repo in the project folder (it tried `git stash`). Resolved on Day 2: the folder is now a git repository connected to GitHub.

### Second real runs: exec smoke tests, one tomb "resurrected"
- Feature: Spec
- Tool used: `run_ritual.py` with `--smoke-kind exec`
- What happened:
  - **django-userena: `succeeded`** (relax-pins, then py2to3), but by an *exec* smoke test (library import), not by serving an app. Builds took 204 s and 228 s (they were 82 s and 69 s before the shared venv volume), so the whole run took 576 s on the CLI, close to the old limits (240 s per build, 600 s total). I raised both for this tomb in the manifest.
  - **gargoyle: `partial`.** The exec smoke failed with `ImportError: cannot import name 'get_cache' from 'django.core.cache'`: Django 4.2 removed `get_cache` years ago, and the old gargoyle code needs a code-level migration, not a packaging fix. A precise, honest stopping point and the natural first target for an LLM fixer.
  - open-data-catalog (3 attempts, then an unrecognised failure with empty evidence) and channels-example (old Daphne/Twisted pins) stayed `failed`; the channels-example case is treated as a dead end.
- Honest notes:
  - The Ritual's own `reason` for the userena run says "booted", which overstates an import smoke test. A small task (7.4) fixes the wording and records the smoke kind in the result.
  - I assumed the userena smoke command from the prompt I suggested; it is recorded in the manifest as `command_confirmed: false`.
  - Slower builds with the volume are unexplained; I have not measured the cause.
- Impact: Five tombs, three honest outcome kinds: resurrected (library smoke), partial (precise reason), stayed dead (safe stop with reasons). That is a coherent story for the demo, and nothing is overstated as long as the kind is always shown.

### Reality check: the date, and what the viewer is
- Feature: Other
- What happened: My assistant's clock says today is Dec 1, 2026, not Nov 28 as earlier plans assumed; the deadline (Dec 4, 2:00 PM PT = Dec 5, 6:00 AM Malaysia time) is about three days away. I also noticed the viewer only replays recorded runs and looks simple next to the amount of engine code behind it.
- Decisions: cut the live API mode, the Gemini fixer and the Crew repo; add an "Under the hood" page (stats and eight lessons from this journal); deploy the viewer with GitHub Pages; show the real engine live in the demo video; put the repository in order first because the submission is the repo.

#### Decisions
- Deterministic fixers first, LLM only as fallback (reliability over cleverness).
- Public site runs allowlisted tombs only; arbitrary repos run locally via Docker.
- Normalize GitHub URLs (strip `.git` and a trailing slash) before strict validation.
- Keep the "no consecutive hyphens" owner rule for now. I could not verify whether older GitHub accounts have double hyphens, and none of the 8 tombs are affected; revisit only if a real repo is rejected.
- Ignore `.hypothesis/` and `backend/hook-last-run.log` in git; never ignore `.kiro/` or `backend/tests/fixtures/logs/`.
- Add a false-positive check: real successful (ALIVE) install logs must classify as `unknown` with no signals.
- Outcome labels always name the smoke kind: exec success means a library installs, compiles and imports, not that an app serves pages.
- Freeze the tomb set for the demo: userena (resurrected, library), gargoyle (partial, get_cache), pyecharts-app (try a web boot), open-data-catalog and channels-example (honest failures).
- Virtualenv shared between build and boot through a per-run Docker named volume at /venv, recreated clean every attempt.
- File-editing fixers are idempotent at plan level (return None when the target state already exists); the applier is not idempotent and is never relied on to be.
- After every Kiro task: tick the box in `tasks.md` and review `git diff` (Kiro may edit existing tests or drift beyond the task).
- Scrub only for display, reports and prompts; classification always runs on the raw output.
- Slow real-Docker tests are marked `docker` and skipped by the hook unless `RUN_DOCKER_TESTS` is set.
- LLM fallback: Gemini behind an interface, off by default, never in hosted mode; decided before building it so the Ritual spec does not wait on it.
- Install-success gate: if the install stage exited 0, its text yields no signals (R5.8).
- Signals list: primary first, then the other matching causes in table order (to be written into the spec).
- Whitespace trimming in `normalize_github_url` is intentional; the strict validator still rejects whitespace.
- Parity check passed on 4 of 5 Tier A tombs (counters, frameworks, entry points, manifests all match the vet reports); `channels-example` could not be compared (no vet entry found). The scan is therefore trusted for those four.
- `octal_literal` is an informational heuristic only. Classification relies on compiler output (for example `leading zeros in decimal integer literal`), and the UI should label the counter "possible legacy octal literals".
- Allowlist comes from `tombs/manifest.json`, read lazily.

#### Mistakes and dead ends
- First tomb batch was mostly libraries and templates, not runnable apps. Added a "RUNS?" check.
- Vetting script lost output on Windows (decoding bug). Fixed with UTF-8 plus replacement.
- Asked Kiro to add a comment that was already there (from an earlier attempt), so no edit happened and the hook had nothing to react to. Use a fresh edit when testing a hook.
- One early shell command in task 3.2 failed with a PowerShell syntax error; Kiro retried and moved on. In task 5 it used `head`, which PowerShell lacks. Expect shell-syntax slips on Windows; add an Environment note to steering.
- My prompt asked for an `@example` on a parametrized test, which Hypothesis does not support; Kiro corrected it (my prompt was wrong, not Kiro).

---

### Day 2: Mon Dec 1 to Tue Dec 2, 2026

**Goal:** finish the viewer, decide about the LLM fixer, record all five tombs with and without it, and put the repository in order for submission.

#### Entries

### Under the hood page and a spooky theme
- Feature: Spec, Steering (design.md)
- Tool used: Kiro CLI
- What happened: UI task 5 added the "Under the hood" page (pipeline diagram as real HTML/SVG text, safety list, Kiro numbers from `stats.json`, one card per lesson, honest limits), a header navigation and a GitHub link, with tests for missing data files. A follow-up added a decorative backdrop (moon glow, fog, embers, a bat), SVG icons instead of text symbols, and entrance and hover transitions. Everything decorative is hidden from screen readers and switched off by `prefers-reduced-motion`.
- Honest notes: Kiro found that the data file is `lesson.json`, not `lessons.json` as my prompt said, and made the page read either. It replaced the badge and back-link symbols with icons partly because they had turned into mojibake in the terminal output. I have not checked the motion in a browser on a slow machine.

### Reversing a cut: the LLM fixer after all
- Feature: Spec, Steering (safety.md)
- Tool used: Kiro CLI
- What happened: On Dec 1 I had cut the Gemini fixer to save time; once the viewer was done I asked for it anyway, plus a "Séance vs LLM" comparison on the tomb page. Kiro built `backend/app/llm/` (a `LLMClient` interface, a null client as the default, a factory that refuses unless `LLM_ENABLED=true`, hosted mode is off, a key and model are set, and `--i-consent-to-send-code` is passed) and `fixers/llm_patch.py` (scrubbed, fenced prompt; JSON-only reply; every edit through the normal patch applier). `run_ritual.py` gained `--llm` (deterministic first) and `--llm-only` (for the comparison).
- Honest note: Kiro could not load the Gemini documentation (the page redirected to another domain), so it checked the adapter against the installed `google-genai` SDK instead of the docs, and said so.

### The first LLM runs did nothing useful, and why
- Feature: Spec, Steering
- Tool used: Kiro CLI, my own runs
- What happened, in order:
  1. gargoyle: the model's first `replace_text` matched 0 times. Cause: gargoyle's files use CRLF and the model wrote `\n`. Prompts now show LF and edits to CRLF files are converted back, and a reply whose edits do not apply is retried once with the reason.
  2. gargoyle again: still partial. The LLM never saw the `get_cache` ImportError, because the loop stopped at the first failed smoke test, although the Ritual spec (R7.4) said a failed boot is partial only "unless a fixer makes progress". A gap between spec and code.
  3. pyecharts-app: the LLM added a build dependency to `requirements.txt`, which cannot work (pip builds each package in an isolated environment), and the loop gave it only one try per failure.
  4. While looking at that, Kiro noticed its own fixer accepted a `pip_preinstall` list from the model, which the safety steering forbids ("never execute installs from model output"). It removed that; the model can now only edit files.
- Fixes (Ritual spec amended: R3.2, R4.3, R5.2, R5.5, R5.6, R6.3, R7.4; Fixers spec R6.3, R6.5, R6.7): a failed smoke test becomes the current failure and only `llm-patch` can take it; a patch that breaks an earlier stage is reverted; the LLM may try the same failure 3 times and is told which of its patches were undone; the same patch is never applied twice to one failure; Gemini retries are capped at 2 and honour `Retry-After`.
- Impact: the safety steering caught a violation in AI-written code that no test was checking for.

### Crash logs were lost to `--rm`
- Feature: Spec
- Tool used: Kiro CLI, real Docker tests
- What happened: pyecharts-app's boot result only said "No such container". With `--rm` Docker removes a crashed app's container before `docker logs` can read it. Services now run with an attached `docker run` client whose output is read as it arrives; a real-Docker test checks that a crashing app's output reaches the report. The next pyecharts-app run showed the real cause: `ImportError: cannot import name 'Markup' from 'jinja2'`.
- Mistake: the first version of the change ran two real `sleep 1` containers during an existing unit test, because that test mocked `subprocess.run` but not the new `Popen`. Both were hardened and removed by `--rm`; Kiro checked that nothing was left and fixed the test.

### PowerShell's `>` struck again
- Feature: Other
- Tool used: Kiro CLI
- What happened: no tomb page showed a cause-of-death score. The autopsy reports in `scratch/` had been saved with `>`, which writes UTF-16 in Windows PowerShell, and the exporter read UTF-8 only. The exporter now reads UTF-16 and UTF-8 with or without BOM; the guide uses `Out-File -Encoding utf8`. This is the same trap as the garbled `requirements.txt` on Day 1.

### A dead container is not a verdict
- Feature: Spec
- Tool used: my runs, Kiro CLI for the diagnosis
- What happened: in one session 6 of 10 runs had a build that ended with no exit codes; all ten runs finished within the same few minutes, so Docker had stopped or the runs overlapped. The loop treated the dead build as a new failure, kept the patch as "progress", and recorded django-userena (resurrected the day before) as dead.
- Fix (Ritual R11.4): such a build is reverted and the Ritual stops with a reason starting with "sandbox error"; the exporter refuses to publish those runs and leaves `index.json` untouched. I re-ran everything one at a time.

### The published patch contained the build
- Feature: Other
- Tool used: Kiro CLI
- What happened: django-userena's `patch.diff` listed 124 files; 2 were fixer edits (`setup.py`, `demo/createdb.py`), the rest were `build/lib/` and `__pycache__` files the sandbox build wrote into the workspace, which every commit staged with `git add -A`. Commits now stage only the files a patch changed, and the exporter drops build output from the older recordings (the raw runs in `out/` are untouched).
- Impact: the patch a visitor downloads is now exactly what the fixers did.

### Results: deterministic fixers vs LLM only
- Same pinned commits, same attempt budget, one recorded run per side (Dec 1, recorded one at a time):

| Tomb | Deterministic fixers | LLM only (Gemini) |
|---|---|---|
| django-userena | resurrected (library), 2 attempts: relax-pins, py2to3 | resurrected (library), 1 attempt editing the same 2 files |
| gargoyle | partial, 1 attempt (py2to3); stops on `get_cache` | partial, 6 attempts: Python 2 syntax, `get_cache` to `caches`, `ugettext_lazy`, a JSON field import; stops on Django's app registry (the smoke command's `settings.configure()` has no `INSTALLED_APPS`) |
| pyecharts-app | partial, 1 attempt (preinstall-build-dep); app exits on Flask/Jinja2 `Markup` | partial, 4 attempts (3 kept); app exits on the old pyecharts API |
| channels-example | stayed dead, 2 attempts; Twisted fails to build | installs and compiles after 4 attempts (psycopg2-binary, Twisted, zope.interface); partial because there is no smoke command |
| Open-Data-Catalog | stayed dead, 3 attempts | stayed dead, 6 attempts, ran out of attempts while still making progress |

- Honest notes: one LLM run per tomb; model output varies, so these are not reliability numbers. The LLM got further on three tombs and never further than "installs and compiles" except on userena, where both sides succeeded. The deterministic fixers are reproducible; the LLM's are not.

### Why a partial tomb scores higher than a resurrected one
- Feature: Other
- What happened: gargoyle (partial) scores 80 and django-userena (resurrected) 55. The score is computed by the Autopsy from the first failure only: the grade of its cause, +10 for an entry point, −5 per extra cause, −10 when dead over ten years. Python 2 syntax looks easy; the `get_cache` removal only appears when the code runs. The tomb page now says "estimated before the Ritual" with that explanation.

### Repository put in order
- What happened: the folder is now a git repository connected to GitHub (it was not, see Day 1). Added an MIT `LICENSE`; recorded each tomb's license in the manifest from the Autopsy's GitHub check (four MIT, gargoyle Apache-2.0, all permissive); added the pyecharts-app smoke command to the manifest (marked unconfirmed); wrote `docs/llm-fixer.md` and `docs/demo-data.md`; checked that no exported file contains host paths or tokens.

### Final review before submission (Dec 2)
- Feature: Other
- Tool used: Claude chat (review), by hand
- What I checked: the README and this journal for secrets and host paths (none found), for stale statements (the credits line above was out of date and is fixed), and for overstatements. The README now links the viewer and the video (to be filled in), and has a section naming the tools used: Kiro CLI for implementation, Claude chat for planning, log review, spec and prompt drafting and first drafts of the helper scripts, Gemini only inside the optional LLM fixer.
- Correction: the README listed django-userena as MIT, but its own README says it is BSD licensed. The license table now says BSD (per its README) and I must confirm each tomb's LICENSE file upstream. The other four came from the Autopsy's GitHub check and are still unverified by me.
- Security: Kiro printed `GITHUB_TOKEN` in full during a `.env` check on Dec 1 and asked me to revoke it. Revoke it (GitHub -> Settings -> Developer settings -> Tokens) and create a new one only if needed; also rotate the Gemini key if it was ever shown.
- Not done (honest list): no controlled spec-driven versus vibe-coding experiment; no MCP, custom agents, powers or Crew; the viewer shows recorded runs only.

#### Decisions
- Keep the LLM fixer: optional, off by default, never hosted, file edits only, and shown beside the deterministic result rather than mixed into it.
- Smoke-test failures go to the fixers (only the LLM can take them in v1); stopping at that stage is always `partial`.
- Run Rituals one at a time; a build without exit codes is a sandbox error, never a result.
- The published patch contains only fixer edits.
- The resurrectability score is labelled as an estimate made before the Ritual.

#### Mistakes and dead ends
- My first guide for the LLM fixer promised it would help gargoyle without noticing that the loop never offered it smoke failures.
- Kiro twice wrote a bash heredoc (`<<'EOF'`) in PowerShell, and appended text with `Add-Content`, which left some test files with mixed line endings until it normalised them.
- While checking `.env`, Kiro masked the Gemini key but printed `GITHUB_TOKEN` in full in the session, then flagged it and asked me to revoke it.
- The Kiro CLI tool runner refused commands that contain `--host` or `--port`, so Kiro could not run the pyecharts-app boot check itself and left it to me.

---

## Special sections

### Bugs caught by property-based testing
| Date | Property tested | What it found | Would unit tests have caught it? | Fix |
|---|---|---|---|---|
| Nov 28 | Applying a patch twice changes nothing (Fixers task 2) | `replace_text` "0" to "01" matches again on a second apply, so the applier is not idempotent (`psycopg2` would become `psycopg2-binary-binary`) | Unlikely: it needs a replacement that contains its own search text | Spec amended (R1.5, R3.5): fixers return nothing when the target state already exists |
| before Nov 28 | URL rejection properties | Strategy-side flaws (a repo named `.git`, leading whitespace) rather than product bugs | n/a | Strategies corrected; not counted as product catches |

The model-based classifier test agreed with an independent reference on 500 examples (evidence of correctness, not a catch).

### Hooks
| Hook | Trigger | What it automates | Result |
|---|---|---|---|
| Autopsy tests after agent edits (`.kiro/hooks/autopsy-tests-on-agent-save.json`) | PostFileSave on agent edits to Python files in `autopsy` or `tests` | Runs `scripts/run_tests.py --fast` and logs each run to `backend/hook-last-run.log` | Verified working; switched to `--fast` when the suite passed a minute. A second hook (`backend-tests-on-write.json.disabled`) is kept disabled. |

### Steering: what mattered most
- Biggest impact: `safety.md`. It shaped the workspace design (no git inside a clone, no symlinks, forced staging) and, on Day 2, exposed a violation in AI-written code (the LLM fixer accepting pip installs from the model).
- Measured change: the Environment section in `tech.md` (PowerShell only, no `head`, `grep` or `&&`) was added after three Windows shell slips on Day 1. Slips still happened on Day 2 (heredocs), so it reduced rather than ended them.

### Kiro surfaces used
- Kiro CLI on Windows (PowerShell) for every task. It shows credits and time per turn, which made the tracker possible. MCP servers, custom agents, powers and Kiro Crew were not used.

---

## Write-up map (where each journal item goes in the Devpost submission)
| Devpost question | Journal source |
|---|---|
| Spec-driven development | Day 1 task entries, "Real logs corrected the draft", Day 2 "The first LLM runs did nothing useful" (spec amendments) |
| Steering strategy | "Steering: what mattered most" |
| Agent hooks | "Hooks" table and the "Hooks: what I learned" entry |
| Property-based testing | "Bugs caught by property-based testing" |
| Kiro surfaces | "Kiro surfaces used" |
| Results and honesty | Day 2 "Results: deterministic fixers vs LLM only" and "A dead container is not a verdict" |
