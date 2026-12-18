# Contributing

This repository is one component of the KubeOptix platform. Use the same branch flow in each component repository.

## Branch strategy

- `develop` is the integration branch for normal work.
- `main` is the production/release branch and accepts this repository's `develop` or `fix/*`.
- Create evolution issues as `feature/issue-N` and bug issues as `fix/issue-N` from `develop`.
- There is no `stage` branch in the pipeline.

GitHub records commit ancestry, not the branch a contributor selected when creating a branch. The workflow checks PR names and destinations; creating a branch from the required base remains a contributor responsibility.

## Feature flow

```text
feature/* or fix/* -> develop -> main
fix/* -> main
```

PRs run Python tests, workflow lint, Trivy source scans, and a non-root validation image build and scan. Scan failures block `ci-required`. On `main`, the redundant validation-image build is skipped, but the exact release image is still built and scanned.

## Pull requests and protections

- Use the required source and target branches above and describe the change, impact, and validation performed.
- Run the checks documented by the component README before requesting a merge.
- The `Validate Branch Flow / check-flow` workflow rejects invalid PR destinations.
- Protect `main` and `develop`, requiring PRs and the `check-flow` and `ci-required` checks, blocking direct updates and deletion, and preventing administrator bypass. The workflow alone does not enforce repository protection.
- `pedroarraes` reviews and merges PRs manually on either branch, including his own, after the required checks pass and the branch is up to date. No separate PR or publication environment approval is required.

## Release process

1. Merge the Operator shared updater into `develop` **before** enabling the service changes.
2. A valid merge to `main` reserves or resumes a patch version, tests the exact versioned source, and publishes the scanned immutable image to Quay.
3. Only the current, highest release updates `latest` and calls the shared updater, which groups service pins in `feature/components` → Operator `develop` without losing other updates or force-pushing.
4. Review and merge that PR into Operator `develop` manually after its mandatory checks, then promote `develop` to `main` with a separate manual PR. The bot does not approve or merge either PR or close existing update PRs. Cluster delivery is separate and may follow the automatic OLM subscription.
5. Resume a failed release with `workflow_dispatch` and the original full merge SHA. Do not move or delete reserved tags.

## Commands

Start a feature from the current `develop`:

```bash
git fetch origin
git switch develop
git pull --ff-only origin develop
git switch -c feature/issue-N
git push --set-upstream origin feature/issue-N
```

Open the PRs in the flow above; do not push commits directly to `main` or `develop`.

## Version and image provenance

`pyproject.toml` is the package version source. The release job reserves a
patch version in a detached tagged commit, installs that exact package version,
and passes the same value to the container as `KUBEOPTIX_VERSION`. Runtime
version reporting, including the Python package, CLI, API, and
`org.opencontainers.image.version`, therefore resolves from the same release
value.

Local and branch images default to `0.0.0-dev`. Pass the source commit
separately as `--build-arg KUBEOPTIX_BUILD_REVISION="$(git rev-parse HEAD)"`;
the revision is retained in `org.opencontainers.image.revision` and reported by
`GET /health` as `build_revision`. The immutable registry digest remains
separate from the version and is carried into Operator updates.
