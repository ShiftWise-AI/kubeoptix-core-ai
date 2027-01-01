# Release Notes

## Unreleased

### Added

- Added a chart QA suite covering batch PNG isolation and SHA-256 uniqueness,
  namespace-without-workload suppression, SVG sizing geometry, MLFLEET text
  collision checks, pure-Markdown HTML rejection, i18n catalog parity across
  `pt-BR`, `en-US`, `es-ES`, and `it-IT`, and exact 1:1 Markdown figure
  reference/definition parity. (#141)
- Added localized editorial captions and descriptive alt text to every report
  figure, including capacity, QoS, certificates, and proposed namespace
  architectures. Figure references and Base64 definitions remain limited to
  images used by the current report across all four supported locales. (#140)
- Added localized Section 14 subsections and an editorial caption for ML
  insights. The chart now identifies K-Means groups and singleton profiles,
  lists evaluated features, explains fleet percentile symbols, and prevents
  overlapping percentile labels. Available in `pt-BR`, `en-US`, `es-ES`,
  and `it-IT`. (#139)
- Documented the Havaster evaluation collection contract and added integration
  coverage for a reduced collection fixture. Findings, evidence, provenance,
  manifest selection, and explicit `pods.metrics.k8s.io` absence remain
  equivalent to the reference collection. Removing consumed paths is now
  detectable. (#118)
- Added an introductory reading guide, an evidence-based glossary, and a
  localized disclaimer snapshot before the first numbered section of Markdown
  reports. The guide distinguishes observed, derived, inferred, and missing
  evidence, explains severity and confidence, and directs users to validate
  findings and recommendations before action. Available in `pt-BR`, `en-US`,
  `es-ES`, and `it-IT`. (#117)
- Executive certificate dashboard summarizing certificate inventory, post-quantum
  algorithm classification, quantum-readiness status, and expiration windows.
  Dashboard labels are localized across the supported report locales.
- Separate Markdown report and appendix packaged together in a ZIP, with CLI
  and API generation returning the package path. (#101)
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
- Storage evidence for PVC/PV binding and phase, requested and effective
  capacity, access modes, StorageClass, CSI drivers, topology, VolumeSnapshots,
  and backup resources. Event and collection metadata now preserve per-domain
  collection state and explicit temporal limitations. (#67)
- Route, Service, workload, and dependency correlation with Endpoints and
  EndpointSlice support, TLS termination and router admission state, and
  evidence-backed dependency statuses: matched, unmatched, ambiguous, or stale.
  Workload references now distinguish ConfigMap, Secret, image pull, environment,
  projected volume, and PVC usage without retaining Secret values. (#68)
- Effective static security analysis for RBAC, OpenShift SCC, and NetworkPolicy,
  including authorization and policy chains, wildcard and sensitive RBAC
  permissions, cluster-wide bindings, observed SCC assignment, container and
  host security controls, default-deny isolation, Pod and namespace selectors,
  IP blocks, ports, protocols, and explicit coverage limitations. Sensitive
  Secret data is never retained. (#69)
- Explainable predictive ML for CPU, memory, and storage time series with
  configurable minimum sample counts, calibrated confidence intervals, quality
  metrics, drift detection, role and environment-aware fleet baselines, and
  reversible low-confidence risks for OOM, Pending, rollout, and saturation.
  Insufficient or low-quality series fall back to deterministic analysis. (#71)
- Namespace ResourceQuota saturation from effective used/hard status,
  LimitRange admission defaults and constraints, Secret metadata and references,
  ExternalSecret synchronization state, ServiceAccount image pull references,
  and PVC/PV/VolumeAttachment correlation with CSI topology checks, backup and
  snapshot limitations. Secret values and provider messages are not retained.
  (#70)
- Structured assessment Markdown with 17 analytical sections and centralized
  source/evidence appendices, explicit collection states, snapshot distinctions,
  prioritized findings, localized content in `pt-BR`, `en-US`, `es-ES`, and
  `it-IT`, and Pandoc-compatible navigation. Source paths and sensitive values
  remain outside the report body. (#72)

### Fixed

- Downloaded report ZIP archives now exclude standalone PNG assets and
  preserve Markdown report and appendix files without redundant image copies.
  (#151)
- Refined workload sizing and quota chart legends and geometry, corrected ML
  panel alignment and percentile-label collision handling, and localized the
  Section 14 heading and validation callout across all supported locales. (#142)
- Aligned Section 5 workload sizing charts with shared CPU and memory rows,
  exact bar origins, right-aligned workload labels, and localized BestEffort
  badges. Aligned ResourceQuota bars and resource labels, added localized
  severity legends, and marked the 80% alert threshold. (#138)
- Isolated report image references by namespace and locale during batch
  generation, suppressed inapplicable charts with localized notes, and limited
  embedded PNG definitions to referenced figures. Workload sizing charts now
  retain their data rows within the PNG canvas. Existing output names can still
  collide for namespace pairs such as `x` and `ml-x`. (#137)
- Added pure-Markdown guide questions and calculated summaries for the findings,
  architecture, workload scorecard and sizing, quota saturation, network
  exposure, and event-chain figures. Summaries use observed report data and are
  localized across `pt-BR`, `en-US`, `es-ES`, and `it-IT`. (#132)
- Added a dedicated Section 14.1 ML insights subsection for the
  `[fig-ml-insights]` chart, with localized guide questions, dynamic summaries
  for active `MLFLEET`, `MLANOM`, `MLCLUST`, and `MLSIM` models, internal links
  to `ML-*` cards, and explicit statistical scope for available or missing
  `PodMetrics`. Markdown rendering remains pure across `pt-BR`, `en-US`,
  `es-ES`, and `it-IT`. (#131)
- Aligned namespace CPU and memory request totals across reports, capacity
  charts, and findings for multi-container workloads with partial requests.
  Capacity charts now render when node allocatable data is available, even
  without PodMetrics. Action plans provide localized recommendations and
  identify affected resources from findings and associated evidence. (#130)
- Corrected Markdown report localization and grouping for `pt-BR`, `en-US`,
  `es-ES`, and `it-IT`. Severity summaries no longer duplicate English
  constants, certificate findings are translated, grouped informative findings
  do not repeat occurrence suffixes, internal `__no_app__` labels are replaced
  in presentation, singular/plural forms are preserved, and the probe legend
  is rendered only with tables that contain a Probes column. (#129)
- Fixed missing workload CPU and memory limits being presented as zero values.
  Aggregated reports, workload tables, and request/limit charts now distinguish
  absent limits from explicitly declared zero limits and from partially
  available container limits. (#127)
- Excluded internal collection directories, including `_cluster`,
  `_collection-metadata`, and `worknodes`, from namespace discovery and
  report generation. Unexpected root directories now preserve explicit
  namespace validation errors instead of being processed as namespaces.
  (#123)
- Corrected namespace CPU and memory request percentages against allocatable
  pool capacity. Unknown desired replicas and incomplete workload data are
  reported as unavailable instead of 0.00%; explicit zero requests remain
  valid known-zero values. Finding evidence and report charts preserve
  resource-specific coverage and limitations. (#122)
- Validated the Harvester assessment contract and aligned Core AI ingestion
  with quantum metadata schema v4. TLS observations now preserve `verified`,
  `unverified`, and `failed` states, and quantum evidence snapshots are selected
  through the latest collection manifest's artifact index instead of unrelated
  run directories or file timestamps. (#121)
- Aligned Section 14 finding analysis with the specific rule subtype and
  collected evidence for probes, NetworkPolicies, RBAC references, and Secret
  references. Probe configuration and runtime failures, permissive
  NetworkPolicies, and unresolved snapshot references now have distinct
  narratives in `pt-BR`, `en-US`, `es-ES`, and `it-IT`. (#114)
- Executive summaries now preserve findings across different severities even
  when they share the same semantic analysis text. (#114)
- Refined report PNG visualizations and consolidated chart renderers, including
  findings Pareto, workload maturity and sizing, quota saturation, network
  exposure, event chains, and ML insights. The ML figure now presents resource
  profile clusters, scored anomalies, and fleet metric distributions.
- Updated namespace architecture diagrams to show service type and ports,
  route host and TLS details, workload replicas and containers, configuration
  and storage references, and internal workload calls with clearer layouts.
- Finalized editorial rendering for Markdown reports across all supported
  locales: finding cards now use consistent compact tables, group findings only
  by matching rule, severity, and subtype, and keep source paths in the
  appendix. Executive counts, resource profiles, dependency and Secret tables,
  per-container Pod logs, TLS diagnostics, and collection limitations now use
  accurate, deduplicated, localized summaries.
- Corrected editorial PNG geometry and dynamic layouts, including ellipsized
  and wrapped labels, explicit SVG text positioning, real assessment data,
  conditional BestEffort sizing, warning-event causal chains, compact ML
  panels, and unmatched architecture dependencies. Markdown reports now group
  repeated findings, compact probe and TLS tables, deduplicate dependencies,
  cap limitations summaries, and avoid CPU optimization recommendations when
  no requests or runtime metrics exist. (#109)
- Refined assessment Markdown structure and report density across 17 analytical
  sections, including strict Markdown syntax, findings and container-profile
  consolidation, compact operator and TLS tables, localized conditional
  resource conclusions, and Base64 PNG references at the end of reports.
  Added the findings Pareto, workload scorecard, sizing, quota, network,
  event-chain, and ML-insights PNG renderers. (#106)
- Report packages now include external PNG assets when Markdown images are not
  embedded, PDF exports include the separate appendix, standalone ZIP downloads
  include both Markdown files, and deleting a report removes its companion
  Markdown, appendix, assets, and package. (#101)
- Moved the “Completeness and freshness” collection-quality item from the main
  report body to Appendix C while preserving its content and formatting. (#99)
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
- Missing PV evidence no longer invalidates a collected PVC. Empty or disabled
  log collection no longer produces operational findings, failed log reads
  remain distinct, and Events are aggregated by reason/resource with
  OOM, probe, HPA, volume, and scheduling correlations. Invalid or incomplete
  Event windows now reduce confidence and retain a snapshot limitation. (#67)
- A Route configured with `insecureEdgeTerminationPolicy: Allow` no longer proves
  that HTTP is effectively reachable, and selectorless Services are classified
  as External or Custom rather than silently matched to workloads. Route target
  ports match only exposed Service ports, and EndpointSlices require the explicit
  `kubernetes.io/service-name` label. Secret contents are excluded from
  findings, reports, logs, normalized models, and YAML parse errors. Every
  generated dependency edge retains field-level evidence and source files. (#68)
- ConfigMaps are no longer reported as unreferenced when no workloads were
  available for reference analysis. Reports retain the collected ConfigMap
  inventory and record the assessment limitation, while preserving orphan
  detection when workloads are available. (#91)
- Pool capacity ratio findings are no longer emitted for namespaces without
  analyzed workloads. CPU, memory, and percentage calculations remain
  unchanged when workload data is available. (#92)
