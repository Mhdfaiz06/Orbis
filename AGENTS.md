# Oris Agent Guide

## Scope

This repository is an early Python package skeleton. `fetch_engine` currently
contains module and package placeholders only. Work from the code that exists;
do not treat prospective source, enrichment, spatial, database, or AI behavior
as implemented.

## Before editing

1. Inspect the target module and neighboring package boundaries.
2. Check `README.md` and `pyproject.toml` for project facts.
3. Search for callers, tests, configuration, and dependency declarations
   before adding an API.
4. Define the smallest change that satisfies the request.

## Implementation rules

- Keep changes inside the appropriate `fetch_engine` boundary.
- Do not add an external service, database, spatial library, model provider, or
  command without an explicit requirement and corresponding configuration.
- Keep secrets out of files and use explicit, typed interfaces for new code.
- Separate retrieval, transformation, validation, enrichment, and persistence
  if those responsibilities are introduced.
- Do not silently discard invalid data or suppress exceptions.
- Preserve unrelated worktree changes.

## Validation and reporting

No project-specific test, lint, type-check, or execution command currently
exists. Do not invent one or report an unrun command as validation. If tooling
is added, document and run the exact configured command. Report changed files,
validation performed, and any validation that remains unavailable.
