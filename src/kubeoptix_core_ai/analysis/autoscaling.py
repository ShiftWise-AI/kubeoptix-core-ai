"""Análise baseada em configuração e status de HPAs."""

from __future__ import annotations

import re

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.workload import HPACondition, HPASpec

_UTILIZATION_METRIC = re.compile(r"^(cpu|memory):\d+(?:\.\d+)?%$")
_SCALING_REASONS = frozenset(
    {
        "SuccessfulRescale",
        "FailedRescale",
        "ScalingLimited",
    }
)


def _hpa_status_present(hpa: HPASpec) -> bool:
    return any(
        value is not None
        for value in (
            hpa.current_replicas,
            hpa.desired_replicas,
            hpa.last_scale_time,
            hpa.observed_generation,
        )
    ) or bool(hpa.current_metrics or hpa.conditions)


def _condition_impact(condition: HPACondition) -> str | None:
    metrics_unavailable = condition.reason == "FailedGetResourceMetric" or (
        condition.message and "metrics.k8s.io" in condition.message.lower()
    )
    if (
        condition.condition_type == "ScalingActive"
        and condition.status.lower() == "false"
        and metrics_unavailable
    ):
        return (
            "O HPA não consegue calcular as réplicas desejadas nem escalar o workload "
            "dinamicamente enquanto as métricas de recursos permanecem indisponíveis."
        )
    return None


def analyze_autoscaling(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    for workload in ctx.workloads:
        hpa = workload.hpa
        if hpa is None:
            continue

        evidence = [
            EvidenceItem(
                description="HPA associado ao workload",
                value=hpa.name,
                file_path=hpa.source.file_path,
            )
        ]
        sources = (hpa.source, workload.source)

        if not _hpa_status_present(hpa):
            builder.add(
                category="HPA",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=tuple(evidence)
                + (
                    EvidenceItem(
                        description="Status do HPA",
                        value="indisponível nos dados coletados",
                        file_path=hpa.source.file_path,
                    ),
                ),
                analysis=(
                    f"O HPA `{hpa.name}` possui configuração declarada, mas seu "
                    "status não está disponível no snapshot."
                ),
                limitation=(
                    "Sem status, não é possível avaliar operação, condições ou "
                    "relação entre réplicas atuais e desejadas."
                ),
                sources=sources,
            )

        for metric in hpa.metrics:
            if not _UTILIZATION_METRIC.fullmatch(metric):
                continue
            resource = metric.partition(":")[0]
            missing = [
                container.name
                for container in workload.containers
                if getattr(container, f"{resource}_request") is None
            ]
            if workload.containers and missing:
                builder.add(
                    category="HPA",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.HIGH,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    evidence=tuple(evidence)
                    + (
                        EvidenceItem(
                            description=f"Target de {resource} por utilização",
                            value=metric,
                            file_path=hpa.source.file_path,
                        ),
                        EvidenceItem(
                            description=f"Containers sem {resource} request",
                            value=", ".join(missing),
                            file_path=workload.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"O HPA `{hpa.name}` usa percentuais de {resource}, mas "
                        "um ou mais containers não declaram o request correspondente."
                    ),
                    impact=(
                        "A utilização do recurso pode não ser calculada pelo HPA "
                        "enquanto os requests necessários estiverem ausentes."
                    ),
                    recommendation=(
                        f"Definir {resource} request para todos os containers considerados pelo HPA."
                    ),
                    sources=sources,
                )

        if hpa.current_replicas is not None:
            if hpa.min_replicas is not None and hpa.current_replicas < hpa.min_replicas:
                builder.add(
                    category="HPA",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Réplicas atuais vs mínimo do HPA",
                            value=(
                                f"current={hpa.current_replicas}, "
                                f"min={hpa.min_replicas}"
                            ),
                            field_path="status.currentReplicas",
                            file_path=hpa.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"No snapshot do HPA, currentReplicas "
                        f"({hpa.current_replicas}) está abaixo de minReplicas "
                        f"({hpa.min_replicas})."
                    ),
                    recommendation="Verificar as condições e eventos do HPA.",
                    limitation="Comparação baseada em um único status observado.",
                    sources=sources,
                )
            if hpa.max_replicas is not None and hpa.current_replicas > hpa.max_replicas:
                builder.add(
                    category="HPA",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Réplicas atuais vs máximo do HPA",
                            value=(
                                f"current={hpa.current_replicas}, "
                                f"max={hpa.max_replicas}"
                            ),
                            field_path="status.currentReplicas",
                            file_path=hpa.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"No snapshot do HPA, currentReplicas "
                        f"({hpa.current_replicas}) excede maxReplicas "
                        f"({hpa.max_replicas})."
                    ),
                    recommendation="Verificar as condições e a versão do status coletado.",
                    limitation="Comparação baseada em um único status observado.",
                    sources=sources,
                )

        if (
            hpa.current_replicas is not None
            and hpa.desired_replicas is not None
            and hpa.current_replicas != hpa.desired_replicas
            and not any(
                condition.condition_type == "ScalingActive"
                and condition.status.lower() == "false"
                for condition in hpa.conditions
            )
        ):
            builder.add(
                category="HPA",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Réplicas atuais e desejadas pelo HPA",
                        value=(
                            f"current={hpa.current_replicas}, "
                            f"desired={hpa.desired_replicas}"
                        ),
                        field_path="status.desiredReplicas",
                        file_path=hpa.source.file_path,
                    ),
                ),
                analysis=(
                    "O status do HPA registra diferença entre réplicas atuais e "
                    "desejadas; isso pode ser um scaling em progresso."
                ),
                limitation=(
                    "Um único snapshot não comprova thrashing nem persistência da diferença."
                ),
                sources=sources,
            )

        inactive_conditions = [
            condition
            for condition in hpa.conditions
            if (
                condition.condition_type in {"AbleToScale", "ScalingActive"}
                and condition.status.lower() == "false"
            )
            or (
                condition.condition_type == "ScalingLimited"
                and condition.status.lower() == "true"
            )
        ]
        for condition in inactive_conditions:
            details = ", ".join(
                part
                for part in (
                    f"status={condition.status}",
                    f"reason={condition.reason}" if condition.reason else None,
                    condition.message,
                )
                if part
            )
            builder.add(
                category="HPA",
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description=f"Condição {condition.condition_type}",
                        value=details,
                        field_path="status.conditions",
                        file_path=hpa.source.file_path,
                    ),
                ),
                analysis=(
                    f"O HPA `{hpa.name}` reporta a condição "
                    f"`{condition.condition_type}={condition.status}`."
                ),
                impact=_condition_impact(condition),
                recommendation="Investigar a causa indicada na condição e nos eventos do HPA.",
                limitation="A condição representa o estado no momento da coleta.",
                sources=sources,
            )

        if hpa.behavior is not None:
            builder.add(
                category="HPA",
                severity=Severity.INFO,
                confidence=Confidence.HIGH,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="HPA behavior configurado",
                        value="scaleUp/scaleDown policies declaradas",
                        field_path="spec.behavior",
                        file_path=hpa.source.file_path,
                    ),
                ),
                analysis=(
                    f"O HPA `{hpa.name}` define políticas customizadas em `behavior`; "
                    "elas limitam a velocidade e estabilização do scaling."
                ),
                limitation=(
                    "A análise do YAML descreve as políticas, mas não comprova frequência "
                    "de scaling ou thrashing sem histórico de status/eventos."
                ),
                sources=sources,
            )

        scaling_events = [
            event
            for event in ctx.events
            if event.involved_kind == "HorizontalPodAutoscaler"
            and event.involved_name == hpa.name
            and event.reason in _SCALING_REASONS
        ]
        if scaling_events:
            total = sum(event.count or 1 for event in scaling_events)
            reasons = sorted(
                {
                    event.reason
                    for event in scaling_events
                    if event.reason is not None
                }
            )
            builder.add(
                category="HPA",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=ctx.namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Histórico parcial de scaling em Events",
                        value=f"events={total}, reasons={', '.join(reasons)}",
                        file_path=scaling_events[0].source.file_path,
                    ),
                ),
                analysis=(
                    f"Foram coletados {total} evento(s) de scaling para o HPA `{hpa.name}`."
                ),
                limitation=(
                    "Events são um histórico parcial do snapshot; thrashing requer série "
                    "temporal completa e oscilações repetidas de réplicas."
                ),
                sources=tuple(event.source for event in scaling_events)
                + (hpa.source,),
            )
