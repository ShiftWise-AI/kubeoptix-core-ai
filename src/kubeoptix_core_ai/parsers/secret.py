"""Secret metadata parser that never retains secret values."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.inventory import SecretSpec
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
