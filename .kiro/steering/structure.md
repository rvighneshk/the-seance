---
inclusion: always
---
# Repository Structure

```
seance/
├── .kiro/
│   ├── steering/        # this folder (never gitignore .kiro)
│   ├── specs/           # one spec per module
│   └── hooks/           # agent hooks
├── backend/
│   ├── app/
│   │   ├── api/         # FastAPI routes + streaming endpoints
│   │   ├── autopsy/     # clone, detect ecosystem, parse manifests, first build, report
│   │   ├── ritual/      # loop controller, attempt budget, error classification, events
│   │   ├── fixers/      # pluggable fixers (deterministic first, then LLM fallback)
│   │   ├── sandbox/     # Docker lifecycle, limits, log capture, preview ports
│   │   ├── artifacts/   # patch/diff, generated tests, changelog, certificate
│   │   └── llm/         # LLMClient interface + provider adapters
│   └── tests/           # mirrors app/ layout; property tests in tests/property/
├── frontend/            # React + TS app (Summon, Autopsy, Ritual, Resurrection, Graveyard)
├── tomb-tools/          # find_tombs.py, vet_tomb.py (candidate discovery and vetting)
├── tombs/manifest.json  # curated tombs: url, pinned SHA, cause of death, known-good fixes
├── docs/                # architecture notes, Kiro usage write-up drafts
├── README.md
└── LICENSE
```

## Rules
- A fixer is a class with `matches(failure) -> bool` and `apply(workspace) -> Patch`, registered in `fixers/registry.py`.
- The ritual loop never edits files directly; it only applies `Patch` objects from fixers, so every change is logged and reversible.
- The companion Crew app ("Graveyard Keeper") lives in a **separate repository**, not in this one.
