"""Conservative dependency correlation from normalized inventory evidence."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from kubeoptix_core_ai.models.inventory import (
    DependencyEdge,
    DependencyStatus,
    ServiceEndpointsSpec,
)
from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.source import FieldRef
from kubeoptix_core_ai.visualization.topology.matcher import services_for_workload, workloads_for_service
from kubeoptix_core_ai.analysis.workload_refs import declared_service_references


def _field(file_path: str, field_path: str) -> FieldRef:
    return FieldRef(file_path=file_path, field_path=field_path)


def _by_name(resources: Iterable, *, namespace: str | None = None) -> dict[str, list]:
    index: dict[str, list] = defaultdict(list)
    for resource in resources:
        resource_namespace = getattr(resource, "namespace", None)
        if namespace is not None and resource_namespace not in {None, "", namespace}:
            continue
        index[str(getattr(resource, "name")).lower()].append(resource)
    return index


def _route_service_status(route, services: list) -> DependencyStatus:
    if not services:
        return DependencyStatus.UNMATCHED
    if len(services) > 1:
        return DependencyStatus.AMBIGUOUS
    if route.target_port is None:
        return DependencyStatus.MATCHED
    service = services[0]
    matching_ports = [
        port
        for port in service.ports
        if route.target_port in {port.name, port.port}
    ]
    return DependencyStatus.MATCHED if matching_ports else DependencyStatus.STALE


def _endpoint_status(service, endpoint: ServiceEndpointsSpec) -> DependencyStatus:
    if not endpoint.ready_addresses:
        return DependencyStatus.STALE
    if not service.ports or not endpoint.ports:
        return DependencyStatus.MATCHED
    service_ports = {
        value
        for port in service.ports
        for value in (port.name, port.port, port.target_port)
        if value is not None
    }
    endpoint_ports = {
        value
        for port in endpoint.ports
        for value in (port.name, port.port)
        if value is not None
    }
    return (
        DependencyStatus.MATCHED
        if service_ports.intersection(endpoint_ports)
        else DependencyStatus.STALE
    )


def build_dependency_edges(
    *,
    namespace: str,
    workloads: tuple,
    services: tuple,
    endpoints: tuple[ServiceEndpointsSpec, ...],
    routes: tuple,
    configmaps: tuple,
    secrets: tuple,
    pvcs: tuple,
    service_accounts: tuple = (),
    external_secrets: tuple = (),
    certificates: tuple[CertificateSpec, ...] = (),
) -> tuple[DependencyEdge, ...]:
    service_index = _by_name(services, namespace=namespace)
    endpoint_index: dict[str, list[ServiceEndpointsSpec]] = defaultdict(list)
    for endpoint in endpoints:
        if endpoint.namespace in {"", namespace}:
            endpoint_index[endpoint.service_name.lower()].append(endpoint)

    resource_indexes = {
        "ConfigMap": _by_name(configmaps, namespace=namespace),
        "Secret": _by_name(secrets, namespace=namespace),
        "PersistentVolumeClaim": _by_name(pvcs, namespace=namespace),
    }
    certificate_sources_by_secret = {
        certificate.secret_name.lower(): certificate.source
        for certificate in certificates
        if certificate.namespace in {"", namespace}
        and certificate.source.resource_kind == "Secret"
    }
    edges: list[DependencyEdge] = []

    for route in routes:
        target_name = route.target_service or ""
        candidates = service_index.get(target_name.lower(), []) if target_name else []
        status = _route_service_status(route, candidates)
        sources = tuple(candidate.source for candidate in candidates[:1])
        edges.append(
            DependencyEdge(
                source_kind="Route",
                source_name=route.name,
                target_kind="Service",
                target_name=target_name or "<undefined>",
                relation="routes_to",
                status=status,
                namespace=namespace,
                description=(
                    "Route target and port matched"
                    if status is DependencyStatus.MATCHED
                    else "Route target is missing, ambiguous, or references a stale port"
                ),
                evidence=(_field(route.source.file_path, "spec.to.name"),),
                sources=(route.source, *sources),
            )
        )
        if route.tls_secret:
            secret_name = route.tls_secret
            candidates = resource_indexes["Secret"].get(secret_name.lower(), [])
            certificate_source = certificate_sources_by_secret.get(secret_name.lower())
            status = (
                DependencyStatus.MATCHED
                if candidates or certificate_source
                else DependencyStatus.UNMATCHED
            )
            edges.append(
                DependencyEdge(
                    source_kind="Route",
                    source_name=route.name,
                    target_kind="Secret",
                    target_name=secret_name,
                    relation="tls_certificate",
                    status=status,
                    namespace=namespace,
                    description="Route TLS certificate Secret correlation",
                    evidence=(
                        _field(route.source.file_path, "spec.tls.externalCertificate.name"),
                    ),
                    sources=(route.source,)
                    + tuple(candidate.source for candidate in candidates[:1])
                    + ((certificate_source,) if certificate_source else ()),
                )
            )

    for service in services:
        if service.selector:
            matched_workloads = workloads_for_service(service, workloads)
            if not matched_workloads:
                edges.append(
                    DependencyEdge(
                        source_kind="Service",
                        source_name=service.name,
                        target_kind="Workload",
                        target_name="<selector>",
                        relation="selects",
                        status=DependencyStatus.UNMATCHED,
                        namespace=namespace,
                        description="Service selector has no matching workload",
                        evidence=(_field(service.source.file_path, "spec.selector"),),
                        sources=(service.source,),
                    )
                )
            for workload in matched_workloads:
                edges.append(
                    DependencyEdge(
                        source_kind="Service",
                        source_name=service.name,
                        target_kind=workload.kind,
                        target_name=workload.name,
                        relation="selects",
                        status=DependencyStatus.MATCHED,
                        namespace=namespace,
                        evidence=(
                            _field(service.source.file_path, "spec.selector"),
                            _field(
                                workload.source.file_path,
                                "spec.template.metadata.labels",
                            ),
                        ),
                        sources=(service.source, workload.source),
                    )
                )
            service_endpoints = endpoint_index.get(service.name.lower(), [])
            if service_endpoints:
                for endpoint in service_endpoints:
                    edges.append(
                        DependencyEdge(
                            source_kind="Service",
                            source_name=service.name,
                            target_kind=endpoint.resource_kind,
                            target_name=endpoint.name,
                            relation="publishes_endpoints",
                            status=_endpoint_status(service, endpoint),
                            namespace=namespace,
                            evidence=(
                                _field(service.source.file_path, "metadata.name"),
                                _field(endpoint.source.file_path, "subsets")
                                if endpoint.resource_kind == "Endpoints"
                                else _field(endpoint.source.file_path, "endpoints"),
                            ),
                            sources=(service.source, endpoint.source),
                        )
                    )
            else:
                edges.append(
                    DependencyEdge(
                        source_kind="Service",
                        source_name=service.name,
                        target_kind="Endpoints",
                        target_name=service.name,
                        relation="publishes_endpoints",
                        status=DependencyStatus.UNMATCHED,
                        namespace=namespace,
                        description="No Endpoints or EndpointSlice collected for the Service",
                        evidence=(_field(service.source.file_path, "metadata.name"),),
                        sources=(service.source,),
                    )
                )
        else:
            service_endpoints = endpoint_index.get(service.name.lower(), [])
            if service.external_name:
                edges.append(
                    DependencyEdge(
                        source_kind="Service",
                        source_name=service.name,
                        target_kind="External",
                        target_name=service.external_name,
                        relation="external_backend",
                        status=DependencyStatus.MATCHED,
                        namespace=namespace,
                        description="Selectorless ExternalName Service",
                        evidence=(
                            _field(service.source.file_path, "spec.externalName"),
                        ),
                        sources=(service.source,),
                    )
                )
            elif service_endpoints:
                for endpoint in service_endpoints:
                    edges.append(
                        DependencyEdge(
                            source_kind="Service",
                            source_name=service.name,
                            target_kind=endpoint.resource_kind,
                            target_name=endpoint.name,
                            relation="custom_backend",
                            status=_endpoint_status(service, endpoint),
                            namespace=namespace,
                            description="Selectorless Service backed by explicit endpoints",
                            evidence=(
                                _field(service.source.file_path, "spec.selector"),
                                _field(endpoint.source.file_path, "subsets")
                                if endpoint.resource_kind == "Endpoints"
                                else _field(endpoint.source.file_path, "endpoints"),
                            ),
                            sources=(service.source, endpoint.source),
                        )
                    )
            else:
                edges.append(
                    DependencyEdge(
                        source_kind="Service",
                        source_name=service.name,
                        target_kind="Custom",
                        target_name=service.name,
                        relation="custom_backend",
                        status=DependencyStatus.UNMATCHED,
                        namespace=namespace,
                        description="Selectorless Service has no collected explicit endpoint",
                        evidence=(_field(service.source.file_path, "spec.selector"),),
                        sources=(service.source,),
                    )
                )

    pod_workloads: dict[str, list] = defaultdict(list)
    for workload in workloads:
        for placement in workload.placements:
            pod_workloads[placement.pod_name.lower()].append(workload)
    for endpoint in endpoints:
        for address in endpoint.addresses:
            if not address.target_name:
                continue
            status = DependencyStatus.MATCHED
            sources = [endpoint.source]
            target_workloads = pod_workloads.get(address.target_name.lower(), [])
            if address.target_kind == "Pod" and not target_workloads:
                status = DependencyStatus.STALE
            elif len(target_workloads) > 1:
                status = DependencyStatus.AMBIGUOUS
            elif address.ready is False:
                status = DependencyStatus.STALE
            if len(target_workloads) == 1:
                sources.append(target_workloads[0].source)
            edges.append(
                DependencyEdge(
                    source_kind=endpoint.resource_kind,
                    source_name=endpoint.name,
                    target_kind=address.target_kind or "Endpoint",
                    target_name=address.target_name,
                    relation="targets",
                    status=status,
                    namespace=namespace,
                    description=(
                        "Endpoint target is current"
                        if status is DependencyStatus.MATCHED
                        else "Endpoint target is stale, not ready, or ambiguous"
                    ),
                    evidence=(address.source,),
                    sources=tuple(sources),
                )
            )

    for workload in workloads:
        own_services = {svc.name for svc in services_for_workload(workload, services)}
        for ref in declared_service_references(workload, configmaps):
            service_name = ref.name
            if service_name in own_services or service_name not in service_index:
                continue
            candidates = service_index[service_name]
            status = (
                DependencyStatus.MATCHED
                if len(candidates) == 1
                else DependencyStatus.AMBIGUOUS
            )
            cm_sources = tuple(item.source for item in resource_indexes["ConfigMap"].get(ref.configmap or "", ()))
            edges.append(
                DependencyEdge(
                    source_kind=workload.kind,
                    source_name=workload.name,
                    target_kind="Service",
                    target_name=service_name,
                    relation="calls",
                    status=status,
                    namespace=namespace,
                    description="Workload references a Service in declared configuration",
                    evidence=(FieldRef.from_source(workload.source, ref.field_path),
                              *(FieldRef.from_source(cm, f"data.{ref.config_key}") for cm in cm_sources)),
                    sources=(workload.source, *cm_sources, *(candidate.source for candidate in candidates)),
                )
            )

    for workload in workloads:
        for reference in workload.resource_references:
            index = resource_indexes.get(reference.resource_kind)
            candidates = index.get(reference.name.lower(), []) if index else []
            certificate_source = (
                certificate_sources_by_secret.get(reference.name.lower())
                if reference.resource_kind == "Secret"
                else None
            )
            status = DependencyStatus.MATCHED
            if not candidates:
                status = (
                    DependencyStatus.MATCHED
                    if certificate_source
                    else DependencyStatus.UNMATCHED
                )
            elif len(candidates) > 1:
                status = DependencyStatus.AMBIGUOUS
            else:
                resource = candidates[0]
                keys = getattr(resource, "keys", ())
                phase = getattr(resource, "phase", None)
                if reference.key and reference.key not in keys:
                    status = DependencyStatus.STALE
                elif phase in {"Lost", "Failed"}:
                    status = DependencyStatus.STALE
            sources = (
                (workload.source,)
                + tuple(candidate.source for candidate in candidates[:1])
                + ((certificate_source,) if certificate_source else ())
            )
            edges.append(
                DependencyEdge(
                    source_kind=workload.kind,
                    source_name=workload.name,
                    target_kind=reference.resource_kind,
                    target_name=reference.name,
                    relation=reference.usage,
                    status=status,
                    namespace=namespace,
                    description=(
                        "Referenced resource matched"
                        if status is DependencyStatus.MATCHED
                        else "Referenced resource is missing, ambiguous, or stale"
                    ),
                    evidence=(reference.source,),
                    sources=sources,
                )
            )

    for service_account in service_accounts:
        pull_refs = (
            ("imagePullSecrets", name)
            for name in service_account.image_pull_secret_names
        )
        for relation, secret_name in pull_refs:
            candidates = resource_indexes["Secret"].get(secret_name.lower(), [])
            certificate_source = certificate_sources_by_secret.get(secret_name.lower())
            status = (
                DependencyStatus.MATCHED
                if len(candidates) == 1 or certificate_source
                else DependencyStatus.AMBIGUOUS
                if candidates
                else DependencyStatus.UNMATCHED
            )
            edges.append(
                DependencyEdge(
                    source_kind="ServiceAccount",
                    source_name=service_account.name,
                    target_kind="Secret",
                    target_name=secret_name,
                    relation=relation,
                    status=status,
                    namespace=namespace,
                    description="ServiceAccount references Secret metadata",
                    evidence=(
                        _field(
                            service_account.source.file_path,
                            f"{relation}.name",
                        ),
                    ),
                    sources=(service_account.source,)
                    + tuple(candidate.source for candidate in candidates[:1])
                    + ((certificate_source,) if certificate_source else ()),
                )
            )

    for external_secret in external_secrets:
        target_name = external_secret.target_secret or external_secret.name
        candidates = resource_indexes["Secret"].get(target_name.lower(), [])
        status = (
            DependencyStatus.MATCHED
            if len(candidates) == 1
            else DependencyStatus.AMBIGUOUS
            if candidates
            else DependencyStatus.UNMATCHED
        )
        edges.append(
            DependencyEdge(
                source_kind="ExternalSecret",
                source_name=external_secret.name,
                target_kind="Secret",
                target_name=target_name,
                relation="materializes",
                status=status,
                namespace=namespace,
                description="ExternalSecret target Secret correlation",
                evidence=(
                    _field(external_secret.source.file_path, "spec.target.name"),
                ),
                sources=(external_secret.source,)
                + tuple(candidate.source for candidate in candidates[:1]),
            )
        )

    return tuple(
        sorted(
            edges,
            key=lambda edge: (
                edge.source_kind,
                edge.source_name,
                edge.relation,
                edge.target_kind,
                edge.target_name,
                edge.status.value,
            ),
        )
    )
