"""Análise de Events do namespace (somente evidência coletada)."""

from __future__ import annotations

from collections import defaultdict

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.inventory import EventSpec

_HIGH_REASONS = frozenset(
    {
        "FailedGetResourceMetric",
        "FailedAttachVolume",
        "FailedMount",
        "FailedScheduling",
        "BackOff",
        "CrashLoopBackOff",
        "OOMKilling",
        "OOMKilled",
    }
)
_MEDIUM_REASONS = frozenset(
    {
        "Unhealthy",
        "ProbeWarning",
    }
)
_CRITICAL_REASONS = frozenset({"OOMKilling", "OOMKilled"})
_HPA_REASONS = frozenset(
    {
        "FailedGetResourceMetric",
        "FailedComputeMetricsReplicas",
        "FailedRescale",
    }
)
_VOLUME_REASONS = frozenset(
    {
        "FailedAttachVolume",
        "FailedMount",
        "VolumeResizeFailed",
        "ProvisioningFailed",
        "ExternalProvisioning",
    }
)
_SCHEDULING_REASONS = frozenset(
    {
        "FailedScheduling",
        "PodSchedulingGated",
    }
)


def _event_count(event: EventSpec) -> int:
    return event.count if event.count is not None else 1


def _signal_for_event(event: EventSpec) -> str:
    reason = event.reason or ""
    message = (event.message or "").lower()
    if reason in _CRITICAL_REASONS or "oomkill" in message or "out of memory" in message:
        return "oom"
    if reason in _HPA_REASONS:
        return "hpa"
    if reason in _VOLUME_REASONS or "volume" in message and "fail" in message:
        return "volume"
    if reason in {"Unhealthy", "ProbeWarning"}:
        return "probe"
    if reason in _SCHEDULING_REASONS:
        return "scheduling"
    return "event"


def _severity_for_event(event: EventSpec) -> Severity:
    reason = event.reason or ""
    signal = _signal_for_event(event)
    if signal == "oom":
        return Severity.CRITICAL
    if reason in _HIGH_REASONS or signal in {"hpa", "volume", "scheduling"}:
        return Severity.HIGH
    if reason in _MEDIUM_REASONS or signal == "probe":
        return Severity.MEDIUM
    return Severity.LOW


def _hpa_failure_cause(event: EventSpec) -> str:
    if event.reason not in _HPA_REASONS:
        return ""
    message = (event.message or "").lower()
    if "resource metrics api" in message or "pods.metrics.k8s.io" in message:
        return "metrics-api"
    if "missing request for " in message:
        return "missing-request"
    return ""


def analyze_events(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    namespace = ctx.namespace
    warnings = [
        event
        for event in ctx.events
        if (event.event_type or "").lower() == "warning" and event.reason
    ]
    if not warnings:
        return

    grouped: dict[tuple[str, str, str, str], list[EventSpec]] = defaultdict(list)
    for event in warnings:
        key = (
            event.reason or "Unknown",
            event.involved_kind or "—",
            event.involved_name or "—",
            _hpa_failure_cause(event),
        )
        grouped[key].append(event)

    for (reason, kind, name, hpa_cause), events in sorted(grouped.items()):
        total_count = sum(_event_count(event) for event in events)
        sample = events[0]
        workload = ctx.event_workload_name(sample)
        message = (sample.message or "").replace("\n", " ")
        if len(message) > 220:
            message = message[:217] + "..."
        temporal_valid = all(event.temporal_window_valid for event in events)
        limitations = sorted({event.limitation for event in events})
        event_label = "Evento Warning" if len(events) == 1 else "Eventos Warning"

        builder.add(
            category="EVENT",
            rule_id=f"EVENT-HPA-{hpa_cause.upper()}" if hpa_cause else None,
            severity=_severity_for_event(sample),
            confidence=Confidence.HIGH if temporal_valid else Confidence.LOW,
            namespace=namespace,
            workload=workload,
            evidence=(
                EvidenceItem(
                    description="Evento Warning agregado",
                    value=(
                        f"reason={reason}, involved={kind}/{name}, "
                        f"ocorrências={total_count}, arquivos={len(events)}"
                    ),
                    file_path=sample.source.file_path,
                ),
                EvidenceItem(
                    description="Mensagem (amostra)",
                    value=message or "—",
                    file_path=sample.source.file_path,
                ),
            ),
            analysis=(
                f"{len(events)} {event_label} `{reason}` em `{kind}/{name}` "
                f"(contagem acumulada {total_count})."
            ),
            impact=_impact_for_reason(reason, sample, hpa_cause),
            recommendation=_recommendation_for_reason(reason, sample, hpa_cause),
            limitation=" ".join(limitations),
            sources=tuple(event.source for event in events),
        )


def _impact_for_reason(reason: str, event: EventSpec, hpa_cause: str) -> str:
    signal = _signal_for_event(event)
    if signal == "hpa":
        if hpa_cause == "metrics-api":
            return "A falha na API de métricas de recursos pode impedir o HPA de calcular a escala."
        return "HPA pode não escalar por falta de métrica de CPU/memória."
    if signal == "volume":
        return "Pod pode permanecer Pending/não pronto por falha de volume."
    if signal == "probe":
        return "Probe de saúde falhou; tráfego ou reinícios podem ser afetados."
    if signal == "scheduling":
        return "Pod pode permanecer Pending por restrições de scheduling ou capacidade."
    if reason in {"BackOff", "CrashLoopBackOff"}:
        return "Container não permanece em execução."
    if signal == "oom":
        return "Processo encerrado por falta de memória."
    return "Evento Warning observado no namespace."


def _recommendation_for_reason(reason: str, event: EventSpec, hpa_cause: str) -> str:
    signal = _signal_for_event(event)
    if signal == "hpa":
        if hpa_cause == "metrics-api":
            return "Verificar a disponibilidade da API `metrics.k8s.io` e do Metrics Server ou adaptador de métricas no cluster."
        if hpa_cause == "missing-request":
            return "Definir o request de CPU ou memória indicado na mensagem do HPA, se estiver ausente."
        return "Investigar a causa da falha de escala nas condições e nos eventos do HPA."
    if signal == "volume":
        return "Verificar PVC, StorageClass e se o volume está montado em um único nó."
    if signal == "probe":
        return "Ajustar probes (path, timeout, initialDelay) com base na falha observada."
    if signal == "scheduling":
        return "Correlacionar requests, taints, afinidade, topology e capacidade dos worknodes."
    if reason in {"BackOff", "CrashLoopBackOff"}:
        return "Inspecionar logs do container e causa do exit code."
    if signal == "oom":
        return "Aumentar memory limit/request após validar o uso real."
    return "Investigar o Evento Warning no namespace."
