---
inclusion: always
---
# Product: The Séance

Summon dead repos back to life. The user pastes a GitHub URL (or picks a curated "tomb");
the app diagnoses why the project died, runs an automated fix-and-rebuild loop in a sandbox,
and delivers a live preview, a patch, generated tests, and a changelog.

## Hackathon context
Kiroween 2026, category **Resurrection**. Built solo by a student. Judged on Potential Impact,
Technological Implementation (depth of Kiro use), Design, Innovation, and Presentation.

## Audience
Engineers inheriting legacy code, students with broken tutorial repos, open-source revivers,
teams with aging internal repos.

## The hero flow (everything else is secondary)
1. **Summon**: choose a repo.
2. **Autopsy**: "cause of death" report plus a resurrectability score.
3. **Ritual**: live, streamed fix-and-rebuild loop.
4. **Resurrection**: before/after live preview, patch, tests, changelog.
5. **Certificate**: shareable card. **Graveyard**: gallery of past resurrections.

## Scope rules
- Primary ecosystem: **old Python projects**. Node/TypeScript is a stretch goal only.
- Ship 5 to 8 curated, repeatedly tested tombs. Arbitrary-repo mode is best-effort and says so.
- Do not add features outside the hero flow unless the spec asks for them.
- No accounts, billing, or multi-language monorepos.

## Principles
- **Deterministic fixers first, LLM patches only as a fallback.** Reliability beats cleverness.
- **Honesty:** never fake a success. Show real logs and real failures; flavor text sits beside them, never replaces them.
- Every resurrection must be reproducible from a pinned commit SHA.
