"""Parser de HorizontalPodAutoscaler (autoscaling/v2)."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.models.workload import HPACondition, HPASpec
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _target_description(target: dict, prefix: str) -> str | None:
    if not isinstance(target, dict):
        return None
    if target.get("averageUtilization") is not None:
        return f"{prefix}:{target['averageUtilization']}%"
    if target.get("averageValue") is not None:
        return f"{prefix}:{target['averageValue']}"
    if target.get("value") is not None:
        return f"{prefix}:{target['value']}"
    return None


def _metric_description(metric: object, *, current: bool = False) -> str | None:
    if not isinstance(metric, dict):
        return None
    raw_metric_type = metric.get("type")
    if raw_metric_type is None or not str(raw_metric_type).strip():
        return None
    metric_type = str(raw_metric_type)
    metric_key = metric_type[0].lower() + metric_type[1:] if metric_type else "unknown"
    metric_data = metric.get(metric_key) or {}
    if not isinstance(metric_data, dict):
        return metric_type

    values = metric_data.get("current") if current else metric_data.get("target")
    if metric_type == "Resource":
        resource_name = metric_data.get("name")
        if not resource_name:
            return metric_type
        description = _target_description(values or {}, str(resource_name))
        return description or str(resource_name)
    if metric_type == "ContainerResource":
        resource_name = metric_data.get("name")
        container = metric_data.get("container")
        prefix = "/".join(
            str(value) for value in (container, resource_name) if value is not None
        )
        description = _target_description(values or {}, prefix or metric_type)
        return description or metric_type

    description = _target_description(values or {}, metric_type)
    if description:
        return description
    metric_name = metric_data.get("metric") or {}
    if isinstance(metric_name, dict) and metric_name.get("name"):
        return f"{metric_type}:{metric_name['name']}"
    return metric_type


def parse_hpa(file_path: Path) -> HPASpec:
    """Interpreta um arquivo YAML de HorizontalPodAutoscaler."""
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "HorizontalPodAutoscaler":
        raise ParseError(
            f"kind esperado 'HorizontalPodAutoscaler', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}

    name = str(metadata.get("name", file_path.stem))
    min_replicas = _optional_int(spec.get("minReplicas"))
    max_replicas = _optional_int(spec.get("maxReplicas"))

    target_ref = spec.get("scaleTargetRef") or {}
    target_workload_name = target_ref.get("name")
    if target_workload_name is not None:
        target_workload_name = str(target_workload_name)
    target_workload_kind = target_ref.get("kind")
    if target_workload_kind is not None:
        target_workload_kind = str(target_workload_kind)

    metric_descriptions: list[str] = []
    for metric in spec.get("metrics") or []:
        description = _metric_description(metric)
        if description:
            metric_descriptions.append(description)
    if (
        not metric_descriptions
        and spec.get("targetCPUUtilizationPercentage") is not None
    ):
        metric_descriptions.append(
            f"cpu:{spec['targetCPUUtilizationPercentage']}%"
        )

    current_metric_descriptions = [
        description
        for metric in status.get("currentMetrics") or []
        if (description := _metric_description(metric, current=True))
    ]
    conditions = tuple(
        HPACondition(
            condition_type=str(condition.get("type") or "Unknown"),
            status=str(condition.get("status") or "Unknown"),
            reason=(
                str(condition["reason"])
                if condition.get("reason") is not None
                else None
            ),
            message=(
                str(condition["message"])
                if condition.get("message") is not None
                else None
            ),
            last_transition_time=(
                str(condition["lastTransitionTime"])
                if condition.get("lastTransitionTime") is not None
                else None
            ),
        )
        for condition in status.get("conditions") or []
        if isinstance(condition, dict)
    )
    behavior = spec.get("behavior")
    if not isinstance(behavior, dict):
        behavior = None

    return HPASpec(
        name=name,
        min_replicas=min_replicas,
        max_replicas=max_replicas,
        current_replicas=_optional_int(status.get("currentReplicas")),
        desired_replicas=_optional_int(status.get("desiredReplicas")),
        target_workload_name=target_workload_name,
        target_workload_kind=target_workload_kind,
        metrics=metric_descriptions,
        current_metrics=current_metric_descriptions,
        conditions=conditions,
        behavior=behavior,
        last_scale_time=(
            str(status["lastScaleTime"])
            if status.get("lastScaleTime") is not None
            else None
        ),
        observed_generation=_optional_int(status.get("observedGeneration")),
        source=source,
    )
