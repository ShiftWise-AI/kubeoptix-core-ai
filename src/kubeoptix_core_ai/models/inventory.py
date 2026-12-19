"""Modelos de inventário de namespace (Services, Routes, ConfigMaps, logs, operadores)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.evidence import CollectionState
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef

PLATFORM_CA_CONFIGMAPS = frozenset({"kube-root-ca.crt", "openshift-service-ca.crt"})


class DependencyStatus(str, Enum):
    MATCHED = "matched"
    UNMATCHED = "unmatched"
    AMBIGUOUS = "ambiguous"
    STALE = "stale"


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

    @property
    def backend_kind(self) -> str:
        if self.selector:
            return "Selector"
        return "External" if self.external_name else "Custom"


class EndpointAddressSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    address: str
    ready: bool | None = None
    serving: bool | None = None
    terminating: bool | None = None
    hostname: str | None = None
    node_name: str | None = None
    target_kind: str | None = None
    target_name: str | None = None
    target_namespace: str | None = None
    target_uid: str | None = None
    source: FieldRef


class EndpointPortSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str | None = None
    port: int | None = None
    protocol: str | None = None
    app_protocol: str | None = None
    source: FieldRef


class ServiceEndpointsSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    service_name: str
    resource_kind: str
    address_type: str | None = None
    addresses: tuple[EndpointAddressSpec, ...] = ()
    ports: tuple[EndpointPortSpec, ...] = ()
    source: DataSourceRef

    @property
    def ready_addresses(self) -> tuple[EndpointAddressSpec, ...]:
        return tuple(address for address in self.addresses if address.ready is not False)


class WorkloadResourceReference(BaseModel):
    model_config = ConfigDict(frozen=True)

    resource_kind: str
    name: str
    usage: str
    container_name: str | None = None
    key: str | None = None
    optional: bool | None = None
    source: FieldRef


class DependencyEdge(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_kind: str
    source_name: str
    target_kind: str
    target_name: str
    relation: str
    status: DependencyStatus
    namespace: str | None = None
    description: str | None = None
    evidence: tuple[FieldRef, ...] = ()
    sources: tuple[DataSourceRef, ...] = ()


class RouteSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    host: str | None = None
    target_service: str | None = None
    alternate_services: tuple[str, ...] = ()
    target_port: int | str | None = None
    tls_termination: str | None = None
    tls_insecure_policy: str | None = None
    tls_secret: str | None = None
    wildcard_policy: str | None = None
    router_name: str | None = None
    router_canonical_hostname: str | None = None
    admitted: bool | None = None
    admission_reason: str | None = None
    source: DataSourceRef


class ConfigMapSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    app_group: str | None = None
    keys: tuple[str, ...] = ()
    data: dict[str, str] = Field(default_factory=dict)
    source: DataSourceRef


class SecretSpec(BaseModel):
    """Secret metadata only; values are intentionally never retained."""

    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    secret_type: str | None = None
    keys: tuple[str, ...] = ()
    source: DataSourceRef


class ExternalSecretSpec(BaseModel):
    """ExternalSecret status without provider credentials or generated values."""

    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    target_secret: str | None = None
    store_kind: str | None = None
    store_name: str | None = None
    refresh_interval: str | None = None
    ready: bool | None = None
    ready_reason: str | None = None
    synced_resource_version: str | None = None
    source: DataSourceRef


class SecretReference(BaseModel):
    """Referência a Secret inferida de workloads (sem conteúdo)."""

    model_config = ConfigDict(frozen=True)

    name: str
    usage: str
    workload: str
    source: DataSourceRef
    key: str | None = None


class PodLogSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    app_group: str
    pod_name: str
    container_name: str | None = None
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
