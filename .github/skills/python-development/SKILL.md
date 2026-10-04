# Python Development Skill

Use when implementing or refactoring Python in `fetch_engine`.

## Procedure

1. Inspect the target module and its package `__init__.py`.
2. Define typed inputs and outputs before implementing behavior.
3. Keep functions focused and public APIs documented.
4. Use `pathlib` for filesystem paths and avoid global mutable state.
5. Validate inputs explicitly and propagate actionable errors.
6. Reuse standard-library functionality before adding a dependency.
7. Add focused tests when a test setup exists or behavior can be tested
   independently.
8. Review imports, public names, and compatibility before finishing.

The project currently declares no runtime dependencies and no lint, type-check,
test, or run scripts. Do not assume a tool is available; update
`pyproject.toml` when intentionally introducing one.
