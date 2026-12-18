# Release Notes

## Unreleased

### Added

- Collection completeness, absence states, temporal metadata, freshness,
  confidence, limitations, rule/model versions, and traceable provenance
  for findings in JSON and Markdown reports. (#62)

### Fixed

- Missing or incomplete data is no longer converted into negative findings
  without supporting evidence. Reports now expose evidence states and
  Havaster collection limitations explicitly. (#62)
- Workload normalization and deduplication, including complete owner chains,
  intermediate controllers, kind-specific status, conflict resolution between
  `apps/` and `resources/`, checksums, and provenance. (#63)
