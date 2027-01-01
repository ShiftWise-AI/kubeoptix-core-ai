"""Modelos de dados normalizados."""

from kubeoptix_core_ai.models.metrics import (
    ContainerMetrics,
    MetricSeries,
    MetricSeriesSample,
    PodMetricsSnapshot,
)
from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    CollectionState,
    Confidence,
    EvidenceProvenance,
    EvidenceStatus,
    TemporalScope,
)
from kubeoptix_core_ai.models.node import NodeCondition, WorkNode
from kubeoptix_core_ai.models.quantities import ResourceQuantity
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.workload import (
    ContainerSpec,
    HPASpec,
    NamespaceWorkloadBundle,
    ProbeSpec,
    Workload,
)

__all__ = [
    "ContainerMetrics",
    "MetricSeries",
    "MetricSeriesSample",
    "ContainerSpec",
    "CollectionMetadata",
    "CollectionState",
    "Confidence",
    "DataSourceRef",
    "EvidenceProvenance",
    "EvidenceStatus",
    "FieldRef",
    "HPASpec",
    "NamespaceWorkloadBundle",
    "NodeCondition",
    "PodMetricsSnapshot",
    "ProbeSpec",
    "ResourceQuantity",
    "TemporalScope",
    "WorkNode",
    "Workload",
]
