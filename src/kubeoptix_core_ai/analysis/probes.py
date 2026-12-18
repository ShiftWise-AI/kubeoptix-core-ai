"""Análise de probes."""

from __future__ import annotations

from collections import defaultdict

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.workload import ProbeSpec, Workload
from kubeoptix_core_ai.normalize.ownership import workload_name_from_pod

_PROBE_ATTRIBUTE_BY_TYPE = {
    "readinessProbe": "readiness_probe",
    "livenessProbe": "liveness_probe",
    "startupProbe": "startup_probe",
}


def analyze_probes(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    namespace = ctx.namespace

    for workload in ctx.workloads:
        replicas = _replica_reference(workload)
        for container in workload.containers:
            if container.readiness_probe is None:
                severity = Severity.HIGH if replicas is not None and replicas >= 2 else Severity.MEDIUM
                builder.add(
                    category="PROBE",
                    severity=severity,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    container=container.name,
                    evidence=(
                        EvidenceItem(
                            description="readinessProbe ausente",
                            field_path="spec.template.spec.containers[].readinessProbe",
                            file_path=workload.source.file_path,
                            container=container.name,
                        ),
                    ),
                    analysis=f"O container `{container.name}` não define readinessProbe.",
                    impact="O Service pode encaminhar tráfego a pods ainda não prontos.",
                    recommendation=(
                        "Adicionar readinessProbe HTTP/TCP adequada ao endpoint de saúde."
                    ),
                    sources=(workload.source,),
                )

            if container.liveness_probe is None:
                builder.add(
                    category="PROBE",
                    severity=Severity.INFO,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    container=container.name,
                    evidence=(
                        EvidenceItem(
                            description="livenessProbe ausente",
                            field_path="spec.template.spec.containers[].livenessProbe",
                            file_path=workload.source.file_path,
                            container=container.name,
                        ),
                    ),
                    analysis=f"O container `{container.name}` não define livenessProbe.",
                    limitation=(
                        "Ausência isolada de livenessProbe não comprova deadlock, "
                        "reinício necessário ou indisponibilidade."
                    ),
                    recommendation=(
                        "Avaliar livenessProbe apenas se o processo puder ficar "
                        "irrecuperável sem encerrar."
                    ),
                    sources=(workload.source,),
                )

            if container.startup_probe is None:
                builder.add(
                    category="PROBE",
                    severity=Severity.INFO,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    container=container.name,
                    evidence=(
                        EvidenceItem(
                            description="startupProbe ausente",
                            field_path="spec.template.spec.containers[].startupProbe",
                            file_path=workload.source.file_path,
                            container=container.name,
                        ),
                    ),
                    analysis=f"O container `{container.name}` não define startupProbe.",
                    limitation=(
                        "A necessidade depende do tempo de inicialização e de "
                        "haver livenessProbe configurada."
                    ),
                    recommendation=(
                        "Considerar startupProbe para apps com boot longo."
                    ),
                    sources=(workload.source,),
                )

            for probe in (
                container.readiness_probe,
                container.liveness_probe,
                container.startup_probe,
            ):
                if probe is not None:
                    _analyze_probe_configuration(
                        builder,
                        namespace,
                        workload,
                        container.name,
                        probe,
                    )

        _correlate_probe_events(ctx, builder, workload)


def _replica_reference(workload: Workload) -> int | None:
    if workload.hpa is not None and workload.hpa.current_replicas is not None:
        return workload.hpa.current_replicas
    return workload.replicas_desired


def _probe_configuration_description(probe: ProbeSpec) -> str:
    parts = [f"handler={probe.handler_type or 'ausente'}"]
    if probe.path is not None:
        parts.append(f"path={probe.path}")
    if probe.port is not None:
        parts.append(f"port={probe.port}")
    for label, value in (
        ("initialDelaySeconds", probe.initial_delay_seconds),
        ("periodSeconds", probe.period_seconds),
        ("timeoutSeconds", probe.timeout_seconds),
        ("successThreshold", probe.success_threshold),
        ("failureThreshold", probe.failure_threshold),
        ("terminationGracePeriodSeconds", probe.termination_grace_period_seconds),
    ):
        if value is not None:
            parts.append(f"{label}={value}")
    return ", ".join(parts)


def _analyze_probe_configuration(
    builder: FindingBuilder,
    namespace: str,
    workload: Workload,
    container: str,
    probe: ProbeSpec,
) -> None:
    issues: list[str] = []
    severity = Severity.MEDIUM
    if probe.handler_type is None:
        issues.append("handler HTTP/TCP/exec não identificado")
    if (
        probe.timeout_seconds is not None
        and probe.period_seconds is not None
        and probe.timeout_seconds > probe.period_seconds
    ):
        issues.append("timeoutSeconds excede periodSeconds")
    if (
        probe.probe_type in {"livenessProbe", "startupProbe"}
        and probe.success_threshold is not None
        and probe.success_threshold != 1
    ):
        issues.append("successThreshold diferente de 1")
        severity = Severity.HIGH
    if probe.failure_threshold is not None and probe.failure_threshold < 1:
        issues.append("failureThreshold menor que 1")
        severity = Severity.HIGH
    if not issues:
        return

    builder.add(
        category="PROBE",
        severity=severity,
        confidence=Confidence.HIGH,
        namespace=namespace,
        workload=workload.name,
        container=container,
        evidence=(
            EvidenceItem(
                description=f"Configuração de {probe.probe_type}",
                value=_probe_configuration_description(probe),
                field_path=probe.source.field_path,
                file_path=probe.source.file_path,
                container=container,
            ),
        ),
        analysis=(
            f"A {probe.probe_type} do container `{container}` possui "
            f"configuração suspeita: {', '.join(issues)}."
        ),
        impact=(
            "A detecção de prontidão ou falha pode ficar atrasada, redundante "
            "ou não executar conforme esperado."
        ),
        recommendation="Revisar handler e thresholds conforme o comportamento real da aplicação.",
        sources=(workload.source,),
    )


def _correlate_probe_events(
    ctx: AnalysisContext,
    builder: FindingBuilder,
    workload: Workload,
) -> None:
    relevant: dict[str, list[EventSpec]] = defaultdict(list)
    configured = {
        "readinessProbe": any(c.readiness_probe for c in workload.containers),
        "livenessProbe": any(c.liveness_probe for c in workload.containers),
        "startupProbe": any(c.startup_probe for c in workload.containers),
    }

    for event in ctx.events:
        if event.event_type and event.event_type.lower() != "warning":
            continue
        if not _event_belongs_to_workload(event, workload):
            continue
        message = (event.message or "").lower()
        reason = (event.reason or "").lower()
        if "probe" not in message and reason not in {"unhealthy", "probewarning"}:
            continue

        types = {
            probe_type
            for probe_type in configured
            if configured[probe_type]
            and probe_type.removesuffix("probe").lower() in message
        }
        if not types:
            types = {probe_type for probe_type, enabled in configured.items() if enabled}
        for probe_type in types:
            relevant[probe_type].append(event)

    for probe_type, events in sorted(relevant.items()):
        sample = max(events, key=lambda item: item.count if item.count is not None else 1)
        count = sum(event.count if event.count is not None else 1 for event in events)
        configured_container = next(
            (
                container
                for container in workload.containers
                if getattr(container, _PROBE_ATTRIBUTE_BY_TYPE[probe_type]) is not None
            ),
            None,
        )
        probe = (
            getattr(configured_container, _PROBE_ATTRIBUTE_BY_TYPE[probe_type])
            if configured_container is not None
            else None
        )
        container = configured_container.name if configured_container is not None else None
        evidence = [
            EvidenceItem(
                description="Evento de falha de probe",
                value=(
                    f"reason={sample.reason}, occurrences={count}, "
                    f"involved={sample.involved_kind}/{sample.involved_name}, "
                    f"message={sample.message or '—'}"
                ),
                file_path=sample.source.file_path,
                container=container,
            )
        ]
        sources = [sample.source]
        if probe is not None:
            evidence.append(
                EvidenceItem(
                    description=f"Configuração de {probe_type}",
                    value=_probe_configuration_description(probe),
                    field_path=probe.source.field_path,
                    file_path=probe.source.file_path,
                    container=container,
                )
            )
            sources.append(workload.source)
        builder.add(
            category="PROBE",
            severity=Severity.HIGH if probe_type != "readinessProbe" else Severity.MEDIUM,
            confidence=Confidence.HIGH,
            namespace=ctx.namespace,
            workload=workload.name,
            container=container,
            evidence=tuple(evidence),
            analysis=(
                f"Events correlacionados indicam {count} falha(s) de {probe_type} "
                f"para o workload `{workload.name}`."
            ),
            impact=(
                "A falha pode remover o Pod do tráfego ou reiniciar o container, "
                "conforme o tipo de probe."
            ),
            recommendation=(
                "Validar path/porta, dependências e thresholds da probe com base "
                "na mensagem e na ocorrência coletada."
            ),
            limitation=(
                "O Event representa o snapshot coletado e não comprova falha atual."
            ),
            sources=tuple(sources),
        )


def _event_belongs_to_workload(event: EventSpec, workload: Workload) -> bool:
    involved_name = event.involved_name or ""
    if involved_name == workload.name:
        return True
    if event.involved_kind != "Pod":
        return False
    if any(placement.pod_name == involved_name for placement in workload.placements):
        return True
    return workload_name_from_pod(involved_name) == workload.name
