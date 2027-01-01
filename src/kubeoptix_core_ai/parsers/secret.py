"""Secret metadata parser that never retains secret values."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.inventory import ExternalSecretSpec, SecretSpec
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file


def parse_secret(file_path: Path) -> SecretSpec:
    document = load_yaml_file(file_path, include_yaml_error_details=False)
    kind = document.get("kind")
    if kind != "Secret":
        raise ParseError(f"kind esperado 'Secret', encontrado {kind!r}", file_path=file_path)

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    keys: set[str] = set()
    for section in ("data", "stringData"):
        values = document.get(section)
        if isinstance(values, dict):
            keys.update(str(key) for key in values)

    return SecretSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        secret_type=document.get("type"),
        keys=tuple(sorted(keys)),
        source=source,
    )


def parse_external_secret(file_path: Path) -> ExternalSecretSpec:
    document = load_yaml_file(file_path, include_yaml_error_details=False)
    kind = document.get("kind")
    if kind != "ExternalSecret":
        raise ParseError(
            f"kind esperado 'ExternalSecret', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    target = spec.get("target") or {}
    store_ref = spec.get("secretStoreRef") or {}
    status = document.get("status") or {}
    ready: bool | None = None
    ready_reason: str | None = None
    for condition in status.get("conditions") or []:
        if not isinstance(condition, dict) or condition.get("type") != "Ready":
            continue
        raw_status = condition.get("status")
        if isinstance(raw_status, bool):
            ready = raw_status
        elif raw_status is not None:
            normalized = str(raw_status).lower()
            if normalized == "true":
                ready = True
            elif normalized == "false":
                ready = False
        ready_reason = (
            str(condition["reason"]) if condition.get("reason") is not None else None
        )
        break

    return ExternalSecretSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        target_secret=(
            str(target["name"])
            if target.get("name") is not None
            else str(metadata.get("name", file_path.stem))
        ),
        store_kind=(
            str(store_ref["kind"]) if store_ref.get("kind") is not None else None
        ),
        store_name=(
            str(store_ref["name"]) if store_ref.get("name") is not None else None
        ),
        refresh_interval=(
            str(spec["refreshInterval"])
            if spec.get("refreshInterval") is not None
            else None
        ),
        ready=ready,
        ready_reason=ready_reason,
        synced_resource_version=(
            str(status["syncedResourceVersion"])
            if status.get("syncedResourceVersion") is not None
            else None
        ),
        source=source,
    )
