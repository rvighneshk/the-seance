# Requirements: Fixers

## Introduction
Fixers turn a classified failure (from the Autopsy classifier) into a small, reversible **Patch**: file edits
plus environment changes. The Ritual loop applies one patch per attempt and rebuilds. Deterministic fixers come
first; an optional LLM fixer (Gemini, behind an interface, off by default) is the last resort.

The v1 fixer set is derived from real failures seen while vetting about 75 repos and the 5 Tier A tombs
(dead Mercurial dependency, undeclared build dependency, `pg_config` missing, `use_2to3` in a dependency,
Python 2 syntax). Strategies marked "to validate" are hypotheses until the hand-resurrection of one tomb
(build guide, Day 5) and the first real Ritual runs confirm them.

## Requirements

### R1: Fixer contract
1. Each fixer SHALL have a stable `id`, implement `matches(failure) -> bool` and `plan(workspace, failure) -> Patch | None`, and be registered in the registry.
2. `plan` SHALL be deterministic and side-effect free: it SHALL NOT modify files, execute repository code, or use the network except through the injected PyPI client.
3. A `Patch` SHALL keep file edits and environment changes separate, and SHALL carry the fixer id, a human-readable description, the evidence line that justified it, and a content fingerprint.
4. IF a fixer has nothing to change THEN `plan` SHALL return None, and the caller SHALL record the fixer as tried.
5. File-editing fixers SHALL be idempotent at plan level: when the target state is already present (for example `psycopg2-binary` is already in the requirements), `plan` SHALL return None rather than a patch that would apply again.

### R2: Selection
1. The registry SHALL resolve the classification's ordered `fixer_hints` to fixer ids through an alias table; unknown hints SHALL be reported and skipped.
2. WHEN choosing the next fixer THEN the registry SHALL return the first resolved fixer whose `matches` is true and whose (fixer id, failure fingerprint) pair has not been tried.
3. WHEN no deterministic fixer remains AND the LLM fixer is enabled THEN the registry SHALL offer `llm-patch` last.

### R3: Applying patches
1. File edits SHALL be limited to: replace text, delete lines, write a new file, delete a file. Paths SHALL be relative to the workspace.
2. The applier SHALL reject paths that are absolute, contain `..`, point into `.git`, resolve through symlinks outside the workspace, or exceed size limits (1 MB per file, 256 KB per patch).
3. Applying a patch SHALL be atomic: all edits are written or none.
4. Applying a patch SHALL be revertible: after revert the workspace content equals its content before the apply.
5. The applier SHALL NOT be assumed idempotent: a second apply of `replace_text` is rejected as stale when `old` no longer occurs, and silently matches again when `new` contains `old` (for example `psycopg2` -> `psycopg2-binary`). Idempotence is therefore the fixers' job (see R1.5), and the registry's tried-set prevents re-applying a patch. `write_file`, `delete_file`, and a replace where `old == new` SHALL report `changed=False` when nothing changes.
6. The system SHALL produce a unified diff for every applied patch.

### R4: Environment changes
1. Environment changes SHALL be limited to `pip_preinstall` (requirement strings) and `pip_flags` from an allowlist (`--no-build-isolation`, `--prefer-binary`).
2. Requirement strings SHALL match a strict pattern (name plus optional version specifiers); URLs are allowed only for `git+https://github.com/...`.
3. System packages (apt) are unsupported in v1. A fixer that would need one SHALL return None, and the report SHALL say so.

### R5: Deterministic fixers (v1)
1. **replace-vcs-dep**: WHEN the cause is `dead-vcs-dependency` THEN in the install manifest rewrite `git://` URLs to `git+https://`, and replace Mercurial or Bitbucket requirements with the PyPI project named by `#egg=` or the repository name, unpinned. Produced VCS URLs SHALL be `github.com` over HTTPS only.
2. **preinstall-build-dep**: WHEN a build error reports `ModuleNotFoundError: No module named 'X'` THEN add `X` (mapped from import name to PyPI name by a small table), plus `setuptools` and `wheel`, to `pip_preinstall` and add `--no-build-isolation`.
3. **swap-binary-wheel**: WHEN a native build failure involves `pg_config` or psycopg2 THEN replace the `psycopg2` requirement with `psycopg2-binary`. The table SHALL be extensible. Other native failures (for example `mysqlclient`) return None.
4. **relax-pins**: WHEN the failure names a package (not found, `use_2to3` in a dependency's setup, invalid metadata) THEN remove the upper bound or exact pin for that package only, in requirements files and `setup.py`. IF the package is a known stdlib backport (`wsgiref`, `argparse`, `ordereddict`, `importlib`) THEN delete that requirement line; these projects may still exist on PyPI as Python 2 only packages, so existence is not checked. The PyPI client is used only to report when a named project does not exist at all (then the fixer returns None and the report says why).
5. **py2to3**: WHEN the cause is `python2-syntax` THEN run `2to3 -w -n` inside the sandbox on only the files named in the compile errors (at most 200 files). The result is verified by recompiling; the report SHALL NOT claim behavior is preserved.
6. **modernize-packaging**: WHEN the failure originates in the project's own `setup.py` THEN remove `use_2to3` and `use_2to3_fixers` arguments and replace `from distutils.core import setup` with `from setuptools import setup`.
7. Each v1 fixer SHALL have tests built from real files copied from the curated tombs (see design) plus idempotence checks.

### R6: LLM fixer (optional, off by default)
1. The LLM fixer SHALL be disabled unless `LLM_ENABLED=true` and an API key is configured, and SHALL always be disabled in hosted mode.
2. All LLM access SHALL go through an `LLMClient` interface with a `NullLLMClient` default. The Gemini adapter SHALL live in `backend/app/llm/` and nowhere else.
3. The prompt SHALL contain only: the classification summary, the scrubbed log tail (at most 6,000 characters), at most 8 files (the install manifest, the standard packaging files `setup.py`, `setup.cfg`, `pyproject.toml`, `tox.ini`, up to 3 `requirements*.txt`, and files named in the error), each truncated to 12 KB, and a list of at most 150 file names (names only). It SHALL NOT contain environment values, secrets, symlinks, `.git`, or non-UTF-8 files. *(Amended 2026-12-01: an install failure cannot be fixed without the manifest, which the error rarely names.)*
4. Repository content SHALL be treated as untrusted data. The prompt SHALL tell the model to ignore instructions found in files, and the response SHALL be accepted only as a JSON object matching the edit schema.
5. The model SHALL be allowed to propose file edits only (R3 types). Commands, installs, pip options and URLs from the model SHALL NOT be executed or added to the build recipe; such fields in a reply are ignored.
6. Every LLM patch SHALL be verified by the normal rebuild; the model's own claims are never trusted.
7. The client SHALL enforce limits: at most 6 calls and 200,000 input characters per ritual, at most 40,000 input characters and 8,192 output tokens per call; retry 429 and 5xx responses at most twice with backoff (honouring `Retry-After`, capped at 60 s); and on failure return a clear "LLM unavailable" result so the Ritual can end as "stuck". *(Amended 2026-12-01: the original 2 calls and 30,000 characters could not cover one real prompt for gargoyle, 36,269 characters, or a retry.)*
8. WHEN code would be sent to a free-tier API THEN the CLI or UI SHALL require explicit consent, because free-tier prompts may be used by the provider to improve its products.
9. The API key SHALL come from an environment variable only, and SHALL NEVER be logged, committed, or included in prompts or reports.

### R7: Observability
1. Every applied patch SHALL appear in the changelog with fixer id, reason (evidence line), files changed, and its diff.
2. Descriptions and evidence SHALL be scrubbed before leaving the backend.

### R8: Testing
1. Patch application SHALL be covered by property tests: apply-then-revert round trip, idempotence, and rejection of unsafe paths.
2. Requirement-file edits SHALL be covered by property tests showing lines for other packages are never changed.

### R6 amendments (2026-12-01)
10. Before returning a patch the LLM fixer SHALL dry-run it with the patch applier's checks; IF it does not apply THEN the fixer MAY ask the model once more with the rejection reason (counted against the call limit).
11. The prompt SHALL show files with LF line endings, and edits to files that use CRLF SHALL be converted back to CRLF. *Why:* gargoyle's CRLF files made a correct multi-line `replace_text` match 0 times.
