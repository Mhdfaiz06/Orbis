# Orbis Agent Guide

The authoritative guidance is **[CLAUDE.md](CLAUDE.md)** (overview, rules, commands, status) and
**[INSTRUCTIONS.md](INSTRUCTIONS.md)** (workflow and build order). Detailed docs live in `docs/`:
`PROJECT`, `ARCHITECTURE`, `PHASES`, `TASKS`, `DEMO_PLAN`, `API_CONTRACTS`, `MONITORING`, `KNOWN_ISSUES`.

Key points for agents:
- Inspect the code that exists before editing; `fetch_engine/` is implemented (offline-tested), the scheduler algorithms are implemented, the recommender works, the agentic monitor / app / dashboard are not yet built.
- The LLM only ranks given candidates; it must never invent places, coordinates, hours or prices.
- No secrets in files; config via environment variables (`.env.example`).
- Tests must not use live services. Report validation you ran and any you could not run.
- Do not commit or push unless asked; work on a branch, never directly on `main`.
- Note: `.github/copilot-instructions.md` is outdated; prefer `CLAUDE.md`.
