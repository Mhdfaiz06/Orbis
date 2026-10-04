# Testing Skill

Use when adding behavior or introducing a test harness.

## Procedure

1. Inspect the change and identify deterministic unit-level behavior first.
2. Check whether the repository already has a test framework and configured
   command; currently it does not.
3. Test normal cases, invalid inputs, and important boundary conditions.
4. Isolate external services, filesystem data, clocks, and randomness behind
   interfaces or fixtures.
5. Keep tests independent, repeatable, and free of live network calls.
6. Run only commands actually configured in the repository.
7. Report the exact command and result; if no test command exists, state that
   clearly rather than inventing one.

When spatial or pipeline behavior is eventually implemented, add fixtures that
verify coordinate order, reference systems, provenance, and failure handling.
