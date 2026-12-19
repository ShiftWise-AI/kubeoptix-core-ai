"""Modelos de métricas de runtime e séries temporais."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from kubeoptix_core_ai.models.quantities import ResourceQuantity
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef


class ContainerMetrics(BaseModel):
    model_config = ConfigDict(frozen=True)

    container_name: str
    cpu_usage: ResourceQuantity | None = None
    memory_usage: ResourceQuantity | None = None


class PodMetricsSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    pod_name: str
    namespace: str
    containers: tuple[ContainerMetrics, ...] = ()
    timestamp: str | None = None
    window_seconds: float | None = None
    source: DataSourceRef


class MetricSeriesSample(BaseModel):
    """Amostra normalizada de uma série temporal fornecida pelo coletor."""

    model_config = ConfigDict(frozen=True)

    timestamp: str
    value: float

    @field_validator("timestamp")
    @classmethod
    def require_timestamp(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("timestamp must not be empty")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be ISO-8601") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        return value

    @field_validator("value")
    @classmethod
    def require_non_negative_finite_value(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("value must be finite and non-negative")
        return value


class MetricSeries(BaseModel):
    """Série temporal associada a workload ou PVC.

    Valores são normalizados para millicores (CPU) ou bytes (memory/storage).
    """

    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    resource: Literal["cpu", "memory", "storage"]
    metric: str
    target_kind: Literal["workload", "pvc"]
    target_name: str
    samples: tuple[MetricSeriesSample, ...] = ()
    source: DataSourceRef
