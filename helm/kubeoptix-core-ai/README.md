# KubeOptix Core AI Helm Chart

> **Elevator pitch:** Deploy the KubeOptix Core AI assessment API to OpenShift as a single-instance StatefulSet.

[![CI](https://img.shields.io/github/actions/workflow/status/ShiftWise-AI/kubeoptix-core-ai/ci-release.yml?branch=main&style=flat-square)](https://github.com/ShiftWise-AI/kubeoptix-core-ai/actions)
[![License](https://img.shields.io/github/license/ShiftWise-AI/kubeoptix-core-ai?style=flat-square)](../../LICENSE)

**Project status:** Active development.

This chart is part of the [`kubeoptix-core-ai`](../../README.md) component. It does not expose a Route or Ingress; the API Service is cluster-internal.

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

The chart installs the Core AI API and optionally creates OpenShift build resources.

## Key Features

- Installs the API as a single-instance `StatefulSet`.
- Creates an internal `ClusterIP` API Service.
- Supports OpenShift `BuildConfig`/`ImageStream` builds or a prebuilt image.
- Mounts the existing `harvester-app-data` PVC at `/app/data`.

## Architecture & Ecosystem Role

| Resource | Configuration |
|----------|---------------|
| Workload | `StatefulSet`; replicas controlled by `scalePolicy.maxReplicas` |
| API service | `ClusterIP` (`service.api`) |
| External exposure | None (no Route/Ingress) |
| Persistence | Existing PVC `harvester-app-data` mounted at `/app/data` |
| Build | `BuildConfig` + `ImageStream` when `build.enabled=true` |

## Prerequisites

1. OpenShift 4.x with the default `restricted` SCC.
2. PVC `harvester-app-data` already exists in the target namespace.
3. Git secret for the BuildConfig (never keep this in `values.example.yaml`):

```bash
oc create secret generic github-auth   --from-literal=username=<user>   --from-literal=password=<token>   --type=kubernetes.io/basic-auth   -n shiftwise-ai
```

## Quick Start

```bash
cp ./helm/kubeoptix-core-ai/values.example.yaml ./my-values.yaml
# adjust build.git.uri, build.git.ref, image.repository, and namespace.name

helm lint ./helm/kubeoptix-core-ai -f ./my-values.yaml
helm template kubeoptix-core-ai ./helm/kubeoptix-core-ai -f ./my-values.yaml

./install.sh -f ./my-values.yaml
```

`install.sh` always installs into the `shiftwise-ai` namespace and triggers `oc start-build` when the chart creates a BuildConfig. After installation, the script also performs cleanup of orphaned resources from the same release (for example, ConfigMaps, Secrets, certificates, and routes that are no longer part of the current manifest). A successful installation also removes completed builds (`status=Complete`) from the BuildConfig of the release.

To disable orphan cleanup for a specific run, use `-x`:

```bash
./install.sh -f ./my-values.yaml -x
```

### OpenShift image build

The project uses a **Containerfile** (UBI 10). With `build.enabled=true`, the chart creates `BuildConfig` + `ImageStream`, and `install.sh` runs the build automatically:

```bash
./install.sh -f ./my-values.yaml
```

Installation runs in two phases. First, `helm template` with `buildOnly=true` renders only build resources (and the namespace when requested), without the StatefulSet or Services, and applies them with `oc apply`. This preserves existing workloads during a rebuild. The build resources include Helm ownership annotations so the final release can adopt them. After `oc start-build --wait`, the script confirms that the BuildConfig output `ImageStreamTag` is available. Only then does Helm with `buildOnly=false` deploy the StatefulSet and Services and validate readiness. Build failures or a missing output image stop installation before workload deployment. With `build.enabled=false`, no build is triggered and the configured prebuilt image is used.

`buildOnly` defaults to false when omitted, preserving direct Helm installations. When `image.useBuildOutput=true`, the pod template also watches the `ImageStreamTag`, so later successful builds trigger a rollout automatically.

When Helm supports `--force-conflicts`, the installer uses it in the final upgrade
to take ownership of chart fields previously managed by `oc apply` (for example,
BuildConfig `.spec.triggers`). This resolves Helm 4 server-side apply conflicts
without deleting or replacing the BuildConfig. Older Helm versions that do not
provide this flag keep their existing upgrade behavior.

Manual rebuild:

```bash
oc start-build kubeoptix-core-ai --wait -n shiftwise-ai
oc rollout restart statefulset/kubeoptix-core-ai -n shiftwise-ai
```

## Configuration

### Environment variables (`podEnv`)

| Variable | Default value |
|----------|---------------|
| `TZ` | `America/Sao_Paulo` |
| `LOG_LEVEL` | `INFO` |
| `PORT` | `8000` |
| `HOME` | `/tmp` |
| `KUBECONFIG` | `/tmp/.kube/config` |
| `KUBEOPTIX_METADATA_DIR` | `/app/data/assessment` |
| `KUBEOPTIX_OUTPUT_DIR` | `/app/data/reports` |

The container uses the image `CMD` (`python api.py`).

## Usage & Examples

### Analysis API

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/analysis` | Analyzes one or more namespaces and writes reports to `KUBEOPTIX_OUTPUT_DIR` |

Example:

```bash
oc exec -n shiftwise-ai statefulset/kubeoptix-core-ai --   curl -sS -X POST "http://127.0.0.1:8000/analysis"   -H "Content-Type: application/json"   -d '{"namespaces": ["example-ns-prd"]}'
```

### Health checks

| Probe | Endpoint |
|-------|----------|
| `startupProbe` | `GET /health/live` |
| `livenessProbe` | `GET /health/live` |
| `readinessProbe` | `GET /health/ready` |

### Single-instance deployment

This application **does not support multiple replicas**. Keep `scalePolicy.maxReplicas: 1` and do not create HPA, KEDA, or any autoscaling configuration.

## Development & Testing

The Quick Start's `helm lint` and `helm template` commands validate chart syntax and render the deployment manifests. Run them with the same values file intended for installation.

## Contributing

Follow the parent repository's [contribution guide](../../CONTRIBUTING.md) when changing the chart and validate any values/template edits with Helm.

## Security

- Compatible with OpenShift `restricted` SCC (do not force `runAsUser` or `fsGroup` in the chart values).
- `readOnlyRootFilesystem` is not enforced in the chart (PVC and `/tmp` require write access).
- `automountServiceAccountToken: false` (no cluster API access).

Do not commit Git tokens or runtime credentials in values files. The chart's service account does not need the Kubernetes API token. Contact project maintainers through a private channel to report vulnerabilities; do not disclose them in public issues.

## License

This chart is distributed under the parent repository's [Apache License 2.0](../../LICENSE).
