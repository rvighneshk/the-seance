# Design: Autopsy Module

## Overview
A pipeline of small, single-purpose stages. Each stage takes typed input, returns typed output,
and emits events. Only the build stage executes untrusted code, and only through the
`SandboxRunner` interface.

```
RepoRef ─► clone ─► scan (static) ─► build (sandbox) ─► classify ─► score ─► AutopsyReport
              │          │               │                 │          │
              └──────────┴───── events ──┴─────────────────┴──────────┘
```

## Location
`backend/app/autopsy/`
```
autopsy/
├── models.py       # Pydantic models (below)
├── pipeline.py     # orchestrates stages, emits events
├── clone.py        # URL validation, shallow clone, SHA pin, license detection
├── scan.py         # static analysis (py2 markers, frameworks, entry points, manifests)
├── build.py        # builds the container script, calls SandboxRunner, parses output
├── classify.py     # applies rules from rules.py
├── rules.py        # ordered cause rules + grades + fixer hints (DATA)
├── score.py        # resurrectability heuristic
├── scrub.py        # log scrubbing
└── events.py       # event models
```
`SandboxRunner` is defined in `backend/app/sandbox/` and injected, so tests use a fake runner.

## Key interfaces
```python
class SandboxRunner(Protocol):
    def run(self, workspace: Path, script: str, limits: Limits) -> RunResult: ...

class RunResult(BaseModel):
    stdout: str; stderr: str
    exit_code: int | None
    timed_out: bool
    duration_s: float
```
Build script stages are marker-delimited (`##STAGE install`, `##EXIT_INSTALL <n>`,
`##STAGE compile`, `##EXIT_COMPILE <n>`) so exit codes can be parsed from combined output.

## Data models (Pydantic v2)
```python
class Grade(str, Enum): GOOD="GOOD"; OK="OK"; HARD="HARD"; SKIP="SKIP"

class Signal(BaseModel):
    cause: str
    evidence: list[str]          # scrubbed log lines, max 5

class Py2Markers(BaseModel):
    print_statement: int = 0; except_comma: int = 0; raise_comma: int = 0
    octal_literal: int = 0; py2_imports: int = 0; py_files: int = 0

class AutopsyReport(BaseModel):
    repo_url: str; sha: str; last_commit: datetime; days_dead: int
    license_file: bool; license_spdx: str | None
    manifests: list[str]; install_manifest: str | None
    frameworks: list[str]; entrypoints: list[str]; runnable: bool
    py2_markers: Py2Markers
    install_exit: int | None; compile_exit: int | None; syntax_errors: int
    primary_cause: str; signals: list[Signal]
    grade: Grade; fixer_hints: list[str]
    alive: bool
    score: int; score_explanation: str
    log_tail: str
```

## Rule table (rules.py)
Ordered list; first match is primary, all matches become signals. Order matters
(e.g. a native-build failure must outrank a generic syntax match).

| Order | Cause | Example evidence (from real runs) | Grade | Fixer hints |
|---|---|---|---|---|
| 1 | install-timeout | `__TIMEOUT__` | SKIP | none |
| 2 | removed-stdlib | `No module named 'distutils'` | GOOD | `shim-distutils`, `bump-setuptools` |
| 3 | native-build-failure | `pg_config executable not found`, `pkg-config --exists mysqlclient`, `Failed building wheel` | HARD | `swap-binary-wheel` (e.g. psycopg2-binary), `apt-deps` |
| 4 | python2-syntax | `Missing parentheses in call to 'print'`, `multiple exception types must be parenthesized`, `leading zeros in decimal integer literal` | GOOD | `py2to3`, `fix-octal` |
| 5 | dead-vcs-dependency | `Cannot find command 'hg'`, `git://github.com` | GOOD | `replace-vcs-dep` |
| 6 | package-not-found | `No matching distribution found`, `ResolutionImpossible` | GOOD | `relax-pins`, `registry-lookup` |
| 7 | packaging-breakage | `use_2to3 is invalid`, `InvalidSpecifier` | OK | `modernize-packaging`, `drop-invalid-spec` |
| 8 | undeclared-build-dependency | `ModuleNotFoundError: No module named 'jupyterpip'` during build | OK | `preinstall-build-dep`, `bump-dependency` |

Rules are `(cause, regex, grade, fixer_hints)` tuples loaded from one module so adding a
cause is a one-line change and is trivially property-testable.

### Exact patterns (case-insensitive, searched across the output text)
These are the patterns used by `tomb-tools/vet_tomb.py`; the golden fixtures were built with them.
```
1. install-timeout  [SKIP]
   __TIMEOUT__
2. removed-stdlib  [GOOD]
   No module named '(?:distutils|imp|asyncore|asynchat|smtpd|cgi)'
3. native-build-failure  [HARD]
   Failed building wheel|pg_config executable not found|error: command '.*(?:gcc|cc)' failed|fatal error: .*\.h: No such file|Microsoft Visual C\+\+|pkg-config --exists|mysql_config
4. python2-syntax  [GOOD]
   Missing parentheses in call to|SyntaxError: (?:invalid syntax|multiple exception types|leading zeros)|Python 2|print statement
5. dead-vcs-dependency  [GOOD]
   Cannot find command '(?:hg|svn|bzr)'|bitbucket\.org/.+(?:hg|mercurial)|git://github\.com|The unauthenticated git protocol
6. package-not-found  [GOOD]
   No matching distribution found|Could not find a version that satisfies|ResolutionImpossible|Could not find a version
7. packaging-breakage  [OK]
   pkg_resources|Invalid version|invalid requirement|InvalidVersion|InvalidSpecifier|use_2to3|error in .* setup command
8. undeclared-build-dependency  [OK]
   ModuleNotFoundError: No module named '[^']+'
```
Removed after checking 31 real successful installs: `Please use pip<` and `invalid.*specifier` (both appear in
pip *warnings* such as "Ignoring version 3.1.15 of celery since it has invalid metadata", which is not a failure).
Known looseness (accepted): rule 4 matches "Python 2" anywhere; rule 6 repeats itself; rule 8 matches
any `ModuleNotFoundError`, so a missing `distutils` also produces an `undeclared-build-dependency` signal.

### Primary cause is stage-aware
Split the output at `##STAGE compile`. The primary cause is the first matching rule (table order) in
the **install** text; only if nothing matches there does it come from the **compile** text. Every rule that
matches anywhere is still a signal. Reason, from the real `django-userena` log: the install fails because
`django-guardian` uses `use_2to3` (`packaging-breakage`), while `print` statements in `demo/createdb.py`
(`python2-syntax`) only show up in the compile stage. Fixing Python 2 syntax first would not unblock the
install, so the install-stage cause must lead.

### Install-success gate
If the install part contains `##EXIT_INSTALL 0`, the install stage succeeded and its text produces **no signals**:
warnings in a successful install are not a cause of death. Only the compile part is classified. A missing exit
marker (for example after a timeout) counts as a failed install. Signals are returned with the primary first, then the
remaining matching causes in table order.

## Static analysis details
- Regexes for Python-2 constructs are compiled once; file reads use `errors="ignore"`.
- Excluded dirs: `.git`, `build`, `dist`, `node_modules`, `venv`, `.venv` (the real runs showed
  `build/lib` copies double-counting syntax errors). Compile checks also skip `tests`, `templates`,
  and `docs`: real runs flagged template scaffold files (`class {{ class_name }}View`) and test files
  as "code does not parse" even though the app itself was fine.
- Success criterion for later stages: "resurrected" means the app boots and answers an HTTP request
  on a smoke URL; it does not mean full feature parity.
- `runnable = bool(frameworks) and bool(entrypoints)`.

## Resurrectability score (heuristic, tunable)
```
base = {GOOD: 80, OK: 60, HARD: 30, SKIP: 5}[grade]
+10 if runnable           (there is something to see)
-5 per extra distinct signal beyond the first (max -20)
-10 if py_files > 300     (large repos take longer to fix)
-10 if days_dead > 3650
clamp to [0, 100]
```
The explanation string lists each adjustment. Weights live in one config object and are
validated against curated tomb outcomes (scores should correlate with whether the Ritual
succeeded); recalibrate once tombs exist.

## Scrubbing
Replace: absolute host paths with `<workspace>`, environment variable values, anything
matching common token patterns. Must be idempotent (`scrub(scrub(x)) == scrub(x)`).

## Error handling
| Failure | Behaviour |
|---|---|
| Invalid / non-allowlisted URL | `autopsy.failed` with reason; no clone |
| Clone failure | `autopsy.failed` with typed reason |
| No manifest | Report with cause `no-installable-manifest`, grade SKIP |
| Docker unavailable | `autopsy.failed` with actionable message |
| Container produced no output, no timeout | cause `tool-error`; retry offered |
| Timeout | Kill container; cause `install-timeout` |
| Unexpected exception | Always clean up container + temp dir; emit `autopsy.failed` |

## Testing strategy
- **Fixture tests (golden):** real logs captured from `vet_reports.json` (one per cause) stored in
  `backend/tests/fixtures/logs/`; each asserts the expected primary cause and grade.
- **Property-based tests (Hypothesis):**
  - Classification is deterministic: same text in, same result out.
  - Rule-order invariant: if the install text matches rule A and rule B and A is earlier, primary is A.
  - Install-success gate: text whose install part contains `##EXIT_INSTALL 0` never yields signals from that part, whatever it matches.
  - Stage priority: if the install text matches rule B and the compile text matches an earlier rule A, primary is B and both are signals.
  - Appending irrelevant noise lines never changes the primary cause.
  - `scrub` is idempotent and never leaves a host path or env value in output.
  - URL validator accepts every well-formed `owner/repo` and rejects anything with extra path
    segments, other hosts, `http://`, whitespace, or shell metacharacters.
  - Py-2 marker counts never decrease when more matching lines are added.
  - Score is always within 0..100 and monotonic in grade.
- **Pipeline tests:** fake `SandboxRunner` returns canned `RunResult`s (including empty output,
  timeout, non-UTF-8 bytes) and asserts events, report, and cleanup.
- **Integration test:** one real tomb through real Docker (skipped if Docker is absent).