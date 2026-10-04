# Oris Copilot Instructions

## Repository status

Oris is currently an initial Python package skeleton. The implemented
repository surface is the `fetch_engine` package and its module placeholders.
No application workflow, integrations, database schema, or test suite is
present. Treat names and docstrings describing future integrations as planned
boundaries, not existing functionality.

## Current structure

- `fetch_engine/`: package root.
- `config.py`, `setup_boundaries.py`, `pipeline.py`, and `dedup.py`: module
  placeholders.
- `sources/` and `enrichment/`: package placeholders for future integrations.
- `climate_data/chirps/` and `worldclim/`: empty data directories.
- `pyproject.toml`: setuptools build metadata and project metadata only.

## Engineering guidance

- Inspect the relevant module before changing it and preserve package
  boundaries.
- Do not invent providers, persistence layers, spatial algorithms, commands,
  or runtime behavior. Add them only when explicitly required.
- Keep retrieval, normalization, deduplication, enrichment, and output
  responsibilities separate if those stages are introduced.
- Keep credentials and environment-specific values out of source control.
- Prefer focused, typed Python functions with explicit error handling.
- Add dependencies only when required and update `pyproject.toml` deliberately.
- Add tests with new behavior, without relying on live external services.

## Commands and validation

The repository currently defines no install, run, test, lint, or type-check
commands and has no declared runtime dependencies. Do not claim that such
commands exist. When tooling is introduced, add its configuration and
document the exact command in the same change.

Before completing a change, inspect the diff, validate affected behavior with
the repository's available tooling, and state clearly when validation is not
possible because the repository does not provide that tooling.
