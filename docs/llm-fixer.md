# Using the LLM fixer

The LLM fixer (`llm-patch`) is optional, local only, and off by default. It never runs on the hosted site.
It sends **scrubbed failure logs and a few repository files** (manifests, files named in the log, a file listing) to Gemini and asks for JSON edits. Only file edits (`FileEdit` objects) are accepted from the reply. Install requests, pip options, commands and URLs in a reply are ignored, and every edit goes through the same path and size checks as any other patch.

Free-tier prompts may be used by the provider to improve its products. Only use tombs whose code you are willing to send.

## 1. Configure

1. Create an API key in Google AI Studio.
2. Pick a model id from the model list there. The project does not hard-code one.
3. Edit `.env` in the repo root (it is git-ignored):

```
LLM_ENABLED=true
GEMINI_API_KEY=<your key>
GEMINI_MODEL=<model id from AI Studio>
HOSTED_MODE=false
```

## 2. Pick a tomb

Good candidates are the ones the deterministic fixers did not fully resurrect: `gargoyle`, `pyecharts-app`, `channels-example`, `Open-Data-Catalog`. Start with `gargoyle`.

## 3. Run the LLM as a last resort

Deterministic fixers go first, the LLM only runs when none are left:

```powershell
python backend\scripts\run_ritual.py gargoyle --llm --i-consent-to-send-code
```

Without `--i-consent-to-send-code` the run is refused before anything starts, and the message says what would be sent.

## 4. Run the comparison (LLM only)

Run each tomb twice with separate output folders. The first run is the normal one you already have in `out\`:

```powershell
python backend\scripts\run_ritual.py gargoyle --llm-only --i-consent-to-send-code --out-dir out-llm
```

`--llm-only` registers only the LLM fixer. Use the same `--max-attempts` on both sides if you want a fair comparison, and re-run the deterministic side if you changed it:

```powershell
python backend\scripts\run_ritual.py gargoyle --max-attempts 6
python backend\scripts\run_ritual.py gargoyle --llm-only --i-consent-to-send-code --out-dir out-llm --max-attempts 6
```

Repeat for each tomb you want on the comparison page. Model output varies, so run the LLM side more than once if you want to say anything about reliability, and keep the run you report honestly (the page labels each side as one recorded run).

## 5. Read the results

Both runs write `events.jsonl`, `result.json`, `patch.diff`, `changelog.md` and `recipe.json`. `result.json` has a `mode` field: `deterministic`, `llm-fallback` or `llm-only`. In `events.jsonl`, `llm.requested` and `llm.completed` events show call counts and sizes. They never contain prompt or reply text.

## 6. Show it in the viewer

```powershell
python scripts\export_demo_data.py
scripts\fe.cmd dev
```

The exporter reads `out\` (the Séance side) and `out-llm\` (the LLM side, only runs with `mode: llm-only`) and writes `frontend\public\demo-data\<tomb>\llm\`. Open a tomb page. The "The Séance vs the LLM" section appears only for tombs that have an LLM run.

## Troubleshooting

| Message | Fix |
| --- | --- |
| `LLM not allowed: set LLM_ENABLED=true` | Edit `.env`. |
| `LLM not allowed: pass --i-consent-to-send-code` | Add the flag after reading the warning above. |
| `LLM not allowed: ... hosted mode` | Set `HOSTED_MODE=false` locally. |
| `llm.completed` with `ok: false` | The reply was not usable (not JSON, invalid edit, or edits that do not match the file) or the call failed. The error field says which. |
| `patch.noop` with `rejected` | The model proposed a path or size the patch applier refuses. |

## How the Ritual uses the LLM

- **Build failures:** with `--llm`, deterministic fixers go first and the LLM is offered a failure only when none of them is left. With `--llm-only`, the LLM gets every failure.
- **Smoke-test failures:** when install and compile pass but the smoke test fails (gargoyle's `get_cache` ImportError), the smoke log becomes the failure and the LLM is offered it. A patch at this stage is kept only if the build still passes and the smoke test passes or fails differently. Otherwise it is undone. If nothing fixes it, the outcome stays **partial**.
- **Retries:** the LLM may try the same failure up to 3 times. Each new prompt lists the earlier patches that were undone. The same patch is never applied twice for one failure. If a reply's edits don't match the files, the model is asked once more with the reason.
- **Stage order:** a patch that makes an earlier stage fail (for example install breaks after compile was the problem) is undone.
- **Limits per Ritual:** 6 model calls, 40,000 input characters per call, 200,000 in total. 429 and 5xx errors are retried twice, honouring `Retry-After`.