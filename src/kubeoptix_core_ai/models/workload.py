"""Modelos de workload normalizados."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.evidence import CollectionMetadata
from kubeoptix_core_ai.models.metrics import MetricSeries, PodMetricsSnapshot
from kubeoptix_core_ai.models.inventory import (
    ConfigMapSpec,
    EventSpec,
    OperatorCSVSpec,
    PodLogSummary,
    RouteSpec,
    SecretSpec,
    ExternalSecretSpec,
    SecretReference,
    ServiceSpec,
    ServiceEndpointsSpec,
    DependencyEdge,
    WorkloadResourceReference,
)
from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.quantum import QuantumEvidence
from kubeoptix_core_ai.models.quota import LimitRangeSpec, ResourceQuotaSpec
from kubeoptix_core_ai.models.quantities import ResourceQuantity
from kubeoptix_core_ai.models.security import (
    ContainerSecurityContextSpec,
    NetworkPolicySpec,
    PodSecurityContextSpec,
    RBACRoleSpec,
    RoleBindingSpec,
    SecurityContextConstraintsSpec,
    ServiceAccountSpec,
)
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.storage import (
    PersistentVolumeClaimSpec,
    PersistentVolumeSpec,
    StorageBackupSpec,
    StorageClassSpec,
    VolumeAttachmentSpec,
    VolumeMountSpec,
    VolumeSnapshotSpec,
    VolumeSpec,
)


class ProbeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    probe_type: str  # readinessProbe | livenessProbe | startupProbe
    handler_type: str | None = None  # httpGet | tcpSocket | exec
    path: str | None = None
    port: int | str | None = None
    initial_delay_seconds: int | None = None
    period_seconds: int | None = None
    timeout_seconds: int | None = None
    success_threshold: int | None = None
    failure_threshold: int | None = None
    termination_grace_period_seconds: int | None = None
    source: FieldRef


class ContainerSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    image: str | None = None
    cpu_request: ResourceQuantity | None = None
    cpu_limit: ResourceQuantity | None = None
    memory_request: ResourceQuantity | None = None
    memory_limit: ResourceQuantity | None = None
    readiness_probe: ProbeSpec | None = None
    liveness_probe: ProbeSpec | None = None
    startup_probe: ProbeSpec | None = None
    security_context: ContainerSecurityContextSpec | None = None
    source: DataSourceRef


class HPACondition(BaseModel):
    model_config = ConfigDict(frozen=True)

    condition_type: str
    status: str
    reason: str | None = None
    message: str | None = None
    last_transition_time: str | None = None


class HPASpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    min_replicas: int | None = None
    max_replicas: int | None = None
    current_replicas: int | None = None
    desired_replicas: int | None = None
    target_workload_name: str | None = None
    target_workload_kind: str | None = None
    metrics: list[str] = Field(default_factory=list)
    current_metrics: list[str] = Field(default_factory=list)
    conditions: tuple[HPACondition, ...] = ()
    behavior: dict | None = None
    last_scale_time: str | None = None
    observed_generation: int | None = None
    source: DataSourceRef


class VPASpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    target_workload_name: str | None = None
    target_workload_kind: str | None = None
    update_mode: str | None = None
    source: DataSourceRef


class PDBSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    min_available: str | int | None = None
    max_unavailable: str | int | None = None
    disruptions_allowed: int | None = None
    current_healthy: int | None = None
    desired_healthy: int | None = None
    expected_pods: int | None = None
    disrupted_pods: int | None = None
    selector: dict[str, str] = Field(default_factory=dict)
    source: DataSourceRef


class ContainerRuntimeStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    restart_count: int | None = None
    current_state: str | None = None
    current_reason: str | None = None
    last_state: str | None = None
    last_reason: str | None = None
    last_exit_code: int | None = None


class OwnerReference(BaseModel):
    model_config = ConfigDict(frozen=True)

    api_version: str | None = None
    kind: str
    name: str
    uid: str | None = None
    controller: bool | None = None
    block_owner_deletion: bool | None = None


class PodPlacement(BaseModel):
    model_config = ConfigDict(frozen=True)

    pod_name: str
    workload_name: str | None = None
    namespace: str
    node_name: str | None = None
    qos_class: str | None = None
    phase: str | None = None
    ready: bool | None = None
    uid: str | None = None
    service_account_name: str | None = None
    effective_scc: str | None = None
    pod_labels: dict[str, str] = Field(default_factory=dict)
    container_statuses: tuple[ContainerRuntimeStatus, ...] = ()
    owner_references: tuple[OwnerReference, ...] = ()
    owner_chain: tuple[OwnerReference, ...] = ()
    provenance: tuple[DataSourceRef, ...] = ()
    source: DataSourceRef


class Workload(BaseModel):
    model_config = ConfigDict(frozen=True)

    namespace: str
    name: str
    app_group: str
    kind: str
    replicas_desired: int | None = None
    replicas_current: int | None = None
    replicas_ready: int | None = None
    replicas_available: int | None = None
    containers: tuple[ContainerSpec, ...] = ()
    init_containers: tuple[ContainerSpec, ...] = ()
    node_selector: dict[str, str] = Field(default_factory=dict)
    affinity: dict | None = None
    tolerations: list[dict] | None = None
    topology_spread_constraints: list[dict] | None = None
    qos_class: str | None = None
    hpa: HPASpec | None = None
    vpa: VPASpec | None = None
    pdb: PDBSpec | None = None
    update_strategy: str | None = None
    schedule: str | None = None
    parent_cronjob: str | None = None
    job_completed: bool = False
    placements: tuple[PodPlacement, ...] = ()
    metrics: tuple[PodMetricsSnapshot, ...] = ()
    volumes: tuple[VolumeSpec, ...] = ()
    volume_claim_templates: tuple[str, ...] = ()
    volume_mounts: tuple[VolumeMountSpec, ...] = ()
    referenced_configmaps: tuple[str, ...] = ()
    referenced_secrets: tuple[str, ...] = ()
    image_pull_secrets: tuple[str, ...] = ()
    service_account_name: str | None = None
    automount_service_account_token: bool | None = None
    pod_security_context: PodSecurityContextSpec | None = None
    resource_references: tuple[WorkloadResourceReference, ...] = ()
    pod_template_labels: dict[str, str] = Field(default_factory=dict)
    match_labels: dict[str, str] = Field(default_factory=dict)
    total_cpu_request_per_pod_millicores: float | None = None
    total_memory_request_per_pod_bytes: float | None = None
    owner_references: tuple[OwnerReference, ...] = ()
    owner_chain: tuple[OwnerReference, ...] = ()
    provenance: tuple[DataSourceRef, ...] = ()
    source: DataSourceRef

    @property
    def is_job_completed(self) -> bool:
        if self.kind != "Job":
            return False
        if self.job_completed:
            return True
        desired = self.replicas_desired or 1
        return (
            not self.replicas_current
            and len(self.placements) >= desired
            and all(placement.phase == "Succeeded" for placement in self.placements)
        )

    @property
    def in_active_reservation_scope(self) -> bool:
        return not self.is_job_completed and not (
            self.kind == "CronJob" and self.replicas_desired is None
        )


class NamespaceWorkloadBundle(BaseModel):
    """Resultado do carregamento de um namespace."""

    namespace: str
    workloads: tuple[Workload, ...]
    metric_series: tuple[MetricSeries, ...] = ()
    parse_errors: tuple[str, ...] = ()
    skipped_files: tuple[str, ...] = ()
    processed_files: tuple[str, ...] = ()
    collection_metadata: tuple[CollectionMetadata, ...] = ()
    pvcs: tuple[PersistentVolumeClaimSpec, ...] = ()
    persistent_volumes: tuple[PersistentVolumeSpec, ...] = ()
    storage_classes: tuple[StorageClassSpec, ...] = ()
    volume_snapshots: tuple[VolumeSnapshotSpec, ...] = ()
    storage_backups: tuple[StorageBackupSpec, ...] = ()
    volume_attachments: tuple[VolumeAttachmentSpec, ...] = ()
    services: tuple[ServiceSpec, ...] = ()
    endpoints: tuple[ServiceEndpointsSpec, ...] = ()
    routes: tuple[RouteSpec, ...] = ()
    configmaps: tuple[ConfigMapSpec, ...] = ()
    secrets: tuple[SecretSpec, ...] = ()
    external_secrets: tuple[ExternalSecretSpec, ...] = ()
    resource_quotas: tuple[ResourceQuotaSpec, ...] = ()
    limit_ranges: tuple[LimitRangeSpec, ...] = ()
    operators: tuple[OperatorCSVSpec, ...] = ()
    events: tuple[EventSpec, ...] = ()
    pod_logs: tuple[PodLogSummary, ...] = ()
    secret_references: tuple[SecretReference, ...] = ()
    dependencies: tuple[DependencyEdge, ...] = ()
    certificates: tuple[CertificateSpec, ...] = ()
    rbac_roles: tuple[RBACRoleSpec, ...] = ()
    role_bindings: tuple[RoleBindingSpec, ...] = ()
    service_accounts: tuple[ServiceAccountSpec, ...] = ()
    security_context_constraints: tuple[SecurityContextConstraintsSpec, ...] = ()
    network_policies: tuple[NetworkPolicySpec, ...] = ()
    quantum_evidence: QuantumEvidence | None = None
    quantum_evidence_error: str | None = None

    @property
    def workload_count(self) -> int:
        return len(self.workloads)
