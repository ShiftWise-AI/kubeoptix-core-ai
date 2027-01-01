"""Parsers de ResourceQuota e LimitRange."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.quota import (
    LimitRangeItemSpec,
    LimitRangeSpec,
    ResourceQuotaSpec,
)
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _string_map(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items()}


def parse_resource_quota(file_path: Path) -> ResourceQuotaSpec:
    document = load_yaml_file(file_path)
    if document.get("kind") != "ResourceQuota":
        raise ParseError(
            f"kind esperado 'ResourceQuota', encontrado {document.get('kind')!r}",
            file_path=file_path,
        )
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}
    declared_hard = _string_map(spec.get("hard"))
    hard = {**declared_hard, **_string_map(status.get("hard"))}
    scopes = tuple(str(scope) for scope in (spec.get("scopes") or []))
    scope_selector: dict[str, str] = {}
    selector = spec.get("scopeSelector") or {}
    for item in selector.get("matchExpressions") or []:
        if isinstance(item, dict) and item.get("scopeName"):
            values = item.get("values") or []
            scope_selector[str(item["scopeName"])] = ",".join(
                str(value) for value in values
            )
    return ResourceQuotaSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        scopes=scopes,
        scope_selector=scope_selector,
        declared_hard=declared_hard,
        hard=hard,
        used=_string_map(status.get("used")),
        source=source,
    )


def parse_limit_range(file_path: Path) -> LimitRangeSpec:
    document = load_yaml_file(file_path)
    if document.get("kind") != "LimitRange":
        raise ParseError(
            f"kind esperado 'LimitRange', encontrado {document.get('kind')!r}",
            file_path=file_path,
        )
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    limits: list[LimitRangeItemSpec] = []
    for raw in (document.get("spec") or {}).get("limits") or []:
        if not isinstance(raw, dict):
            continue
        limits.append(
            LimitRangeItemSpec(
                resource_type=str(raw.get("type", "")),
                default=_string_map(raw.get("default")),
                default_request=_string_map(raw.get("defaultRequest")),
                minimum=_string_map(raw.get("min")),
                maximum=_string_map(raw.get("max")),
                max_limit_request_ratio=_string_map(
                    raw.get("maxLimitRequestRatio")
                ),
            )
        )
    return LimitRangeSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        limits=tuple(limits),
        source=source,
    )
