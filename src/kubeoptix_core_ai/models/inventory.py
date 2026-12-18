"""Modelos de inventário de namespace (Services, Routes, ConfigMaps, logs, operadores)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.evidence import CollectionState
from kubeoptix_core_ai.models.source import DataSourceRef

PLATFORM_CA_CONFIGMAPS = frozenset({"kube-root-ca.crt", "openshift-service-ca.crt"})


class ServicePortSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str | None = None
    port: int | None = None
    target_port: int | str | None = None
    protocol: str | None = None


class ServiceSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    service_type: str | None = None
    cluster_ip: str | None = None
    selector: dict[str, str] = Field(default_factory=dict)
    ports: tuple[ServicePortSpec, ...] = ()
    session_affinity: str | None = None
    external_name: str | None = None
    source: DataSourceRef


class RouteSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    host: str | None = None
    target_service: str | None = None
    target_port: int | str | None = None
    tls_termination: str | None = None
    tls_insecure_policy: str | None = None
    wildcard_policy: str | None = None
    router_name: str | None = None
    router_canonical_hostname: str | None = None
    source: DataSourceRef


class ConfigMapSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    app_group: str | None = None
    keys: tuple[str, ...] = ()
    data: dict[str, str] = Field(default_factory=dict)
    source: DataSourceRef


class SecretReference(BaseModel):
    """Referência a Secret inferida de workloads (sem conteúdo)."""

    model_config = ConfigDict(frozen=True)

    name: str
    usage: str  # envFrom | volume | imagePullSecrets
    workload: str
    source: DataSourceRef


class PodLogSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_group: str
    pod_name: str
    file_path: str
    line_count: int
    levels: dict[str, int] = Field(default_factory=dict)
    empty: bool = False
    runtime_signals: tuple[str, ...] = ()
    collection_state: CollectionState = CollectionState.COLLECTED
    collection_error: str | None = None


class EventSpec(BaseModel):
    """Evento Kubernetes/OpenShift (sem inventar campos ausentes)."""

    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    event_type: str | None = None
    reason: str | None = None
    message: str | None = None
    count: int | None = None
    involved_kind: str | None = None
    involved_name: str | None = None
    first_timestamp: str | None = None
    last_timestamp: str | None = None
    event_timestamp: str | None = None
    temporal_window_valid: bool = True
    limitation: str = (
        "Snapshot de Events; a evidência não garante continuidade nem persistência."
    )
    source: DataSourceRef


class OperatorCSVSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    display_name: str | None = None
    version: str | None = None
    provider: str | None = None
    phase: str | None = None
    reason: str | None = None
    package_name: str | None = None
    default_channel: str | None = None
    channel_current_csv: str | None = None
    upgrade_status: str | None = None  # AtLatestKnown | UpgradeAvailable | Unknown
    source: DataSourceRef

    @property
    def is_cluster_copied(self) -> bool:
        return (self.reason or "").lower() == "copied"
