# KubeOptix Core AI

> **One-line elevator pitch:** Assess collected Kubernetes and OpenShift workload artifacts with deterministic rules and optional offline statistical signals.

[![CI](https://img.shields.io/github/actions/workflow/status/ShiftWise-AI/kubeoptix-core-ai/ci-release.yml?branch=main&style=flat-square)](https://github.com/ShiftWise-AI/kubeoptix-core-ai/actions)
[![Release](https://img.shields.io/github/v/release/ShiftWise-AI/kubeoptix-core-ai?style=flat-square)](https://github.com/ShiftWise-AI/kubeoptix-core-ai/releases)
[![License](https://img.shields.io/github/license/ShiftWise-AI/kubeoptix-core-ai?style=flat-square)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)

**Project status:** Active development.

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Architecture & Ecosystem Role](#architecture--ecosystem-role)
- [Prerequisites](#prerequisites)
- [Quick Start](#quick-start)
- [Configuration](#configuration)
- [Usage & Examples](#usage--examples)
- [Development & Testing](#development--testing)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

## Overview

KubeOptix Core AI is an artifact-based workload assessment component in the ShiftWise AI ecosystem. It reads collected Kubernetes/OpenShift metadata, normalizes workloads and related resources, and produces evidence-linked reports; it does not connect to or change a live cluster during analysis.

The optional machine-learning layer runs locally on CPU without an external LLM, paid API, or network access at runtime. Reports distinguish directly verifiable configuration facts from statistical investigation signals.

## Key Features

- Analyzes collected YAML, PodMetrics, logs, events, and related workload metadata.
- Applies deterministic checks and optionally compares workload profiles with local statistical methods.
- Produces Markdown reports with visualizations, recommendations, limitations, and per-finding confidence.
- Offers a Python CLI and an HTTP API for namespace and report workflows.
- Packages the API for OpenShift deployment with Helm.

## Architecture & Ecosystem Role

Harvester provides the collected artifacts. Core AI assesses those artifacts and makes reports available to the Dashboard through its API.

```mermaid
flowchart LR
    Harvester[KubeOptix Harvester] --> Artifacts[Collected cluster artifacts]
    Artifacts --> CoreAI[KubeOptix Core AI]
    CoreAI --> Rules[Deterministic rules]
    CoreAI --> ML[Optional local statistical analysis]
    Rules --> Report[Markdown report and visualizations]
    ML --> Report
    Report --> Dashboard[KubeOptix Dashboard]
```

### Project Structure

```text
.
├── src/kubeoptix_core_ai/  # CLI, API, analysis, ML, and visualization
├── tests/                 # Automated tests
├── docs/                  # API and technical documentation
├── helm/                 # OpenShift Helm chart
├── pyproject.toml
└── Containerfile
```

## Prerequisites

- Python 3.12+
- CPU only — no GPU, no external LLM, no paid APIs, no network at runtime
- **drawsvg** — SVG-based CPU, memory, QoS, architecture and certificate charts
- **resvg-py** — high-resolution PNG rasterization with a solid white background
- **Pillow** — PNG post-processing and dimension/layout validation
### Optional diagram-generation tools

The report uses `drawsvg` and `resvg-py` for the current namespace, proposed
namespace redistribution, workload, communication, external dependency, and node
placement diagrams. The renderer writes both SVG and PNG, with a white 16:9 canvas
that grows vertically for dense diagrams. Report generation does not require
KubeDiagrams or Graphviz.

## Quick Start

Install the package and development dependencies:

```bash
pip install -e ".[dev]"
```

Prepare a metadata directory using the [Harvester](https://github.com/ShiftWise-AI/kubeoptix-harvester) or another compatible collection process, then inspect the CLI:

```bash
kubeoptix-core-ai --help
```

### Havaster collection contract

The assessment reads workload and evidence artifacts from namespace directories
and node manifests from `worknodes/*.yaml`. Namespace inputs include workloads,
Pods and PodMetrics, metric series, autoscalers, services, endpoints, routes,
ConfigMaps, storage objects, quotas, policies, certificates, quantum evidence,
operator CSVs, events and pod logs. `_collection-metadata/run-*/manifest.json`
is used for source states and provenance; the latest manifest is selected.

The following categories are not consumed by the current assessment and may be
excluded from an evaluation-only collection when no separate product consumer
requires them:

- `_cluster/rbac`, `_cluster/security-context` and `_cluster/network-isolation`
- specialized JSON under namespace `log-sampling`, `capacity`, `storage`,
  `autoscaling`, `network-isolation` and `security-context`
- the `events.events.k8s.io` copy when the canonical `events` representation
  already contains the same event
- duplicate workload, Service, ConfigMap and Route copies under `apps/`
- PackageManifest catalog entries outside packages referenced by installed CSVs
- unconsumed resource directories for controller revisions, ingresses,
  BuildConfigs, Builds, image streams/tags and OpenShift roles/bindings
- manifests and snapshots from runs older than the current run

`pods.metrics.k8s.io` must be retained when present and an unavailable source
must remain `not_available` in the latest manifest. Removing an unavailable
metrics source or a consumed workload path must be detectable as an assessment
change. The reduced-collection integration coverage is in
`tests/test_reduced_collection.py`.

## Configuration

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `KUBEOPTIX_WORKLOADS_BASE` | No | CLI default | Base directory containing namespace metadata |
| `KUBEOPTIX_WORKNODES_PATH` | No | CLI default | Directory containing worker-node YAML |
| `KUBEOPTIX_ML_ENABLED` | No | `true` | Enable the optional statistical layer |
| `KUBEOPTIX_ML_SEED` | No | `42` | Seed stochastic algorithms for reproducibility |
| `KUBEOPTIX_METADATA_DIR` | No | `/app/data/assessment` in container | HTTP API input directory |
| `KUBEOPTIX_OUTPUT_DIR` | No | `/app/data/reports` in container | HTTP API report output directory |
| `KUBEOPTIX_CONFIGURATIONS_PACKAGE_URL` | No | Unset | Base URL for idempotent versioned document package uploads |
| `KUBEOPTIX_API_HOST` | No | `0.0.0.0` in container | HTTP API bind address |
| `KUBEOPTIX_API_PORT` | No | `8000` in container | HTTP API port |

Use `--metadata-dir` or the CLI-specific `--workloads-base` and `--worknodes-path` options when configuring the CLI. The HTTP API uses `KUBEOPTIX_METADATA_DIR` and `KUBEOPTIX_OUTPUT_DIR`. Versioned packages are persisted under `<KUBEOPTIX_OUTPUT_DIR>/.document-packages/<versionId>` for transition downloads and are uploaded component-by-component when `KUBEOPTIX_CONFIGURATIONS_PACKAGE_URL` is configured. Legacy filename-based downloads remain available in compatibility mode.

## Usage & Examples

The CLI reads a metadata directory containing one directory per namespace and a
`worknodes/` directory. A namespace directory may contain workload controllers,
pods, PodMetrics, Services, Endpoints, EndpointSlices, Routes, ConfigMaps,
Secret metadata, PVCs, PVs, StorageClasses, VolumeSnapshots, backup resources,
autoscalers, PDBs, events, pod logs, and OLM resources in the layout produced
by the cluster collection process. Secret values are never retained. Empty,
disabled, unauthorized, failed, and unavailable collection domains remain
distinct; the analyzer does not convert missing evidence into operational
findings or invent runtime data.

```bash
# List available namespaces
kubeoptix-core-ai list-namespaces

# Inspect parsed workloads and worknodes
kubeoptix-core-ai load-workloads --namespace my-namespace-prd
kubeoptix-core-ai load-worknodes

# Ingestion diagnostics (no operational findings)
kubeoptix-core-ai diagnose --namespace my-namespace-prd

# Full analysis (deterministic + local ML)
kubeoptix-core-ai analyze --namespace my-namespace-prd

# Deterministic rules only
kubeoptix-core-ai analyze --namespace my-namespace-prd --no-ml

# Reproducible seed for K-Means and Isolation Forest
kubeoptix-core-ai analyze --namespace my-namespace-prd --ml-seed 42

# JSON output
kubeoptix-core-ai analyze --namespace my-namespace-prd --json

# Markdown assessment report
kubeoptix-core-ai report --namespace my-namespace-prd --output output/

# Batch: all namespaces under a metadata directory
./run.sh /path/to/metadata /path/to/output
```

The `load-workloads`, `load-worknodes`, `diagnose`, and `analyze` commands
support `--json` for machine-readable output. Use `--metadata-dir
/path/to/metadata` to configure a metadata tree in one option, or use
`--workloads-base` and `--worknodes-path` separately. The `run` command requires
`--metadata-dir` and `--output`; `run.sh` is a convenience wrapper for that
command.

The Markdown report includes an executive summary and an action plan. Inventory
tables separate compute from placement, and declared resource profiles list every
matching workload/container pair. Equivalent findings share a card without
mixing warning reasons. The cards reference source IDs; source paths stay in the
companion `*_appendix.md` exactly as collected, including `apps/__no_app__/`.
The limitations table consolidates pod log and external CRD entries; the appendix
retains the individual sources.
Embedded PNGs are referenced in the body and stored as Base64 definitions at the
end of the report.

Namespace request totals sum declared container requests per pod and multiply by
desired replicas. Missing container requests contribute zero and partial
declarations are noted; missing replica counts remain unknown for active workloads.
Completed Jobs and CronJobs without fixed replicas do not contribute to continuous
reservations. The scorecard marks inapplicable batch checks as N/A rather than failures. The capacity
chart uses collected node allocatable values independently of PodMetrics and
flags incomplete node capacity. Requests represent reservations, not actual usage.

### Operational log benchmark

The project includes a deterministic benchmark for operational failure patterns in
pod logs, such as DNS/service lookup errors (`ENOTFOUND`, `fetch failed`), HTTP
5xx responses, and PostgreSQL local `trust` authentication. This is intentional
and local-only; it does not depend on any external LLM or API.

```bash
python3 scripts/benchmark_log_signals.py
```

The benchmark reads the assessment corpus configured for the local development environment (the corpus is not included in this repository) and reports precision, recall, and F1 for the expected operational signals.

The deterministic layer also correlates runtime DNS failures with service names declared in
ConfigMaps and workload env values, such as `ANALYZER_API_URL=http://analyzer-api:8000`,
which helps distinguish a genuine missing backend from a transient startup-order problem.

### Structural report parity benchmark

To compare the generated report with the analyzer reference and verify that the
report keeps the same section flow, architecture block and action plan structure,
run:

```bash
python3 scripts/benchmark_report_structure.py
```

This check is deterministic and local-only: it measures how close the generated
Markdown is to the structural reference without relying on any external LLM or
generative model.

Section 13 uses the same four-column layout for the current namespace and proposed
groups. It shows declared links, marks referenced resources missing from the
snapshot, and excludes platform defaults and unused configuration from the diagrams.
The YAML counts for proposed groups include only collected, linked resources.
The `__no_app__` directory is not an application label: unlabeled workloads are
grouped only through declared service relationships or shared application resources.
Internal Service dependencies are evaluated per workload and exclude its own Service.

Download all Markdown reports in the configured output directory as a ZIP:

```bash
curl -OJ http://localhost:8000/api/reports/download
```

The archive contains top-level `.md` files (case-insensitive); other files and
symbolic links are excluded. Generated reports already embed their images.

The dashboard should download only on HTTP 200. Error responses are JSON:

| HTTP | `detail.code` | Meaning |
|------|---------------|---------|
| 409 | `REPORTS_IN_PROGRESS` | A report is pending or being generated; retry after it finishes. |
| 404 | `NO_REPORTS` | No Markdown reports are available. |

Pending or running reports take precedence over an empty output directory.
Execution tracking is in-memory and applies to the current API instance only;
multiple workers or replicas require shared coordination.

### Analysis pipeline

```text
YAML → parsers → Pydantic models
                    ↓
         ┌──────────┴──────────┐
         ↓                     ↓
  Deterministic analysis   Local ML layer (optional)
  (absolute rules)         (statistical signals)
         └──────────┬──────────┘
                    ↓
              AnalysisReport
                    ↓
         Markdown report + visualizations
```

The deterministic layer handles verifiable facts such as missing requests,
usage above request, and missing probes. The ML layer adds relative comparisons
within the namespace; it **never replaces** simple rules when those are more
reliable.

Availability findings use collected Pod ownership before name-based fallbacks and
do not treat completed Jobs as unavailable services. Probe events are attributed
only to the probe named in the message. HPA events that identify a resource
metrics API failure point to the cluster's metrics provider, not to resource
requests. The action plan checks the condition behind each finding (for example,
PDB disruption headroom), and valid post-quantum certificates receive an
informational note about end-to-end TLS compatibility.

### Statistical analysis techniques

> **Important:** this project does **not** use generative AI or external LLMs.
> All “AI” runs locally on CPU, offline, on structured numeric features extracted
> from ingested YAML and PodMetrics.

The optional ML layer (`src/kubeoptix_core_ai/ml/`) complements deterministic
rules. It is disabled with `--no-ml` or `KUBEOPTIX_ML_ENABLED=false`.

| Technique | Module | Purpose |
|-----------|--------|---------|
| Robust z-score (median/MAD) and IQR | `ml/statistics.py` | Univariate outliers resistant to extremes (Tukey fences) |
| Euclidean distance to centroid | `ml/comparison.py` | Workloads farthest from the namespace profile; divergent pairs |
| Isolation Forest | `ml/anomalies.py` | Multivariate anomalies (unusual feature combinations) |
| K-Means | `ml/clustering.py` | Natural resource-profile groups for right-sizing comparison |
| Cosine similarity | `ml/similarity.py` | Similar numeric profiles for in-namespace benchmarking |
| Temporal forecast | `ml/forecast.py` | Short-horizon CPU, memory, and storage trends with confidence intervals, calibration, drift, and risk guardrails |

**Feature vector:** each workload is encoded as a fixed 14-dimensional vector
(requests, limits, replicas, probes, scheduling flags, usage/request ratios when
PodMetrics exist). See `FEATURE_NAMES` in `ml/features.py`.

**Execution order:** temporal forecast → statistics → comparison → anomalies →
clustering → similarity.

Fleet comparisons are restricted to peers with the same inferred workload role
and environment. Forecasts require `KUBEOPTIX_ML_MIN_SERIES_POINTS` valid
samples (default: 6), publish MAE/MAPE and interval coverage from rolling
backtests, and fall back to deterministic findings when the series is absent,
irregular, or poorly calibrated. `MetricSeries` artifacts from Havaster are
accepted under `resources/metric-series/`; CPU is normalized to millicores and
memory/storage to bytes. PodMetrics can also form a series when multiple
timestamped snapshots are supplied.

Forecast horizon, seasonality, and drift sensitivity are configured with
`KUBEOPTIX_ML_FORECAST_HORIZON_STEPS`,
`KUBEOPTIX_ML_SEASONAL_PERIOD`, and
`KUBEOPTIX_ML_DRIFT_THRESHOLD`. OOM, Pending, rollout, and saturation findings
remain LOW-confidence signals, never elevate deterministic severity, and
recommend only small, reversible actions.

**Explicitly not used** (evaluated and rejected for this use case):

- Text embeddings and semantic similarity over YAML
- TF-IDF on manifest text
- pandas (namespace-scale data fits lists/NumPy)
- External model APIs or cloud inference

ML findings use IDs `ML-<CATEGORY>-NNN`, including categories `MLSTAT`,
`MLCOMP`, `MLANOM`, `MLCLUST`, `MLSIM`, `MLFLEET`, `MLFORECAST`, `MLDRIFT`,
and `MLRISK`. They are tagged with the standard limitation: *statistical
outlier or forecast ≠ confirmed operational defect*.

The report's ML insights figure lists resource-profile clusters and highlights
Isolation Forest anomalies with their scores. When fleet findings are present,
it also shows each flagged metric on a linear scale with a P10–P90 band, a P50
marker, and the workload's value, including values outside the percentile band.

Further detail: [`src/kubeoptix_core_ai/ml/README.md`](src/kubeoptix_core_ai/ml/README.md).

### Report confidence model

Every finding in the assessment report carries a **confidence** grade. The report
as a whole is designed so readers can separate **evidence**, **analysis**,
**recommendation**, and **limitations** — and judge how much to trust each item.

### Per-finding confidence

| Level | Meaning | Typical source |
|-------|---------|----------------|
| **HIGH** | Direct evidence in ingested artifacts (Deployment YAML, Pod status, PodMetrics snapshot) | Deterministic rules: missing probes, request/limit values, usage vs request in a single metrics snapshot |
| **MEDIUM** | Supported inference with partial or contextual data | Scheduling heuristics, inventory checks, ML statistics/comparison/anomaly signals |
| **LOW** | Hypothesis with limited evidence | Some clustering outliers, sparse namespace comparisons |

Deterministic findings (`RES-<CATEGORY>-NNN`) usually score **HIGH** when the
checked field is present in collected YAML or metrics. ML findings (`ML-*`) are
capped at **MEDIUM** or **LOW** and use lower severities (INFO/LOW) by design.

### What the report guarantees

- **Traceability:** findings link to source files and field paths when available.
- **No invented data:** missing metrics, events, or secret content are stated
  explicitly in the limitations section rather than inferred.
- **Terminology discipline:** configured *request/limit* is never labeled as
  measured *usage*; PodMetrics usage is labeled as a point-in-time snapshot.
- **Actionable vs exploratory:** recommendations in §19 link back to detailed
  findings; ML signals in §16 are indexed as investigation hints, not confirmed
  defects.

### Overall trust boundaries

The produced report is **high confidence for configuration facts** present in
the dump and **moderate confidence for sizing and optimization advice** based
on a single PodMetrics snapshot. Time-series forecasts are published only when
the configured sample minimum is met and include quality, confidence interval,
and drift evidence. Validation with 7–30 days of metrics before production
changes remains recommended when runtime data exists.

Disable the ML layer (`--no-ml`) for a **fully rule-based report** with the
highest per-item confidence — at the cost of missing relative/statistical signals
within the namespace.

### HTTP API

The API provides interactive OpenAPI documentation at `/docs` and `/redoc`
when running `python api.py`.

Start the API locally with:

```bash
KUBEOPTIX_METADATA_DIR=/path/to/metadata \
KUBEOPTIX_OUTPUT_DIR=/path/to/output \
python api.py
```

The container exposes port `8000`; `KUBEOPTIX_API_HOST` and
`KUBEOPTIX_API_PORT` control the bind address and port. For OpenShift, use
`run-ocp.sh` to generate reports from the configured data directories. The
application runs without an external LLM, cloud inference service, or network
access at runtime.

### Agent specification

Methodology and report format:
[`kubeoptix-core-ai-agent-spec/`](kubeoptix-core-ai-agent-spec/).

## Development & Testing

Install development dependencies and run the test suite:

```bash
pip install -e ".[dev]"
python -m pytest
```

The project also provides deterministic local benchmark scripts:

```bash
python3 scripts/benchmark_log_signals.py
python3 scripts/benchmark_report_structure.py
```

## Contributing

Contributions are welcome. Read the repository's [CONTRIBUTING.md](CONTRIBUTING.md) before submitting a pull request.

## Security

Do not include credentials or sensitive cluster data in issues, pull requests, or assessment fixtures. Do not report vulnerabilities through public issues; contact project maintainers through a private channel.

## License

Licensed under the [Apache License 2.0](LICENSE).
