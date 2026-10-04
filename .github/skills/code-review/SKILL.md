# Code Review Skill

Use for a focused review of a proposed change.

## Procedure

1. Read the diff and surrounding implementation, then compare it with the
   repository's actual package boundaries.
2. Check correctness, input validation, error handling, API compatibility, and
   dependency changes.
3. Check security properties relevant to code that actually exists, especially
   secret handling, unsafe input construction, and accidental data disclosure.
4. For future integrations, verify that network, persistence, spatial, or
   model assumptions are explicit rather than inferred from filenames.
5. Check tests and validation evidence; distinguish missing coverage from a
   confirmed defect.
6. Report findings in severity order with file, line, impact, confidence, and a
   concrete remediation. Report no findings only after checking the complete
   diff.

Do not report hypothetical provider or database violations as current findings
when the repository contains no such implementation.
