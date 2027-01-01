"""Testes de previsão explicável e guardrails da camada ML."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.ml.config import MLConfig
from kubeoptix_core_ai.ml.engine import MLEngine
from kubeoptix_core_ai.ml.findings_builder import MLFindingBuilder
from kubeoptix_core_ai.ml.forecast import SeriesPoint, analyze_forecasts, forecast_series
from kubeoptix_core_ai.models.metrics import MetricSeries, MetricSeriesSample
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle
from test_ml_engine import _mem, _workload

_SERIES_SOURCE = DataSourceRef(
    file_path="/tmp/cpu-series.yaml",
    resource_kind="MetricSeries",
    resource_name="api-cpu",
    namespace="ns-test",
)


def _points(values: list[float]) -> tuple[SeriesPoint, ...]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return tuple(
        SeriesPoint(timestamp=start + timedelta(minutes=index * 5), value=value)
        for index, value in enumerate(values)
    )


def _series(values: list[float]) -> MetricSeries:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return MetricSeries(
        name="api-cpu",
        namespace="ns-test",
        resource="cpu",
        metric="cpu_usage",
        target_kind="workload",
        target_name="api",
        samples=tuple(
            MetricSeriesSample(
                timestamp=(start + timedelta(minutes=index * 5)).isoformat(),
                value=value,
            )
            for index, value in enumerate(values)
        ),
        source=_SERIES_SOURCE,
    )


def test_forecast_honors_configurable_minimum_and_horizon() -> None:
    points = _points([100, 110, 120, 130])

    assert forecast_series(
        points,
        resource="cpu",
        target_kind="workload",
        target_name="api",
        config=MLConfig(min_series_points=5, forecast_horizon_steps=2),
    ) is None

    result = forecast_series(
        points,
        resource="cpu",
        target_kind="workload",
        target_name="api",
        config=MLConfig(min_series_points=4, forecast_horizon_steps=2),
    )

    assert result is not None
    assert result.horizon_steps == 2
    assert result.point_forecast == 150 or abs(result.point_forecast - 150) < 1e-9
    assert result.lower_bound <= result.point_forecast <= result.upper_bound
    assert result.mae >= 0
    assert result.quality == "good"


def test_temporal_analysis_reports_quality_drift_and_reversible_risk() -> None:
    workload = _workload("api", cpu_req=100, mem_req=128)
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="ns-test",
            workloads=(workload,),
            metric_series=(
                _series([100, 120, 140, 160, 180, 200, 220, 240]),
            ),
        ),
        nodes=(),
    )
    builder = MLFindingBuilder()

    limitations = analyze_forecasts(
        ctx,
        MLConfig(min_series_points=6, forecast_horizon_steps=3),
        builder,
    )

    findings = builder.findings
    forecast = next(item for item in findings if item.category == "MLFORECAST")
    risk = next(item for item in findings if item.category == "MLRISK")
    assert any("MAE=" in evidence.value for evidence in forecast.evidence if evidence.value)
    assert any("IC95%" in evidence.value for evidence in forecast.evidence if evidence.value)
    assert "reverter" in (risk.recommendation or "").lower()
    assert risk.severity.value == "LOW"
    assert risk.confidence.value == "LOW"
    assert any(item.category == "MLDRIFT" for item in findings)
    assert any("não são aplicadas automaticamente" in item for item in limitations)


def test_insufficient_series_falls_back_without_forecast_finding() -> None:
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="ns-test",
            workloads=(_workload("api"),),
            metric_series=(_series([100, 105, 110]),),
        ),
        nodes=(),
    )

    findings, limitations = MLEngine(MLConfig(min_series_points=6)).analyze(ctx)

    assert not any(item.category == "MLFORECAST" for item in findings)
    assert any("Previsão omitida" in item for item in limitations)


def test_role_and_environment_are_not_mixed_in_fleet_baseline() -> None:
    from kubeoptix_core_ai.ml.features import infer_workload_role
    from kubeoptix_core_ai.ml.fleet import build_fleet_baseline, fleet_is_usable

    production = tuple(
        _workload(f"api-{index}").model_copy(update={"namespace": f"payments-prd-{index}"})
        for index in range(8)
    )
    baseline = build_fleet_baseline(production)

    assert infer_workload_role(production[0]) == "service"
    assert baseline is not None
    assert not fleet_is_usable(baseline, "payments-dev", MLConfig())


def test_storage_forecast_reports_capacity_risk() -> None:
    gib = 1024**3
    source = _SERIES_SOURCE.model_copy(
        update={
            "file_path": "/tmp/database-storage.yaml",
            "resource_name": "database-storage",
        }
    )
    series = MetricSeries(
        name="database-storage",
        namespace="ns-test",
        resource="storage",
        metric="storage_used",
        target_kind="pvc",
        target_name="database",
        samples=tuple(
            MetricSeriesSample(
                timestamp=(
                    datetime(2026, 1, 1, tzinfo=timezone.utc)
                    + timedelta(minutes=index * 5)
                ).isoformat(),
                value=value,
            )
            for index, value in enumerate(
                [8 * gib, 9 * gib, 10 * gib, 11 * gib, 12 * gib, 13 * gib]
            )
        ),
        source=source,
    )
    pvc = PersistentVolumeClaimSpec(
        name="database",
        namespace="ns-test",
        capacity=_mem(14 * 1024),
        source=source,
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="ns-test",
            workloads=(),
            pvcs=(pvc,),
            metric_series=(series,),
        ),
        nodes=(),
    )
    builder = MLFindingBuilder()

    analyze_forecasts(ctx, MLConfig(min_series_points=6), builder)

    storage_risk = next(
        item
        for item in builder.findings
        if item.category == "MLRISK" and "PVC `database`" in item.analysis
    )
    assert storage_risk.confidence.value == "LOW"
    assert "reversão" in (storage_risk.recommendation or "")


def test_event_signals_emit_pending_and_rollout_risks_without_forecast() -> None:
    workload = _workload("api", replicas=3).model_copy(
        update={"replicas_ready": 1, "replicas_available": 1}
    )
    event_source = _SERIES_SOURCE.model_copy(
        update={
            "file_path": "/tmp/events.yaml",
            "resource_kind": "Event",
            "resource_name": "api-events",
        }
    )
    events = (
        EventSpec(
            name="pending",
            namespace="ns-test",
            reason="FailedScheduling",
            count=2,
            involved_kind="Pod",
            involved_name="api-7dd76c8686-g7z2n",
            source=event_source,
        ),
        EventSpec(
            name="unhealthy",
            namespace="ns-test",
            reason="Unhealthy",
            count=2,
            involved_kind="Pod",
            involved_name="api-7dd76c8686-g7z2n",
            source=event_source,
        ),
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="ns-test",
            workloads=(workload,),
            events=events,
        ),
        nodes=(),
    )

    findings, _ = MLEngine(MLConfig(min_series_points=6)).analyze(ctx)
    analyses = "\n".join(
        finding.analysis for finding in findings if finding.category == "MLRISK"
    )

    assert "Pending" in analyses
    assert "rollout" in analyses
