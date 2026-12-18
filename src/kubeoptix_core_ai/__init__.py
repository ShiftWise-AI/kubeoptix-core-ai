"""KubeOptix Core AI — local OpenShift workload analysis agent."""

from __future__ import annotations

import os
from importlib import metadata

PACKAGE_NAME = "kubeoptix-core-ai"
DEVELOPMENT_VERSION = "0.0.0-dev"


def resolve_version() -> str:
    configured = os.getenv("KUBEOPTIX_VERSION", "").strip()
    if configured:
        return configured
    try:
        return metadata.version(PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        return DEVELOPMENT_VERSION


def resolve_build_revision() -> str | None:
    revision = os.getenv("KUBEOPTIX_BUILD_REVISION", "").strip()
    return revision or None


__version__ = resolve_version()
__build_revision__ = resolve_build_revision()
