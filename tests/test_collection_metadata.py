from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path

from kubeoptix_core_ai.models.evidence import CollectionState, TemporalScope
from kubeoptix_core_ai.parsers.collection_metadata import load_collection_metadata
from kubeoptix_core_ai.report.markdown import _limitation_summary_rows


NAMESPACE = "example-ns-prd"


def _write_manifest(root: Path, run_id: str, manifest: dict) -> Path:
    path = root / "_collection-metadata" / f"run-{run_id}" / "manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_metric_series_source_has_series_temporal_scope(tmp_path: Path) -> None:
    _write_manifest(
        tmp_path,
        "series",
        {
            "schema_version": 1,
            "collection_start": "2026-12-18T10:00:00Z",
            "collection_end": "2026-12-18T11:00:00Z",
            "collection_status": "collected",
            "scope": {"namespaces": [NAMESPACE], "expected_artifacts": []},
            "sources": [
                {
                    "namespace": NAMESPACE,
                    "resource": "metric-series",
                    "status": "collected",
                }
            ],
        },
    )

    metadata = load_collection_metadata(tmp_path, NAMESPACE)
    series = next(item for item in metadata if item.domain == "metric-series")

    assert series.temporal_scope is TemporalScope.SERIES


def test_partial_pod_logs_are_one_limitation_without_losing_source_domains(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "logs", {
        "schema_version": 1, "scope": {"namespaces": [NAMESPACE]},
        "collection_status_reasons": ["previous_logs_not_available"],
        "sources": [
            {"namespace": NAMESPACE, "resource": pod, "command": command, "status": state}
            for pod in ("api-1", "api-2", "worker-1")
            for command, state in (("oc logs", "collected"), ("oc logs --previous", "not_available"))
        ],
    })
    metadata = load_collection_metadata(tmp_path, NAMESPACE)
    rows = [row for row in _limitation_summary_rows(metadata) if row[0].startswith("Logs de pods")]
    assert len(rows) == 1 and rows[0][0] == "Logs de pods (3 itens)"
    assert rows[0][1] == "Parcial"
    assert "previous_logs_not_available" in rows[0][2]
    assert {item.domain for item in metadata if item.domain.startswith("pod-logs/")} == {
        "pod-logs/api-1", "pod-logs/api-2", "pod-logs/worker-1",
    }


def test_loads_havaster_states_provenance_and_completeness(tmp_path: Path) -> None:
    now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    manifest_path = _write_manifest(
        tmp_path,
        "current",
        {
            "schema_version": 1,
            "collected_at": "2026-12-18T11:59:00Z",
            "collection_start": "2026-12-18T11:00:00Z",
            "collection_end": "2026-12-18T11:59:00Z",
            "timezone": "UTC",
            "freshness": {
                "observed_at": "2026-12-18T11:59:00Z",
                "expires_at": "2026-12-19T11:59:00Z",
            },
            "collection_status": "incomplete",
            "exit_code": 0,
            "scope": {
                "namespaces": [NAMESPACE],
                "other_namespaces_workloads": "out_of_scope",
                "operator_evidence": "not_configured",
                "expected_artifacts": [],
            },
            "sources": [
                {"namespace": NAMESPACE, "resource": "pods", "status": "collected"},
                {"namespace": NAMESPACE, "resource": "events", "status": "empty"},
                {
                    "namespace": NAMESPACE,
                    "resource": "resourcequotas",
                    "status": "collected",
                    "configuration_status": "not_configured",
                },
                {
                    "namespace": NAMESPACE,
                    "resource": "customresources",
                    "status": "not_available",
                },
            ],
        },
    )

    metadata = load_collection_metadata(tmp_path, NAMESPACE, now=now)
    by_domain = {item.domain: item for item in metadata}

    assert by_domain["collection_run"].state is CollectionState.PARTIAL
    assert by_domain["collection_run"].completeness == 0.75
    assert by_domain["namespace"].state is CollectionState.PARTIAL
    assert by_domain["namespace"].completeness == 0.75
    assert by_domain["namespace"].freshness_seconds == 60
    assert by_domain["namespace"].provenance[0].source_file == (
        manifest_path.relative_to(tmp_path).as_posix()
    )
    assert "1 indisponíveis" in (by_domain["namespace"].limitation or "")
    assert "consistência do manifesto deve ser verificada" in (
        by_domain["collection_run"].limitation or ""
    )
    assert by_domain["operator_evidence"].state is CollectionState.NOT_CONFIGURED
    assert by_domain["configuration:resourcequotas"].state is (
        CollectionState.NOT_CONFIGURED
    )
    assert by_domain["other_namespaces_workloads"].state is (
        CollectionState.OUT_OF_SCOPE
    )


def test_uses_only_the_latest_manifest_and_marks_expired_data(
    tmp_path: Path,
) -> None:
    base = {
        "schema_version": 1,
        "collected_at": "2026-12-18T10:00:00Z",
        "collection_start": "2026-12-18T09:00:00Z",
        "collection_end": "2026-12-18T10:00:00Z",
        "timezone": "UTC",
        "freshness": {
            "observed_at": "2026-12-18T10:00:00Z",
            "expires_at": "2026-12-18T11:00:00Z",
        },
        "scope": {
            "namespaces": [NAMESPACE],
            "expected_artifacts": [],
        },
    }
    older_path = _write_manifest(
        tmp_path,
        "older",
        {
            **base,
            "collection_status": "collected",
            "sources": [{"namespace": NAMESPACE, "status": "collected"}],
        },
    )
    latest_path = _write_manifest(
        tmp_path,
        "latest",
        {
            **base,
            "collection_status": "failed",
            "sources": [{"namespace": NAMESPACE, "status": "failed"}],
        },
    )
    os.utime(older_path, ns=(1_000_000_000, 1_000_000_000))
    os.utime(latest_path, ns=(2_000_000_000, 2_000_000_000))

    metadata = load_collection_metadata(
        tmp_path,
        NAMESPACE,
        now=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
    )
    by_domain = {item.domain: item for item in metadata}

    assert by_domain["collection_run"].state is CollectionState.EXPIRED
    assert by_domain["namespace"].state is CollectionState.EXPIRED
    assert by_domain["namespace"].provenance[0].source_file == (
        latest_path.relative_to(tmp_path).as_posix()
    )
    assert "1 com falha" in (by_domain["namespace"].limitation or "")


def test_missing_manifest_is_explicit(tmp_path: Path) -> None:
    metadata = load_collection_metadata(tmp_path, NAMESPACE)

    assert len(metadata) == 1
    assert metadata[0].state is CollectionState.ABSENT_IN_MANIFEST


def test_incomplete_reason_is_reported_without_false_inconsistency(
    tmp_path: Path,
) -> None:
    _write_manifest(
        tmp_path,
        "current",
        {
            "schema_version": 1,
            "collection_status": "incomplete",
            "collection_status_reasons": ["previous_logs_not_available"],
            "exit_code": 0,
            "scope": {"namespaces": [NAMESPACE], "expected_artifacts": []},
            "sources": [
                {"namespace": NAMESPACE, "status": "not_available"},
            ],
        },
    )

    metadata = load_collection_metadata(
        tmp_path,
        NAMESPACE,
        now=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
    )
    run = next(item for item in metadata if item.domain == "collection_run")

    assert run.state is CollectionState.PARTIAL
    assert "previous_logs_not_available" in (run.limitation or "")
    assert "consistência do manifesto deve ser verificada" not in (
        run.limitation or ""
    )
    assert any(p.field_path == "collection_status_reasons" for p in run.provenance)


def test_unauthorized_sources_remain_distinct(tmp_path: Path) -> None:
    _write_manifest(
        tmp_path,
        "unauthorized",
        {
            "schema_version": 1,
            "collection_status": "incomplete",
            "scope": {"namespaces": [NAMESPACE], "expected_artifacts": []},
            "sources": [
                {"namespace": NAMESPACE, "resource": "secrets", "status": "not_authorized"}
            ],
        },
    )

    metadata = load_collection_metadata(
        tmp_path,
        NAMESPACE,
        now=datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc),
    )
    by_domain = {item.domain: item for item in metadata}

    assert by_domain["namespace"].state is CollectionState.NOT_AUTHORIZED
    assert by_domain["namespace"].completeness == 0


def test_exposes_empty_disabled_and_failed_source_domains(tmp_path: Path) -> None:
    _write_manifest(
        tmp_path,
        "sources",
        {
            "schema_version": 1,
            "collection_start": "2026-12-18T10:00:00Z",
            "collection_end": "2026-12-18T10:05:00Z",
            "timezone": "UTC",
            "collection_status": "incomplete",
            "scope": {"namespaces": [NAMESPACE], "expected_artifacts": []},
            "sources": [
                {
                    "namespace": NAMESPACE,
                    "resource": "events",
                    "status": "empty",
                },
                {
                    "namespace": NAMESPACE,
                    "resource": "logs",
                    "status": "not_collected",
                    "configuration_status": "not_configured",
                },
                {
                    "namespace": NAMESPACE,
                    "resource": "previous_logs",
                    "status": "failed",
                },
            ],
        },
    )

    metadata = load_collection_metadata(
        tmp_path,
        NAMESPACE,
        now=datetime(2026, 12, 18, 10, 6, tzinfo=timezone.utc),
    )
    by_domain = {item.domain: item for item in metadata}

    assert by_domain["events"].state is CollectionState.EMPTY
    assert by_domain["events"].temporal_scope.value == "window"
    assert by_domain["logs"].state is CollectionState.NOT_CONFIGURED
    assert by_domain["previous_logs"].state is CollectionState.FAILED
