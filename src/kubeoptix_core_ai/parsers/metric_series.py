"""Parser de séries temporais normalizadas fornecidas pelo Havaster."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.metrics import MetricSeries, MetricSeriesSample
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef, source_from_document
from kubeoptix_core_ai.normalize.quantities import (
    parse_cpu_quantity,
    parse_memory_quantity,
)
from kubeoptix_core_ai.parsers.base import load_yaml_file


def parse_metric_series(file_path: Path) -> MetricSeries:
    """Interpreta um arquivo ``MetricSeries``.

    O contrato usa ``spec.samples`` com ``timestamp`` e ``value``. Os aliases
    ``workload``/``pvc`` e ``series`` aceitam variações compatíveis do coletor.
    """
    document = load_yaml_file(file_path)
    if document.get("kind") != "MetricSeries":
        raise ParseError(
            f"kind esperado 'MetricSeries', encontrado {document.get('kind')!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    if not isinstance(metadata, dict) or not isinstance(spec, dict):
        raise ParseError("metadata e spec devem ser objetos", file_path=file_path)

    namespace = str(metadata.get("namespace") or source.namespace or "")
    name = str(metadata.get("name") or file_path.stem)
    resource = str(spec.get("resource") or spec.get("type") or "").lower()
    if resource == "mem":
        resource = "memory"
    if resource not in {"cpu", "memory", "storage"}:
        raise ParseError(
            f"resource deve ser cpu, memory ou storage, encontrado {resource!r}",
            file_path=file_path,
        )

    target = spec.get("target") or {}
    if not isinstance(target, dict):
        target = {}
    workload_name = spec.get("workload") or spec.get("workload_name")
    pvc_name = spec.get("pvc") or spec.get("pvc_name")
    target_kind_raw = str(target.get("kind") or "").lower()
    target_name_raw = target.get("name")
    if target_kind_raw in {
        "deployment",
        "statefulset",
        "daemonset",
        "job",
        "cronjob",
        "workload",
    }:
        workload_name = target_name_raw or workload_name
    elif target_kind_raw in {"pvc", "persistentvolumeclaim"}:
        pvc_name = target_name_raw or pvc_name

    if bool(workload_name) == bool(pvc_name):
        raise ParseError(
            "MetricSeries deve indicar exatamente um workload ou PVC em spec.target",
            file_path=file_path,
        )
    target_kind = "workload" if workload_name else "pvc"
    target_name = str(workload_name or pvc_name)

    raw_samples = spec.get("samples", spec.get("series", []))
    if not isinstance(raw_samples, (list, tuple)):
        raise ParseError("spec.samples deve ser uma lista", file_path=file_path)
    samples: list[MetricSeriesSample] = []
    for index, raw in enumerate(raw_samples):
        parsed = _parse_sample(
            raw,
            resource=resource,
            source=source,
            file_path=file_path,
            index=index,
        )
        if parsed is not None:
            samples.append(parsed)
    if not samples:
        raise ParseError("MetricSeries não contém amostras válidas", file_path=file_path)

    return MetricSeries(
        name=name,
        namespace=namespace,
        resource=resource,
        metric=str(spec.get("metric") or f"{resource}_usage"),
        target_kind=target_kind,
        target_name=target_name,
        samples=tuple(samples),
        source=source,
    )


def _parse_sample(
    raw: Any,
    *,
    resource: str,
    source: DataSourceRef,
    file_path: Path,
    index: int,
) -> MetricSeriesSample | None:
    timestamp: Any
    value: Any
    if isinstance(raw, dict):
        timestamp = raw.get("timestamp") or raw.get("time") or raw.get("t")
        value = raw.get("value") or raw.get("v")
    elif isinstance(raw, (list, tuple)) and len(raw) >= 2:
        timestamp, value = raw[0], raw[1]
    else:
        return None
    if timestamp is None or value is None:
        return None

    field_ref = FieldRef(
        file_path=source.file_path,
        field_path=f"spec.samples[{index}].value",
        raw_value=str(value),
    )
    try:
        if resource == "cpu":
            normalized = (
                float(value)
                if isinstance(value, (int, float))
                else parse_cpu_quantity(
                    value,
                    source=source,
                    field_path=field_ref.field_path,
                ).normalized_value
            )
        else:
            normalized = (
                float(value)
                if isinstance(value, (int, float))
                else parse_memory_quantity(
                    value,
                    source=source,
                    field_path=field_ref.field_path,
                ).normalized_value
            )
    except ValueError as exc:
        raise ParseError(
            f"amostra {index} possui valor inválido para {resource}",
            file_path=file_path,
        ) from exc
    if normalized < 0:
        raise ParseError(
            f"amostra {index} possui valor negativo para {resource}",
            file_path=file_path,
        )
    try:
        return MetricSeriesSample(
            timestamp=str(timestamp),
            value=float(normalized),
        )
    except ValueError as exc:
        raise ParseError(
            f"amostra {index} possui timestamp ou valor inválido",
            file_path=file_path,
        ) from exc
