"""Parsers de recursos de storage."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.models.storage import (
    PersistentVolumeClaimSpec,
    PersistentVolumeSpec,
    StorageBackupSpec,
    StorageClassSpec,
    VolumeAttachmentSpec,
    VolumeSnapshotSpec,
)
from kubeoptix_core_ai.normalize.quantities import parse_memory_quantity
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _storage_quantity(
    raw: object,
    *,
    source,
    field_path: str,
):
    if raw is None:
        return None
    return parse_memory_quantity(
        raw,
        source=source,
        field_path=field_path,
    )


def _bool_value(raw: object) -> bool | None:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return None
    normalized = str(raw).strip().lower()
    if normalized in {"true", "yes", "1"}:
        return True
    if normalized in {"false", "no", "0"}:
        return False
    return None


def _string_tuple(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(str(item) for item in raw if item is not None)


def parse_pvc(file_path: Path) -> PersistentVolumeClaimSpec:
    """Interpreta um arquivo YAML de PersistentVolumeClaim."""
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "PersistentVolumeClaim":
        raise ParseError(
            f"kind esperado 'PersistentVolumeClaim', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}

    name = str(metadata.get("name", file_path.stem))
    namespace = str(metadata.get("namespace", ""))

    access_modes_raw = spec.get("accessModes") or []
    access_modes = tuple(str(m) for m in access_modes_raw)

    storage_request = None
    resources = spec.get("resources") or {}
    requests = resources.get("requests") or {}
    if "storage" in requests:
        storage_request = _storage_quantity(
            requests["storage"],
            source=source,
            field_path="spec.resources.requests.storage",
        )

    storage_class = spec.get("storageClassName")
    if storage_class is not None:
        storage_class = str(storage_class)

    status = document.get("status") or {}
    capacity_raw = (status.get("capacity") or {}).get("storage")

    return PersistentVolumeClaimSpec(
        name=name,
        namespace=namespace,
        phase=str(status["phase"]) if status.get("phase") is not None else None,
        volume_name=(
            str(spec["volumeName"]) if spec.get("volumeName") is not None else None
        ),
        volume_mode=(
            str(spec["volumeMode"]) if spec.get("volumeMode") is not None else None
        ),
        storage_class=storage_class,
        access_modes=access_modes,
        storage_request=storage_request,
        capacity=_storage_quantity(
            capacity_raw,
            source=source,
            field_path="status.capacity.storage",
        ),
        source=source,
    )


def parse_persistent_volume(file_path: Path) -> PersistentVolumeSpec:
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "PersistentVolume":
        raise ParseError(
            f"kind esperado 'PersistentVolume', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}
    claim_ref = spec.get("claimRef") or {}
    csi = spec.get("csi") or {}

    topology: list[dict[str, str]] = []
    node_affinity = spec.get("nodeAffinity") or {}
    required = node_affinity.get("required") or {}
    for term in required.get("nodeSelectorTerms") or []:
        values: dict[str, str] = {}
        for expression in term.get("matchExpressions") or []:
            key = expression.get("key")
            expression_values = expression.get("values") or []
            if key is not None and expression_values:
                values[str(key)] = ",".join(str(value) for value in expression_values)
        if values:
            topology.append(values)

    return PersistentVolumeSpec(
        name=str(metadata.get("name", file_path.stem)),
        phase=str(status["phase"]) if status.get("phase") is not None else None,
        storage_class=(
            str(spec["storageClassName"])
            if spec.get("storageClassName") is not None
            else None
        ),
        access_modes=_string_tuple(spec.get("accessModes")),
        volume_mode=(
            str(spec["volumeMode"]) if spec.get("volumeMode") is not None else None
        ),
        reclaim_policy=(
            str(spec["persistentVolumeReclaimPolicy"])
            if spec.get("persistentVolumeReclaimPolicy") is not None
            else None
        ),
        capacity=_storage_quantity(
            (spec.get("capacity") or {}).get("storage"),
            source=source,
            field_path="spec.capacity.storage",
        ),
        claim_name=(
            str(claim_ref["name"]) if claim_ref.get("name") is not None else None
        ),
        claim_namespace=(
            str(claim_ref["namespace"])
            if claim_ref.get("namespace") is not None
            else None
        ),
        csi_driver=(
            str(csi["driver"]) if csi.get("driver") is not None else None
        ),
        csi_volume_handle=(
            str(csi["volumeHandle"])
            if csi.get("volumeHandle") is not None
            else None
        ),
        topology=tuple(topology),
        source=source,
    )


def parse_volume_attachment(file_path: Path) -> VolumeAttachmentSpec:
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "VolumeAttachment":
        raise ParseError(
            f"kind esperado 'VolumeAttachment', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}
    source_spec = spec.get("source") or {}
    attach_error = status.get("attachError") or {}
    detach_error = status.get("detachError") or {}
    return VolumeAttachmentSpec(
        name=str(metadata.get("name", file_path.stem)),
        attacher=(
            str(spec["attacher"]) if spec.get("attacher") is not None else None
        ),
        node_name=(
            str(spec["nodeName"]) if spec.get("nodeName") is not None else None
        ),
        persistent_volume_name=(
            str(source_spec["persistentVolumeName"])
            if source_spec.get("persistentVolumeName") is not None
            else None
        ),
        attached=_bool_value(status.get("attached")),
        attachment_time=(
            str(status["attachmentMetadataTime"])
            if status.get("attachmentMetadataTime") is not None
            else None
        ),
        attach_error=(
            str(attach_error["message"])
            if attach_error.get("message") is not None
            else None
        ),
        detach_error=(
            str(detach_error["message"])
            if detach_error.get("message") is not None
            else None
        ),
        source=source,
    )


def parse_storage_class(file_path: Path) -> StorageClassSpec:
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "StorageClass":
        raise ParseError(
            f"kind esperado 'StorageClass', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    annotations = metadata.get("annotations") or {}
    allowed_topologies: list[dict[str, tuple[str, ...]]] = []
    for topology in document.get("allowedTopologies") or []:
        term: dict[str, tuple[str, ...]] = {}
        for expression in topology.get("matchLabelExpressions") or []:
            if expression.get("key") is not None:
                term[str(expression["key"])] = _string_tuple(
                    expression.get("values")
                )
        if term:
            allowed_topologies.append(term)

    return StorageClassSpec(
        name=str(metadata.get("name", file_path.stem)),
        provisioner=(
            str(document["provisioner"])
            if document.get("provisioner") is not None
            else None
        ),
        reclaim_policy=(
            str(document["reclaimPolicy"])
            if document.get("reclaimPolicy") is not None
            else None
        ),
        volume_binding_mode=(
            str(document["volumeBindingMode"])
            if document.get("volumeBindingMode") is not None
            else None
        ),
        allow_volume_expansion=_bool_value(
            document.get("allowVolumeExpansion")
        ),
        parameters={
            str(key): str(value)
            for key, value in (document.get("parameters") or {}).items()
        },
        allowed_topologies=tuple(allowed_topologies),
        is_default=any(
            str(annotations.get(key, "")).lower() == "true"
            for key in (
                "storageclass.kubernetes.io/is-default-class",
                "storageclass.beta.kubernetes.io/is-default-class",
            )
        ),
        source=source,
    )


def parse_volume_snapshot(file_path: Path) -> VolumeSnapshotSpec:
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "VolumeSnapshot":
        raise ParseError(
            f"kind esperado 'VolumeSnapshot', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}
    snapshot_source = spec.get("source") or {}
    return VolumeSnapshotSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        source_pvc=(
            str(snapshot_source["persistentVolumeClaimName"])
            if snapshot_source.get("persistentVolumeClaimName") is not None
            else None
        ),
        snapshot_class=(
            str(spec["volumeSnapshotClassName"])
            if spec.get("volumeSnapshotClassName") is not None
            else None
        ),
        bound_content_name=(
            str(status["boundVolumeSnapshotContentName"])
            if status.get("boundVolumeSnapshotContentName") is not None
            else None
        ),
        ready_to_use=_bool_value(status.get("readyToUse")),
        creation_time=(
            str(status["creationTime"])
            if status.get("creationTime") is not None
            else None
        ),
        source=source,
    )


def parse_storage_backup(file_path: Path) -> StorageBackupSpec:
    document = load_yaml_file(file_path)
    kind = str(document.get("kind") or "")
    if not kind.lower().endswith("backup"):
        raise ParseError(
            f"kind esperado com sufixo 'Backup', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}
    included_namespaces = _string_tuple(
        spec.get("includedNamespaces") or status.get("includedNamespaces")
    )
    return StorageBackupSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        resource_kind=kind,
        phase=(
            str(status["phase"]) if status.get("phase") is not None else None
        ),
        completion_time=(
            str(status["completionTimestamp"])
            if status.get("completionTimestamp") is not None
            else None
        ),
        included_namespaces=included_namespaces,
        source=source,
    )


parse_pv = parse_persistent_volume
parse_snapshot = parse_volume_snapshot
parse_backup = parse_storage_backup
