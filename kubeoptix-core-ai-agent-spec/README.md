# OpenShift Workload Analysis Agent Specification

> **Purpose:** Define the evidence-first methodology and report contract for KubeOptix Core AI development.

This specification belongs to the [`kubeoptix-core-ai`](../README.md) project. It guides contributors working on the artifact-based Kubernetes/OpenShift analyzer; it is not a separate runtime or installation package.

## Table of Contents

- [Overview](#overview)
- [Contents](#contents)
- [How to use in Cursor](#how-to-use-in-cursor)
- [Implementation workflow](#implementation-workflow)
- [Core principle](#core-principle)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

## Overview

Use this specification to keep analysis behavior traceable to collected evidence and to maintain a consistent Markdown report format.

## Contents

- `.cursor/rules/workload-agent.mdc` — permanent rules for Cursor.
- `docs/methodology.md` — analysis methodology.
- `docs/report-format.md` — Markdown report standard.

## How to use in Cursor

Open the project in Cursor and allow the rules in `.cursor/rules` to load.

## Implementation workflow

Before implementation, ask the coding agent to:

1. inspect the real workload files;
2. inspect the worknode files;
3. inspect the reference report;
4. identify the actual formats;
5. propose the architecture;
6. only then start the implementation.

For example:

> Read the project rules and inspect the configured data sources. Do not implement anything yet. Inspect the real files, identify their formats and fields, analyze the reference report, and propose an architecture for the agent. Do not make assumptions about the data unless they are confirmed by the files.

## Core principle

The solution should prioritize:

**Reliability → Traceability → Accuracy → Quality → AI**

AI should complement the analysis, not replace evidence.

## Contributing

Follow the parent project's [contribution guide](../CONTRIBUTING.md) when changing this specification or its report contract.

## Security

Do not add real credentials, private keys, or sensitive cluster artifacts to examples. Report vulnerabilities privately to project maintainers.

## License

This specification is distributed under the parent repository's [Apache License 2.0](../LICENSE).
