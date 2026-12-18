"""Parser de Pods (v1)."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.normalize.ownership import (
    infer_deployment_from_replicaset_name,
    parse_owner_references,
    resolve_workload_from_owner,
)
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.models.workload import ContainerRuntimeStatus, PodPlacement
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _owner_workload_name(document: dict) -> str | None:
    owners = document.get("metadata", {}).get("ownerReferences") or []
    for owner in owners:
        if not isinstance(owner, dict):
            continue
        if not owner.get("controller", True):
            continue
        kind = str(owner.get("kind", ""))
        name = str(owner.get("name", ""))
        if not kind or not name:
            continue
        resolved = resolve_workload_from_owner(kind, name, {})
        if resolved:
            return resolved[0]
        if kind == "ReplicaSet":
            inferred = infer_deployment_from_replicaset_name(name)
            return inferred or name
        return name
    return None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _state_values(state: object) -> tuple[str | None, str | None]:
    if not isinstance(state, dict) or not state:
        return None, None
    state_name, details = next(iter(state.items()))
    reason = details.get("reason") if isinstance(details, dict) else None
    return str(state_name), str(reason) if reason is not None else None


def _container_statuses(status: dict) -> tuple[ContainerRuntimeStatus, ...]:
    result: list[ContainerRuntimeStatus] = []
    statuses = list(status.get("initContainerStatuses") or [])
    statuses.extend(status.get("containerStatuses") or [])
    for container_status in statuses:
        if not isinstance(container_status, dict):
            continue
        current_state, current_reason = _state_values(container_status.get("state"))
        last_state, last_reason = _state_values(container_status.get("lastState"))
        terminated = (container_status.get("lastState") or {}).get("terminated") or {}
        result.append(
            ContainerRuntimeStatus(
                name=str(container_status.get("name") or "unknown"),
                restart_count=_optional_int(container_status.get("restartCount")),
                current_state=current_state,
                current_reason=current_reason,
                last_state=last_state,
                last_reason=last_reason,
                last_exit_code=_optional_int(terminated.get("exitCode")),
            )
        )
    return tuple(result)


def _pod_ready(status: dict) -> bool | None:
    for condition in status.get("conditions") or []:
        if not isinstance(condition, dict) or condition.get("type") != "Ready":
            continue
        value = str(condition.get("status", "")).lower()
        if value == "true":
            return True
        if value == "false":
            return False
        return None
    return None


def parse_pod(file_path: Path) -> PodPlacement:
    """Interpreta um arquivo YAML de Pod."""
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "Pod":
        raise ParseError(f"kind esperado 'Pod', encontrado {kind!r}", file_path=file_path)

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}

    namespace = str(metadata.get("namespace", ""))
    pod_name = str(metadata.get("name", file_path.stem))
    node_name = spec.get("nodeName")
    if node_name is not None:
        node_name = str(node_name)

    qos_class = status.get("qosClass")
    if qos_class is not None:
        qos_class = str(qos_class)
    phase = status.get("phase")
    if phase is not None:
        phase = str(phase)
    labels = metadata.get("labels") or {}
    annotations = metadata.get("annotations") or {}

    return PodPlacement(
        pod_name=pod_name,
        workload_name=_owner_workload_name(document),
        namespace=namespace,
        node_name=node_name,
        qos_class=qos_class,
        phase=phase,
        ready=_pod_ready(status),
        uid=str(metadata["uid"]) if metadata.get("uid") is not None else None,
        service_account_name=(
            str(spec["serviceAccountName"])
            if spec.get("serviceAccountName") is not None
            else None
        ),
        effective_scc=(
            str(annotations["openshift.io/scc"])
            if isinstance(annotations, dict) and annotations.get("openshift.io/scc")
            else None
        ),
        pod_labels=(
            {str(key): str(value) for key, value in labels.items()}
            if isinstance(labels, dict)
            else {}
        ),
        container_statuses=_container_statuses(status),
        owner_references=parse_owner_references(metadata),
        provenance=(source,),
        source=source,
    )
