---
inclusion: always
---
# Tech Stack and Conventions

## Backend (`backend/`)
- Python 3.12, FastAPI, Pydantic v2, async where it helps (streaming), sync elsewhere.
- Streaming: WebSocket or SSE for ritual events. Events are typed Pydantic models.
- Docker is driven through the `docker` CLI via `subprocess` (argument lists only, never `shell=True`).
- LLM access goes through one interface, `LLMClient`, so the provider can be swapped. Provider is undecided; never import a vendor SDK outside `backend/app/llm/`.
- Lint/format: ruff. Types: type hints everywhere, mypy-clean on `backend/app/`.

## Testing
- pytest for unit and integration tests; **Hypothesis for property-based tests**.
- PBT targets: version-range resolution, manifest parsing round-trips, patch apply/revert idempotence.
- Every fixer needs: a unit test with a real failing sample, and a recorded before/after fixture.
- Integration test per tomb: must pass 10 of 10 consecutive runs before the demo is recorded.

## Frontend (`frontend/`)
- React 18 + TypeScript (strict) + Vite. Plain CSS variables (see design steering); no heavy UI kit.
- Tests: Vitest + React Testing Library for logic-heavy components.
- All server data typed from a shared schema; no `any`.

## Conventions
- Small modules, one responsibility each; mirrors the module list in structure steering.
- No secrets in code or logs. Config via environment variables, documented in `.env.example`.
- Commit messages: imperative, scoped (`autopsy: classify yanked packages`).
- Dependencies: add sparingly and pin versions; this project is about fixing dependency rot, so ours must not rot.

## Environment
- The developer's shell is Windows PowerShell. Do not use Unix-only commands (head, tail, grep, sed, &&). Use PowerShell equivalents (Select-Object -First N, Select-String) or write a small Python script.
- Read and write text files with encoding="utf-8"; fixtures contain non-ASCII characters and CRLF line endings.

## LLM
- Provider: Gemini, behind the LLMClient interface. The model name comes from GEMINI_MODEL; do not hard-code it. Read the current Gemini API documentation before writing the adapter. Handle HTTP 429 and 5xx with bounded retries.

## Sandbox services
- The Ritual's boot check runs the app inside the sandbox with a loopback-only published port, a TTL, and the same hardening as builds.

## Frontend tooling (Docker)
- Node and npm are NOT installed on this machine. Never run npm, npx or node directly. Run every frontend command through scripts\fe.cmd (it uses a Node container): install, test, build, run <npm args>. Do not run `dev` or `preview` (interactive servers; the developer runs them).
- Do not use `npm create vite` (interactive); write the project files by hand.
- In vite.config.ts set server: { host: true, port: 5173, watch: { usePolling: true } } and preview: { host: true, port: 4173 } so the dev server works inside Docker on Windows.
- Pin exact package versions and commit package-lock.json.