# Architecture Skill

Use when adding modules, defining boundaries, or changing the shape of
`fetch_engine`.

## Procedure

1. Read the target module, package initializers, `README.md`, and
   `pyproject.toml`.
2. Search for callers and tests before changing a public interface.
3. Record what is implemented versus what is only a placeholder.
4. Place new behavior in the narrowest existing package boundary.
5. If a new stage is needed, define its input/output contract before coding.
6. Review dependency direction and remove accidental cross-layer coupling.
7. Validate the design against the requested behavior and describe trade-offs.

Do not assume that the current skeleton already has a database, provider
integrations, spatial processing, or an AI pipeline. Introduce those only as
explicitly requested features.
