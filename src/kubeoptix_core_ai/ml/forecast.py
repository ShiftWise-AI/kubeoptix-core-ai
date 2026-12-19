"""Previsão local, explicável e conservadora para séries operacionais."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Literal

import numpy as np

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.ml.config import MLConfig
from kubeoptix_core_ai.ml.findings_builder import MLFindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.metrics import MetricSeries
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import Workload
from kubeoptix_core_ai.normalize.ownership import workload_name_from_pod

ForecastResource = Literal["cpu", "memory", "storage"]


@dataclass(frozen=True)
class SeriesPoint:
    timestamp: datetime
    value: float


@dataclass(frozen=True)
class ForecastResult:
    resource: ForecastResource
    target_kind: str
    target_name: str
    sample_count: int
    horizon_steps: int
    point_forecast: float
    lower_bound: float
    upper_bound: float
    mae: float
    mape: float | None
    interval_coverage: float
    regularity: float
    drift_ratio: float
    quality: Literal["good", "limited", "poor"]

    @property
    def usable_for_risk(self) -> bool:
        return self.quality in {"good", "limited"} and self.regularity >= 0.6


@dataclass(frozen=True)
class _Series:
    resource: ForecastResource
    target_kind: str
    target_name: str
    points: tuple[SeriesPoint, ...]
    sources: tuple[DataSourceRef, ...]


def analyze_forecasts(
    ctx: AnalysisContext,
    config: MLConfig,
    builder: MLFindingBuilder,
) -> tuple[str, ...]:
    """Adiciona forecasts e riscos; retorna limitações observadas."""
    limitations: list[str] = []
    for workload in ctx.workloads:
        for resource in ("cpu", "memory"):
            series = _workload_series(workload, ctx.metric_series, resource)
            result = _forecast_series_if_eligible(series, config)
            if result is None:
                continue
            _add_forecast_finding(ctx.namespace, series, result, builder)
            _add_drift_finding(ctx.namespace, series, result, config, builder)
            _add_capacity_risk(
                ctx.namespace,
                workload,
                series,
                result,
                builder,
            )

    for pvc in ctx.pvcs:
        series = _storage_series(ctx.namespace, pvc.name, ctx.metric_series)
        result = _forecast_series_if_eligible(series, config)
        if result is None:
            continue
        _add_forecast_finding(ctx.namespace, series, result, builder)
        _add_drift_finding(ctx.namespace, series, result, config, builder)
        capacity = pvc.capacity or pvc.storage_request
        if capacity is not None:
            _add_storage_risk(
                ctx.namespace,
                series,
                result,
                float(capacity.normalized_value),
                builder,
            )

    _add_event_risks(ctx, builder)

    eligible_series = _eligible_series_count(ctx, config)
    if eligible_series == 0:
        limitations.append(
            "Previsão omitida: nenhuma série temporal atingiu o mínimo configurável "
            f"de {config.min_series_points} amostras válidas. "
            "CPU/memória/storage continuam avaliados pelas regras determinísticas "
            "e por snapshots quando disponíveis."
        )
    else:
        limitations.append(
            f"Previsões geradas para {eligible_series} série(s) com horizonte de "
            f"{config.forecast_horizon_steps} passo(s). Recomendações não são "
            "aplicadas automaticamente e exigem rollback."
        )
    limitations.append(
        "A previsão não atribui separadamente impactos de rollout, mudança de "
        "configuração ou sazonalidade ausente na janela; confiança reduzida é "
        "refletida na qualidade e no intervalo."
    )
    return tuple(limitations)


def forecast_series(
    points: tuple[SeriesPoint, ...],
    *,
    resource: ForecastResource,
    target_kind: str,
    target_name: str,
    config: MLConfig,
) -> ForecastResult | None:
    """Prevê a última janela de uma série e publica métricas de calibração."""
    ordered = tuple(sorted(points, key=lambda point: point.timestamp))
    unique = _deduplicate_points(ordered)
    if len(unique) < config.min_series_points:
        return None
    values = np.array([point.value for point in unique], dtype=np.float64)
    if not np.all(np.isfinite(values)):
        return None

    quality_errors: list[float] = []
    quality_pct_errors: list[float] = []
    covered = 0
    evaluated = 0
    split = max(3, len(values) // 2)
    for index in range(split, len(values)):
        pred, low, high = _predict(
            values[:index],
            1,
            seasonal_period=config.seasonal_period,
        )
        actual = float(values[index])
        quality_errors.append(abs(actual - float(pred[-1])))
        if actual != 0:
            quality_pct_errors.append(abs(actual - float(pred[-1])) / abs(actual))
        if float(low[-1]) <= actual <= float(high[-1]):
            covered += 1
        evaluated += 1

    mae = float(np.mean(quality_errors)) if quality_errors else 0.0
    mape = float(np.mean(quality_pct_errors)) if quality_pct_errors else None
    coverage = covered / evaluated if evaluated else 0.0
    regularity = _regularity(unique)
    predictions, lower, upper = _predict(
        values,
        config.forecast_horizon_steps,
        seasonal_period=config.seasonal_period,
    )
    drift = _drift_ratio(values)
    quality = _quality_label(mape, coverage, regularity)
    return ForecastResult(
        resource=resource,
        target_kind=target_kind,
        target_name=target_name,
        sample_count=len(unique),
        horizon_steps=config.forecast_horizon_steps,
        point_forecast=float(predictions[-1]),
        lower_bound=max(0.0, float(lower[-1])),
        upper_bound=max(0.0, float(upper[-1])),
        mae=mae,
        mape=mape,
        interval_coverage=coverage,
        regularity=regularity,
        drift_ratio=drift,
        quality=quality,
    )


def _workload_series(
    workload: Workload,
    explicit_series: tuple[MetricSeries, ...],
    resource: ForecastResource,
) -> _Series:
    explicit = tuple(
        series
        for series in explicit_series
        if series.namespace == workload.namespace
        and series.target_kind == "workload"
        and series.target_name == workload.name
        and series.resource == resource
    )
    if explicit:
        return _merge_explicit_series(
            resource, "workload", workload.name, explicit
        )

    samples_by_time: dict[datetime, list[float]] = defaultdict(list)
    sources: dict[str, DataSourceRef] = {}
    for snapshot in workload.metrics:
        timestamp = _parse_timestamp(snapshot.timestamp)
        if timestamp is None:
            continue
        total = 0.0
        valid = False
        for container in snapshot.containers:
            quantity = (
                container.cpu_usage if resource == "cpu" else container.memory_usage
            )
            if quantity is not None:
                total += quantity.normalized_value
                valid = True
        if valid:
            samples_by_time[timestamp].append(total)
            sources[snapshot.source.file_path] = snapshot.source
    points = tuple(
        SeriesPoint(timestamp=timestamp, value=float(np.mean(values)))
        for timestamp, values in sorted(samples_by_time.items())
    )
    return _Series(
        resource=resource,
        target_kind="workload",
        target_name=workload.name,
        points=points,
        sources=tuple(sources.values()),
    )


def _storage_series(
    namespace: str,
    pvc_name: str,
    explicit_series: tuple[MetricSeries, ...],
) -> _Series:
    matching = tuple(
        series
        for series in explicit_series
        if series.namespace == namespace
        and series.target_kind == "pvc"
        and series.target_name == pvc_name
        and series.resource == "storage"
    )
    return _merge_explicit_series("storage", "pvc", pvc_name, matching)


def _merge_explicit_series(
    resource: ForecastResource,
    target_kind: str,
    target_name: str,
    series_items: tuple[MetricSeries, ...],
) -> _Series:
    by_time: dict[datetime, list[float]] = defaultdict(list)
    sources: dict[str, DataSourceRef] = {}
    for series in series_items:
        sources[series.source.file_path] = series.source
        for sample in series.samples:
            timestamp = _parse_timestamp(sample.timestamp)
            if timestamp is not None:
                by_time[timestamp].append(sample.value)
    points = tuple(
        SeriesPoint(timestamp=timestamp, value=float(np.mean(values)))
        for timestamp, values in sorted(by_time.items())
    )
    return _Series(
        resource,
        target_kind,
        target_name,
        points,
        tuple(sources.values()),
    )


def _deduplicate_points(
    points: tuple[SeriesPoint, ...],
) -> tuple[SeriesPoint, ...]:
    grouped: dict[datetime, list[float]] = defaultdict(list)
    for point in points:
        grouped[point.timestamp].append(point.value)
    return tuple(
        SeriesPoint(timestamp, float(np.mean(values)))
        for timestamp, values in sorted(grouped.items())
    )


def _parse_timestamp(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def _predict(
    values: np.ndarray,
    horizon: int,
    *,
    seasonal_period: int | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    x = np.arange(len(values), dtype=np.float64)
    slope, intercept = np.polyfit(x, values, 1)
    fitted = intercept + slope * x
    residual = values - fitted

    seasonal: np.ndarray | None = None
    if (
        seasonal_period is not None
        and len(values) >= seasonal_period * 3
    ):
        seasonal = np.zeros(seasonal_period, dtype=np.float64)
        counts = np.zeros(seasonal_period, dtype=np.int64)
        for index, value in enumerate(residual):
            phase = index % seasonal_period
            seasonal[phase] += value
            counts[phase] += 1
        seasonal = np.divide(
            seasonal,
            counts,
            out=np.zeros_like(seasonal),
            where=counts > 0,
        )
        fitted = fitted + np.array(
            [seasonal[index % seasonal_period] for index in range(len(values))]
        )
        residual = values - fitted

    future_x = np.arange(len(values), len(values) + horizon, dtype=np.float64)
    point = intercept + slope * future_x
    if seasonal is not None:
        point += np.array(
            [seasonal[int(index) % seasonal_period] for index in future_x]
        )

    degrees = max(1, len(values) - 2)
    sigma = float(np.sqrt(np.sum(residual**2) / degrees))
    center = float(np.mean(x))
    sxx = float(np.sum((x - center) ** 2)) or 1.0
    leverage = 1.0 + (1.0 / len(values)) + ((future_x - center) ** 2 / sxx)
    margin = 1.96 * sigma * np.sqrt(leverage)
    return point, point - margin, point + margin


def _regularity(points: tuple[SeriesPoint, ...]) -> float:
    if len(points) < 3:
        return 0.0
    deltas = np.array(
        [
            (current.timestamp - previous.timestamp).total_seconds()
            for previous, current in zip(points, points[1:])
        ],
        dtype=np.float64,
    )
    positive = deltas[deltas > 0]
    if positive.size == 0:
        return 0.0
    median = float(np.median(positive))
    if median <= 0:
        return 0.0
    return float(np.mean(np.minimum(positive / median, median / positive)))


def _drift_ratio(values: np.ndarray) -> float:
    recent_count = max(2, len(values) // 4)
    baseline = values[:-recent_count]
    recent = values[-recent_count:]
    if baseline.size == 0:
        return 0.0
    baseline_mean = float(np.mean(baseline))
    denominator = max(abs(baseline_mean), 1e-12)
    return float((np.mean(recent) - baseline_mean) / denominator)


def _quality_label(
    mape: float | None,
    coverage: float,
    regularity: float,
) -> Literal["good", "limited", "poor"]:
    if regularity < 0.4:
        return "poor"
    if mape is not None and mape <= 0.15 and coverage >= 0.8:
        return "good"
    if mape is not None and mape <= 0.50 and coverage >= 0.5:
        return "limited"
    return "poor"


def _forecast_series_if_eligible(
    series: _Series,
    config: MLConfig,
) -> ForecastResult | None:
    if not series.points:
        return None
    return forecast_series(
        series.points,
        resource=series.resource,
        target_kind=series.target_kind,
        target_name=series.target_name,
        config=config,
    )


def _add_forecast_finding(
    namespace: str,
    series: _Series,
    result: ForecastResult,
    builder: MLFindingBuilder,
) -> None:
    confidence = Confidence.MEDIUM if result.quality == "good" else Confidence.LOW
    mape = f"{result.mape:.1%}" if result.mape is not None else "N/A"
    builder.add(
        category="MLFORECAST",
        severity=Severity.INFO,
        confidence=confidence,
        namespace=namespace,
        workload=series.target_name if series.target_kind == "workload" else None,
        evidence=(
            EvidenceItem(
                description="Horizonte e intervalo de confiança",
                value=(
                    f"{result.horizon_steps} passo(s), ponto={_format_value(result.resource, result.point_forecast)}, "
                    f"IC95%=[{_format_value(result.resource, result.lower_bound)}, "
                    f"{_format_value(result.resource, result.upper_bound)}]"
                ),
            ),
            EvidenceItem(
                description="Qualidade de backtesting",
                value=(
                    f"qualidade={result.quality}, amostras={result.sample_count}, "
                    f"MAE={_format_value(result.resource, result.mae)}, "
                    f"MAPE={mape}, coberturaIC={result.interval_coverage:.1%}, "
                    f"regularidade={result.regularity:.1%}"
                ),
            ),
            EvidenceItem(
                description="Drift observado na janela",
                value=f"{result.drift_ratio:+.1%}",
            ),
        ),
        analysis=(
            f"A série de {result.resource} para `{series.target_name}` projeta "
            f"{_format_value(result.resource, result.point_forecast)} ao fim de "
            f"{result.horizon_steps} passo(s)."
        ),
        impact=(
            "Estimativa de curto prazo, não confirmação de incidente ou garantia "
            "de comportamento futuro."
        ),
        recommendation=(
            "Validar a previsão contra novas amostras; não automatizar mudança de "
            "recursos somente com este sinal."
            if result.quality != "poor"
            else "Manter a análise determinística como fonte primária; o forecast "
            "tem qualidade insuficiente para sustentar ação."
        ),
        limitation=(
            "Previsão local baseada em tendência e sazonalidade configurável. "
            "Mudanças abruptas, rollout e tráfego não observados podem invalidá-la."
        ),
        sources=series.sources,
    )


def _add_drift_finding(
    namespace: str,
    series: _Series,
    result: ForecastResult,
    config: MLConfig,
    builder: MLFindingBuilder,
) -> None:
    if abs(result.drift_ratio) < config.drift_threshold:
        return
    builder.add(
        category="MLDRIFT",
        severity=Severity.INFO,
        confidence=Confidence.LOW,
        namespace=namespace,
        workload=series.target_name if series.target_kind == "workload" else None,
        evidence=(
            EvidenceItem(
                description="Mudança relativa recente",
                value=(
                    f"drift={result.drift_ratio:+.1%}, "
                    f"limiar={config.drift_threshold:.1%}"
                ),
            ),
            EvidenceItem(
                description="Qualidade do forecast",
                value=result.quality,
            ),
        ),
        analysis=(
            f"A média recente de {result.resource} em `{series.target_name}` "
            f"mudou {result.drift_ratio:+.1%} em relação à parte anterior da série."
        ),
        impact="Pode refletir mudança de carga, rollout ou alteração de configuração.",
        recommendation=(
            "Correlacionar com rollout, HPA, eventos e SLO antes de recalibrar "
            "o baseline; reverter a mudança somente após validar o efeito."
        ),
        limitation=(
            "Drift estatístico não distingue alteração legítima de degradação."
        ),
        sources=series.sources,
    )


def _add_capacity_risk(
    namespace: str,
    workload: Workload,
    series: _Series,
    result: ForecastResult,
    builder: MLFindingBuilder,
) -> None:
    if not result.usable_for_risk:
        return
    if result.resource == "cpu":
        configured = tuple(
            container.cpu_limit
            for container in workload.containers
            if container.cpu_limit is not None
        )
        risk_name = "saturation"
    elif result.resource == "memory":
        configured = tuple(
            container.memory_limit
            for container in workload.containers
            if container.memory_limit is not None
        )
        risk_name = "OOM"
    else:
        return
    if len(configured) != len(workload.containers):
        return
    capacity = float(sum(item.normalized_value for item in configured))
    if capacity <= 0 or result.upper_bound <= capacity:
        return
    builder.add(
        category="MLRISK",
        severity=Severity.LOW,
        confidence=Confidence.LOW,
        namespace=namespace,
        workload=workload.name,
        evidence=(
            EvidenceItem(
                description=f"Risco {risk_name}",
                value=(
                    f"IC95% superior={_format_value(result.resource, result.upper_bound)}, "
                    f"limite por pod={_format_value(result.resource, capacity)}"
                ),
            ),
            EvidenceItem(
                description="Calibração",
                value=(
                    f"qualidade={result.quality}, "
                    f"coberturaIC={result.interval_coverage:.1%}"
                ),
            ),
        ),
        analysis=(
            f"O intervalo de confiança projetado de {result.resource} "
            f"ultrapassa o limite configurado; risco potencial de {risk_name}."
        ),
        impact=(
            "O workload pode sofrer throttling, término de container ou degradação "
            "se a tendência persistir."
        ),
        recommendation=(
            "Executar uma mudança pequena e reversível em canário, observar "
            "métricas/HPA por toda a janela e reverter ao primeiro sinal de regressão."
        ),
        limitation=(
            "Hipótese de curto prazo; outlier ou IC95% acima do limite não comprova "
            "incidente."
        ),
        sources=series.sources + (workload.source,),
    )


def _add_storage_risk(
    namespace: str,
    series: _Series,
    result: ForecastResult,
    capacity: float,
    builder: MLFindingBuilder,
) -> None:
    if not result.usable_for_risk or capacity <= 0 or result.upper_bound <= capacity:
        return
    builder.add(
        category="MLRISK",
        severity=Severity.LOW,
        confidence=Confidence.LOW,
        namespace=namespace,
        evidence=(
            EvidenceItem(
                description="Risco de saturation em storage",
                value=(
                    f"IC95% superior={_format_value('storage', result.upper_bound)}, "
                    f"capacidade={_format_value('storage', capacity)}"
                ),
            ),
        ),
        analysis=(
            f"O PVC `{series.target_name}` pode aproximar-se da capacidade no "
            f"horizonte de {result.horizon_steps} passo(s)."
        ),
        impact="Crescimento futuro pode esgotar espaço disponível.",
        recommendation=(
            "Validar retenção e crescimento; ampliar storage em etapa pequena "
            "com backup e plano de reversão testado."
        ),
        limitation="A previsão não confirma ocupação futura nem tempo exato de exaustão.",
        sources=series.sources,
    )


def _add_event_risks(
    ctx: AnalysisContext,
    builder: MLFindingBuilder,
) -> None:
    for workload in ctx.workloads:
        desired = workload.hpa.current_replicas if workload.hpa else None
        desired = desired or workload.replicas_desired
        ready = workload.replicas_ready
        readiness_gap = (
            desired is not None
            and ready is not None
            and desired > ready
        )
        events = [
            event
            for event in ctx.events
            if (
                event.involved_name
                in {workload.name, workload.hpa.name if workload.hpa else ""}
                or (
                    event.involved_kind == "Pod"
                    and workload_name_from_pod(event.involved_name or "")
                    == workload.name
                )
            )
        ]
        pending_count = sum(
            (event.count or 1)
            for event in events
            if (event.reason or "") in {
                "FailedScheduling",
                "PodSchedulingGated",
                "FailedCreate",
            }
        )
        if readiness_gap and pending_count:
            builder.add(
                category="MLRISK",
                severity=Severity.LOW,
                confidence=Confidence.LOW,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Sinal de Pending persistente",
                        value=f"ready={ready}, referência={desired}, eventos={pending_count}",
                    ),
                ),
                analysis=(
                    f"`{workload.name}` apresenta gap de prontidão e eventos de "
                    "scheduling; novos Pods podem permanecer Pending."
                ),
                impact="Capacidade efetiva pode ficar abaixo da desejada.",
                recommendation=(
                    "Corrigir um único fator de scheduling em canário e reverter "
                    "se o readiness ou a distribuição degradar."
                ),
                limitation=(
                    "Eventos são parciais; a repetição não comprova persistência "
                    "fora da janela coletada."
                ),
                sources=tuple(event.source for event in events),
            )

        rollout_count = sum(
            (event.count or 1)
            for event in events
            if (event.reason or "") in {
                "FailedCreate",
                "Unhealthy",
                "BackOff",
                "OOMKilling",
            }
        )
        if readiness_gap and rollout_count:
            builder.add(
                category="MLRISK",
                severity=Severity.LOW,
                confidence=Confidence.LOW,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Sinal de risco de rollout",
                        value=(
                            f"ready={ready}, referência={desired}, "
                            f"eventos={rollout_count}, strategy={workload.update_strategy or 'unknown'}"
                        ),
                    ),
                ),
                analysis=(
                    f"O rollout de `{workload.name}` pode degradar disponibilidade "
                    "porque ainda há gap de prontidão e sinais de falha."
                ),
                impact="A capacidade disponível pode permanecer reduzida.",
                recommendation=(
                    "Pausar ou reverter o rollout, aplicar a próxima tentativa em "
                    "lote pequeno e exigir probes/HPA saudáveis antes de avançar."
                ),
                limitation=(
                    "Sinal de risco baseado na janela do snapshot, não previsão "
                    "garantida da duração do rollout."
                ),
                sources=tuple(event.source for event in events),
            )

def _eligible_series_count(ctx: AnalysisContext, config: MLConfig) -> int:
    count = 0
    for workload in ctx.workloads:
        for resource in ("cpu", "memory"):
            if _forecast_series_if_eligible(
                _workload_series(workload, ctx.metric_series, resource),
                config,
            ) is not None:
                count += 1
    for pvc in ctx.pvcs:
        if _forecast_series_if_eligible(
            _storage_series(ctx.namespace, pvc.name, ctx.metric_series),
            config,
        ) is not None:
            count += 1
    return count


def _format_value(resource: ForecastResource, value: float) -> str:
    if resource == "cpu":
        return f"{value:.1f}m"
    unit = 1024**3
    if abs(value) >= unit:
        return f"{value / unit:.2f}Gi"
    return f"{value / 1024**2:.2f}Mi"
