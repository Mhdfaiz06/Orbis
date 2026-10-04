# Data Pipeline Skill

Use only when an ingestion or transformation feature is explicitly added to
`fetch_engine`. The current repository has no implemented pipeline.

## Procedure

1. Identify the source format, trust boundary, and required output contract.
2. Keep acquisition, normalization, validation, deduplication, enrichment, and
   persistence as separate steps.
3. Preserve source provenance and make invalid or incomplete records visible.
4. Define coordinate reference systems and coordinate ordering before geographic
   work.
5. Make retries, rate limits, timeouts, and partial-failure behavior explicit
   for every external source.
6. Keep provider-specific fields out of generic normalized data unless required.
7. Use deterministic fixtures; do not test against live APIs or downloaded
   rasters.
8. Verify representative records at each boundary and report data-loss risks.

Do not infer a provider, database, raster library, deduplication threshold, or
geographic region from placeholder filenames. Specify and implement those
decisions together.
