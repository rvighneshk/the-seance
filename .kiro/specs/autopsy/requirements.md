# Requirements: Autopsy Module

## Introduction
The Autopsy module examines a dead Python repository and produces a "cause of death" report:
what is wrong, how sure we are, and how likely a resurrection is. It is the first stage of the
hero flow (Summon → **Autopsy** → Ritual → Resurrection) and feeds the Ritual loop with a
classified cause and fixer hints.

It generalizes the logic proven in `tomb-tools/vet_tomb.py`, whose real runs on ~75 repos
exposed the failure modes below (Python 2 syntax, `use_2to3` removed from setuptools,
missing `pg_config`, dead Mercurial/Bitbucket dependencies, metadata rejected by new pip,
removed stdlib modules such as `distutils`, and tool-side output loss on Windows).

## Requirements

### R1: Summon and clone
**User story:** As a user, I paste a GitHub URL so the app can examine that project.
1. WHEN a repo URL is submitted THEN the system SHALL validate it as an HTTPS GitHub URL of the form `https://github.com/<owner>/<repo>` and reject anything else with a clear error.
2. WHEN the URL is valid THEN the system SHALL shallow-clone the default branch into an isolated temporary workspace and record the exact commit SHA, last commit date, and the repo's license (file presence and, if detectable, SPDX id).
3. WHEN a tomb has a pinned SHA in `tombs/manifest.json` THEN the system SHALL check out that SHA so results are reproducible.
4. IF cloning fails (not found, private, network) THEN the system SHALL return a typed error and SHALL NOT proceed to later stages.
5. WHILE running in hosted mode THE system SHALL accept only allowlisted tomb URLs.

### R2: Ecosystem and manifest detection
**User story:** As a user, I want the app to know what kind of project this is.
1. WHEN the workspace is ready THEN the system SHALL detect installable manifests among `requirements.txt`, `setup.py`, `pyproject.toml`, and `Pipfile`.
2. IF no installable manifest exists THEN the system SHALL report cause `no-installable-manifest` and mark the repo not resurrectable by automatic install (it SHALL NOT crash).
3. WHEN more than one manifest exists THEN the system SHALL record all of them and state which one the install step used (precedence: `requirements.txt`, then `pyproject.toml`/`setup.py`).

### R3: Static analysis (no code execution)
**User story:** As a user, I want a quick diagnosis before anything is executed.
1. WHEN the workspace is ready THEN the system SHALL scan `.py` files, excluding `.git`, `build`, `dist`, `node_modules`, `venv`, and `.venv`, and count Python-2-only constructs: print statements, `except X, e`, `raise X, "msg"`, legacy octal literals (`0755`), and removed modules (`urllib2`, `urlparse`, `ConfigParser`, `StringIO`, `cPickle`, `Queue`, `httplib`).
2. WHEN scanning THEN the system SHALL detect web frameworks (Flask, Django, FastAPI, Bottle, Tornado, Pyramid, aiohttp, Streamlit) and runnable entry points (`manage.py`, `app.py`, `wsgi.py`, `main.py`, `run.py`, `server.py`, `Procfile`, `docker-compose.yml`), so the report can say whether it is a runnable app or a library.
3. The static scan SHALL be deterministic and SHALL NOT import or execute any repo code.

### R4: Sandboxed first build
**User story:** As a user, I want to see how the project actually fails today.
1. WHEN static analysis is complete THEN the system SHALL run, inside a sandbox container, a first build: create a virtualenv, install dependencies from the chosen manifest, then byte-compile runtime code (excluding the directories in R3.1 and test, template, and docs directories, whose syntax errors do not stop the app from running).
2. The sandbox SHALL enforce CPU, memory, process-count, and wall-clock limits, drop all Linux capabilities, forbid privilege escalation, and use a non-root user where the platform supports it (see `safety.md`).
3. WHEN the build finishes THEN the system SHALL capture stdout and stderr merged in chronological order (stderr redirected into stdout inside the container) and decoded as UTF-8 with replacement of invalid bytes, so output is never lost or reordered on any host locale, and SHALL retain at least the last 8,000 characters so the root-cause error is not truncated.
4. IF the container produces no output at all and did not time out THEN the system SHALL report a `tool-error` (not an "unknown cause") and SHALL offer a retry.
5. IF the wall-clock limit is exceeded THEN the system SHALL kill the container and report `install-timeout`.
6. WHEN install succeeds but compilation fails THEN the system SHALL report that the project installs but its code does not parse on modern Python.
7. Build logs SHALL stream to the caller as events while the build runs.

### R5: Cause-of-death classification
**User story:** As a user, I want a plain-language cause so I know what is being fixed.
1. WHEN build output is available THEN the system SHALL classify it using an ordered, data-driven rule table and return one primary cause plus every matching signal.
2. The supported causes SHALL include at least: `python2-syntax`, `removed-stdlib`, `package-not-found`, `dead-vcs-dependency`, `packaging-breakage` (including `use_2to3` and invalid specifiers), `native-build-failure` (including missing system libraries such as `pg_config` and `mysqlclient`), `undeclared-build-dependency` (a `setup.py` that imports a package it never declares), `install-timeout`, `no-installable-manifest`, `tool-error`, and `unknown`.
3. Each cause SHALL carry a grade (`GOOD`, `OK`, `HARD`, `SKIP`) describing how automatable a fix is, and a list of `fixer_hints` naming candidate fixers for the Ritual stage.
4. WHEN nothing matches THEN the system SHALL return `unknown` with the last relevant log excerpt, and SHALL NOT guess a cause.
5. Every classification SHALL include evidence: the matching log lines (scrubbed, max 5 per signal).
6. Rules SHALL live in data (not scattered conditionals) so new causes can be added without changing control flow.
7. WHEN the build output contains both an install stage and a compile stage (split at the `##STAGE compile` marker) THEN the primary cause SHALL come from the install stage if any rule matches there, because a failed install blocks everything after it; otherwise it SHALL come from the compile stage. Within a stage, the first matching rule in table order wins. Signals from both stages SHALL still be reported.
8. IF the install part of the output contains `##EXIT_INSTALL 0` THEN the install stage SHALL be treated as successful and SHALL NOT contribute signals, because warnings in a successful install are not a cause of death; a missing exit marker SHALL count as a failed install. The signals list SHALL start with the primary cause, followed by the other matching causes in table order.

### R6: Report and resurrectability score
**User story:** As a user, I want a clear report and a sense of whether revival is realistic.
1. WHEN classification completes THEN the system SHALL produce an `AutopsyReport` containing: repo URL, SHA, last commit date and "days dead", license info, manifests, frameworks, entry points, Python-2 marker counts, build exit codes, primary cause, signals, evidence, grade, and a resurrectability score from 0 to 100 with a one-line explanation.
2. The score SHALL be a documented heuristic (see design) and SHALL be treated as an estimate, never a guarantee; the UI copy SHALL say so.
3. WHEN the repo is alive (installs and compiles) THEN the report SHALL say so plainly and the flow SHALL stop with "not a tomb".
4. The report SHALL serialize to JSON and validate against a published schema.

### R7: Reproducibility and safety
1. GIVEN the same SHA and the same build output THEN the system SHALL produce an identical classification and score (determinism).
2. The system SHALL NEVER execute repo code outside the sandbox; the static scan SHALL only read files.
3. Logs and reports SHALL scrub environment values, tokens, and host filesystem paths before leaving the backend.
4. The system SHALL clean up containers and temp workspaces on success, failure, and timeout.

### R8: Streaming events
1. WHILE an autopsy runs THE system SHALL emit typed events: `autopsy.started`, `clone.done`, `scan.done`, `build.started`, `build.log`, `build.done`, `classify.done`, `report.ready`, and `autopsy.failed`.
2. Event payloads SHALL be JSON-serializable and ordered; the UI's séance log depends on them.