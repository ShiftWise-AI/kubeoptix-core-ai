# Release Notes

## Unreleased

### Added

- Collection completeness, absence states, temporal metadata, freshness,
  confidence, limitations, rule/model versions, and traceable provenance
  for findings in JSON and Markdown reports. (#62)
- HPA status analysis covering current and desired replicas, conditions, CPU
  and memory metrics, behavior policies, and scaling events with explicit
  temporal limitations. (#64)
- Health and availability analysis for readiness, liveness, and startup probes,
  including handlers, paths, ports, timing, thresholds, Event correlation,
  desired/current/ready replicas, Pod readiness, container runtime state, and
  PodDisruptionBudget disruption margins. (#65)
- Workload-to-node scheduling correlation for `nodeSelector`, required node
  affinity, topology spread constraints, tolerations, compatible node pools,
  normalized pool/zone/region/datacenter metadata, per-pod capacity checks,
  Pending risk, and observed concentration by node or datacenter. (#66)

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
- Missing liveness probes no longer imply a generic health failure, and probe
  Events are only correlated to matching workloads and configured probe types.
  Missing PDBs and single-replica workloads now include explicit limitations,
  while PDB/HPA/topology/rollout combinations and service criticality condition
  severity without asserting observed downtime. (#65)
- Scheduling correlation now preserves unknown labels instead of treating them
  as incompatibilities, limits placement findings to observed Pods, does not
  infer a taint without toleration as a Pending cause, and keeps reserved
  capacity requests separate from actual runtime consumption. (#66)
