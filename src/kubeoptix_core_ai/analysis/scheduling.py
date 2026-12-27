"""Análise de scheduling."""

from __future__ import annotations

from collections import Counter

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.helpers import (
    compatible_nodes_for_workload,
    has_custom_tolerations,
    has_pod_anti_affinity,
    has_required_node_affinity,
    node_affinity_compatibility,
    scheduling_pool_key,
    selector_compatibility,
)
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.workload import Workload


def _has_scheduling_constraints(workload: Workload) -> bool:
    return bool(workload.node_selector or has_required_node_affinity(workload))


def _constraint_summary(workload: Workload) -> str:
    parts: list[str] = []
    if workload.node_selector:
        parts.append(
            "nodeSelector="
            + ", ".join(
                f"{key}={value}"
                for key, value in sorted(workload.node_selector.items())
            )
        )
    if has_required_node_affinity(workload):
        parts.append("required nodeAffinity")
    return "; ".join(parts)


def _pool_summary(nodes: tuple[WorkNode, ...]) -> str:
    counts = Counter(scheduling_pool_key(node) for node in nodes)
    summaries: list[str] = []
    for key, count in sorted(counts.items(), key=lambda item: str(item[0])):
        pool, zone, region, datacenter = key
        topology = ", ".join(
            f"{name}={value}"
            for name, value in (
                ("pool", pool),
                ("zone", zone),
                ("region", region),
                ("datacenter", datacenter),
            )
            if value
        )
        node_label = "nó" if count == 1 else "nós"
        summaries.append(f"{topology or 'topologia não informada'} ({count} {node_label})")
    return "; ".join(summaries)


def _has_unknown_compatibility(workload: Workload, nodes: tuple[WorkNode, ...]) -> bool:
    return any(
        selector_compatibility(node, workload.node_selector) is None
        or node_affinity_compatibility(node, workload) is None
        for node in nodes
    )


def analyze_scheduling(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    namespace = ctx.namespace

    workloads_with_selector = [w for w in ctx.workloads if _has_scheduling_constraints(w)]
    workloads_without_selector = [
        w for w in ctx.workloads if not _has_scheduling_constraints(w)
    ]

    if workloads_with_selector and workloads_without_selector:
        names_with = ", ".join(w.name for w in workloads_with_selector)
        names_without = ", ".join(w.name for w in workloads_without_selector)
        builder.add(
            category="SCHED",
            severity=Severity.MEDIUM,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="Workloads com restrições de node scheduling",
                    value=names_with,
                ),
                EvidenceItem(
                    description="Workloads sem restrições de node scheduling",
                    value=names_without,
                ),
            ),
            analysis=(
                "Há workloads com e sem restrições de node scheduling no mesmo namespace, "
                "o que pode levar a agendamento em pools de nós diferentes."
            ),
            impact=(
                "Réplicas sem restrições podem ser alocadas em nós de outros papéis "
                "(ex.: infra/router), conforme evidência de placement."
            ),
            recommendation=(
                "Alinhar nodeSelector/affinity entre workloads do mesmo namespace quando "
                "apropriado."
            ),
            affected_resources=(f"Namespace/{namespace}",),
            sources=tuple(
                dict.fromkeys(workload.source for workload in ctx.workloads)
            ),
        )

    for workload in ctx.workloads:
        pool = compatible_nodes_for_workload(ctx.nodes, workload)
        if _has_scheduling_constraints(workload) and ctx.nodes:
            if not pool:
                builder.add(
                    category="SCHED",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Restrições de scheduling sem nós compatíveis",
                            value=_constraint_summary(workload),
                            field_path="spec.template.spec",
                            file_path=workload.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"Nenhum worknode nos dados coletados satisfaz as restrições "
                        f"de scheduling de `{workload.name}`."
                    ),
                    impact="Pods podem permanecer Pending por impossibilidade de scheduling.",
                    recommendation="Revisar labels dos nós ou o nodeSelector do workload.",
                    sources=(workload.source,),
                )
            else:
                unknown = _has_unknown_compatibility(workload, pool)
                builder.add(
                    category="SCHED",
                    severity=Severity.INFO,
                    confidence=Confidence.MEDIUM if unknown else Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Pool compatível identificado",
                            value=(
                                f"nós={','.join(sorted(node.name for node in pool))}; "
                                f"topologia={_pool_summary(pool)}"
                            ),
                        ),
                        EvidenceItem(
                            description="Critérios de scheduling",
                            value=_constraint_summary(workload),
                            file_path=workload.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"`{workload.name}` tem {len(pool)} {'nó candidato' if len(pool) == 1 else 'nós candidatos'} "
                        "segundo nodeSelector e required nodeAffinity."
                    ),
                    limitation=(
                        "Labels ausentes permanecem como compatibilidade desconhecida. "
                        "Taints/tolerations não são usados para inferir bloqueio; "
                        "a correlação representa o pool candidato, não uma decisão "
                        "cluster-wide do scheduler."
                    ),
                    sources=(workload.source,),
                )

        pending = tuple(
            placement
            for placement in workload.placements
            if placement.phase == "Pending"
        )
        if pending:
            if ctx.nodes and pool:
                builder.add(
                    category="SCHED",
                    severity=Severity.HIGH,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Pods em Pending",
                            value=", ".join(placement.pod_name for placement in pending),
                            field_path="status.phase",
                            file_path=pending[0].source.file_path,
                        ),
                        EvidenceItem(
                            description="Nós candidatos ao scheduling",
                            value=", ".join(sorted(node.name for node in pool)),
                        ),
                    ),
                    analysis=(
                        f"`{workload.name}` possui {len(pending)} pod(s) Pending "
                        f"mesmo com {len(pool)} {'nó candidato' if len(pool) == 1 else 'nós candidatos'} pelos critérios "
                        "de nodeSelector/required nodeAffinity."
                    ),
                    impact="Há risco de indisponibilidade das réplicas ainda não agendadas.",
                    recommendation=(
                        "Investigar eventos do Pod, capacity por nó e recursos auxiliares "
                        "sem atribuir automaticamente a causa a taints."
                    ),
                    limitation=(
                        "Pending é observado no snapshot. Taint sem toleration não é "
                        "inferido como causa."
                    ),
                    sources=(pending[0].source, workload.source),
                )
            elif not ctx.nodes:
                builder.add(
                    category="SCHED",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Pods em Pending",
                            value=", ".join(placement.pod_name for placement in pending),
                            field_path="status.phase",
                            file_path=pending[0].source.file_path,
                        ),
                        EvidenceItem(
                            description="Worknodes disponíveis",
                            value="0",
                        ),
                    ),
                    analysis=(
                        f"`{workload.name}` possui {len(pending)} pod(s) Pending "
                        "no snapshot, mas não há worknodes para correlacionar capacidade "
                        "e restrições de scheduling."
                    ),
                    impact="Há risco de indisponibilidade das réplicas ainda não agendadas.",
                    recommendation=(
                        "Disponibilizar a coleta de Nodes e investigar os eventos do Pod."
                    ),
                    limitation=(
                        "Pending é observado no snapshot; causa e pool candidato não "
                        "podem ser determinados sem worknodes."
                    ),
                    sources=(pending[0].source, workload.source),
                )

        replicas = workload.replicas_desired or 0
        if replicas >= 2 and not has_pod_anti_affinity(workload):
            builder.add(
                category="SCHED",
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="podAntiAffinity ausente",
                        field_path="spec.template.spec.affinity.podAntiAffinity",
                        file_path=workload.source.file_path,
                    ),
                    EvidenceItem(
                        description="Réplicas desejadas",
                        value=str(replicas),
                        field_path="spec.replicas",
                    ),
                ),
                analysis=(
                    f"O workload `{workload.name}` possui {replicas} réplicas sem "
                    "podAntiAffinity configurada."
                ),
                impact=(
                    "Réplicas podem concentrar-se no mesmo nó, reduzindo resiliência "
                    "a falha de nó."
                ),
                recommendation=(
                    "Adicionar podAntiAffinity (preferred ou required) por hostname."
                ),
                sources=(workload.source,),
            )

        if not workload.topology_spread_constraints and replicas >= 2:
            builder.add(
                category="SCHED",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="topologySpreadConstraints ausente",
                        file_path=workload.source.file_path,
                    ),
                ),
                analysis=(
                    f"`{workload.name}` não define topologySpreadConstraints."
                ),
                recommendation=(
                    "Considerar topologySpreadConstraints para distribuição uniforme."
                ),
                sources=(workload.source,),
            )

        if has_custom_tolerations(workload):
            builder.add(
                category="SCHED",
                severity=Severity.INFO,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="tolerations customizadas configuradas",
                        file_path=workload.source.file_path,
                    ),
                ),
                analysis="O workload define tolerations além das padrão do Kubernetes.",
                impact="Pode ser agendado em nós com taints correspondentes.",
                sources=(workload.source,),
            )
