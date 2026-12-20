"""Workload loader for a namespace."""

from __future__ import annotations

from collections.abc import Callable
from itertools import chain
from pathlib import Path

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.analysis.dependencies import build_dependency_edges
from kubeoptix_core_ai.discovery.scanner import discover_namespace, list_namespace_dirs
from kubeoptix_core_ai.errors import ConfigurationError, ParseError
from kubeoptix_core_ai.loaders.workload_correlation import (
    build_replicaset_index,
    correlate_autoscalers,
    correlate_metrics_by_workload,
    correlate_pdbs,
    correlate_pod_placements,
    enrich_workloads_with_correlations,
    filter_canonical_workloads,
    normalize_workload_documents,
)
from kubeoptix_core_ai.logging import get_logger
from kubeoptix_core_ai.models.inventory import (
    ConfigMapSpec,
    EventSpec,
    ExternalSecretSpec,
    OperatorCSVSpec,
    PodLogSummary,
    RouteSpec,
    SecretReference,
    SecretSpec,
    ServiceEndpointsSpec,
    ServiceSpec,
)
from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.evidence import CollectionMetadata, CollectionState
from kubeoptix_core_ai.parsers.certificate import (
    parse_certificate_metadata,
    parse_certificate_secret,
)
from kubeoptix_core_ai.parsers.collection_metadata import (
    CollectionManifestError,
    load_collection_metadata,
    load_manifest_artifact_paths,
)
from kubeoptix_core_ai.parsers.quantum import parse_quantum_evidence
from kubeoptix_core_ai.models.quantum import QuantumEvidence
from kubeoptix_core_ai.models.metrics import MetricSeries, PodMetricsSnapshot
from kubeoptix_core_ai.models.quota import LimitRangeSpec, ResourceQuotaSpec
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import (
    HPASpec,
    NamespaceWorkloadBundle,
    OwnerReference,
    PDBSpec,
    PodPlacement,
    VPASpec,
    Workload,
)
from kubeoptix_core_ai.normalize.ownership import (
    resolve_owner_chain,
    resolve_workload_from_owner,
    workload_name_from_pod,
)
from kubeoptix_core_ai.normalize.workload import enrich_workload
from kubeoptix_core_ai.parsers.configmap import parse_configmap
from kubeoptix_core_ai.parsers.csv import (
    catalog_keys_for_packagemanifest,
    operator_upgrade_status,
    packagemanifest_lookup_stems,
    parse_clusterserviceversion,
    parse_packagemanifest,
)
from kubeoptix_core_ai.parsers.event import parse_event
from kubeoptix_core_ai.parsers.endpoints import parse_endpoint_slice, parse_endpoints
from kubeoptix_core_ai.parsers.hpa import parse_hpa
from kubeoptix_core_ai.parsers.log import parse_pod_log
from kubeoptix_core_ai.parsers.metric_series import parse_metric_series
from kubeoptix_core_ai.parsers.pdb import parse_pdb
from kubeoptix_core_ai.parsers.pod import parse_pod
from kubeoptix_core_ai.parsers.pod_metrics import parse_pod_metrics
from kubeoptix_core_ai.parsers.pvc import (
    parse_persistent_volume,
    parse_pvc,
    parse_storage_backup,
    parse_storage_class,
    parse_volume_attachment,
    parse_volume_snapshot,
)
from kubeoptix_core_ai.parsers.quota import parse_limit_range, parse_resource_quota
from kubeoptix_core_ai.parsers.route import parse_route
from kubeoptix_core_ai.parsers.security import (
    parse_network_policy,
    parse_rbac_role,
    parse_role_binding,
    parse_security_context_constraints,
    parse_service_account,
)
from kubeoptix_core_ai.parsers.secret import parse_external_secret, parse_secret
from kubeoptix_core_ai.parsers.service import parse_service
from kubeoptix_core_ai.parsers.vpa import parse_vpa
from kubeoptix_core_ai.parsers.workload_controller import parse_workload_controller

logger = get_logger("loaders.workload")

_TRACKED_PATH_ATTRS = frozenset(
    {
        "workload_files",
        "workload_candidates",
        "pod_files",
        "pod_metrics_files",
        "metric_series_files",
        "hpa_files",
        "vpa_files",
        "pdb_files",
        "secret_files",
        "external_secret_files",
        "certificate_files",
        "quantum_evidence_files",
        "pvc_files",
        "persistent_volume_files",
        "volume_attachment_files",
        "storage_class_files",
        "volume_snapshot_files",
        "storage_backup_files",
        "resource_quota_files",
        "limit_range_files",
        "service_files",
        "endpoint_files",
        "route_files",
        "configmap_files",
        "csv_files",
        "packagemanifest_files",
        "event_files",
        "pod_log_files",
        "rbac_role_files",
        "role_binding_files",
        "service_account_files",
        "security_context_constraints_files",
        "network_policy_files",
    }
)


class _TrackingNamespacePaths:
    """Iterate namespace files and report progress after each one."""

    def __init__(
        self,
        paths,
        on_file_processed: Callable[[int, int], None],
        on_file_started: Callable[[Path], None] | None = None,
    ) -> None:
        self._paths = paths
        self._on_file_processed = on_file_processed
        self._on_file_started = on_file_started
        self._attempted = 0
        self._total = paths.processable_file_count

    def __getattr__(self, name: str):
        value = getattr(self._paths, name)
        if name in _TRACKED_PATH_ATTRS:
            return self._tracked(value)
        return value

    def _tracked(self, files):
        for item in files:
            if self._on_file_started is not None:
                self._on_file_started(item)
            yield item
            self._attempted += 1
            self._on_file_processed(self._attempted, self._total)


class WorkloadLoader:
    """Load and normalize workloads for a namespace."""

    def __init__(self, config: AnalyzerConfig | None = None) -> None:
        self._config = config or AnalyzerConfig.from_env()

    def load_namespace(
        self,
        namespace: str,
        *,
        on_file_processed: Callable[[int, int], None] | None = None,
        on_file_started: Callable[[Path], None] | None = None,
        include_olm: bool = True,
        include_events: bool = True,
        include_logs: bool = True,
        include_inventory: bool = True,
    ) -> NamespaceWorkloadBundle:
        """Load all workloads from a namespace."""
        namespace_root = self._config.namespace_path(namespace)
        if not namespace_root.is_dir():
            raise ConfigurationError(
                f"Diretório do namespace não encontrado: {namespace_root}"
            )

        paths = discover_namespace(namespace_root)
        parse_errors: list[str] = []
        skipped_files: list[str] = []
        processed_files: list[str] = []
        if on_file_processed is not None:
            paths = _TrackingNamespacePaths(
                paths,
                on_file_processed,
                on_file_started=on_file_started,
            )

        raw_workloads = self._load_workload_controllers(
            paths, parse_errors, processed_files
        )
        raw_workloads = normalize_workload_documents(
            raw_workloads, parse_errors, skipped_files
        )
        rs_index = build_replicaset_index(raw_workloads)
        job_targets = {
            workload.name: workload.parent_cronjob or workload.name
            for workload in raw_workloads
            if workload.kind == "Job"
        }

        hpas, vpas, pdbs = self._load_operational_resources(
            paths, parse_errors, processed_files
        )
        hpa_by_target, vpa_by_target = correlate_autoscalers(hpas, vpas)

        placements, qos_by_workload = self._load_pods(
            paths, rs_index, job_targets, parse_errors, skipped_files, processed_files
        )
        placements_by_workload = correlate_pod_placements(placements)

        metrics_by_workload = self._load_pod_metrics(
            paths, placements, job_targets, parse_errors, processed_files
        )
        metric_series = self._load_metric_series(
            paths, parse_errors, processed_files
        )

        canonical = []
        for workload in filter_canonical_workloads(raw_workloads):
            owner = _controller_owner(workload.owner_references)
            canonical.append(
                workload.model_copy(
                    update={
                        "owner_chain": (
                            resolve_owner_chain(
                                owner.kind,
                                owner.name,
                                rs_index,
                                owner,
                            )
                            if owner is not None
                            else ()
                        )
                    }
                )
            )
        pdb_by_workload = correlate_pdbs(pdbs, canonical)

        workloads = enrich_workloads_with_correlations(
            canonical,
            placements_by_workload,
            metrics_by_workload,
            qos_by_workload,
            hpa_by_target,
            vpa_by_target,
            pdb_by_workload,
        )
        workloads = [enrich_workload(w) for w in workloads]

        if not canonical and not raw_workloads:
            logger.info("Nenhum workload controller encontrado em %s", namespace_root)

        (
            pvcs,
            persistent_volumes,
            storage_classes,
            volume_attachments,
            volume_snapshots,
            storage_backups,
        ) = self._load_storage_resources(paths, parse_errors, processed_files)
        resource_quotas, limit_ranges = self._load_quota_resources(
            paths,
            parse_errors,
            processed_files,
        )
        services, endpoints, routes, configmaps, operators, events, pod_logs = (
            _load_inventory_resources(
                paths,
                parse_errors,
                processed_files,
                logger,
                include_olm=include_olm,
                include_events=include_events,
                include_logs=include_logs,
                include_inventory=include_inventory,
            )
        )
        (
            rbac_roles,
            role_bindings,
            service_accounts,
            security_context_constraints,
            network_policies,
        ) = (
            _load_security_resources(paths, parse_errors, processed_files, logger)
            if include_inventory
            else ((), (), (), (), ())
        )
        secret_references = _build_secret_references(workloads)
        certificates, secrets = _load_certificates(
            paths,
            secret_references,
            parse_errors,
            processed_files,
            logger,
        )
        external_secrets = _load_external_secrets(
            paths,
            parse_errors,
            processed_files,
            logger,
        )
        quantum_evidence, snapshot_certificates, quantum_error = _load_quantum_evidence(
            paths, parse_errors, processed_files, self._config.workloads_base,
        )
        if quantum_evidence is not None:
            certificates = tuple(
                certificate.model_copy(update={
                    "workloads": _certificate_workloads(certificate, secret_references),
                })
                for certificate in snapshot_certificates
            )
        elif quantum_error:
            certificates = ()
        dependencies = build_dependency_edges(
            namespace=namespace,
            workloads=tuple(workloads),
            services=services,
            endpoints=endpoints,
            routes=routes,
            configmaps=configmaps,
            secrets=secrets,
            pvcs=tuple(pvcs),
            service_accounts=service_accounts,
            external_secrets=external_secrets,
            certificates=certificates,
        )

        try:
            collection_metadata = load_collection_metadata(
                self._config.workloads_base,
                namespace,
            )
        except CollectionManifestError as exc:
            logger.warning("Não foi possível carregar metadados da coleta: %s", exc)
            parse_errors.append(str(exc))
            collection_metadata = (
                CollectionMetadata(
                    domain="collection_run",
                    state=CollectionState.UNKNOWN,
                    limitation="Manifesto de coleta inválido ou incompatível.",
                ),
            )

        return NamespaceWorkloadBundle(
            namespace=namespace,
            workloads=tuple(sorted(workloads, key=lambda w: w.name)),
            metric_series=tuple(metric_series),
            parse_errors=tuple(parse_errors),
            skipped_files=tuple(skipped_files),
            processed_files=tuple(sorted(processed_files)),
            collection_metadata=collection_metadata,
            pvcs=tuple(pvcs),
            persistent_volumes=tuple(persistent_volumes),
            storage_classes=tuple(storage_classes),
            volume_attachments=tuple(volume_attachments),
            volume_snapshots=tuple(volume_snapshots),
            storage_backups=tuple(storage_backups),
            services=services,
            endpoints=endpoints,
            routes=routes,
            configmaps=configmaps,
            secrets=secrets,
            external_secrets=external_secrets,
            resource_quotas=resource_quotas,
            limit_ranges=limit_ranges,
            operators=operators,
            events=events,
            pod_logs=pod_logs,
            secret_references=secret_references,
            certificates=certificates,
            rbac_roles=rbac_roles,
            role_bindings=role_bindings,
            service_accounts=service_accounts,
            security_context_constraints=security_context_constraints,
            network_policies=network_policies,
            dependencies=dependencies,
            quantum_evidence=quantum_evidence,
            quantum_evidence_error=quantum_error,
        )

    def load_fleet_workloads(self) -> tuple[Workload, ...]:
        """Load workloads from all namespaces for fleet baseline.

        Omits OLM catalog entries, events, and logs — only controllers, pods, and metrics.
        """
        workloads: list[Workload] = []
        for ns_dir in list_namespace_dirs(self._config.workloads_base):
            try:
                bundle = self.load_namespace(
                    ns_dir.name,
                    include_olm=False,
                    include_events=False,
                    include_logs=False,
                    include_inventory=False,
                )
            except ConfigurationError:
                continue
            workloads.extend(bundle.workloads)
        return tuple(workloads)

    def _load_workload_controllers(
        self,
        paths,
        parse_errors: list[str],
        processed_files: list[str],
    ) -> list[Workload]:
        workloads: list[Workload] = []
        workload_files = paths.workload_candidates or paths.workload_files
        for workload_file in workload_files:
            app_group = _app_group_from_path(workload_file)
            try:
                workload = parse_workload_controller(workload_file, app_group=app_group)
                processed_files.append(str(workload_file))
                workloads.append(workload)
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning(
                    "Falha ao parsear workload %s: %s", workload_file, msg
                )
        return workloads

    def _load_operational_resources(
        self,
        paths,
        parse_errors: list[str],
        processed_files: list[str],
    ) -> tuple[list[HPASpec], list[VPASpec], list[PDBSpec]]:
        hpas: list[HPASpec] = []
        for hpa_file in paths.hpa_files:
            try:
                hpas.append(parse_hpa(hpa_file))
                processed_files.append(str(hpa_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear HPA %s: %s", hpa_file, msg)

        vpas: list[VPASpec] = []
        for vpa_file in paths.vpa_files:
            try:
                vpas.append(parse_vpa(vpa_file))
                processed_files.append(str(vpa_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear VPA %s: %s", vpa_file, msg)

        pdbs: list[PDBSpec] = []
        for pdb_file in paths.pdb_files:
            try:
                pdbs.append(parse_pdb(pdb_file))
                processed_files.append(str(pdb_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear PDB %s: %s", pdb_file, msg)

        return hpas, vpas, pdbs

    def _load_pods(
        self,
        paths,
        rs_index,
        job_targets: dict[str, str],
        parse_errors: list[str],
        skipped_files: list[str],
        processed_files: list[str],
    ) -> tuple[list[PodPlacement], dict[str, str]]:
        placements_by_identity: dict[tuple[str, str], PodPlacement] = {}
        qos_by_workload: dict[str, str] = {}

        for pod_file in paths.pod_files:
            try:
                placement = parse_pod(pod_file)
                processed_files.append(str(pod_file))

                workload_name = _resolve_pod_workload_from_placement(
                    placement, rs_index, job_targets
                )
                owner = _controller_owner(placement.owner_references)
                owner_chain = (
                    resolve_owner_chain(owner.kind, owner.name, rs_index, owner)
                    if owner is not None
                    else ()
                )

                if workload_name:
                    placement = placement.model_copy(
                        update={
                            "workload_name": workload_name,
                            "owner_chain": owner_chain,
                        }
                    )

                identity = (
                    ("uid", placement.uid)
                    if placement.uid
                    else ("name", f"{placement.namespace}/{placement.pod_name}")
                )
                existing = placements_by_identity.get(identity)
                if existing is None:
                    placements_by_identity[identity] = placement
                else:
                    selected, discarded = (
                        (placement, existing)
                        if _source_precedes(
                            placement.source.file_path,
                            existing.source.file_path,
                        )
                        else (existing, placement)
                    )
                    skipped_files.append(discarded.source.file_path)
                    provenance = tuple(
                        sorted(
                            existing.provenance + placement.provenance,
                            key=lambda source: (
                                0 if "/resources/" in source.file_path else 1,
                                source.file_path,
                            ),
                        )
                    )
                    placements_by_identity[identity] = selected.model_copy(
                        update={"provenance": provenance}
                    )
                    checksums = {
                        source.checksum
                        for source in provenance
                        if source.checksum is not None
                    }
                    if len(checksums) > 1:
                        parse_errors.append(
                            "Documento de Pod conflitante ou desatualizado para "
                            f"{placement.namespace}/{placement.pod_name}; mantido "
                            f"{selected.source.file_path}: "
                            f"{existing.source.file_path}, {placement.source.file_path}"
                        )
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear Pod %s: %s", pod_file, msg)

        placements = list(placements_by_identity.values())
        for placement in placements:
            workload_name = placement.workload_name
            if (
                placement.qos_class
                and workload_name
                and workload_name not in qos_by_workload
            ):
                qos_by_workload[workload_name] = placement.qos_class
        return placements, qos_by_workload

    def _load_pod_metrics(
        self,
        paths,
        placements: list[PodPlacement],
        job_targets: dict[str, str],
        parse_errors: list[str],
        processed_files: list[str],
    ) -> dict[str, list[PodMetricsSnapshot]]:
        metrics_by_pod: dict[str, list[PodMetricsSnapshot]] = {}
        for metrics_file in paths.pod_metrics_files:
            try:
                snapshot = parse_pod_metrics(metrics_file)
                processed_files.append(str(metrics_file))
                metrics_by_pod.setdefault(snapshot.pod_name, []).append(snapshot)
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear PodMetrics %s: %s", metrics_file, msg)

        return correlate_metrics_by_workload(metrics_by_pod, placements, job_targets=job_targets)

    def _load_metric_series(
        self,
        paths,
        parse_errors: list[str],
        processed_files: list[str],
    ) -> list[MetricSeries]:
        series: list[MetricSeries] = []
        for series_file in paths.metric_series_files:
            try:
                series.append(parse_metric_series(series_file))
                processed_files.append(str(series_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning(
                    "Falha ao parsear MetricSeries %s: %s",
                    series_file,
                    msg,
                )
        return series

    def _load_storage_resources(
        self,
        paths,
        parse_errors: list[str],
        processed_files: list[str],
    ) -> tuple[list, list, list, list, list, list]:
        def load_group(label, files, parser) -> list:
            resources: list = []
            for file_path in files:
                try:
                    resources.append(parser(file_path))
                    processed_files.append(str(file_path))
                except ParseError as exc:
                    msg = str(exc)
                    parse_errors.append(msg)
                    logger.warning("Falha ao parsear %s %s: %s", label, file_path, msg)
            return resources

        pvcs = load_group("PVC", paths.pvc_files, parse_pvc)
        persistent_volumes = load_group(
            "PersistentVolume",
            paths.persistent_volume_files,
            parse_persistent_volume,
        )
        storage_classes = load_group(
            "StorageClass",
            paths.storage_class_files,
            parse_storage_class,
        )
        volume_attachments = load_group(
            "VolumeAttachment",
            paths.volume_attachment_files,
            parse_volume_attachment,
        )
        volume_snapshots = load_group(
            "VolumeSnapshot",
            paths.volume_snapshot_files,
            parse_volume_snapshot,
        )
        storage_backups = load_group(
            "StorageBackup",
            paths.storage_backup_files,
            parse_storage_backup,
        )
        return (
            pvcs,
            persistent_volumes,
            storage_classes,
            volume_attachments,
            volume_snapshots,
            storage_backups,
        )

    def _load_quota_resources(
        self,
        paths,
        parse_errors: list[str],
        processed_files: list[str],
    ) -> tuple[tuple[ResourceQuotaSpec, ...], tuple[LimitRangeSpec, ...]]:
        quotas: list[ResourceQuotaSpec] = []
        limits: list[LimitRangeSpec] = []
        for label, files, parser, target in (
            (
                "ResourceQuota",
                paths.resource_quota_files,
                parse_resource_quota,
                quotas,
            ),
            ("LimitRange", paths.limit_range_files, parse_limit_range, limits),
        ):
            for file_path in files:
                try:
                    target.append(parser(file_path))
                    processed_files.append(str(file_path))
                except ParseError as exc:
                    message = str(exc)
                    parse_errors.append(message)
                    logger.warning(
                        "Falha ao parsear %s %s: %s",
                        label,
                        file_path,
                        message,
                    )
        return (
            tuple(sorted(quotas, key=lambda item: item.name)),
            tuple(sorted(limits, key=lambda item: item.name)),
        )


def _app_group_from_path(file_path: Path) -> str | None:
    parts = file_path.parts
    if "apps" in parts:
        try:
            apps_idx = parts.index("apps")
            if apps_idx + 1 < len(parts):
                app_group = parts[apps_idx + 1]
                if app_group != "__sem_app__":
                    return app_group
        except ValueError:
            pass
    return None


def _resolve_pod_workload_from_placement(
    placement: PodPlacement,
    controller_index,
    job_targets: dict[str, str],
) -> str | None:
    """Resolve o owner do Pod usando a cadeia completa de controllers."""
    for owner in placement.owner_references:
        if owner.controller is False:
            continue
        resolved = resolve_workload_from_owner(
            owner.kind, owner.name, controller_index
        )
        if resolved:
            return resolved[0]

    return workload_name_from_pod(placement.pod_name, job_targets=job_targets)


def _controller_owner(
    owner_references: tuple[OwnerReference, ...],
) -> OwnerReference | None:
    return next(
        (owner for owner in owner_references if owner.controller is not False),
        None,
    )


def _source_precedes(candidate_path: str, current_path: str) -> bool:
    """Aplica a precedência resources sobre apps para fontes equivalentes."""
    candidate_resource = "/resources/" in candidate_path
    current_resource = "/resources/" in current_path
    if candidate_resource != current_resource:
        return candidate_resource
    return candidate_path < current_path


def _load_inventory_resources(
    paths,
    parse_errors: list[str],
    processed_files: list[str],
    logger,
    *,
    include_olm: bool = True,
    include_events: bool = True,
    include_logs: bool = True,
    include_inventory: bool = True,
) -> tuple[
    tuple[ServiceSpec, ...],
    tuple[ServiceEndpointsSpec, ...],
    tuple[RouteSpec, ...],
    tuple[ConfigMapSpec, ...],
    tuple[OperatorCSVSpec, ...],
    tuple[EventSpec, ...],
    tuple[PodLogSummary, ...],
]:
    services: list[ServiceSpec] = []
    endpoints: list[ServiceEndpointsSpec] = []
    routes: list[RouteSpec] = []
    configmaps: list[ConfigMapSpec] = []
    if include_inventory:
        for service_file in paths.service_files:
            try:
                services.append(parse_service(service_file))
                processed_files.append(str(service_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear Service %s: %s", service_file, msg)

        for endpoint_file in paths.endpoint_files:
            try:
                parser = (
                    parse_endpoint_slice
                    if endpoint_file.parent.name.startswith("endpointslices")
                    else parse_endpoints
                )
                endpoints.append(parser(endpoint_file))
                processed_files.append(str(endpoint_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear Endpoints %s: %s", endpoint_file, msg)

        for route_file in paths.route_files:
            try:
                routes.append(parse_route(route_file))
                processed_files.append(str(route_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear Route %s: %s", route_file, msg)

        for cm_file in paths.configmap_files:
            app_group = _app_group_from_path(cm_file)
            try:
                configmaps.append(parse_configmap(cm_file, app_group=app_group))
                processed_files.append(str(cm_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear ConfigMap %s: %s", cm_file, msg)

    manifest_index: dict[str, tuple[str, str, str | None]] = {}
    package_names_needed: set[str] = set()

    operators: list[OperatorCSVSpec] = []
    if include_olm:
        for csv_file in paths.csv_files:
            try:
                op = parse_clusterserviceversion(csv_file)
                processed_files.append(str(csv_file))
                if op.package_name:
                    package_names_needed.add(op.package_name)
                operators.append(op)
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear CSV %s: %s", csv_file, msg)

        needed_stems = packagemanifest_lookup_stems(package_names_needed)
        for pm_file in paths.packagemanifest_files:
            if pm_file.stem not in needed_stems:
                continue
            try:
                pkg, channel, channel_csv = parse_packagemanifest(pm_file)
                entry = (pkg, channel, channel_csv)
                for key in catalog_keys_for_packagemanifest(pkg, channel_csv):
                    manifest_index[key] = entry
                processed_files.append(str(pm_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear PackageManifest %s: %s", pm_file, msg)

    enriched: list[OperatorCSVSpec] = []
    for op in operators:
        catalog = None
        if op.package_name:
            catalog = manifest_index.get(op.package_name)
        if catalog is None:
            catalog = manifest_index.get(op.name)
        if catalog is not None:
            pkg, channel, channel_csv = catalog
            upgrade = "Unknown"
            if channel_csv:
                upgrade = operator_upgrade_status(
                    op.name,
                    op.version,
                    channel_csv,
                )
            op = op.model_copy(
                update={
                    "package_name": pkg or op.package_name,
                    "default_channel": channel or None,
                    "channel_current_csv": channel_csv,
                    "upgrade_status": upgrade,
                }
            )
        enriched.append(op)
    operators = enriched

    events: list[EventSpec] = []
    if include_events:
        for event_file in paths.event_files:
            try:
                events.append(parse_event(event_file))
                processed_files.append(str(event_file))
            except ParseError as exc:
                msg = str(exc)
                parse_errors.append(msg)
                logger.warning("Falha ao parsear Event %s: %s", event_file, msg)

    pod_logs: list[PodLogSummary] = []
    if include_logs:
        for log_file in paths.pod_log_files:
            try:
                pod_logs.append(parse_pod_log(log_file))
                processed_files.append(str(log_file))
            except Exception as exc:  # noqa: BLE001 — log parsing não deve abortar carga
                msg = f"Falha ao parsear log {log_file}: {exc}"
                parse_errors.append(msg)
                logger.warning(msg)

    return (
        tuple(sorted(services, key=lambda s: s.name)),
        tuple(sorted(endpoints, key=lambda e: (e.service_name, e.resource_kind, e.name))),
        tuple(sorted(routes, key=lambda r: r.name)),
        tuple(sorted(configmaps, key=lambda c: c.name)),
        tuple(sorted(operators, key=lambda o: o.name)),
        tuple(sorted(events, key=lambda e: e.name)),
        tuple(sorted(pod_logs, key=lambda p: p.pod_name)),
    )


def _load_security_resources(
    paths,
    parse_errors: list[str],
    processed_files: list[str],
    logger,
) -> tuple[tuple, ...]:
    groups: list[tuple] = []
    for attr, parser, label, key in (
        ("rbac_role_files", parse_rbac_role, "Role RBAC", lambda item: (item.namespace or "", item.name)),
        ("role_binding_files", parse_role_binding, "Binding RBAC", lambda item: (item.namespace or "", item.name)),
        ("service_account_files", parse_service_account, "ServiceAccount", lambda item: (item.namespace, item.name)),
        ("security_context_constraints_files", parse_security_context_constraints, "SCC", lambda item: item.name),
        ("network_policy_files", parse_network_policy, "NetworkPolicy", lambda item: (item.namespace, item.name)),
    ):
        parsed: list = []
        seen: set[tuple[str, str, str]] = set()
        for path in getattr(paths, attr):
            try:
                item = parser(path)
                identity = (
                    item.source.resource_kind,
                    str(getattr(item, "namespace", "") or ""),
                    item.name,
                )
                if identity not in seen:
                    seen.add(identity)
                    parsed.append(item)
                processed_files.append(str(path))
            except ParseError as exc:
                message = str(exc)
                parse_errors.append(message)
                logger.warning("Falha ao parsear %s %s: %s", label, path, message)
        groups.append(tuple(sorted(parsed, key=key)))
    return tuple(groups)


def _load_quantum_evidence(
    paths,
    parse_errors: list[str],
    processed_files: list[str],
    workloads_base: Path,
) -> tuple[QuantumEvidence | None, tuple[CertificateSpec, ...], str | None]:
    candidates: list[tuple[QuantumEvidence, tuple[CertificateSpec, ...]]] = []
    invalid = False
    manifest_paths = load_manifest_artifact_paths(
        workloads_base,
        paths.namespace,
        path_suffix="/resources/quantum-metadata/",
    )
    snapshot_paths = (
        paths.quantum_evidence_files
        if manifest_paths is None
        else tuple(
            path for path in manifest_paths
            if path.name == "evidence.json"
        )
    )
    for path in snapshot_paths:
        try:
            candidates.append(parse_quantum_evidence(path, paths.namespace))
            processed_files.append(str(path))
        except ParseError as exc:
            invalid = True
            parse_errors.append(str(exc))
            logger.warning("%s", exc)
    if invalid:
        return None, (), "invalid_snapshot"
    if not candidates:
        return None, (), None
    latest = max(evidence.collected_at for evidence, _ in candidates)
    selected = [(evidence, certs) for evidence, certs in candidates if evidence.collected_at == latest]
    if len(selected) != 1:
        message = "Ambiguous quantum evidence: multiple snapshots share the latest collected_at"
        parse_errors.append(message)
        logger.warning("%s", message)
        return None, (), "ambiguous_snapshot"
    return selected[0][0], selected[0][1], None


def _certificate_workloads(
    certificate: CertificateSpec,
    secret_references: tuple[SecretReference, ...],
) -> tuple[str, ...]:
    if certificate.source.resource_kind != "Secret":
        return ()
    return tuple(sorted({
        reference.workload
        for reference in secret_references
        if reference.name == certificate.secret_name
    }))


def _load_certificates(
    paths,
    secret_references: tuple[SecretReference, ...],
    parse_errors: list[str],
    processed_files: list[str],
    logger,
) -> tuple[tuple[CertificateSpec, ...], tuple[SecretSpec, ...]]:
    certificates: list[CertificateSpec] = []
    secrets: list[SecretSpec] = []
    files = chain(
        ((path, False) for path in paths.secret_files),
        ((path, True) for path in paths.certificate_files),
    )
    for secret_file, is_metadata in files:
        try:
            if not is_metadata:
                secrets.append(parse_secret(secret_file))
            certificate = (
                parse_certificate_metadata(secret_file, paths.namespace)
                if is_metadata else parse_certificate_secret(secret_file)
            )
            processed_files.append(str(secret_file))
            if certificate is None:
                continue
            certificates.append(certificate.model_copy(update={
                "workloads": _certificate_workloads(certificate, secret_references),
            }))
        except ParseError as exc:
            msg = f"Failed to parse certificate metadata from {secret_file}: {exc}"
            parse_errors.append(msg)
            logger.warning(msg)
    return (
        tuple(sorted(certificates, key=lambda c: (c.namespace, c.secret_name))),
        tuple(sorted(secrets, key=lambda secret: secret.name)),
    )


def _load_external_secrets(
    paths,
    parse_errors: list[str],
    processed_files: list[str],
    logger,
) -> tuple[ExternalSecretSpec, ...]:
    resources: list[ExternalSecretSpec] = []
    for file_path in paths.external_secret_files:
        try:
            resources.append(parse_external_secret(file_path))
            processed_files.append(str(file_path))
        except ParseError as exc:
            message = str(exc)
            parse_errors.append(message)
            logger.warning("Falha ao parsear ExternalSecret %s: %s", file_path, message)
    return tuple(sorted(resources, key=lambda item: item.name))


def _build_secret_references(workloads: list[Workload]) -> tuple[SecretReference, ...]:
    refs: list[SecretReference] = []
    for workload in workloads:
        detailed = [
            reference
            for reference in workload.resource_references
            if reference.resource_kind == "Secret"
        ]
        for reference in detailed:
            refs.append(
                SecretReference(
                    name=reference.name,
                    usage=reference.usage,
                    workload=workload.name,
                    key=reference.key,
                    source=DataSourceRef(
                        file_path=reference.source.file_path,
                        resource_kind=workload.kind,
                        resource_name=workload.name,
                        namespace=workload.namespace,
                    ),
                )
            )
        detailed_names = {reference.name for reference in detailed}
        for name in workload.referenced_secrets:
            if name not in detailed_names:
                refs.append(
                    SecretReference(
                        name=name,
                        usage="reference",
                        workload=workload.name,
                        source=workload.source,
                    )
                )
    return tuple(sorted(refs, key=lambda r: (r.name, r.workload, r.usage)))
