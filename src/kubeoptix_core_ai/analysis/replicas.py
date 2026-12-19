"""Análise de réplicas."""

from __future__ import annotations

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.workload import PDBSpec, Workload

_STUCK_REASONS = frozenset(
    {
        "CrashLoopBackOff",
        "CreateContainerConfigError",
        "ErrImagePull",
        "ImagePullBackOff",
        "RunContainerError",
    }
)
_CRITICAL_LABEL_KEYS = frozenset(
    {
        "business-criticality",
        "criticality",
        "service-tier",
        "sla",
        "tier",
    }
)
_CRITICAL_LABEL_VALUES = frozenset(
    {
        "1",
        "critical",
        "high",
        "mission-critical",
        "p0",
        "p1",
        "tier-0",
        "tier-1",
    }
)


def analyze_replicas(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    namespace = ctx.namespace

    for workload in ctx.workloads:
        if workload.kind == "Job" and _job_completed(workload):
            continue
        desired = workload.replicas_desired
        current = workload.replicas_current
        ready = workload.replicas_ready
        available = workload.replicas_available
        hpa_current = (
            workload.hpa.current_replicas
            if workload.hpa is not None
            else None
        )
        replica_reference = hpa_current if hpa_current is not None else desired
        critical = _is_critical_workload(workload)

        if workload.kind == "CronJob":
            if not workload.schedule:
                builder.add(
                    category="REPLICA",
                    severity=Severity.LOW,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="CronJob sem schedule",
                            file_path=workload.source.file_path,
                        ),
                    ),
                    analysis=f"CronJob `{workload.name}` não possui schedule configurado.",
                    sources=(workload.source,),
                )
            continue

        if workload.kind == "DaemonSet":
            if ready is not None and desired is not None and ready != desired:
                builder.add(
                    category="REPLICA",
                    rule_id="REPLICA-DAEMONSET-READY",
                    severity=Severity.HIGH,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="DaemonSet pods prontos vs desejados",
                            value=_replica_status_value(
                                desired, current, ready, available
                            ),
                            field_path="status.numberReady",
                            file_path=workload.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"DaemonSet `{workload.name}`: pods prontos ({ready}) "
                        f"diferem dos agendados ({desired})."
                    ),
                    recommendation="Investigar pods não prontos e taints/tolerations.",
                    sources=(workload.source,),
                )
            if workload.pdb is None:
                _add_missing_pdb_finding(builder, namespace, workload, desired, critical)
            else:
                _analyze_pdb(builder, namespace, workload, desired, ready, critical)
            _analyze_pod_runtime(builder, namespace, workload, critical)
            continue

        if replica_reference is None:
            builder.add(
                category="REPLICA",
                severity=Severity.LOW,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="spec.replicas indisponível",
                        file_path=workload.source.file_path,
                    ),
                ),
                analysis=f"Número de réplicas desejadas não disponível para `{workload.name}`.",
                limitation="Informação não disponível nos dados coletados.",
                sources=(workload.source,),
            )
            continue

        if (
            current is not None
            and desired is not None
            and current != desired
            and hpa_current is None
        ):
            builder.add(
                category="REPLICA",
                rule_id="REPLICA-CURRENT-MISMATCH",
                severity=Severity.HIGH if current < desired else Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Réplicas desejadas vs atuais",
                        value=_replica_status_value(
                            desired, current, ready, available
                        ),
                        field_path="status.replicas",
                        file_path=workload.source.file_path,
                    ),
                ),
                analysis=(
                    f"O workload `{workload.name}` declara {desired} réplica(s) "
                    f"desejada(s), mas o status registra {current} atual(is)."
                ),
                impact=(
                    "Capacidade declarada e capacidade atual divergentes no "
                    "snapshot coletado."
                ),
                recommendation="Investigar rollout, Pods pendentes e eventos do workload.",
                sources=(workload.source,),
            )

        if workload.kind != "Job" and replica_reference == 1 and (
            workload.hpa is None
            or hpa_current is not None
            or (
                workload.hpa.min_replicas is not None
                and workload.hpa.min_replicas <= 1
            )
        ):
            builder.add(
                category="REPLICA",
                rule_id="REPLICA-SINGLE",
                severity=Severity.HIGH if critical else Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description=(
                            "Réplicas atuais do HPA"
                            if hpa_current is not None
                            else "Réplicas desejadas"
                        ),
                        value=str(replica_reference),
                        field_path=(
                            "status.currentReplicas"
                            if hpa_current is not None
                            else "spec.replicas"
                        ),
                        file_path=(
                            workload.hpa.source.file_path
                            if hpa_current is not None and workload.hpa is not None
                            else workload.source.file_path
                        ),
                    ),
                ),
                analysis=(
                    f"O workload `{workload.name}` ({workload.kind}) opera com uma única "
                    f"réplica (réplicas={replica_reference})."
                ),
                impact=(
                    "Risco potencial de indisponibilidade durante rollout, eviction "
                    "ou falha de nó; criticidade de serviço condiciona a severidade e "
                    "o snapshot não comprova downtime efetivo."
                ),
                recommendation=_single_replica_recommendation(workload),
                limitation=(
                    "Réplica única é uma exposição de configuração, não prova de "
                    "indisponibilidade atual."
                ),
                sources=(
                    workload.source,
                    *((workload.hpa.source,) if workload.hpa is not None else ()),
                    *((workload.pdb.source,) if workload.pdb is not None else ()),
                ),
            )

        if ready is not None and ready != replica_reference:
            builder.add(
                category="REPLICA",
                rule_id="REPLICA-READY-MISMATCH",
                severity=Severity.HIGH,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Réplicas de referência vs prontas",
                        value=_replica_status_value(
                            desired, current, ready, available
                        ),
                        field_path="status.readyReplicas",
                        file_path=workload.source.file_path,
                    ),
                ),
                analysis=(
                    f"Réplicas prontas ({ready}) diferem da referência "
                    f"({replica_reference})."
                ),
                impact="Pod(s) não ready reduzem a capacidade efetiva do workload.",
                recommendation=(
                    "Distinguir Pod não ready de container bloqueado ao revisar "
                    "conditions, containerStatuses e Events."
                ),
                sources=(workload.source,),
            )

        _analyze_pod_runtime(builder, namespace, workload, critical)

        if workload.vpa and workload.vpa.update_mode == "Off":
            builder.add(
                category="REPLICA",
                severity=Severity.INFO,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="VPA em modo Off",
                        value=f"vpa={workload.vpa.name}, mode=Off",
                        file_path=workload.vpa.source.file_path,
                    ),
                ),
                analysis=(
                    f"VPA `{workload.vpa.name}` associado a `{workload.name}` está em "
                    "modo Off — recomendações não são aplicadas automaticamente."
                ),
                recommendation="Revisar recomendações do VPA e ajustar requests manualmente.",
                sources=(workload.vpa.source, workload.source),
            )

        if workload.pdb is None:
            _add_missing_pdb_finding(builder, namespace, workload, replica_reference, critical)
        else:
            _analyze_pdb(
                builder,
                namespace,
                workload,
                replica_reference,
                ready,
                critical,
            )

    _analyze_cross_workload_concentration(ctx, builder)


def _job_completed(workload: Workload) -> bool:
    if workload.job_completed:
        return True
    return (
        not workload.replicas_current
        and len(workload.placements) >= (workload.replicas_desired or 1)
        and all(pod.phase == "Succeeded" for pod in workload.placements)
    )


def _replica_status_value(
    desired: int | None,
    current: int | None,
    ready: int | None,
    available: int | None,
) -> str:
    return (
        f"desired={desired if desired is not None else 'unknown'}, "
        f"current={current if current is not None else 'unknown'}, "
        f"ready={ready if ready is not None else 'unknown'}, "
        f"available={available if available is not None else 'unknown'}"
    )


def _analyze_pod_runtime(
    builder: FindingBuilder,
    namespace: str,
    workload: Workload,
    critical: bool,
) -> None:
    for placement in workload.placements:
        if workload.kind == "Job" and placement.phase == "Succeeded":
            continue
        stuck = tuple(
            status
            for status in placement.container_statuses
            if status.current_state == "waiting"
            and (
                status.current_reason in _STUCK_REASONS
                or (status.restart_count or 0) >= 3
            )
        )
        for status in stuck:
            reason = status.current_reason or "waiting"
            builder.add(
                category="REPLICA",
                rule_id="REPLICA-CONTAINER-WAITING",
                severity=Severity.HIGH if critical or (status.restart_count or 0) >= 3 else Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                container=status.name,
                evidence=(
                    EvidenceItem(
                        description="Container bloqueado no runtime",
                        value=(
                            f"pod={placement.pod_name}, state={status.current_state}, "
                            f"reason={reason}, restarts={status.restart_count}, "
                            f"lastExitCode={status.last_exit_code}"
                        ),
                        file_path=placement.source.file_path,
                        container=status.name,
                    ),
                ),
                analysis=(
                    f"O container `{status.name}` do Pod `{placement.pod_name}` "
                    f"permanece em waiting ({reason})."
                ),
                impact="Container bloqueado não atende requisições e pode manter o Pod não ready.",
                recommendation=(
                    "Inspecionar containerStatuses, último exit code, imagem, configuração "
                    "e Events do Pod."
                ),
                sources=(placement.source, workload.source),
            )

        if placement.ready is False and not stuck:
            builder.add(
                category="REPLICA",
                rule_id="REPLICA-POD-NOT-READY",
                severity=Severity.HIGH if critical else Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Pod Ready=False",
                        value=(
                            f"pod={placement.pod_name}, phase={placement.phase or 'unknown'}, "
                            f"ready=False"
                        ),
                        field_path="status.conditions[type=Ready].status",
                        file_path=placement.source.file_path,
                    ),
                ),
                analysis=(
                    f"O Pod `{placement.pod_name}` está explicitamente não ready, "
                    "sem container em estado waiting bloqueado no snapshot."
                ),
                impact="O Pod pode estar fora do conjunto de endpoints do Service.",
                recommendation="Correlacionar readinessProbe, conditions e Events do Pod.",
                sources=(placement.source, workload.source),
            )


def _add_missing_pdb_finding(
    builder: FindingBuilder,
    namespace: str,
    workload: Workload,
    replicas: int | None,
    critical: bool,
) -> None:
    sources = [workload.source]
    if workload.hpa is not None:
        sources.append(workload.hpa.source)
    severity = Severity.MEDIUM if critical else Severity.INFO
    builder.add(
        category="REPLICA",
        rule_id="REPLICA-PDB-MISSING",
        severity=severity,
        confidence=Confidence.MEDIUM,
        namespace=namespace,
        workload=workload.name,
        evidence=(
            EvidenceItem(
                description="PDB não correlacionado",
                value=(
                    f"replicas={replicas if replicas is not None else 'unknown'}, "
                    f"{_operational_context(workload)}"
                ),
                file_path=workload.source.file_path,
            ),
        ),
        analysis=(
            f"Nenhum PodDisruptionBudget foi correlacionado ao workload "
            f"`{workload.name}` nos dados coletados."
        ),
        impact=(
            "Evictions voluntárias podem não ter proteção explícita; o impacto "
            "depende das réplicas e da distribuição entre nós."
        ),
        recommendation=(
            "Avaliar um PDB compatível com o mínimo de disponibilidade, HPA e "
            "estratégia de rollout."
        ),
        limitation=(
            "PDB pode estar ausente da coleta, usar selector incompatível ou "
            "não ser aplicável ao ciclo de vida deste workload."
        ),
        sources=tuple(sources),
    )


def _analyze_pdb(
    builder: FindingBuilder,
    namespace: str,
    workload: Workload,
    replicas: int | None,
    ready: int | None,
    critical: bool,
) -> None:
    pdb = workload.pdb
    if pdb is None:
        return
    blocked = _pdb_blocks_all_evictions(pdb, replicas, ready)
    status_parts = _pdb_description(pdb)
    if blocked:
        severity = Severity.HIGH if critical or replicas == 1 else Severity.MEDIUM
        builder.add(
            category="REPLICA",
            rule_id="REPLICA-PDB-BLOCKED",
            severity=severity,
            confidence=Confidence.HIGH if pdb.disruptions_allowed == 0 else Confidence.MEDIUM,
            namespace=namespace,
            workload=workload.name,
            evidence=(
                EvidenceItem(
                    description="PDB pode bloquear evictions voluntárias",
                    value=f"{status_parts}, {_operational_context(workload)}",
                    field_path="status.disruptionsAllowed",
                    file_path=pdb.source.file_path,
                ),
            ),
            analysis=(
                f"O PDB `{pdb.name}` deixa nenhuma ou potencialmente nenhuma "
                f"disrupção permitida para `{workload.name}` ({status_parts})."
            ),
            impact=(
                "Manutenção voluntária pode ser bloqueada; combine isso com réplicas, "
                "HPA, distribuição e estratégia de rollout."
            ),
            recommendation=(
                "Revisar minAvailable/maxUnavailable para manter disponibilidade sem "
                "bloquear toda eviction."
            ),
            limitation=(
                "disruptionsAllowed é um snapshot; quando ausente, a conclusão decorre "
                "dos thresholds declarados e das réplicas observadas."
            ),
            sources=(pdb.source, workload.source),
        )
    elif pdb.disruptions_allowed is None:
        builder.add(
            category="REPLICA",
            severity=Severity.INFO,
            confidence=Confidence.MEDIUM,
            namespace=namespace,
            workload=workload.name,
            evidence=(
                EvidenceItem(
                    description="Status do PDB indisponível",
                    value=status_parts,
                    file_path=pdb.source.file_path,
                ),
            ),
            analysis=(
                f"PDB `{pdb.name}` correlacionado, mas status.disruptionsAllowed "
                "não está disponível."
            ),
            limitation="Não é possível confirmar a margem de disruption do snapshot.",
            sources=(pdb.source, workload.source),
        )


def _pdb_description(pdb: PDBSpec) -> str:
    parts = [f"name={pdb.name}"]
    for label, value in (
        ("minAvailable", pdb.min_available),
        ("maxUnavailable", pdb.max_unavailable),
        ("currentHealthy", pdb.current_healthy),
        ("desiredHealthy", pdb.desired_healthy),
        ("expectedPods", pdb.expected_pods),
        ("disruptedPods", pdb.disrupted_pods),
        ("disruptionsAllowed", pdb.disruptions_allowed),
    ):
        if value is not None:
            parts.append(f"{label}={value}")
    return ", ".join(parts)


def _operational_context(workload: Workload) -> str:
    hpa = workload.hpa
    return (
        f"hpa={hpa.name if hpa is not None else 'none'}"
        f"{f' (min={hpa.min_replicas}, max={hpa.max_replicas})' if hpa is not None else ''}, "
        f"topologySpread={'configured' if workload.topology_spread_constraints else 'none'}, "
        f"rollout={workload.update_strategy or 'unknown'}"
    )


def _pdb_blocks_all_evictions(
    pdb: PDBSpec,
    replicas: int | None,
    ready: int | None,
) -> bool:
    if pdb.disruptions_allowed is not None:
        return pdb.disruptions_allowed == 0
    available = ready if ready is not None else replicas
    if available is None:
        return False
    min_available = _absolute_threshold(pdb.min_available, available)
    max_unavailable = _absolute_threshold(pdb.max_unavailable, available)
    if min_available is not None and min_available >= available:
        return True
    if max_unavailable is not None and max_unavailable <= 0:
        return True
    return False


def _absolute_threshold(value: str | int | None, replicas: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    raw = str(value).strip()
    if raw.endswith("%"):
        try:
            return (replicas * int(raw[:-1]) + 99) // 100
        except ValueError:
            return None
    try:
        return int(raw)
    except ValueError:
        return None


def _is_critical_workload(workload: Workload) -> bool:
    for labels in (workload.pod_template_labels, workload.match_labels):
        for key, value in labels.items():
            if (
                key.lower() in _CRITICAL_LABEL_KEYS
                and str(value).lower() in _CRITICAL_LABEL_VALUES
            ):
                return True
    return False


def _single_replica_recommendation(workload: Workload) -> str:
    parts = ["Avaliar aumento de réplicas"]
    if workload.hpa is not None:
        parts.append("e minReplicas compatível com HA")
    if workload.pdb is not None:
        parts.append("com PDB que permita pelo menos uma eviction")
    if not workload.topology_spread_constraints:
        parts.append("distribuição topológica entre nós")
    return "; ".join(parts) + "."


def _analyze_cross_workload_concentration(
    ctx: AnalysisContext,
    builder: FindingBuilder,
) -> None:
    constrained = [
        w
        for w in ctx.workloads
        if w.kind != "Job" and w.node_selector
        and (w.replicas_desired or 0) >= 2 and len(w.placements) >= 2
    ]
    if len(constrained) < 2:
        return

    shared_nodes: set[str] = set()
    for workload in constrained:
        for placement in workload.placements:
            if placement.node_name:
                shared_nodes.add(placement.node_name)
    total_pods = sum(len(workload.placements) for workload in constrained)
    if len(shared_nodes) > 2 or total_pods < 4:
        return

    workload_names = sorted(workload.name for workload in constrained)
    builder.add(
        category="REPLICA",
        rule_id="REPLICA-NODE-CONCENTRATION",
        severity=Severity.MEDIUM,
        confidence=Confidence.HIGH,
        namespace=ctx.namespace,
        evidence=(
            EvidenceItem(
                description="Workloads com nodeSelector concentrados em poucos nós",
                value=(
                    f"workloads={workload_names}, nós={sorted(shared_nodes)}, "
                    f"pods={total_pods}"
                ),
            ),
        ),
        analysis=(
            f"{len(workload_names)} workload(s) com nodeSelector e ≥2 réplicas compartilham "
            f"apenas {len(shared_nodes)} nó(s): {', '.join(sorted(shared_nodes))}."
        ),
        impact=(
            "Falha de um único nó pode afetar réplicas de múltiplas aplicações "
            "simultaneamente, reduzindo resiliência do namespace."
        ),
        recommendation=(
            "Configurar podAntiAffinity ou topologySpreadConstraints para "
            "distribuir réplicas entre nós distintos."
        ),
        sources=tuple(workload.source for workload in constrained),
    )
