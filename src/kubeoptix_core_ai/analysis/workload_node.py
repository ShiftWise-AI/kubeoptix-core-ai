"""Correlação workload × worknode."""

from __future__ import annotations

from collections import Counter, defaultdict

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.helpers import (
    compatible_nodes_for_workload,
    derive_scheduling_pool_selector,
    format_cpu_millicores,
    format_memory_bytes,
    has_pod_anti_affinity,
    has_required_node_affinity,
    matching_nodes,
    node_matches_workload,
    pool_cpu_allocatable_millicores,
    pool_memory_allocatable_bytes,
)
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.diagnostic.aggregator import active_reservation_exclusion_note, summarize_workloads
from kubeoptix_core_ai.i18n_messages import message


def analyze_workload_node(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    namespace = ctx.namespace

    if not ctx.nodes:
        return

    node_by_name = {n.name: n for n in ctx.nodes}
    explicitly_marked_workers = tuple(
        node
        for node in ctx.nodes
        if node.role == "worker" or "node-role.kubernetes.io/worker" in node.labels
    )
    worker_node_count = len(explicitly_marked_workers)
    if not explicitly_marked_workers:
        non_control_plane_nodes = tuple(
            node
            for node in ctx.nodes
            if not any(
                marker in node.labels
                for marker in (
                    "node-role.kubernetes.io/control-plane",
                    "node-role.kubernetes.io/master",
                )
            )
        )
        worker_node_count = len(non_control_plane_nodes) or (
            1 if len(ctx.nodes) == 1 else 0
        )

    # Request por pod vs allocatable do nó
    for workload in ctx.workloads:
        if (
            workload.total_cpu_request_per_pod_millicores is None
            and workload.total_memory_request_per_pod_bytes is None
        ):
            continue
        cpu_per_pod = workload.total_cpu_request_per_pod_millicores
        mem_per_pod = workload.total_memory_request_per_pod_bytes

        candidate_nodes = compatible_nodes_for_workload(ctx.nodes, workload)
        for node in candidate_nodes:
            if (
                cpu_per_pod is not None
                and node.cpu_allocatable
                and cpu_per_pod > node.cpu_allocatable.normalized_value
            ):
                builder.add(
                    category="WNODE",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="CPU request por pod excede allocatable do nó",
                            value=(
                                f"request/pod={format_cpu_millicores(cpu_per_pod)}, "
                                f"allocatable={node.cpu_allocatable.raw}"
                            ),
                            file_path=node.cpu_allocatable.source.file_path,
                        ),
                        EvidenceItem(
                            description="Nó analisado",
                            value=node.name,
                            file_path=node.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"CPU request por pod ({format_cpu_millicores(cpu_per_pod)}) "
                        f"excede CPU allocatable do nó `{node.name}` "
                        f"({node.cpu_allocatable.raw})."
                    ),
                    impact="Scheduling do pod pode ser impossível neste nó.",
                    recommendation="Reduzir request ou usar nós com maior capacidade.",
                    limitation="Baseado em request configurado, não em uso real.",
                    sources=(workload.source, node.source),
                )

            if (
                mem_per_pod is not None
                and node.memory_allocatable
                and mem_per_pod > node.memory_allocatable.normalized_value
            ):
                builder.add(
                    category="WNODE",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Memory request por pod excede allocatable",
                            value=(
                                f"request/pod={format_memory_bytes(mem_per_pod)}, "
                                f"allocatable={node.memory_allocatable.raw}"
                            ),
                            file_path=node.memory_allocatable.source.file_path,
                        ),
                        EvidenceItem(
                            description="Nó",
                            value=node.name,
                        ),
                    ),
                    analysis=(
                        f"Memory request por pod excede allocatable do nó `{node.name}`."
                    ),
                    impact="Pod pode não ser agendado neste nó.",
                    recommendation="Reduzir o memory request ou usar nós com maior capacidade.",
                    sources=(workload.source, node.source),
                )

    # Concentração de placements
    for workload in ctx.workloads:
        if not workload.placements:
            continue

        by_node: Counter[str] = Counter()
        for p in workload.placements:
            if p.node_name:
                by_node[p.node_name] += 1

        if workload.replicas_desired and workload.replicas_desired >= 2:
            for node_name, count in by_node.items():
                if count >= 2:
                    placement_constraints = (
                        has_pod_anti_affinity(workload)
                        or bool(workload.topology_spread_constraints)
                    )
                    single_worker_cluster = worker_node_count == 1
                    single_worker_limited = (
                        single_worker_cluster and placement_constraints
                    )
                    concentration_analysis = message(
                        "wnode_concentration", workload=workload.name, count=count, node=node_name,
                    )
                    if single_worker_cluster:
                        concentration_analysis += " " + message(
                            "wnode_rules_declared" if placement_constraints else "wnode_rules_missing",
                        )
                        recommendation = message("wnode_single_action")
                    elif placement_constraints:
                        recommendation = (
                            "Verificar a efetividade das regras de distribuição."
                        )
                    else:
                        recommendation = (
                            "Configurar podAntiAffinity ou topologySpread."
                        )
                    builder.add(
                        category="WNODE",
                        rule_id="WNODE-SINGLE-WORKER-CONCENTRATION" if single_worker_cluster else None,
                        severity=Severity.MEDIUM,
                        confidence=Confidence.HIGH,
                        namespace=namespace,
                        workload=workload.name,
                        evidence=(
                            EvidenceItem(
                                description="Concentração de pods no mesmo nó",
                                value=f"nó={node_name}, pods={count}",
                            ),
                            EvidenceItem(
                                description="Placements observados",
                                value=str(dict(by_node)),
                            ),
                            EvidenceItem(
                                description="Worker nodes considerados",
                                value=str(worker_node_count),
                            ),
                        ),
                        analysis=concentration_analysis,
                        impact=(
                            "A distribuição entre falhas de nó é fisicamente limitada "
                            "pela existência de um único worker."
                            if single_worker_cluster
                            else "Reduz resiliência a falha de nó único."
                        ),
                        recommendation=recommendation,
                        limitation=(
                            "As regras declaradas não criam um segundo domínio de falha; "
                            "seriam necessários mais worker nodes."
                            if single_worker_limited
                            else None
                        ),
                        sources=(workload.source,),
                    )

        # Pod em nó explicitamente incompatível com os critérios declarados.
        for placement in workload.placements:
            if not placement.node_name or not (
                workload.node_selector or has_required_node_affinity(workload)
            ):
                continue
            node = node_by_name.get(placement.node_name)
            if node and not node_matches_workload(node, workload):
                builder.add(
                    category="WNODE",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="Pod em nó incompatível com o scheduling declarado",
                            value=(
                                f"pod={placement.pod_name}, nó={placement.node_name}, "
                                f"selector={workload.node_selector}, required nodeAffinity="
                                f"{has_required_node_affinity(workload)}"
                            ),
                            file_path=placement.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"Pod `{placement.pod_name}` está em `{placement.node_name}`, "
                        "que contradiz nodeSelector/required nodeAffinity do workload."
                    ),
                    impact="Pode indicar mudança de labels/manifesto após o agendamento.",
                    limitation=(
                        "Labels ausentes não são tratados como incompatibilidade. "
                        "Placement é somente o snapshot observado."
                    ),
                    sources=(placement.source, workload.source),
                )

    # Concentração cross-workload no mesmo nó (namespace inteiro)
    node_workloads: dict[str, list[str]] = defaultdict(list)
    for workload in ctx.workloads:
        for placement in workload.placements:
            if placement.node_name:
                node_workloads[placement.node_name].append(workload.name)

    for node_name, wl_names in node_workloads.items():
        unique = set(wl_names)
        if len(unique) >= 2 and len(wl_names) >= 3:
            builder.add(
                category="WNODE",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=namespace,
                evidence=(
                    EvidenceItem(
                        description="Múltiplos workloads no mesmo nó",
                        value=f"nó={node_name}, workloads={sorted(unique)}",
                    ),
                ),
                analysis=(
                    f"O nó `{node_name}` hospeda pods de {len(unique)} workloads: "
                    f"{', '.join(sorted(unique))}."
                ),
                impact="Concentração de carga de múltiplas aplicações no mesmo nó.",
                affected_resources=(f"Node/{node_name}",),
                sources=tuple(dict.fromkeys(
                    (
                        *((node_by_name[node_name].source,) if node_name in node_by_name else ()),
                        *(workload.source for workload in ctx.workloads if workload.name in unique),
                        *(
                            placement.source
                            for workload in ctx.workloads
                            for placement in workload.placements
                            if placement.node_name == node_name
                        ),
                    )
                )),
            )

    # Resumo pool vs namespace (pool derivado do nodeSelector majoritário)
    active = tuple(w for w in ctx.workloads if w.in_active_reservation_scope)
    selector = derive_scheduling_pool_selector(active)
    pool_nodes = matching_nodes(ctx.nodes, selector)
    pool_cpu = pool_cpu_allocatable_millicores(pool_nodes)
    pool_mem = pool_memory_allocatable_bytes(pool_nodes)

    if ctx.workloads and pool_cpu and pool_mem:
        workload_summary = summarize_workloads(ctx.workloads)
        cpu_requests = workload_summary.cpu_requests
        memory_requests = workload_summary.memory_requests
        cpu_complete = (
            cpu_requests.available
            and cpu_requests.total_normalized is not None
        )
        memory_complete = (
            memory_requests.available
            and memory_requests.total_normalized is not None
        )
        ns_cpu = cpu_requests.total_normalized if cpu_complete else None
        ns_mem = memory_requests.total_normalized if memory_complete else None
        selector_desc = (
            ", ".join(f"{k}={v}" for k, v in sorted(selector.items()))
            if selector
            else "todos os nós coletados"
        )

        analysis_parts: list[str] = []
        if ns_cpu is not None:
            analysis_parts.append(
                f"CPU disponível: {ns_cpu / pool_cpu * 100:.2f}% "
                f"({format_cpu_millicores(ns_cpu)} de "
                f"{format_cpu_millicores(pool_cpu)})"
            )
        else:
            analysis_parts.append(
                f"CPU indisponível: {cpu_requests.note or 'cobertura incompleta'}"
            )
        if ns_mem is not None:
            analysis_parts.append(
                f"memória disponível: {ns_mem / pool_mem * 100:.2f}% "
                f"({format_memory_bytes(ns_mem)} de "
                f"{format_memory_bytes(pool_mem)})"
            )
        else:
            analysis_parts.append(
                f"memória indisponível: "
                f"{memory_requests.note or 'cobertura incompleta'}"
            )

        nodes_display = f"{len(pool_nodes)} {'nó' if len(pool_nodes) == 1 else 'nós'}"
        if ns_cpu is not None and ns_mem is not None:
            finding_analysis = (
                f"Requests do namespace representam "
                f"{ns_cpu / pool_cpu * 100:.2f}% CPU e "
                f"{ns_mem / pool_mem * 100:.2f}% memória do pool allocatable "
                f"({nodes_display}, pool `{selector_desc}`)."
            )
            if exclusion_note := active_reservation_exclusion_note(ctx.workloads):
                finding_analysis += f" {exclusion_note}."
        else:
            finding_analysis = (
                "Cobertura de requests do namespace × pool allocatable "
                f"({nodes_display}, pool `{selector_desc}`): "
                + "; ".join(analysis_parts)
                + "."
            )

        builder.add(
            category="WNODE",
            severity=Severity.INFO,
            confidence=Confidence.MEDIUM,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="CPU request namespace vs pool allocatable",
                    value=(
                        f"namespace={format_cpu_millicores(ns_cpu) if ns_cpu is not None else 'indisponível'}, "
                        f"pool={format_cpu_millicores(pool_cpu)}"
                    ),
                ),
                EvidenceItem(
                    description="Memory request namespace vs pool allocatable",
                    value=(
                        f"namespace={format_memory_bytes(ns_mem) if ns_mem is not None else 'indisponível'}, "
                        f"pool={format_memory_bytes(pool_mem)}"
                    ),
                ),
                EvidenceItem(
                    description="Pool de scheduling",
                    value=f"selector={selector_desc}, nós={len(pool_nodes)}",
                ),
            ),
            analysis=finding_analysis,
            limitation=(
                "Capacidade reservada (requests), não consumo real. "
                "Pool compartilhado entre namespaces."
            ),
            affected_resources=(
                f"Namespace/{namespace}",
                *(f"Node/{node.name}" for node in pool_nodes),
            ),
            sources=tuple(dict.fromkeys((
                *(workload.source for workload in ctx.workloads),
                *(node.source for node in pool_nodes),
            ))),
        )

    _analyze_datacenter_placement(ctx, builder)
    _analyze_app_pool_capacity(ctx, builder)


def _analyze_datacenter_placement(
    ctx: AnalysisContext,
    builder: FindingBuilder,
) -> None:
    node_by_name = {n.name: n for n in ctx.nodes}
    namespace = ctx.namespace

    dc_counts: Counter[str] = Counter()
    unknown = 0
    for workload in ctx.workloads:
        for placement in workload.placements:
            if not placement.node_name:
                continue
            node = node_by_name.get(placement.node_name)
            if node and node.datacenter:
                dc_counts[node.datacenter] += 1
            else:
                unknown += 1

    if dc_counts:
        builder.add(
            category="WNODE",
            severity=Severity.INFO,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="Pods por datacenter",
                    value=str(dict(dc_counts)),
                ),
                EvidenceItem(
                    description="Pods sem datacenter no nó",
                    value=str(unknown),
                ),
            ),
            analysis=(
                "Distribuição de pods do namespace entre datacenters: "
                + ", ".join(f"{dc}={count}" for dc, count in sorted(dc_counts.items()))
                + ("." if not unknown else f" ({unknown} sem label datacenter).")
            ),
            limitation=(
                "Baseado somente na label `datacenter` dos worknodes e no placement "
                "observado dos pods; não representa alocação cluster-wide."
            ),
        )

    for workload in ctx.workloads:
        if not workload.placements:
            continue
        desired = workload.replicas_desired or len(workload.placements)
        if desired < 2:
            continue
        dcs: set[str] = set()
        for placement in workload.placements:
            node = node_by_name.get(placement.node_name or "")
            if node and node.datacenter:
                dcs.add(node.datacenter)
        if len(dcs) == 1 and len(workload.placements) >= 2:
            only_dc = next(iter(dcs))
            builder.add(
                category="WNODE",
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                evidence=(
                    EvidenceItem(
                        description="Datacenters com pods do workload",
                        value=only_dc,
                    ),
                    EvidenceItem(
                        description="Pods observados",
                        value=str(len(workload.placements)),
                    ),
                ),
                analysis=(
                    f"`{workload.name}` possui {len(workload.placements)} pod(s) "
                    f"somente no datacenter `{only_dc}`."
                ),
                impact="Falha do datacenter único indisponibiliza todas as réplicas observadas.",
                recommendation=(
                    "Distribuir réplicas entre datacenters (labels `datacenter`) "
                    "via topologySpreadConstraints ou afinidade."
                ),
                limitation=(
                    "Concentração restrita aos pods presentes no snapshot; não "
                    "representa placement cluster-wide."
                ),
                sources=(workload.source,),
            )


def _analyze_app_pool_capacity(
    ctx: AnalysisContext,
    builder: FindingBuilder,
) -> None:
    app_nodes = tuple(n for n in ctx.nodes if n.role == "app")
    if len(app_nodes) < 2:
        return

    mem_values = [
        n.memory_allocatable.normalized_value
        for n in app_nodes
        if n.memory_allocatable is not None
    ]
    cpu_values = [
        n.cpu_allocatable.normalized_value
        for n in app_nodes
        if n.cpu_allocatable is not None
    ]
    if len(mem_values) < 2:
        return

    mem_min, mem_max = min(mem_values), max(mem_values)
    if mem_max <= 0 or mem_min / mem_max >= 0.85:
        return

    dcs = sorted({n.datacenter or "—" for n in app_nodes})
    cpu_display = "—"
    if cpu_values:
        cpu_display = (
            f"{format_cpu_millicores(min(cpu_values))}–"
            f"{format_cpu_millicores(max(cpu_values))}"
        )
    builder.add(
        category="WNODE",
        severity=Severity.INFO,
        confidence=Confidence.HIGH,
        namespace=ctx.namespace,
        evidence=(
            EvidenceItem(
                description="Pool type=app",
                value=(
                    f"nós={len(app_nodes)}, datacenters={dcs}, "
                    f"mem={format_memory_bytes(mem_min)}–{format_memory_bytes(mem_max)}, "
                    f"cpu={cpu_display}"
                ),
            ),
        ),
        analysis=(
            f"O pool `type=app` tem {len(app_nodes)} nós em {', '.join(dcs)} "
            f"com memória allocatable heterogênea "
            f"({format_memory_bytes(mem_min)} a {format_memory_bytes(mem_max)})."
        ),
        impact=(
            "Pods com memory request acima do menor nó do pool só agendam "
            "em um subconjunto dos workers."
        ),
        recommendation=(
            "Dimensionar requests pelo menor nó do pool app ou separar pools "
            "por capacidade."
        ),
    )
