# Release Notes

## Unreleased

### Added

- Collection completeness, absence states, temporal metadata, freshness,
  confidence, limitations, rule/model versions, and traceable provenance
  for findings in JSON and Markdown reports. (#62)
- HPA status analysis covering current and desired replicas, conditions, CPU
  and memory metrics, behavior policies, and scaling events with explicit
  temporal limitations. (#64)

### Fixed

- Missing or incomplete data is no longer converted into negative findings
  without supporting evidence. Reports now expose evidence states and
  Havaster collection limitations explicitly. (#62)
- Workload normalization and deduplication, including complete owner chains,
  intermediate controllers, kind-specific status, conflict resolution between
  `apps/` and `resources/`, checksums, and provenance. (#63)
- CPU and memory requests, limits, and runtime usage remain distinct in
  findings and comparisons. Point-in-time usage is reported with limited
  severity and confidence, while OOM findings require runtime evidence.
  HPA findings no longer infer active scaling or thrashing without sufficient
  status history. (#64)
