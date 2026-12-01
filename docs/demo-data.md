# Preparing the demo data for all 5 tombs

This guide records every tomb twice and exports the results for the viewer:

| Run | Folder | Fixers | Shown in the viewer as |
| --- | --- | --- | --- |
| **Without LLM** | `out\<tomb>\` | Deterministic fixers only | The tomb page (Autopsy, Ritual, Outcome, Certificate) |
| **With LLM (LLM only)** | `out-llm\<tomb>\` | `llm-patch` only | "The Séance vs the LLM" section on the tomb page |

All commands run from the repo root in Windows PowerShell. Every repository runs only inside the Docker sandbox; the host only edits text files.

The tombs:

| Tomb id | Manifest name | Smoke test | Notes |
| --- | --- | --- | --- |
| `django-userena` | django-userena | exec, from the manifest | Library import check |
| `gargoyle` | gargoyle | exec, from the manifest | Ends partial on `get_cache` without an LLM |
| `pyecharts-app` | pyecharts-app | http, from the manifest | Smoke command not yet confirmed (`command_confirmed: false`) |
| `channels-example` | channels-example | none | Fails at the build stage |
| `open-data-catalog` | Open-Data-Catalog | none | Fails at the build stage |

`channels-example` and `open-data-catalog` have no smoke command. If a run gets their build to pass, the outcome is partial with "boot not configured", and the LLM is not offered a smoke failure for them.

---

## 1. One-time setup

1. Start Docker Desktop and wait until it says it is running.
2. Activate the virtualenv and install the backend:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements-dev.txt
   ```
3. Check that nothing is left over from earlier runs:
   ```powershell
   python scripts\cleanup_sandbox.py          # lists seance-* containers and volumes
   python scripts\cleanup_sandbox.py --yes    # removes them, if any are listed
   ```
4. For the LLM runs only, set these in `.env` (git-ignored, never commit it):
   ```
   LLM_ENABLED=true
   GEMINI_API_KEY=<your key>
   GEMINI_MODEL=<a model id from Google AI Studio>
   HOSTED_MODE=false
   ```
   LLM runs send scrubbed failure logs and some repository files to Gemini. Free-tier prompts may be used by the provider to improve its products. Every LLM command below needs `--i-consent-to-send-code` for that reason.

5. Optional: confirm the tests pass before recording.
   ```powershell
   python scripts\run_tests.py --fast
   ```

---

## 2. Optional: refresh the autopsy reports

The exporter takes each tomb's autopsy report (cause of death, score) from `scratch\autopsy-<Manifest name>.jsonl`. Reports for all 5 tombs already exist there. Refresh them only if the autopsy code changed. Use `Out-File -Encoding utf8`, not `>`:

```powershell
python backend\scripts\run_autopsy.py https://github.com/bread-and-pepper/django-userena | Out-File -Encoding utf8 scratch\autopsy-django-userena.jsonl
```

Repeat with each tomb's URL from `tombs\manifest.json` and its **manifest name** in the file name (for example `scratch\autopsy-Open-Data-Catalog.jsonl`). The autopsy uses the SHA pinned in the manifest.

---

## 3. Record the runs without the LLM

**Run one Ritual at a time.** Each build runs in its own container (1 CPU, 512 MB by default), and some take minutes. Starting several in parallel, or letting the laptop sleep, can stop Docker in the middle of a build. Such a run ends with a reason starting with `sandbox error`, and the exporter refuses to publish it. Give Docker Desktop at least 4 GB of memory (Settings, Resources).

Each command writes `events.jsonl`, `result.json`, `patch.diff`, `changelog.md` and `recipe.json` to `out\<tomb>\`, replacing the previous run of that tomb. Runs take 1 to 25 minutes each (gargoyle and django-userena have a 25-minute budget).

```powershell
python backend\scripts\run_ritual.py django-userena
python backend\scripts\run_ritual.py gargoyle
python backend\scripts\run_ritual.py channels-example
python backend\scripts\run_ritual.py open-data-catalog
python backend\scripts\run_ritual.py pyecharts-app
```

Each command uses the tomb's smoke test from `tombs\manifest.json`. To try a different smoke command for one run without editing the manifest, add `--smoke-command`, `--smoke-port`, `--smoke-path` and `--boot-timeout`.

Check each run after it finishes (the last line printed is a summary):

```powershell
foreach ($t in "django-userena","gargoyle","channels-example","open-data-catalog","pyecharts-app") {
  $r = Get-Content "out\$t\result.json" -Raw | ConvertFrom-Json
  "{0,-18} mode={1,-13} outcome={2,-9} attempts={3}  {4}" -f $t, $r.mode, $r.outcome, $r.attempts.Count, $r.reason
}
```

Every `mode` must be `deterministic`. Outcomes recorded on Dec 1: django-userena succeeded (library), gargoyle and pyecharts-app partial, channels-example and open-data-catalog failed. A different outcome is not necessarily wrong (PyPI changes over time), but read the reason before you publish it.

---

## 4. Record the runs with the LLM (LLM only)

The comparison is fair only if both sides start from the same pinned commit with the same budget. The budget comes from the manifest, so do not pass different `--max-attempts` to one side.

```powershell
python backend\scripts\run_ritual.py django-userena --llm-only --i-consent-to-send-code --out-dir out-llm
python backend\scripts\run_ritual.py gargoyle --llm-only --i-consent-to-send-code --out-dir out-llm
python backend\scripts\run_ritual.py channels-example --llm-only --i-consent-to-send-code --out-dir out-llm
python backend\scripts\run_ritual.py open-data-catalog --llm-only --i-consent-to-send-code --out-dir out-llm
python backend\scripts\run_ritual.py pyecharts-app --llm-only --i-consent-to-send-code --out-dir out-llm
```

Each run makes at most 6 model calls. On the free tier you may hit rate limits (HTTP 429): the client retries twice, and if a run still ends on a 429, wait a minute and re-run that tomb.

Check that the LLM really ran:

```powershell
foreach ($t in "django-userena","gargoyle","channels-example","open-data-catalog","pyecharts-app") {
  $r = Get-Content "out-llm\$t\result.json" -Raw | ConvertFrom-Json
  $calls = @(Select-String "out-llm\$t\events.jsonl" -Pattern '"llm.requested"').Count
  $ok = @(Select-String "out-llm\$t\events.jsonl" -Pattern '"llm.completed".*"ok": true').Count
  "{0,-18} mode={1,-9} outcome={2,-9} model calls={3} usable={4}  {5}" -f $t, $r.mode, $r.outcome, $calls, $ok, $r.reason
}
```

Every `mode` must be `llm-only` (the exporter skips any other mode for the comparison). If `model calls` is 0, or a run fails on its first call, look at the reason of the first `llm.completed` with `"ok": false`:

```powershell
Select-String out-llm\gargoyle\events.jsonl -Pattern '"llm.completed"|"patch.noop"'
```

### Optional: deterministic first, LLM as the last resort

This is the mode for actually reviving a tomb, not for the comparison. Write it to its own folder so it does not replace either recording:

```powershell
python backend\scripts\run_ritual.py gargoyle --llm --i-consent-to-send-code --out-dir out-fallback
```

On gargoyle this lets `py2to3` fix the build and then offers the `get_cache` smoke failure to the LLM. The viewer does not show `out-fallback\`; to publish such a run as the main recording, run it with `--out-dir out` instead, and say so in your demo notes (the comparison then compares a fallback run against LLM only).

### Optional: more than one LLM run per tomb

Model output varies between runs. To say something about reliability, record extra runs in separate folders and count the outcomes:

```powershell
foreach ($n in 2, 3) {
  python backend\scripts\run_ritual.py gargoyle --llm-only --i-consent-to-send-code --out-dir "out-llm-$n"
}
```

The viewer shows one LLM run per tomb (the one in `out-llm\`). Keep the run that matches the typical result there, and write the counts (for example "2 of 3 LLM runs succeeded") in the README or the demo script.

---

## 5. Export for the viewer

```powershell
python scripts\export_demo_data.py
python scripts\project_stats.py
```

`export_demo_data.py` reads `out\`, `out-llm\`, `scratch\` and `tombs\manifest.json` and writes `frontend\public\demo-data\`: one folder per tomb, `index.json`, `<tomb>\autopsy.json`, and `<tomb>\llm\` for tombs with an LLM-only run. It prints one line per tomb, for example:

```
exported gargoyle: Partially resurrected (installs and compiles) (1 attempts)
  + LLM side: Resurrected (library: install, compile, import smoke test) (3 attempts)
```

A tomb without `out\<tomb>\result.json` is skipped. A missing `+ LLM side` line means there is no `out-llm\<tomb>\result.json` or its mode is not `llm-only`. Lines such as `dropped 42 build-output file(s) from patch.diff` are normal for runs recorded before Dec 2: older recordings committed build output (`build/`, `__pycache__`) into the patch, and the exporter removes it.

`project_stats.py` refreshes `stats.json` for the "Under the hood" page. `lesson.json` is written by hand; edit it if testing taught you something new.

---

## 6. Check the viewer

```powershell
scripts\fe.cmd test
scripts\fe.cmd dev          # http://localhost:5173
```

For each tomb check:

1. **Graveyard card:** outcome label, cause of death, fixers, attempts.
2. **Tomb page, Autopsy:** cause of death and a score (both come from `scratch\`).
3. **Tomb page, Ritual:** each attempt, its build result, its smoke test where one ran, and why reverted patches were undone.
4. **Outcome:** the reason matches `out\<tomb>\result.json`, and the downloads open.
5. **"The Séance vs the LLM":** present for every tomb with an LLM-only run, both labels correct, both patches readable.

Then build the static site you will host:

```powershell
scripts\fe.cmd build        # writes frontend\dist
```

---

## 7. Clean up and commit

```powershell
python scripts\cleanup_sandbox.py --yes
git status
```

Commit `frontend\public\demo-data\` (and `tombs\manifest.json` if you added a smoke command). `out\`, `out-llm\`, `out-llm-*\`, `out-fallback\` and `scratch\` stay local and are git-ignored. Never commit `.env`.

---

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `LLM not allowed: ...` | The message names the missing setting: `LLM_ENABLED`, the consent flag, `HOSTED_MODE`, or the key and model in `.env`. |
| `llm.completed` with `"ok": false` and `HTTP 429` | Rate limit. Wait and re-run the tomb. |
| `llm.completed` with `"ok": false` and `HTTP 404` or `400` | Usually a wrong `GEMINI_MODEL`. Check the id in AI Studio. |
| `patch.noop` with `rejected` | The model's edit did not match the file or failed the path and size checks. The `detail` says which. |
| Boot fails with `could not start the app: ...` | The app crashed while starting; the message ends with its last output lines. |
| Tomb page shows no score | The autopsy report in `scratch\` is missing or unreadable. Re-run step 2 for that tomb with `Out-File -Encoding utf8`. |
| Reason starts with `sandbox error`, or the exporter says "index.json was NOT updated" | A build died without exit codes (Docker stopped, ran out of memory, or runs were started in parallel). Re-run the listed tombs one at a time, then export again. |
| `docker` errors or leftover containers | Start Docker Desktop, then `python scripts\cleanup_sandbox.py --yes`. |
