"""Modelos de storage (volumes e PVCs)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.quantities import ResourceQuantity
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef


class VolumeMountSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    mount_path: str | None = None
    read_only: bool | None = None
    container_name: str | None = None
    source: FieldRef


class VolumeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    volume_type: str
    claim_name: str | None = None
    source: FieldRef


class PersistentVolumeClaimSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    phase: str | None = None
    volume_name: str | None = None
    volume_mode: str | None = None
    storage_class: str | None = None
    access_modes: tuple[str, ...] = ()
    storage_request: ResourceQuantity | None = None
    capacity: ResourceQuantity | None = None
    source: DataSourceRef


class PersistentVolumeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    phase: str | None = None
    storage_class: str | None = None
    access_modes: tuple[str, ...] = ()
    volume_mode: str | None = None
    reclaim_policy: str | None = None
    capacity: ResourceQuantity | None = None
    claim_name: str | None = None
    claim_namespace: str | None = None
    csi_driver: str | None = None
    csi_volume_handle: str | None = None
    topology: tuple[dict[str, str], ...] = ()
    source: DataSourceRef


class VolumeAttachmentSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    attacher: str | None = None
    node_name: str | None = None
    persistent_volume_name: str | None = None
    attached: bool | None = None
    attachment_time: str | None = None
    attach_error: str | None = None
    detach_error: str | None = None
    source: DataSourceRef


class StorageClassSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    provisioner: str | None = None
    reclaim_policy: str | None = None
    volume_binding_mode: str | None = None
    allow_volume_expansion: bool | None = None
    parameters: dict[str, str] = Field(default_factory=dict)
    allowed_topologies: tuple[dict[str, tuple[str, ...]], ...] = ()
    is_default: bool = False
    source: DataSourceRef


class VolumeSnapshotSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    source_pvc: str | None = None
    snapshot_class: str | None = None
    bound_content_name: str | None = None
    ready_to_use: bool | None = None
    creation_time: str | None = None
    source: DataSourceRef


class StorageBackupSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    resource_kind: str
    phase: str | None = None
    completion_time: str | None = None
    included_namespaces: tuple[str, ...] = ()
    source: DataSourceRef
