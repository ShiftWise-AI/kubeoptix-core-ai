"""Diagrama consolidado de arquitetura do namespace (artefatos estáticos YAML)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from kubeoptix_core_ai.analysis.namespace_partition import ProposedNamespace
from kubeoptix_core_ai.analysis.workload_refs import (
    application_objects,
    declared_service_references,
    extract_cross_namespace_service_refs,
    extract_database_refs,
    extract_service_calls,
)
from kubeoptix_core_ai.models.inventory import RouteSpec, ServiceSpec
from kubeoptix_core_ai.models.source import DataSourceRef, source_from_document
from kubeoptix_core_ai.models.workload import Workload
from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.report.pipeline import AssessmentBundle
from kubeoptix_core_ai.visualization.manifest_sources.manifests import (
    architecture_ingress_paths,
)
from kubeoptix_core_ai.visualization.manifest_sources.yamlutil import (
    load_diagram_documents,
)
from kubeoptix_core_ai.visualization.models import (
    DiagramEdge,
    DiagramNode,
    FlowchartDataset,
    FlowchartSubgraph,
)
from kubeoptix_core_ai.visualization.provenance import from_source, matched
from kubeoptix_core_ai.visualization.route_labels import (
    tls_edge_label as _tls_edge_label,
)
from kubeoptix_core_ai.visualization.topology.matcher import services_for_workload, workloads_for_service

_SUBGRAPH_CURRENT = "ns_current"
_SUBGRAPH_OTHER = "ns_other"
_SUBGRAPH_EXTERNAL = "external"

_SCOPE_LABELS = {
    "internal": "interno",
    "cross_namespace": "entre namespaces",
    "external": "externo",
}


@dataclass(frozen=True)
class _EntryPoint:
    kind: str
    name: str
    source: DataSourceRef
    backends: tuple[str, ...]
    details: tuple[str, ...] = ()
    secrets: tuple[str, ...] = ()


def architecture_entry_points(bundle: AssessmentBundle) -> tuple[_EntryPoint, ...]:
    entries = []
    for route in bundle.context.routes:
        details = [route.host] if route.host else []
        if route.target_port is not None:
            details.append(f"target_port={route.target_port}")
        if route.tls_termination:
            tls = f"TLS: {route.tls_termination}"
            if route.tls_insecure_policy:
                tls += f" / {route.tls_insecure_policy}"
            details.append(tls)
        entries.append(_EntryPoint(
            "Route", route.name, route.source,
            ((route.target_service,) if route.target_service else ()) + route.alternate_services,
            tuple(details), (route.tls_secret,) if route.tls_secret else (),
        ))
    root = bundle.config.namespace_path(bundle.context.namespace)
    for path in architecture_ingress_paths(root):
        for doc in load_diagram_documents(path):
            if doc.get("kind") != "Ingress":
                continue
            metadata = doc.get("metadata") or {}
            spec = doc.get("spec") or {}
            if metadata.get("namespace", bundle.context.namespace) != bundle.context.namespace:
                continue
            rules = spec.get("rules") or ()
            backends = [spec.get("defaultBackend") or spec.get("backend") or {}]
            backends.extend(
                item.get("backend") or {}
                for rule in rules for item in (rule.get("http") or {}).get("paths", ())
            )
            services = tuple(
                name for backend in backends
                if isinstance(name := (backend.get("service") or {}).get("name") or backend.get("serviceName"), str)
            )
            entries.append(_EntryPoint(
                "Ingress", metadata.get("name") or path.stem, source_from_document(path, doc), services,
                (
                    *tuple(dict.fromkeys(rule["host"] for rule in rules if rule.get("host"))),
                    *(("TLS: edge",) if spec.get("tls") else ()),
                ),
                tuple(tls["secretName"] for tls in spec.get("tls") or () if tls.get("secretName")),
            ))
    return tuple(entries)


def build_report_architecture_diagram(
    bundle: AssessmentBundle,
    locale: str,
    *,
    proposal: ProposedNamespace | None = None,
    groups: tuple[ProposedNamespace, ...] = (),
) -> FlowchartDataset | None:
    """Build either view from the same inventory and evidenced relationships."""
    ctx = bundle.context
    selected = set(proposal.workload_names) if proposal else None
    workloads = tuple(wl for wl in ctx.workloads if selected is None or wl.name in selected)
    destinations = {name: group.suggested_name for group in groups for name in group.workload_names}
    nodes: dict[str, DiagramNode] = {}
    edges: list[DiagramEdge] = []
    configs = {
        (kind, item.name): item.source
        for kind, items in (("ConfigMap", ctx.configmaps), ("Secret", ctx.secrets), ("PVC", ctx.pvcs))
        for item in items
    }

    def add_reference(owner: str, kind: str, name: str, evidence: DataSourceRef) -> None:
        config_id = f"{kind}:{name}"
        source = configs.get((kind, name))
        details: tuple[str, ...] = ()
        if source is not None:
            if kind == "Secret":
                secret = next((item for item in ctx.secrets if item.name == name), None)
                secret_type = secret.secret_type if secret and secret.secret_type else "Opaque"
                details = (f"type={'TLS / ' if owner.startswith(('Route:', 'Ingress:')) else ''}{secret_type}",)
            elif kind == "PVC":
                claim = next((item for item in ctx.pvcs if item.name == name), None)
                if claim and claim.storage_request:
                    details = (f"storage={claim.storage_request.raw}",)
                else:
                    details = ("type=PVC",)
            else:
                details = ("type=ConfigMap",)
        nodes.setdefault(config_id, DiagramNode(
            id=config_id, node_type="config", label=f"{kind}/{name}", subgraph=_SUBGRAPH_CURRENT,
            provenance=(from_source(source),) if source else (),
            details=details if source else ("unmatched",),
        ))
        edges.append(DiagramEdge(
            source_id=owner, target_id=config_id, edge_type="references",
            evidence=(from_source(evidence),),
        ))

    def workload_id(workload: Workload) -> str:
        return f"workload:{workload.kind}:{workload.name}"

    for workload in workloads:
        node_id = workload_id(workload)
        details = []
        if workload.replicas_ready is not None and workload.replicas_desired is not None:
            details.append(f"{translate_report('Réplicas prontas', locale)}: {workload.replicas_ready}/{workload.replicas_desired}")
            details.append(f"replicas={workload.replicas_desired}/{workload.replicas_ready}")
        container_names = tuple(dict.fromkeys(container.name for container in workload.containers if container.name))
        if container_names:
            details.append(f"containers={', '.join(container_names)}")
        details.extend(dict.fromkeys(container.image for container in workload.containers if container.image))
        linked_sources = (
            *(resource.source for resource in (workload.hpa, workload.vpa, workload.pdb) if resource is not None),
            *(source for pod in workload.placements for source in pod.provenance if source.resource_kind == "Pod"),
        )
        nodes[node_id] = DiagramNode(
            id=node_id, node_type="workload", label=f"{workload.kind}/{workload.name}",
            subgraph=_SUBGRAPH_CURRENT, details=tuple(details),
            provenance=tuple(from_source(source) for source in (workload.source, *linked_sources)),
        )
        for kind, name in application_objects(workload):
            add_reference(node_id, kind, name, workload.source)

    backends = {service.name: workloads_for_service(service, ctx.workloads) for service in ctx.services}
    calls = {
        wl.name: extract_service_calls(
            wl, {name for name, targets in backends.items() if wl not in targets}, ctx.configmaps
        )
        for wl in workloads
    }
    referenced_services = {name for refs in calls.values() for name, _, _ in refs}
    for service in ctx.services:
        targets = tuple(wl for wl in backends[service.name] if selected is None or wl.name in selected)
        if proposal and not targets and (backends[service.name] or service.name not in referenced_services):
            continue
        service_id = f"service:{service.name}"
        ports = tuple(
            f"{port.port}"
            + (f" → {port.target_port}" if port.target_port is not None else "")
            + (f" / {port.protocol}" if port.protocol else "")
            for port in service.ports if port.port is not None
        )
        nodes[service_id] = DiagramNode(
            id=service_id, node_type="service", label=f"Service/{service.name}",
            provenance=(from_source(service.source),),
            details=(f"service_type={service.service_type or 'ClusterIP'}", *ports),
        )
        for workload in targets:
            edges.append(DiagramEdge(
                source_id=service_id, target_id=workload_id(workload), edge_type="selects",
                evidence=(matched("service.spec.selector ⊆ pod template labels", source=service.source),),
            ))
    for entry in architecture_entry_points(bundle):
        targets = tuple(
            name for name in dict.fromkeys(entry.backends)
            if not proposal or f"service:{name}" in nodes
        )
        if proposal and not targets:
            continue
        route_id = f"{entry.kind}:{entry.name}"
        nodes[route_id] = DiagramNode(
            id=route_id, node_type="route", label=f"{entry.kind}/{entry.name}",
            provenance=(from_source(entry.source),), details=entry.details,
        )
        for name in targets:
            service_id = f"service:{name}"
            nodes.setdefault(service_id, DiagramNode(
                id=service_id, node_type="service", label=f"Service/{name}",
                details=("unmatched",),
            ))
            edges.append(DiagramEdge(
                source_id=route_id, target_id=service_id, edge_type="routes_to",
                evidence=(from_source(entry.source, field_path="spec"),),
            ))
        for name in dict.fromkeys(entry.secrets):
            add_reference(route_id, "Secret", name, entry.source)

    selected_workload_names = {workload.name for workload in workloads}
    for workload in workloads:
        for service_name, field, _ in calls[workload.name]:
            service_id = f"service:{service_name}"
            targets = [service_id] if service_id in nodes else []
            for target_workload in backends[service_name]:
                if (
                    target_workload.name == workload.name
                    or target_workload.name not in selected_workload_names
                ):
                    continue
                edges.append(DiagramEdge(
                    source_id=workload_id(workload),
                    target_id=workload_id(target_workload),
                    edge_type="calls",
                    communication_scope="internal",
                    evidence=(from_source(workload.source, field_path=field),),
                ))
            if proposal:
                remote = {
                    destinations[wl.name] for wl in backends[service_name]
                    if wl.name in destinations and destinations[wl.name] != proposal.suggested_name
                }
                for namespace in sorted(remote):
                    external_id = f"external:{namespace}:{service_name}"
                    nodes.setdefault(external_id, DiagramNode(
                        id=external_id, node_type="external_service", label=f"Service/{service_name}",
                        subgraph=namespace,
                        details=(f"Namespace: {namespace}", translate_report("Chamada entre namespaces", locale)),
                    ))
                    targets.append(external_id)
            for target in targets:
                edges.append(DiagramEdge(
                    source_id=workload_id(workload), target_id=target, edge_type="calls",
                    communication_scope="cross_namespace" if target != service_id else "internal",
                    evidence=(from_source(workload.source, field_path=field),),
                ))

    if not nodes:
        return None
    title = translate_report("Arquitetura do namespace", locale)
    namespace = f"Namespace: {ctx.namespace}"
    if proposal:
        title = f"{translate_report('Arquitetura proposta', locale)} — {proposal.suggested_name}"
        namespace = f"{translate_report('Namespace proposto', locale)}: {proposal.suggested_name}"
    worker_nodes = {pod.node_name for wl in workloads for pod in wl.placements if pod.node_name}
    if len(worker_nodes) == 1:
        namespace += f"\n{translate_report('Nó observado', locale)}: {next(iter(worker_nodes))}"
    return FlowchartDataset(
        title=title,
        question=translate_report("Fluxo de entrada, Service e dependências internas", locale),
        direction="LR", locale=locale, nodes=tuple(nodes.values()), edges=tuple(edges),
        subgraphs=(FlowchartSubgraph(id=_SUBGRAPH_CURRENT, title=namespace),),
    )


def _edge_label(scope: str | None, detail: str | None) -> str | None:
    if scope and detail:
        return f"{detail} · {_SCOPE_LABELS[scope]}"
    if scope:
        return _SCOPE_LABELS[scope]
    return detail


def _pod_instance_label(workload: Workload) -> str:
    """Rótulo do Pod com contagem de instâncias evidenciada no inventário YAML."""
    desired = workload.replicas_desired
    ready = workload.replicas_ready
    placements = len(workload.placements)

    if desired is not None and ready is not None:
        count = f"{desired}/{ready} inst."
    elif desired is not None:
        count = f"{desired} inst."
    elif placements > 0:
        count = f"{placements} inst."
    else:
        return f"Pod/{workload.name}"

    return f"Pod/{workload.name} ({count})"


def _pod_node(wl: Workload) -> DiagramNode:
    return DiagramNode(
        id=f"pod_{wl.name}",
        node_type="workload",
        label=_pod_instance_label(wl),
        subgraph=_SUBGRAPH_CURRENT,
        provenance=(from_source(wl.source),),
    )


def _service_node(service: ServiceSpec) -> DiagramNode:
    return DiagramNode(
        id=f"svc_{service.name}",
        node_type="service",
        label=f"Service/{service.name}",
        subgraph=_SUBGRAPH_CURRENT,
        provenance=(from_source(service.source),),
    )


def _route_node(route: RouteSpec) -> DiagramNode:
    return DiagramNode(
        id=f"route_{route.name}",
        node_type="route",
        label=f"Route/{route.name}",
        subgraph=_SUBGRAPH_CURRENT,
        provenance=(from_source(route.source),),
    )


def _external_node(node_id: str, label: str, *, provenance: tuple) -> DiagramNode:
    return DiagramNode(
        id=node_id,
        node_type="external",
        label=label,
        subgraph=_SUBGRAPH_EXTERNAL,
        provenance=provenance,
    )


def _database_node(node_id: str, label: str, *, provenance: tuple) -> DiagramNode:
    return DiagramNode(
        id=node_id,
        node_type="database",
        label=label,
        subgraph=_SUBGRAPH_EXTERNAL,
        provenance=provenance,
    )


def _other_namespace_node(node_id: str, label: str, *, provenance: tuple) -> DiagramNode:
    return DiagramNode(
        id=node_id,
        node_type="messaging",
        label=label,
        subgraph=_SUBGRAPH_OTHER,
        provenance=provenance,
    )


def _add_edge(
    edges: list[DiagramEdge],
    *,
    source_id: str,
    target_id: str,
    edge_type: str,
    label: str | None = None,
    scope: str | None = None,
    evidence: tuple = (),
) -> None:
    edges.append(
        DiagramEdge(
            source_id=source_id,
            target_id=target_id,
            edge_type=edge_type,
            label=_edge_label(scope, label),
            communication_scope=scope,  # type: ignore[arg-type]
            evidence=evidence,
        )
    )


def build_namespace_architecture_diagram(
    bundle: AssessmentBundle,
    *,
    workloads: tuple[Workload, ...] | None = None,
    title: str | None = None,
    current_subgraph_title: str | None = None,
    question: str | None = None,
    include_isolated_workloads: bool = False,
) -> FlowchartDataset | None:
    """
    Diagrama simplificado de comunicação: Pods, Services, Routes, bancos e externos.

    Não inclui Secrets, imagens de container nem ConfigMaps. Apenas relações
    comprováveis nos YAMLs estáticos do inventário.
    """
    namespace = bundle.analysis.namespace
    all_workloads = bundle.context.workloads
    focus = workloads if workloads is not None else all_workloads
    focus_names = {wl.name for wl in focus}
    services = bundle.context.services
    routes = bundle.context.routes
    is_subset = workloads is not None and focus_names != {wl.name for wl in all_workloads}

    nodes: dict[str, DiagramNode] = {}
    edges: list[DiagramEdge] = []

    def _ensure_node(node: DiagramNode) -> None:
        nodes.setdefault(node.id, node)

    service_map = {svc.name: svc for svc in services}
    service_names = set(service_map)
    in_group_services = {
        svc.name
        for svc in services
        if any(wl.name in focus_names for wl in workloads_for_service(svc, all_workloads))
    }
    database_nodes: dict[str, str] = {}

    def _ensure_pod(wl: Workload) -> str:
        pod_id = f"pod_{wl.name}"
        _ensure_node(_pod_node(wl))
        return pod_id

    def _ensure_service(svc: ServiceSpec, *, subgraph: str | None = None) -> str:
        svc_id = f"svc_{svc.name}"
        node = _service_node(svc)
        if subgraph is not None:
            node = node.model_copy(update={"subgraph": subgraph})
        _ensure_node(node)
        return svc_id

    # Service → Pod (selector)
    for svc in services:
        selected = [
            wl for wl in workloads_for_service(svc, all_workloads) if wl.name in focus_names
        ]
        if not selected:
            continue
        for wl in selected:
            _add_edge(
                edges,
                source_id=_ensure_service(svc),
                target_id=_ensure_pod(wl),
                edge_type="selects",
                scope="internal",
                label="selector",
                evidence=(
                    matched(
                        "service.spec.selector ⊆ pod template labels",
                        source=svc.source,
                    ),
                ),
            )

    # Externo → Route → Service
    for route in routes:
        if not route.target_service:
            continue
        if is_subset and route.target_service not in in_group_services:
            continue

        host = route.host or route.name
        ext_id = f"ext_client_{route.name}"
        _ensure_node(
            _external_node(
                ext_id,
                f"Cliente externo / {host}",
                provenance=(from_source(route.source, field_path="spec.host"),),
            )
        )
        route_id = f"route_{route.name}"
        _ensure_node(_route_node(route))

        _add_edge(
            edges,
            source_id=ext_id,
            target_id=route_id,
            edge_type="ingress",
            scope="external",
            label=_tls_edge_label(route),
            evidence=(from_source(route.source, field_path="spec.host"),),
        )

        target_svc = service_map.get(route.target_service)
        if target_svc is None:
            _ensure_node(
                DiagramNode(
                    id=f"svc_{route.target_service}",
                    node_type="service",
                    label=f"Service/{route.target_service}",
                    subgraph=_SUBGRAPH_CURRENT,
                    provenance=(
                        from_source(
                            route.source,
                            field_path="spec.to.name",
                            description="Service referenciado; YAML ausente no inventário",
                        ),
                    ),
                )
            )
        svc_id = f"svc_{route.target_service}"
        _add_edge(
            edges,
            source_id=route_id,
            target_id=svc_id,
            edge_type="routes_to",
            scope="internal",
            label="spec.to",
            evidence=(from_source(route.source, field_path="spec.to.name"),),
        )

    # Service ExternalName → destino externo
    for svc in services:
        if not svc.external_name:
            continue
        if is_subset and svc.name not in in_group_services:
            continue
        ext_id = f"ext_name_{svc.name}"
        _ensure_node(
            _external_node(
                ext_id,
                f"Destino externo / {svc.external_name}",
                provenance=(from_source(svc.source, field_path="spec.externalName"),),
            )
        )
        _add_edge(
            edges,
            source_id=_ensure_service(svc),
            target_id=ext_id,
            edge_type="external_name",
            scope="external",
            label="ExternalName",
            evidence=(from_source(svc.source, field_path="spec.externalName"),),
        )

    for wl in focus:
        # Pod → Service interno (variáveis de ambiente)
        own_services = {svc.name for svc in services_for_workload(wl, services)}
        for ref in declared_service_references(wl, bundle.context.configmaps):
            service_name = ref.name
            if service_name not in service_names or service_name in own_services:
                continue
            svc = service_map[service_name]
            detail = f"ConfigMap/{ref.configmap}" if ref.configmap else f"env {ref.key}"
            outside = is_subset and service_name not in in_group_services
            subgraph = _SUBGRAPH_OTHER if outside else None
            scope = "cross_namespace" if outside else "internal"
            _add_edge(
                edges,
                source_id=_ensure_pod(wl),
                target_id=_ensure_service(svc, subgraph=subgraph),
                edge_type="http_call",
                scope=scope,
                label=detail,
                evidence=(from_source(wl.source, field_path=ref.field_path),),
            )

        # Pod → Banco de dados (credencial nomeada no YAML)
        for db_hint, field_path in extract_database_refs(wl):
            db_id = database_nodes.get(db_hint)
            if db_id is None:
                safe = re.sub(r"[^a-zA-Z0-9_]", "_", db_hint)[:40]
                db_id = f"db_{safe}"
                database_nodes[db_hint] = db_id
                label = (
                    f"Banco de dados / {db_hint}"
                    if len(db_hint) <= 48
                    else "Banco de dados"
                )
                _ensure_node(
                    _database_node(
                        db_id,
                        label,
                        provenance=(from_source(wl.source, field_path=field_path),),
                    )
                )
            _add_edge(
                edges,
                source_id=_ensure_pod(wl),
                target_id=db_id,
                edge_type="database",
                scope="external",
                label="credenciais DB",
                evidence=(from_source(wl.source, field_path=field_path),),
            )

        # Pod → recurso em outro namespace (somente DB evidenciado)
        for other_ns, name, field_path in extract_cross_namespace_service_refs(wl):
            other_id = f"other_db_{other_ns}_{name}".replace("-", "_")
            _ensure_node(
                _other_namespace_node(
                    other_id,
                    f"Banco de dados / {name} ({other_ns})",
                    provenance=(
                        from_source(
                            wl.source,
                            field_path=field_path,
                            description=f"namespace={other_ns}",
                        ),
                    ),
                )
            )
            _add_edge(
                edges,
                source_id=_ensure_pod(wl),
                target_id=other_id,
                edge_type="cross_namespace_db",
                scope="cross_namespace",
                label=f"namespace={other_ns}",
                evidence=(from_source(wl.source, field_path=field_path),),
            )

    if include_isolated_workloads:
        for wl in focus:
            _ensure_pod(wl)
    if not edges and not nodes:
        return None

    if not include_isolated_workloads:
        connected_ids = {e.source_id for e in edges} | {e.target_id for e in edges}
        nodes = {node_id: node for node_id, node in nodes.items() if node_id in connected_ids}
        if not nodes:
            return None

    current_title = current_subgraph_title or f"Namespace atual ({namespace})"
    subgraphs = (
        FlowchartSubgraph(id=_SUBGRAPH_CURRENT, title=current_title),
        FlowchartSubgraph(id=_SUBGRAPH_OTHER, title="Outros namespaces"),
        FlowchartSubgraph(id=_SUBGRAPH_EXTERNAL, title="Fora do cluster"),
    )

    return FlowchartDataset(
        title=title or "Arquitetura do namespace",
        question=question
        or "Como Pods, Services, Routes e dependências externas se comunicam?",
        direction="LR",
        nodes=tuple(nodes.values()),
        edges=tuple(edges),
        subgraphs=subgraphs,
    )


def build_proposed_namespace_architecture_diagram(
    bundle: AssessmentBundle,
    proposal: ProposedNamespace,
    locale: str = "pt-BR",
    *,
    groups: tuple[ProposedNamespace, ...] = (),
) -> FlowchartDataset | None:
    """Arquitetura do recorte de workloads proposto como namespace distinto."""
    return build_report_architecture_diagram(bundle, locale, proposal=proposal, groups=groups)
