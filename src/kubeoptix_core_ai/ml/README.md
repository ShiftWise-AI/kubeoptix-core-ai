# Local AI / statistical layer

> **Purpose:** Document the optional, local statistical-analysis layer used by KubeOptix Core AI.

This guide is part of the [`kubeoptix-core-ai`](../../../README.md) implementation. The layer is secondary to deterministic findings and runs offline on CPU without an external LLM or paid API.

## Table of Contents

- [Overview](#overview)
- [Dependencies and rationale](#dependencies-and-rationale)
- [Execution order](#execution-order)
- [Features](#features-mlfeaturespy)
- [Reproducibility](#reproducibility)
- [Interpretation](#interpretation)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

## Overview

Statistical signals compare structured workload features within the collected namespace. They do not replace deterministic rules or establish that a workload is defective.

## Dependencies and rationale

| Library | Used for | Why |
|---------|----------|-----|
| `statistics` | robust z-score (MAD), IQR, quantiles | standard library; robust to extreme outliers |
| `numpy` | feature matrices | lightweight vector operations |
| `scikit-learn` | Isolation Forest, K-Means, scaler | mature algorithms with reproducible `random_state` |

**Not added** (evaluated and rejected for this phase):

- **pandas** — namespace-scale data is small; lists and NumPy are sufficient.
- **sentence-transformers / FAISS** — features are structured numeric values; semantic similarity on names is not operational proof.
- **TF-IDF over YAML** — no value against resource-based feature vectors.

## Execution order

1. **Statistics** (`ml/statistics.py`) — robust z-score (median/MAD) and IQR per feature.
2. **Comparison** (`ml/comparison.py`) — centroid distance and divergent pairs.
3. **Anomalies** (`ml/anomalies.py`) — multivariate Isolation Forest.
4. **Clustering** (`ml/clustering.py`) — K-Means by resource profile.
5. **Similarity** (`ml/similarity.py`) — cosine similarity between standardized vectors.

## Features (`ml/features.py`)

Each workload becomes a fixed 14-dimensional vector (requests, limits, replicas, probes, scheduling flags, usage/request ratios when PodMetrics exist). See `FEATURE_NAMES` and `FEATURE_DESCRIPTIONS` in the code.

## Reproducibility

- `MLConfig.random_seed` (default `42`, environment variable `KUBEOPTIX_ML_SEED`).
- `KUBEOPTIX_ML_ENABLED=false` or CLI `--no-ml` disables the layer.
- ML findings use IDs `ML-<CATEGORY>-NNN` and MEDIUM/LOW confidence.

## Interpretation

> A statistical outlier is not a defect. Use it as an investigation signal, not as a substitute for deterministic rules such as “missing request” or “usage > limit”.

Finding categories: `MLSTAT`, `MLCOMP`, `MLANOM`, `MLCLUST`, `MLSIM`.

For the API, CLI options, and report confidence model, see the [project README](../../../README.md).

## Contributing

Follow the parent project's [contribution guide](../../../CONTRIBUTING.md) when changing the analysis methods or findings contract.

## Security

Use synthetic or sanitized workload data in tests and examples. Report vulnerabilities privately to project maintainers.

## License

This documentation is distributed under the parent repository's [Apache License 2.0](../../../LICENSE).
