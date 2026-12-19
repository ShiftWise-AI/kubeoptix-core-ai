"""Resolução de cadeia de ownership Pod → controller canônico."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from kubeoptix_core_ai.models.workload import OwnerReference

_POD_ORDINAL = re.compile(r"-[0-9]+\Z")
_REPLICASET_POD_SUFFIX = re.compile(
    r"-(?:[456789bcdf]{6,10}|(?=[a-f0-9]*[0-9])[a-f0-9]{6,10})-[a-z0-9]{5,6}\Z"
)
_GENERATED_POD_SUFFIX = re.compile(r"[a-z0-9]{5}\Z")


@dataclass
class ReplicaSetInfo:
    name: str
    parent_kind: str | None
    parent_name: str | None
    match_labels: dict[str, str] = field(default_factory=dict)
    owner_references: tuple[OwnerReference, ...] = ()


def infer_deployment_from_replicaset_name(rs_name: str) -> str | None:
    """ReplicaSet: <deployment>-<hash> → nome do Deployment."""
    parts = rs_name.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isalnum():
        return parts[0]
    return None


def resolve_workload_from_owner(
    owner_kind: str,
    owner_name: str,
    rs_index: dict[str, ReplicaSetInfo],
) -> tuple[str, str] | None:
    """Resolve (workload_name, workload_kind) a partir de ownerReference."""
    current_kind = owner_kind
    current_name = owner_name
    visited: set[tuple[str, str]] = set()

    while (current_kind, current_name) not in visited:
        visited.add((current_kind, current_name))
        info = rs_index.get(f"{current_kind}/{current_name}") or rs_index.get(current_name)
        if info and info.parent_kind and info.parent_name:
            current_kind = info.parent_kind
            current_name = info.parent_name
            continue
        break

    if current_kind == "ReplicaSet":
        if owner_kind == "ReplicaSet" and owner_name == current_name:
            inferred = infer_deployment_from_replicaset_name(current_name)
            if inferred:
                return inferred, "Deployment"
        return current_name, current_kind

    if current_kind in (
        "Deployment",
        "StatefulSet",
        "DaemonSet",
        "DeploymentConfig",
        "Job",
        "CronJob",
        "ReplicationController",
    ):
        return current_name, current_kind

    if owner_kind == "ReplicaSet":
        inferred = infer_deployment_from_replicaset_name(owner_name)
        if inferred:
            return inferred, "Deployment"
        return owner_name, "ReplicaSet"

    return None


def resolve_owner_chain(
    owner_kind: str,
    owner_name: str,
    controller_index: dict[str, ReplicaSetInfo],
    owner_reference: OwnerReference | None = None,
) -> tuple[OwnerReference, ...]:
    """Resolve a cadeia até o controller canônico, sem loops."""
    chain: list[OwnerReference] = []
    current_kind = owner_kind
    current_name = owner_name
    current_reference = owner_reference or OwnerReference(
        kind=owner_kind,
        name=owner_name,
        controller=True,
    )
    visited: set[tuple[str, str]] = set()

    while current_kind and current_name and (current_kind, current_name) not in visited:
        visited.add((current_kind, current_name))
        info = controller_index.get(f"{current_kind}/{current_name}") or controller_index.get(
            current_name
        )
        chain.append(current_reference)
        if info is None or not info.parent_kind or not info.parent_name:
            break
        parent_reference = next(
            (
                owner
                for owner in info.owner_references
                if owner.kind == info.parent_kind
                and owner.name == info.parent_name
            ),
            None,
        )
        current_reference = parent_reference or OwnerReference(
            kind=info.parent_kind,
            name=info.parent_name,
            controller=True,
        )
        current_kind = info.parent_kind
        current_name = info.parent_name

    return tuple(chain)


def parse_owner_references(metadata: dict) -> tuple[OwnerReference, ...]:
    """Normaliza ownerReferences preservando UID e flags."""
    result: list[OwnerReference] = []
    for owner in metadata.get("ownerReferences") or []:
        if not isinstance(owner, dict):
            continue
        kind = owner.get("kind")
        name = owner.get("name")
        if not kind or not name:
            continue
        result.append(
            OwnerReference(
                api_version=owner.get("apiVersion"),
                kind=str(kind),
                name=str(name),
                uid=str(owner["uid"]) if owner.get("uid") is not None else None,
                controller=owner.get("controller"),
                block_owner_deletion=owner.get("blockOwnerDeletion"),
            )
        )
    return tuple(result)


def workload_name_from_pod(
    pod_name: str, *, job_targets: Mapping[str, str] | None = None,
) -> str:
    """Remove somente sufixos reconhecíveis quando o owner não foi coletado."""
    prefix, _, suffix = pod_name.rpartition("-")
    if job_targets and _GENERATED_POD_SUFFIX.fullmatch(suffix):
        if prefix in job_targets:
            return job_targets[prefix]
        if (index := _POD_ORDINAL.search(prefix)) is not None:
            job_name = prefix[:index.start()]
            if job_name in job_targets:
                return job_targets[job_name]
    if (ordinal := _POD_ORDINAL.search(pod_name)) is not None:
        return pod_name[:ordinal.start()]
    return _REPLICASET_POD_SUFFIX.sub("", pod_name)
