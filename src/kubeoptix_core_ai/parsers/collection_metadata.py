"""Leitura do manifesto de provenance produzido pelo Havaster."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    CollectionState,
    EvidenceProvenance,
    TemporalScope,
)

_KNOWN_SOURCE_STATES = {
    "absent",
    "collected",
    "empty",
    "failed",
    "not_authorized",
    "not_available",
    "not_collected",
}
_COMPLETE_SOURCE_STATES = {"absent", "collected", "empty"}
_CONFIGURATION_STATES = {"configured", "not_configured"}
_SAFE_RESOURCE = re.compile(r"^[A-Za-z0-9._/-]{1,253}$")
_STATE_LABELS = {
    "absent": "ausentes",
    "collected": "coletadas",
    "empty": "vazias",
    "failed": "com falha",
    "not_authorized": "não autorizadas",
    "not_available": "indisponíveis",
    "not_collected": "não coletadas",
    "unknown": "desconhecidas",
}


class CollectionManifestError(ValueError):
    """Manifesto inválido ou incompatível com o contrato suportado."""


def load_manifest_artifact_paths(
    workloads_base: Path,
    namespace: str,
    *,
    path_suffix: str,
) -> tuple[Path, ...] | None:
    """Resolve paths de artefatos do namespace no manifesto mais recente."""
    root = workloads_base.resolve()
    manifests = tuple(
        path
        for path in (root / "_collection-metadata").glob("run-*/manifest.json")
        if path.is_file()
        and not path.is_symlink()
        and not path.parent.is_symlink()
        and path.resolve().is_relative_to(root)
    )
    if not manifests:
        return None

    manifest_path = max(
        manifests,
        key=lambda path: (
            _manifest_timestamp(path),
            path.stat().st_mtime_ns,
        ),
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CollectionManifestError(
            f"{manifest_path}: erro ao ler manifesto de coleta: {exc}"
        ) from exc
    if not isinstance(manifest, dict):
        raise CollectionManifestError(
            f"{manifest_path}: raiz do manifesto deve ser um objeto."
        )

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        return ()

    resolved: list[Path] = []
    seen: set[Path] = set()
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            continue
        artifact_namespace = artifact.get("namespace")
        if artifact_namespace not in (None, namespace):
            continue
        relative = artifact.get("path")
        if not isinstance(relative, str):
            continue
        if path_suffix not in f"/{relative.strip('/')}":
            continue
        candidate = (root / relative).resolve()
        if candidate.is_relative_to(root) and candidate not in seen and candidate.is_file():
            seen.add(candidate)
            resolved.append(candidate)
    return tuple(sorted(resolved))


def _manifest_timestamp(path: Path) -> float:
    """Usa timestamps do manifesto como chave principal, com mtime como desempate."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return path.stat().st_mtime_ns / 1e9
    if not isinstance(manifest, dict):
        return path.stat().st_mtime_ns / 1e9
    for field in ("collected_at", "collection_end"):
        value = manifest.get(field)
        if not isinstance(value, str):
            continue
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return parsed.timestamp()
        except ValueError:
            continue
    return path.stat().st_mtime_ns / 1e9

def load_collection_metadata(
    workloads_base: Path,
    namespace: str,
    *,
    now: datetime | None = None,
) -> tuple[CollectionMetadata, ...]:
    """Carrega o manifesto mais recente sem combinar execuções distintas."""
    root = workloads_base.resolve()
    manifests = tuple(
        path
        for path in (root / "_collection-metadata").glob("run-*/manifest.json")
        if path.is_file()
        and not path.is_symlink()
        and not path.parent.is_symlink()
        and path.resolve().is_relative_to(root)
    )
    if not manifests:
        return (
            CollectionMetadata(
                domain="collection_run",
                state=CollectionState.ABSENT_IN_MANIFEST,
                limitation="Manifesto de coleta ausente na entrada.",
            ),
        )

    manifest_path = max(
        manifests,
        key=lambda path: (
            _manifest_timestamp(path),
            path.stat().st_mtime_ns,
        ),
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CollectionManifestError(
            f"{manifest_path}: erro ao ler manifesto de coleta: {exc}"
        ) from exc
    if not isinstance(manifest, dict):
        raise CollectionManifestError(
            f"{manifest_path}: raiz do manifesto deve ser um objeto."
        )
    if manifest.get("schema_version") != 1:
        raise CollectionManifestError(
            f"{manifest_path}: schema_version não suportado: "
            f"{manifest.get('schema_version')!r}."
        )

    manifest_path = manifest_path.resolve()
    try:
        source_file = manifest_path.relative_to(root).as_posix()
    except ValueError as exc:
        raise CollectionManifestError(
            f"{manifest_path}: manifesto fora do diretório de metadados."
        ) from exc

    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must include a timezone")
    collected_at = _timestamp(manifest.get("collected_at"), manifest_path, "collected_at")
    collection_start = _timestamp(
        manifest.get("collection_start"), manifest_path, "collection_start"
    )
    collection_end = _timestamp(
        manifest.get("collection_end"), manifest_path, "collection_end"
    )
    freshness = manifest.get("freshness")
    if freshness is not None and not isinstance(freshness, dict):
        raise CollectionManifestError(f"{manifest_path}: freshness deve ser um objeto.")
    freshness = freshness or {}
    observed_at = _timestamp(
        freshness.get("observed_at"), manifest_path, "freshness.observed_at"
    )
    expires_at = _timestamp(
        freshness.get("expires_at"), manifest_path, "freshness.expires_at"
    )
    observed_at = observed_at or collected_at or collection_end
    freshness_seconds = (
        max(0.0, (current_time - observed_at).total_seconds())
        if observed_at is not None
        else None
    )
    expired = expires_at is not None and current_time >= expires_at
    timezone_name = manifest.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        timezone_name = None

    scope = manifest.get("scope")
    if scope is not None and not isinstance(scope, dict):
        raise CollectionManifestError(f"{manifest_path}: scope deve ser um objeto.")
    scope = scope or {}
    namespaces = scope.get("namespaces", [])
    if not isinstance(namespaces, list) or not all(
        isinstance(item, str) for item in namespaces
    ):
        raise CollectionManifestError(
            f"{manifest_path}: scope.namespaces deve ser uma lista de strings."
        )

    sources = manifest.get("sources", [])
    if not isinstance(sources, list) or not all(
        isinstance(item, dict) for item in sources
    ):
        raise CollectionManifestError(
            f"{manifest_path}: sources deve ser uma lista de objetos."
        )
    expected_artifacts = scope.get("expected_artifacts", [])
    if not isinstance(expected_artifacts, list) or not all(
        isinstance(item, dict) for item in expected_artifacts
    ):
        raise CollectionManifestError(
            f"{manifest_path}: scope.expected_artifacts deve ser uma lista de objetos."
        )

    status_reasons = manifest.get("collection_status_reasons", [])
    if not isinstance(status_reasons, list) or not all(
        isinstance(reason, str) and re.fullmatch(r"[a-z0-9_]{1,128}", reason)
        for reason in status_reasons
    ):
        raise CollectionManifestError(
            f"{manifest_path}: collection_status_reasons deve ser uma lista "
            "de códigos de motivo válidos."
        )
    provenance = [
        EvidenceProvenance(source_file=source_file, field_path="collection_status")
    ]
    run_status = manifest.get("collection_status")
    run_states = {
        "collected": CollectionState.COLLECTED,
        "incomplete": CollectionState.PARTIAL,
        "failed": CollectionState.FAILED,
    }
    run_state = (
        run_states.get(run_status, CollectionState.ABSENT_IN_MANIFEST)
        if isinstance(run_status, str)
        else CollectionState.ABSENT_IN_MANIFEST
    )
    run_limitations = []
    exit_code = manifest.get("exit_code")
    if type(exit_code) is int:
        run_limitations.append(f"exit_code={exit_code}.")
    run_counts = _status_counts(sources)
    if run_counts:
        run_limitations.append(f"Fontes no manifesto: {run_counts}.")
    if status_reasons:
        run_limitations.append(
            f"Motivos informados pelo Havaster: {', '.join(status_reasons)}."
        )
        provenance.append(
            EvidenceProvenance(
                source_file=source_file,
                field_path="collection_status_reasons",
            )
        )
    if (
        run_status == "incomplete"
        and not status_reasons
        and exit_code == 0
        and not expected_artifacts
        and not any(
            _normalized_status(source) in {"failed", "not_authorized"}
            for source in sources
        )
    ):
        run_limitations.append(
            "collection_status=incomplete sem erro de execução ou fonte "
            "não autorizada; consistência do manifesto deve ser verificada."
        )
    run_metadata = CollectionMetadata(
        domain="collection_run",
        state=CollectionState.EXPIRED if expired else run_state,
        collected_at=collected_at,
        collection_start=collection_start,
        collection_end=collection_end,
        timezone=timezone_name,
        provenance=tuple(provenance),
        freshness_seconds=freshness_seconds,
        completeness=_completeness(sources, expected_artifacts),
        limitation=(
            " ".join(run_limitations)
            or (
                "Manifesto não informa collection_status."
                if run_status is None
                else None
            )
        ),
    )

    namespace_sources = [item for item in sources if item.get("namespace") == namespace]
    namespace_expected = [
        item for item in expected_artifacts if item.get("namespace") == namespace
    ]
    namespace_state = _namespace_state(
        namespace,
        namespaces,
        namespace_sources,
        namespace_expected,
    )
    if expired:
        namespace_state = CollectionState.EXPIRED
    namespace_limitations = []
    namespace_counts = _status_counts(namespace_sources)
    if namespace_counts:
        namespace_limitations.append(f"Fontes: {namespace_counts}.")
    if namespace_expected:
        namespace_limitations.append(
            f"{len(namespace_expected)} artefato(s) esperado(s) não coletado(s)."
        )
    if namespace in namespaces and not namespace_sources:
        namespace_limitations.append(
            "Namespace no escopo, mas sem eventos de fonte no manifesto."
        )
    namespace_metadata = CollectionMetadata(
        domain="namespace",
        state=namespace_state,
        collected_at=collected_at,
        collection_start=collection_start,
        collection_end=collection_end,
        timezone=timezone_name,
        provenance=(
            EvidenceProvenance(
                source_file=source_file,
                field_path=f"sources[namespace={namespace}]",
                namespace=namespace,
            ),
        ),
        freshness_seconds=freshness_seconds,
        completeness=_completeness(namespace_sources, namespace_expected),
        limitation=" ".join(namespace_limitations) or None,
    )

    metadata = [run_metadata, namespace_metadata]
    metadata.extend(
        _configuration_metadata(
            scope,
            namespace_sources,
            source_file,
            namespace,
            collected_at,
            collection_start,
            collection_end,
            timezone_name,
            freshness_seconds,
            expired,
        )
    )
    metadata.extend(
        _source_metadata(
            namespace_sources,
            source_file,
            namespace,
            collected_at,
            collection_start,
            collection_end,
            timezone_name,
            freshness_seconds,
            expired,
        )
    )
    if scope.get("other_namespaces_workloads") == "out_of_scope":
        metadata.append(
            CollectionMetadata(
                domain="other_namespaces_workloads",
                state=CollectionState.OUT_OF_SCOPE,
                collected_at=collected_at,
                collection_start=collection_start,
                collection_end=collection_end,
                timezone=timezone_name,
                provenance=(
                    EvidenceProvenance(
                        source_file=source_file,
                        field_path="scope.other_namespaces_workloads",
                        namespace=namespace,
                    ),
                ),
                freshness_seconds=freshness_seconds,
                limitation="Workloads fora do escopo da coleta não foram avaliados.",
            )
        )
    return tuple(metadata)


def _timestamp(value: Any, source: Path, field_path: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CollectionManifestError(
            f"{source}: {field_path} deve ser uma string ISO-8601."
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CollectionManifestError(
            f"{source}: {field_path} não é um timestamp ISO-8601 válido."
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CollectionManifestError(
            f"{source}: {field_path} deve incluir fuso horário."
        )
    return parsed


def _normalized_status(source: dict[str, Any]) -> str:
    status = source.get("status")
    if not isinstance(status, str):
        return "unknown"
    if status == "not_found":
        return "absent"
    return status if status in _KNOWN_SOURCE_STATES else "unknown"


def _status_counts(sources: list[dict[str, Any]]) -> str:
    counts = Counter(_normalized_status(source) for source in sources)
    return ", ".join(
        f"{count} {_STATE_LABELS[state]}"
        for state, count in sorted(counts.items())
    )


def _completeness(
    sources: list[dict[str, Any]],
    expected_artifacts: list[dict[str, Any]],
) -> float | None:
    total = len(sources) + len(expected_artifacts)
    if total == 0:
        return None
    complete = sum(
        _normalized_status(source) in _COMPLETE_SOURCE_STATES
        for source in sources
    )
    return complete / total


def _namespace_state(
    namespace: str,
    namespaces: list[str],
    sources: list[dict[str, Any]],
    expected_artifacts: list[dict[str, Any]],
) -> CollectionState:
    if namespace not in namespaces:
        return (
            CollectionState.OUT_OF_SCOPE
            if namespaces
            else CollectionState.NOT_COLLECTED
        )
    statuses = [_normalized_status(source) for source in sources]
    if not statuses:
        return (
            CollectionState.NOT_COLLECTED
            if expected_artifacts
            else CollectionState.UNKNOWN
        )
    if all(status == "not_authorized" for status in statuses):
        return CollectionState.NOT_AUTHORIZED
    if all(status == "failed" for status in statuses):
        return CollectionState.FAILED
    if all(status == "not_available" for status in statuses):
        return CollectionState.NOT_AVAILABLE
    if expected_artifacts:
        return CollectionState.PARTIAL
    if all(status == "empty" for status in statuses):
        return CollectionState.EMPTY
    if all(status == "absent" for status in statuses):
        return CollectionState.NOT_FOUND
    incomplete_statuses = {
        "failed",
        "not_authorized",
        "not_available",
        "not_collected",
        "unknown",
    }
    if any(status in incomplete_statuses for status in statuses):
        return CollectionState.PARTIAL
    return CollectionState.COLLECTED


def _configuration_metadata(
    scope: dict[str, Any],
    sources: list[dict[str, Any]],
    source_file: str,
    namespace: str,
    collected_at: datetime | None,
    collection_start: datetime | None,
    collection_end: datetime | None,
    timezone_name: str | None,
    freshness_seconds: float | None,
    expired: bool,
) -> list[CollectionMetadata]:
    metadata: list[CollectionMetadata] = []
    operator_status = scope.get("operator_evidence")
    if isinstance(operator_status, str) and operator_status in {
        "configured",
        "not_configured",
    }:
        metadata.append(
            CollectionMetadata(
                domain="operator_evidence",
                state=(
                    CollectionState.EXPIRED
                    if expired
                    else CollectionState.CONFIGURED
                    if operator_status == "configured"
                    else CollectionState.NOT_CONFIGURED
                ),
                collected_at=collected_at,
                collection_start=collection_start,
                collection_end=collection_end,
                timezone=timezone_name,
                provenance=(
                    EvidenceProvenance(
                        source_file=source_file,
                        field_path="scope.operator_evidence",
                        namespace=namespace,
                    ),
                ),
                freshness_seconds=freshness_seconds,
            )
        )

    configurations: dict[str, set[str]] = defaultdict(set)
    for source in sources:
        status = source.get("configuration_status")
        resource = source.get("resource")
        if (
            isinstance(status, str)
            and status in _CONFIGURATION_STATES
            and isinstance(resource, str)
        ):
            if _SAFE_RESOURCE.fullmatch(resource):
                configurations[resource].add(status)
    for resource, statuses in sorted(configurations.items()):
        state = (
            CollectionState.EXPIRED
            if expired
            else CollectionState.CONFIGURED
            if statuses == {"configured"}
            else CollectionState.NOT_CONFIGURED
            if statuses == {"not_configured"}
            else CollectionState.PARTIAL
        )
        metadata.append(
            CollectionMetadata(
                domain=f"configuration:{resource}",
                state=state,
                collected_at=collected_at,
                collection_start=collection_start,
                collection_end=collection_end,
                timezone=timezone_name,
                provenance=(
                    EvidenceProvenance(
                        source_file=source_file,
                        field_path="sources[*].configuration_status",
                        resource_kind=resource,
                        namespace=namespace,
                    ),
                ),
                freshness_seconds=freshness_seconds,
            )
        )
    return metadata


def _source_metadata(
    sources: list[dict[str, Any]],
    source_file: str,
    namespace: str,
    collected_at: datetime | None,
    collection_start: datetime | None,
    collection_end: datetime | None,
    timezone_name: str | None,
    freshness_seconds: float | None,
    expired: bool,
) -> list[CollectionMetadata]:
    grouped: dict[tuple[str, bool], list[dict[str, Any]]] = defaultdict(list)
    for source in sources:
        resource = source.get("resource")
        if (
            isinstance(resource, str)
            and _SAFE_RESOURCE.fullmatch(resource)
        ):
            command = str(source.get("command", "")).split()
            pod_logs = command[:2] in (["oc", "logs"], ["kubectl", "logs"]) or (
                source.get("reason") == "previous_logs_not_available"
            )
            grouped[resource, pod_logs].append(source)

    metadata: list[CollectionMetadata] = []
    for (resource, pod_logs), resource_sources in sorted(grouped.items()):
        previous_unavailable = pod_logs and any(
            source.get("reason") == "previous_logs_not_available"
            or (_normalized_status(source) == "not_available"
                and "--previous" in str(source.get("command", "")).split())
            for source in resource_sources
        )
        states = {
            source.get("configuration_status")
            for source in resource_sources
            if source.get("configuration_status") in _CONFIGURATION_STATES
        }
        if states == {"not_configured"}:
            state = CollectionState.NOT_CONFIGURED
        elif states == {"configured"}:
            state = _namespace_state(namespace, [namespace], resource_sources, [])
        elif states:
            state = CollectionState.PARTIAL
        else:
            state = _namespace_state(namespace, [namespace], resource_sources, [])
        if expired:
            state = CollectionState.EXPIRED

        if "metric" in resource.lower() and "series" in resource.lower():
            temporal_scope = TemporalScope.SERIES
        elif (
            collection_start is not None
            and collection_end is not None
            and (pod_logs or "event" in resource.lower() or "log" in resource.lower())
        ):
            temporal_scope = TemporalScope.WINDOW
        else:
            temporal_scope = TemporalScope.SNAPSHOT
        metadata.append(
            CollectionMetadata(
                domain=f"pod-logs/{resource}" if pod_logs else resource,
                state=state,
                collected_at=collected_at,
                collection_start=collection_start,
                collection_end=collection_end,
                timezone=timezone_name,
                temporal_scope=temporal_scope,
                provenance=(
                    EvidenceProvenance(
                        source_file=source_file,
                        field_path=(
                            f"sources[namespace={namespace},resource={resource}]"
                        ),
                        resource_kind=resource,
                        namespace=namespace,
                    ),
                ),
                freshness_seconds=freshness_seconds,
                completeness=_completeness(resource_sources, []),
                limitation=(
                    f"Estado da coleta para {resource}: "
                    f"{_status_counts(resource_sources)}."
                    + (" previous_logs_not_available." if previous_unavailable else "")
                ),
            )
        )
    return metadata
