"""Utilitários compartilhados da camada de análise."""

from __future__ import annotations

from collections import Counter
from typing import Any

from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.workload import Workload


def format_cpu_millicores(value: float) -> str:
    if value == int(value):
        return f"{int(value)}m"
    return f"{value:.2f}m"


def format_memory_bytes(value: float) -> str:
    mib = value / (1024**2)
    if abs(mib - round(mib)) < 0.01:
        return f"{int(round(mib))}Mi"
    return f"{mib:.2f}Mi"


def selector_compatibility(
    node: WorkNode,
    selector: dict[str, str],
) -> bool | None:
    """Tri-state selector match: unknown labels never become incompatibilities."""
    if not selector:
        return True
    unknown = False
    for key, value in selector.items():
        if key not in node.labels:
            unknown = True
        elif str(node.labels[key]) != str(value):
            return False
    return None if unknown else True


def node_matches_selector(node: WorkNode, selector: dict[str, str]) -> bool:
    return selector_compatibility(node, selector) is not False


def matching_nodes(nodes: tuple[WorkNode, ...], selector: dict[str, str]) -> tuple[WorkNode, ...]:
    if not selector:
        return nodes
    return tuple(n for n in nodes if node_matches_selector(n, selector))


def _match_expression(
    node: WorkNode,
    requirement: dict[str, Any],
) -> bool | None:
    key = requirement.get("key")
    operator = requirement.get("operator")
    if not isinstance(key, str) or not isinstance(operator, str):
        return None

    values = requirement.get("values") or []
    normalized_values = {str(value) for value in values if value is not None}
    actual = node.labels.get(key)

    if operator == "Exists":
        return True if actual is not None else None
    if operator == "DoesNotExist":
        return False if actual is not None else True
    if actual is None:
        return None
    if operator == "In":
        return actual in normalized_values
    if operator == "NotIn":
        return actual not in normalized_values
    if operator in {"Gt", "Lt"}:
        try:
            actual_number = int(actual)
            reference = int(next(iter(normalized_values)))
        except (StopIteration, TypeError, ValueError):
            return None
        return actual_number > reference if operator == "Gt" else actual_number < reference
    return None


def _match_affinity_term(
    node: WorkNode,
    term: dict[str, Any],
) -> bool | None:
    expressions = term.get("matchExpressions") or []
    fields = term.get("matchFields") or []
    results: list[bool | None] = []

    for expression in expressions:
        if isinstance(expression, dict):
            results.append(_match_expression(node, expression))

    for field in fields:
        if not isinstance(field, dict):
            continue
        key = field.get("key")
        if key == "metadata.name":
            requirement = {
                **field,
                "key": "__metadata_name__",
            }
            field_node = node.model_copy(
                update={"labels": {**node.labels, "__metadata_name__": node.name}}
            )
            results.append(_match_expression(field_node, requirement))
        else:
            results.append(None)

    if not results:
        return False
    if False in results:
        return False
    if any(result is None for result in results):
        return None
    return True


def node_affinity_compatibility(node: WorkNode, workload: Workload) -> bool | None:
    """Evaluate required nodeAffinity while preserving unknown label states."""
    affinity = workload.affinity or {}
    node_affinity = affinity.get("nodeAffinity")
    if not isinstance(node_affinity, dict):
        return True
    required = node_affinity.get("requiredDuringSchedulingIgnoredDuringExecution")
    if not isinstance(required, dict):
        return True
    terms = required.get("nodeSelectorTerms") or []
    if not isinstance(terms, list) or not terms:
        return True

    term_results = [
        _match_affinity_term(node, term)
        for term in terms
        if isinstance(term, dict)
    ]
    if not term_results:
        return None
    if True in term_results:
        return True
    if all(result is False for result in term_results):
        return False
    return None


def node_matches_workload(node: WorkNode, workload: Workload) -> bool:
    """Return whether a node is a possible scheduling candidate.

    Unknown labels keep the node as a candidate. Taints are deliberately not
    evaluated here because the collected snapshot cannot establish that a
    missing toleration caused a Pending pod.
    """
    return (
        selector_compatibility(node, workload.node_selector) is not False
        and node_affinity_compatibility(node, workload) is not False
    )


def compatible_nodes_for_workload(
    nodes: tuple[WorkNode, ...],
    workload: Workload,
) -> tuple[WorkNode, ...]:
    return tuple(node for node in nodes if node_matches_workload(node, workload))


def has_required_node_affinity(workload: Workload) -> bool:
    affinity = workload.affinity or {}
    node_affinity = affinity.get("nodeAffinity")
    if not isinstance(node_affinity, dict):
        return False
    required = node_affinity.get("requiredDuringSchedulingIgnoredDuringExecution")
    return isinstance(required, dict) and bool(required.get("nodeSelectorTerms"))


def scheduling_pool_key(node: WorkNode) -> tuple[str | None, str | None, str | None, str | None]:
    return (node.pool or node.role, node.zone, node.region, node.datacenter)


def derive_scheduling_pool_selector(workloads: tuple[Workload, ...]) -> dict[str, str]:
    """
    Retorna o nodeSelector do pool de scheduling relevante.

    Quando workloads divergem (ex.: frontend sem selector, backends com
    ``env=prd,type=app``), usa o selector majoritário entre workloads que
    definem nodeSelector — não o pool inteiro do cluster.
    """
    selectors = [w.node_selector for w in workloads if w.node_selector]
    if not selectors:
        return {}
    ranked = Counter(tuple(sorted(s.items())) for s in selectors)
    return dict(ranked.most_common(1)[0][0])


def node_role_label(node: WorkNode) -> str:
    """Descrição curta do papel do nó para tabelas de placement."""
    parts: list[str] = []
    if node.role:
        parts.append(node.role)
    if node.env:
        parts.append(node.env)
    if parts:
        return "/".join(parts)
    return "—"


def aggregate_runtime_usage(workloads: tuple[Workload, ...]) -> tuple[float | None, float | None]:
    """Soma CPU usage (millicores) e memória usage (bytes) de todos os PodMetrics."""
    cpu_total = 0.0
    mem_total = 0.0
    has_cpu = False
    has_mem = False
    for workload in workloads:
        for snapshot in workload.metrics:
            for cm in snapshot.containers:
                if cm.cpu_usage is not None:
                    cpu_total += cm.cpu_usage.normalized_value
                    has_cpu = True
                if cm.memory_usage is not None:
                    mem_total += cm.memory_usage.normalized_value
                    has_mem = True
    return (cpu_total if has_cpu else None, mem_total if has_mem else None)


def pool_cpu_allocatable_millicores(nodes: tuple[WorkNode, ...]) -> float | None:
    total = 0.0
    has_any = False
    for node in nodes:
        if node.cpu_allocatable is None:
            return None
        total += node.cpu_allocatable.normalized_value
        has_any = True
    return total if has_any else None


def pool_memory_allocatable_bytes(nodes: tuple[WorkNode, ...]) -> float | None:
    total = 0.0
    has_any = False
    for node in nodes:
        if node.memory_allocatable is None:
            return None
        total += node.memory_allocatable.normalized_value
        has_any = True
    return total if has_any else None


def workload_total_cpu_request_millicores(workload: Workload) -> float | None:
    if workload.total_cpu_request_per_pod_millicores is None:
        return None
    if workload.replicas_desired is None:
        return None
    return workload.total_cpu_request_per_pod_millicores * workload.replicas_desired


def workload_total_memory_request_bytes(workload: Workload) -> float | None:
    if workload.total_memory_request_per_pod_bytes is None:
        return None
    if workload.replicas_desired is None:
        return None
    return workload.total_memory_request_per_pod_bytes * workload.replicas_desired


def has_pod_anti_affinity(workload: Workload) -> bool:
    affinity = workload.affinity or {}
    pod_anti = affinity.get("podAntiAffinity")
    if not pod_anti:
        return False
    required = pod_anti.get("requiredDuringSchedulingIgnoredDuringExecution") or []
    preferred = pod_anti.get("preferredDuringSchedulingIgnoredDuringExecution") or []
    return bool(required or preferred)


def has_custom_tolerations(workload: Workload) -> bool:
    """Tolerations além das default do Kubernetes."""
    if not workload.tolerations:
        return False
    for tol in workload.tolerations:
        key = str(tol.get("key", ""))
        if key.startswith("node.kubernetes.io"):
            continue
        return True
    return False
