"""Descoberta de arquivos nos diretórios de dados."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from kubeoptix_core_ai.discovery.apps import (
    IGNORED_APP_DIRS,
    dedupe_yaml_by_stem,
    discover_apps_tree,
    merge_file_lists,
)
from kubeoptix_core_ai.config import is_valid_namespace_name
from kubeoptix_core_ai.errors import ConfigurationError

IGNORED_RESOURCE_PREFIXES = (
    "packagemanifests.packages.operators.coreos.com",
    "clusterserviceversions.operators.coreos.com",
)

INTERNAL_ASSESSMENT_DIRS = frozenset(
    {
        "worknodes",
        "_cluster",
        "_collection-metadata",
    }
)

# Mapeamento apps/<app>/<subdir> → kind Kubernetes
WORKLOAD_APP_SUBDIRS: dict[str, str] = {
    "deployments": "Deployment",
    "statefulsets": "StatefulSet",
    "daemonsets": "DaemonSet",
    "deploymentconfigs": "DeploymentConfig",
    "jobs": "Job",
    "cronjobs": "CronJob",
    "replicationcontrollers": "ReplicationController",
    "replicasets": "ReplicaSet",
}

# Mapeamento resources/<api-resource-dir> → kind Kubernetes
WORKLOAD_RESOURCE_DIRS: dict[str, str] = {
    "deployments.apps": "Deployment",
    "statefulsets.apps": "StatefulSet",
    "daemonsets.apps": "DaemonSet",
    "deploymentconfigs.apps.openshift.io": "DeploymentConfig",
    "jobs.batch": "Job",
    "cronjobs.batch": "CronJob",
    "replicationcontrollers": "ReplicationController",
    "replicasets.apps": "ReplicaSet",
    "horizontalpodautoscalers.autoscaling": "HorizontalPodAutoscaler",
    "verticalpodautoscalers.autoscaling.k8s.io": "VerticalPodAutoscaler",
    "poddisruptionbudgets.policy": "PodDisruptionBudget",
    "secrets": "Secret",
    "configmaps": "ConfigMap",
}

AUTOSCALER_APP_SUBDIRS = frozenset({"hpa", "vpa", "pdb"})


@dataclass(frozen=True)
class NamespacePaths:
    """Caminhos relevantes descobertos em um namespace."""

    namespace: str
    root: Path
    workload_files: tuple[Path, ...]
    pod_files: tuple[Path, ...]
    pod_metrics_files: tuple[Path, ...]
    hpa_files: tuple[Path, ...]
    metric_series_files: tuple[Path, ...] = ()
    vpa_files: tuple[Path, ...] = ()
    pdb_files: tuple[Path, ...] = ()
    secret_files: tuple[Path, ...] = ()
    external_secret_files: tuple[Path, ...] = ()
    certificate_files: tuple[Path, ...] = ()
    quantum_evidence_files: tuple[Path, ...] = ()
    service_files: tuple[Path, ...] = ()
    endpoint_files: tuple[Path, ...] = ()
    route_files: tuple[Path, ...] = ()
    configmap_files: tuple[Path, ...] = ()
    pvc_files: tuple[Path, ...] = ()
    persistent_volume_files: tuple[Path, ...] = ()
    volume_attachment_files: tuple[Path, ...] = ()
    storage_class_files: tuple[Path, ...] = ()
    volume_snapshot_files: tuple[Path, ...] = ()
    storage_backup_files: tuple[Path, ...] = ()
    resource_quota_files: tuple[Path, ...] = ()
    limit_range_files: tuple[Path, ...] = ()
    csv_files: tuple[Path, ...] = ()
    packagemanifest_files: tuple[Path, ...] = ()
    event_files: tuple[Path, ...] = ()
    pod_log_files: tuple[Path, ...] = ()
    rbac_role_files: tuple[Path, ...] = ()
    role_binding_files: tuple[Path, ...] = ()
    service_account_files: tuple[Path, ...] = ()
    security_context_constraints_files: tuple[Path, ...] = ()
    network_policy_files: tuple[Path, ...] = ()
    workload_candidates: tuple[Path, ...] = ()

    @property
    def deployment_files(self) -> tuple[Path, ...]:
        """Compatibilidade: retorna apenas arquivos de Deployment."""
        return tuple(
            f for f in self.workload_files
            if f.parent.name == "deployments"
            or "deployments.apps" in f.parts
        )

    @property
    def processable_file_count(self) -> int:
        """Quantidade de arquivos que o loader de workloads itera."""
        return (
            len(self.workload_candidates or self.workload_files)
            + len(self.pod_files)
            + len(self.pod_metrics_files)
            + len(self.metric_series_files)
            + len(self.hpa_files)
            + len(self.vpa_files)
            + len(self.pdb_files)
            + len(self.secret_files)
            + len(self.external_secret_files)
            + len(self.certificate_files)
            + len(self.quantum_evidence_files)
            + len(self.pvc_files)
            + len(self.persistent_volume_files)
            + len(self.volume_attachment_files)
            + len(self.storage_class_files)
            + len(self.volume_snapshot_files)
            + len(self.storage_backup_files)
            + len(self.resource_quota_files)
            + len(self.limit_range_files)
            + len(self.service_files)
            + len(self.endpoint_files)
            + len(self.route_files)
            + len(self.configmap_files)
            + len(self.csv_files)
            + len(self.packagemanifest_files)
            + len(self.event_files)
            + len(self.pod_log_files)
            + len(self.rbac_role_files)
            + len(self.role_binding_files)
            + len(self.service_account_files)
            + len(self.security_context_constraints_files)
            + len(self.network_policy_files)
        )


def _collect_named_yaml_files(
    namespace_root: Path,
    resources_subdir: str,
    apps_subdir: str,
) -> tuple[Path, ...]:
    """Coleta YAML por nome; `resources/` tem precedência sobre `apps/<app>/`."""
    seen: dict[str, Path] = {}
    res_dir = namespace_root / "resources" / resources_subdir
    if res_dir.is_dir():
        for path in sorted(res_dir.glob("*.yaml")):
            seen[path.stem] = path
    apps_dir = namespace_root / "apps"
    if apps_dir.is_dir():
        for app_dir in sorted(apps_dir.iterdir()):
            if not app_dir.is_dir() or app_dir.name in IGNORED_APP_DIRS:
                continue
            sub = app_dir / apps_subdir
            if sub.is_dir():
                for path in sorted(sub.glob("*.yaml")):
                    seen.setdefault(path.stem, path)
    return tuple(seen.values())


def _collect_workload_files(namespace_root: Path) -> tuple[Path, ...]:
    """Coleta todos os controllers; precedência é resolvida após o parse."""
    paths: list[Path] = []

    for subdir in WORKLOAD_APP_SUBDIRS:
        apps_dir = namespace_root / "apps"
        if apps_dir.is_dir():
            for app_dir in sorted(apps_dir.iterdir()):
                if not app_dir.is_dir() or app_dir.name in IGNORED_APP_DIRS:
                    continue
                target = app_dir / subdir
                if target.is_dir():
                    paths.extend(sorted(target.glob("*.yaml")))

    for resource_dir in WORKLOAD_RESOURCE_DIRS:
        if resource_dir in (
            "horizontalpodautoscalers.autoscaling",
            "verticalpodautoscalers.autoscaling.k8s.io",
            "poddisruptionbudgets.policy",
            "secrets",
            "configmaps",
        ):
            continue
        res_path = namespace_root / "resources" / resource_dir
        if res_path.is_dir():
            paths.extend(sorted(res_path.glob("*.yaml")))

    return tuple(paths)


def _collect_autoscaler_files(
    namespace_root: Path,
    subdir: str,
    resource_dir: str,
) -> tuple[Path, ...]:
    files: list[Path] = []
    apps_dir = namespace_root / "apps"
    if apps_dir.is_dir():
        for app_dir in sorted(apps_dir.iterdir()):
            if not app_dir.is_dir() or app_dir.name in IGNORED_APP_DIRS:
                continue
            target = app_dir / subdir
            if target.is_dir():
                files.extend(sorted(target.glob("*.yaml")))
    res_path = namespace_root / "resources" / resource_dir
    if res_path.is_dir():
        files.extend(sorted(res_path.glob("*.yaml")))
    return tuple(files)


def discover_namespace(namespace_root: Path) -> NamespacePaths:
    """
    Descobre arquivos relevantes em um diretório de namespace.

    Fontes: `apps/<app_group>/` (varredura recursiva) e `resources/`.
    Workloads canônicos: Deployment, StatefulSet, DaemonSet, DeploymentConfig,
    Job, CronJob, ReplicationController (e ReplicaSet para correlação).
    """
    namespace = namespace_root.name
    apps_tree = discover_apps_tree(namespace_root)

    workload_candidates = merge_file_lists(
        _collect_workload_files(namespace_root),
        apps_tree.get("workload", ()),
    )
    workload_files = dedupe_yaml_by_stem(workload_candidates)

    pod_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_pod_files(namespace_root),
            apps_tree.get("pod", ()),
        )
    )

    pod_metrics_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_pod_metrics_files(namespace_root),
            apps_tree.get("pod_metrics", ()),
        )
    )
    metric_series_files = _collect_metric_series_files(namespace_root)

    hpa_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_autoscaler_files(
                namespace_root, "hpa", "horizontalpodautoscalers.autoscaling"
            ),
            apps_tree.get("hpa", ()),
        )
    )
    vpa_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_autoscaler_files(
                namespace_root, "vpa", "verticalpodautoscalers.autoscaling.k8s.io"
            ),
            apps_tree.get("vpa", ()),
        )
    )
    pdb_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_autoscaler_files(
                namespace_root, "pdb", "poddisruptionbudgets.policy"
            ),
            apps_tree.get("pdb", ()),
        )
    )

    pod_log_files = merge_file_lists(
        _collect_pod_log_files(namespace_root),
        apps_tree.get("pod_log", ()),
    )

    secret_files = merge_file_lists(
        _collect_named_yaml_files(namespace_root, "secrets", "secrets"),
        apps_tree.get("secret", ()),
    )
    external_secret_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(
                namespace_root,
                "externalsecrets.external-secrets.io",
                "externalsecrets",
            ),
            apps_tree.get("external_secret", ()),
        )
    )

    service_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_named_yaml_files(namespace_root, "services", "services"),
            apps_tree.get("service", ()),
        )
    )
    endpoint_files = merge_file_lists(
        _collect_resource_yaml_files(namespace_root, "endpoints"),
        _collect_resource_yaml_files(
            namespace_root, "endpointslices.discovery.k8s.io", "endpointslices"
        ),
        apps_tree.get("endpoint", ()),
    )
    route_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_named_yaml_files(
                namespace_root, "routes.route.openshift.io", "routes"
            ),
            apps_tree.get("route", ()),
        )
    )
    configmap_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_named_yaml_files(namespace_root, "configmaps", "configmaps"),
            apps_tree.get("configmap", ()),
        )
    )

    pvc_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_pvc_files(namespace_root),
            apps_tree.get("pvc", ()),
        )
    )
    persistent_volume_files = _collect_resource_yaml_files(
        namespace_root,
        "persistentvolumes",
    )
    volume_attachment_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(
                namespace_root,
                "volumeattachments.storage.k8s.io",
                "volumeattachments",
            ),
            apps_tree.get("volume_attachment", ()),
        )
    )
    storage_class_files = _collect_resource_yaml_files(
        namespace_root,
        "storageclasses.storage.k8s.io",
        "storageclasses",
    )
    volume_snapshot_files = _collect_resource_yaml_files(
        namespace_root,
        "volumesnapshots.snapshot.storage.k8s.io",
        "volumesnapshots",
    )
    storage_backup_files = _collect_resource_yaml_files(
        namespace_root,
        "backups.velero.io",
        "backups",
    )
    resource_quota_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(namespace_root, "resourcequotas"),
            apps_tree.get("resource_quota", ()),
        )
    )
    limit_range_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(namespace_root, "limitranges"),
            apps_tree.get("limit_range", ()),
        )
    )

    csv_dir = namespace_root / "resources" / "clusterserviceversions.operators.coreos.com"
    csv_files = tuple(sorted(csv_dir.glob("*.yaml"))) if csv_dir.is_dir() else ()

    pm_dir = namespace_root / "resources" / "packagemanifests.packages.operators.coreos.com"
    packagemanifest_files = (
        tuple(sorted(pm_dir.glob("*.yaml"))) if pm_dir.is_dir() else ()
    )

    event_files = _collect_event_files(namespace_root)
    rbac_role_files = merge_file_lists(
        _collect_resource_yaml_files(
            namespace_root, "roles.rbac.authorization.k8s.io", "roles"
        ),
        _collect_resource_yaml_files(
            namespace_root, "clusterroles.rbac.authorization.k8s.io", "clusterroles"
        ),
        apps_tree.get("rbac_role", ()),
    )
    role_binding_files = merge_file_lists(
        _collect_resource_yaml_files(
            namespace_root, "rolebindings.rbac.authorization.k8s.io", "rolebindings"
        ),
        _collect_resource_yaml_files(
            namespace_root,
            "clusterrolebindings.rbac.authorization.k8s.io",
            "clusterrolebindings",
        ),
        apps_tree.get("role_binding", ()),
    )
    service_account_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(namespace_root, "serviceaccounts"),
            apps_tree.get("service_account", ()),
        )
    )
    security_context_constraints_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(
                namespace_root,
                "securitycontextconstraints.security.openshift.io",
                "securitycontextconstraints",
            ),
            apps_tree.get("scc", ()),
        )
    )
    network_policy_files = dedupe_yaml_by_stem(
        merge_file_lists(
            _collect_resource_yaml_files(
                namespace_root,
                "networkpolicies.networking.k8s.io",
                "networkpolicies",
            ),
            apps_tree.get("network_policy", ()),
        )
    )

    return NamespacePaths(
        namespace=namespace,
        root=namespace_root,
        workload_files=workload_files,
        workload_candidates=workload_candidates,
        pod_files=pod_files,
        pod_metrics_files=pod_metrics_files,
        metric_series_files=metric_series_files,
        hpa_files=hpa_files,
        vpa_files=vpa_files,
        pdb_files=pdb_files,
        secret_files=secret_files,
        external_secret_files=external_secret_files,
        certificate_files=tuple(sorted(
            (namespace_root / "resources" / "certificates").rglob("*.txt")
        )),
        quantum_evidence_files=tuple(sorted(
            (namespace_root / "resources" / "quantum-metadata").glob("run-*/evidence.json")
        )),
        service_files=service_files,
        endpoint_files=endpoint_files,
        route_files=route_files,
        configmap_files=configmap_files,
        pvc_files=pvc_files,
        persistent_volume_files=persistent_volume_files,
        volume_attachment_files=volume_attachment_files,
        storage_class_files=storage_class_files,
        volume_snapshot_files=volume_snapshot_files,
        storage_backup_files=storage_backup_files,
        resource_quota_files=resource_quota_files,
        limit_range_files=limit_range_files,
        csv_files=csv_files,
        packagemanifest_files=packagemanifest_files,
        event_files=event_files,
        pod_log_files=pod_log_files,
        rbac_role_files=rbac_role_files,
        role_binding_files=role_binding_files,
        service_account_files=service_account_files,
        security_context_constraints_files=security_context_constraints_files,
        network_policy_files=network_policy_files,
    )


def _collect_pod_files(namespace_root: Path) -> tuple[Path, ...]:
    pod_dir = namespace_root / "resources" / "pods"
    return tuple(sorted(pod_dir.glob("*.yaml"))) if pod_dir.is_dir() else ()


def _collect_pod_metrics_files(namespace_root: Path) -> tuple[Path, ...]:
    metrics_dir = namespace_root / "resources" / "pods.metrics.k8s.io"
    return (
        tuple(sorted(metrics_dir.glob("*.yaml"))) if metrics_dir.is_dir() else ()
    )


def _collect_metric_series_files(namespace_root: Path) -> tuple[Path, ...]:
    files: dict[str, Path] = {}
    for subdir in ("metric-series", "metricseries", "metrics-series"):
        target = namespace_root / "resources" / subdir
        if target.is_dir():
            for path in sorted((*target.glob("*.yaml"), *target.glob("*.json"))):
                files.setdefault(path.stem, path)
    apps_dir = namespace_root / "apps"
    if apps_dir.is_dir():
        for app_dir in sorted(apps_dir.iterdir()):
            target = app_dir / "metric-series"
            if not app_dir.is_dir() or not target.is_dir():
                continue
            for path in sorted((*target.glob("*.yaml"), *target.glob("*.json"))):
                files.setdefault(path.stem, path)
    return tuple(files[name] for name in sorted(files))


def _collect_pvc_files(namespace_root: Path) -> tuple[Path, ...]:
    pvc_dir = namespace_root / "resources" / "persistentvolumeclaims"
    return tuple(sorted(pvc_dir.glob("*.yaml"))) if pvc_dir.is_dir() else ()


def _collect_resource_yaml_files(
    namespace_root: Path,
    *resource_dirs: str,
) -> tuple[Path, ...]:
    paths: dict[str, Path] = {}
    for resource_dir in resource_dirs:
        target = namespace_root / "resources" / resource_dir
        if not target.is_dir():
            continue
        for path in sorted(target.glob("*.yaml")):
            paths.setdefault(path.stem, path)
    return tuple(paths[stem] for stem in sorted(paths))


def _collect_event_files(namespace_root: Path) -> tuple[Path, ...]:
    """Coleta Events; `resources/events/` tem precedência sobre `events.events.k8s.io/`."""
    seen: dict[str, Path] = {}
    for subdir in ("events", "events.events.k8s.io"):
        event_dir = namespace_root / "resources" / subdir
        if not event_dir.is_dir():
            continue
        for path in sorted(event_dir.glob("*.yaml")):
            seen.setdefault(path.stem, path)
    return tuple(seen[stem] for stem in sorted(seen))


def _collect_pod_log_files(namespace_root: Path) -> tuple[Path, ...]:
    pod_log_files: list[Path] = []
    apps_dir = namespace_root / "apps"
    if apps_dir.is_dir():
        for app_dir in apps_dir.iterdir():
            if not app_dir.is_dir() or app_dir.name in IGNORED_APP_DIRS:
                continue
            logs_dir = app_dir / "pod-logs"
            if logs_dir.is_dir():
                pod_log_files.extend(sorted(logs_dir.glob("*.log")))
    return tuple(sorted(pod_log_files))


def list_namespace_dirs(workloads_base: Path) -> list[Path]:
    """Lista diretórios de namespace e exclui dados internos da coleta."""
    if not workloads_base.is_dir():
        return []

    namespace_dirs: list[Path] = []
    for path in sorted(workloads_base.iterdir()):
        if not path.is_dir():
            continue
        if path.name in INTERNAL_ASSESSMENT_DIRS:
            continue
        if not is_valid_namespace_name(path.name):
            raise ConfigurationError(
                f"Diretório inesperado na raiz de assessment não é um namespace válido: "
                f"{path.name!r}"
            )
        namespace_dirs.append(path)
    return namespace_dirs
