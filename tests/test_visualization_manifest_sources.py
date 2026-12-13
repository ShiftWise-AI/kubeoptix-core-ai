"""Testes da seleção de manifests para os diagramas."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kubeoptix_core_ai.visualization.manifest_sources.manifests import select_architecture_manifests

from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"
TRAINING_NAMESPACE_ROOT = Path(
    "/home/parraes/redhat/shiftwise-ai/base-treinamento/plfat-tbforte"
)


@pytest.fixture
def architecture_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    ns = base / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "services").mkdir(parents=True)
    (app / "routes").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )
    shutil.copy(
        FIXTURES / "service_backend_acesso_app.yaml",
        app / "services" / "backend-acesso-app.yaml",
    )
    shutil.copy(
        FIXTURES / "route_backend_acesso_app.yaml",
        app / "routes" / "backend-acesso-app.yaml",
    )
    return ns


def test_select_architecture_manifests_includes_workload_service_route(
    architecture_tree: Path,
) -> None:
    manifests = select_architecture_manifests(architecture_tree)
    paths = {path.name for path in manifests}

    assert "backend-acesso-app.yaml" in paths
    assert len(manifests) >= 3
    assert not any("replicaset" in str(path).lower() for path in manifests)


def test_select_architecture_manifests_includes_inventory_categories(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "services").mkdir(parents=True)
    (app / "configmaps").mkdir(parents=True)
    (app / "secrets").mkdir(parents=True)
    (app / "hpa").mkdir(parents=True)
    (ns / "resources" / "persistentvolumeclaims").mkdir(parents=True)
    (ns / "resources" / "pods").mkdir(parents=True)
    (ns / "resources" / "ingresses.networking.k8s.io").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "services" / "backend-acesso-app.yaml").write_text(
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "backend-acesso-app-cm.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: backend-acesso-app-cm\n",
        encoding="utf-8",
    )
    (app / "secrets" / "backend-acesso-app-secret.yaml").write_text(
        "apiVersion: v1\nkind: Secret\nmetadata:\n  name: backend-acesso-app-secret\n",
        encoding="utf-8",
    )
    (ns / "resources" / "persistentvolumeclaims" / "data-backend-acesso-app.yaml").write_text(
        "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata:\n  name: data-backend-acesso-app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "pods" / "backend-acesso-app-12345.yaml").write_text(
        "apiVersion: v1\nkind: Pod\nmetadata:\n  name: backend-acesso-app-12345\n",
        encoding="utf-8",
    )
    (app / "hpa" / "backend-acesso-app.yaml").write_text(
        "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "ingresses.networking.k8s.io" / "backend-ingress.yaml").write_text(
        "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: backend-ingress\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    paths = {str(path) for path in manifests}

    assert any("/deployments/" in path for path in paths)
    assert any("/services/" in path for path in paths)
    assert any("/pods/" in path for path in paths)
    assert any("/ingresses.networking.k8s.io/" in path for path in paths)
    assert any("/configmaps/" in path for path in paths)
    assert any("/secrets/" in path for path in paths)
    assert any("/persistentvolumeclaims/" in path for path in paths)
    assert any("/hpa/" in path for path in paths)


def test_select_architecture_manifests_includes_networking_and_config_kinds(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (ns / "resources" / "ingresses.networking.k8s.io").mkdir(parents=True)
    (ns / "resources" / "networkpolicies.networking.k8s.io").mkdir(parents=True)
    (ns / "resources" / "serviceaccounts").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "ingresses.networking.k8s.io" / "backend-ingress.yaml").write_text(
        "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: backend-ingress\n",
        encoding="utf-8",
    )
    (ns / "resources" / "networkpolicies.networking.k8s.io" / "backend-netpol.yaml").write_text(
        "apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata:\n  name: backend-netpol\n",
        encoding="utf-8",
    )
    (ns / "resources" / "serviceaccounts" / "backend-sa.yaml").write_text(
        "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: backend-sa\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    paths = {str(path) for path in manifests}

    assert any("/ingresses.networking.k8s.io/" in path for path in paths)
    assert any("/networkpolicies.networking.k8s.io/" in path for path in paths)
    assert any("/serviceaccounts/" in path for path in paths)


def test_select_architecture_manifests_excludes_noisy_derived_resources(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (ns / "resources" / "replicasets.apps").mkdir(parents=True)
    (ns / "resources" / "endpointslices.discovery.k8s.io").mkdir(parents=True)
    (ns / "resources" / "endpoints").mkdir(parents=True)
    (ns / "resources" / "leases.coordination.k8s.io").mkdir(parents=True)
    (ns / "resources" / "ingresses.networking.k8s.io").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "replicasets.apps" / "backend-rs.yaml").write_text(
        "apiVersion: apps/v1\n"
        "kind: ReplicaSet\n"
        "metadata:\n"
        "  name: backend-acesso-app-7f98c8d4c9\n"
        "  ownerReferences:\n"
        "    - kind: Deployment\n"
        "      name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "endpointslices.discovery.k8s.io" / "backend-es.yaml").write_text(
        "apiVersion: discovery.k8s.io/v1\nkind: EndpointSlice\nmetadata:\n  name: backend-es\n",
        encoding="utf-8",
    )
    (ns / "resources" / "endpoints" / "backend-ep.yaml").write_text(
        "apiVersion: v1\nkind: Endpoints\nmetadata:\n  name: backend-ep\n",
        encoding="utf-8",
    )
    (ns / "resources" / "leases.coordination.k8s.io" / "backend-lease.yaml").write_text(
        "apiVersion: coordination.k8s.io/v1\nkind: Lease\nmetadata:\n  name: backend-lease\n",
        encoding="utf-8",
    )
    (ns / "resources" / "ingresses.networking.k8s.io" / "backend-ingress.yaml").write_text(
        "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: backend-ingress\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    paths = {str(path) for path in manifests}

    assert any("/deployments/" in path for path in paths)
    assert any("/ingresses.networking.k8s.io/" in path for path in paths)
    assert not any("/replicasets.apps/" in path for path in paths)
    assert not any("/endpointslices.discovery.k8s.io/" in path for path in paths)
    assert not any("/endpoints/" in path for path in paths)
    assert not any("/leases.coordination.k8s.io/" in path for path in paths)


def test_select_architecture_manifests_keeps_standalone_replicaset(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    (ns / "resources" / "replicasets.apps").mkdir(parents=True)
    (ns / "resources" / "replicasets.apps" / "orphan-rs.yaml").write_text(
        "apiVersion: apps/v1\nkind: ReplicaSet\nmetadata:\n  name: orphan-rs\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    paths = {str(path) for path in manifests}
    assert any("/replicasets.apps/orphan-rs.yaml" in path for path in paths)


def test_select_architecture_manifests_excludes_build_resources(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    (ns / "resources" / "buildconfigs.build.openshift.io").mkdir(parents=True)
    (ns / "resources" / "imagestreams.image.openshift.io").mkdir(parents=True)
    (ns / "resources" / "pods").mkdir(parents=True)
    (ns / "resources" / "buildconfigs.build.openshift.io" / "app-bc.yaml").write_text(
        "apiVersion: build.openshift.io/v1\nkind: BuildConfig\nmetadata:\n  name: app-bc\n",
        encoding="utf-8",
    )
    (ns / "resources" / "imagestreams.image.openshift.io" / "app.yaml").write_text(
        "apiVersion: image.openshift.io/v1\nkind: ImageStream\nmetadata:\n  name: app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "pods" / "app-1-build.yaml").write_text(
        "apiVersion: v1\nkind: Pod\nmetadata:\n  name: app-1-build\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    paths = {str(path) for path in manifests}
    assert not any("/buildconfigs.build.openshift.io/" in path for path in paths)
    assert not any("/imagestreams.image.openshift.io/" in path for path in paths)
    assert not any(path.endswith("app-1-build.yaml") for path in paths)


def test_select_architecture_manifests_prioritizes_layered_order(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "services").mkdir(parents=True)
    (app / "routes").mkdir(parents=True)
    (ns / "resources" / "pods").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "services" / "backend-acesso-app.yaml").write_text(
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "routes" / "backend-acesso-app.yaml").write_text(
        "apiVersion: route.openshift.io/v1\nkind: Route\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (ns / "resources" / "pods" / "backend-acesso-app-12345.yaml").write_text(
        "apiVersion: v1\nkind: Pod\nmetadata:\n  name: backend-acesso-app-12345\n",
        encoding="utf-8",
    )
    (app / "configmaps").mkdir(parents=True)
    (app / "configmaps" / "backend-cm.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: backend-cm\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    ordered = [str(path) for path in manifests]

    route_idx = next(i for i, p in enumerate(ordered) if "/routes/" in p)
    service_idx = next(i for i, p in enumerate(ordered) if "/services/" in p)
    workload_idx = next(i for i, p in enumerate(ordered) if "/deployments/" in p)
    pod_idx = next(i for i, p in enumerate(ordered) if "/pods/" in p)
    config_idx = next(i for i, p in enumerate(ordered) if "/configmaps/" in p)

    assert config_idx < workload_idx < pod_idx < service_idx
    assert pod_idx < route_idx


def test_select_architecture_manifests_excludes_common_ocp_artifacts(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "configmaps").mkdir(parents=True)
    (app / "secrets").mkdir(parents=True)
    (ns / "resources" / "serviceaccounts").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "kube-root-ca.crt.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: kube-root-ca.crt\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "backend-1-ca.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: backend-1-ca\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "backend-config.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: backend-config\n",
        encoding="utf-8",
    )
    (app / "secrets" / "default-token-abcd1.yaml").write_text(
        "apiVersion: v1\nkind: Secret\nmetadata:\n  name: default-token-abcd1\n",
        encoding="utf-8",
    )
    (app / "secrets" / "backend-secret.yaml").write_text(
        "apiVersion: v1\nkind: Secret\nmetadata:\n  name: backend-secret\n",
        encoding="utf-8",
    )
    (ns / "resources" / "serviceaccounts" / "default.yaml").write_text(
        "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: default\n",
        encoding="utf-8",
    )
    (ns / "resources" / "serviceaccounts" / "deployer.yaml").write_text(
        "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: deployer\n",
        encoding="utf-8",
    )
    (ns / "resources" / "serviceaccounts" / "builder.yaml").write_text(
        "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: builder\n",
        encoding="utf-8",
    )
    (ns / "resources" / "serviceaccounts" / "backend-sa.yaml").write_text(
        "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: backend-sa\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    names = {path.name for path in manifests}

    assert "backend-acesso-app.yaml" in names
    assert "backend-config.yaml" in names
    assert "backend-secret.yaml" in names
    assert "backend-sa.yaml" in names
    assert "kube-root-ca.crt.yaml" not in names
    assert "backend-1-ca.yaml" not in names
    assert "default-token-abcd1.yaml" not in names
    assert "default.yaml" not in names
    assert "deployer.yaml" not in names
    assert "builder.yaml" not in names


def test_select_architecture_manifests_excludes_global_no_app_objects(
    tmp_path: Path,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "configmaps").mkdir(parents=True)
    (ns / "apps" / "__sem_app__" / "configmaps").mkdir(parents=True)
    (ns / "apps" / "_no_app_" / "secrets").mkdir(parents=True)
    (ns / "apps" / "__no_app__" / "configmaps").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "global-ca.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: global-ca\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "kubeoptix-core-ai-2-global-ca.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: kubeoptix-core-ai-2-global-ca\n",
        encoding="utf-8",
    )
    (app / "configmaps" / "kubeoptix-core-ai-2-sys-config.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: kubeoptix-core-ai-2-sys-config\n",
        encoding="utf-8",
    )
    (ns / "apps" / "__sem_app__" / "configmaps" / "sys-config.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: sys-config\n",
        encoding="utf-8",
    )
    (ns / "apps" / "_no_app_" / "secrets" / "shared-secret.yaml").write_text(
        "apiVersion: v1\nkind: Secret\nmetadata:\n  name: shared-secret\n",
        encoding="utf-8",
    )
    (ns / "apps" / "__no_app__" / "configmaps" / "global-ca.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: global-ca\n",
        encoding="utf-8",
    )

    manifests = select_architecture_manifests(ns)
    paths = {str(path) for path in manifests}

    assert any("/deployments/" in path for path in paths)
    assert not any("global-ca.yaml" in path for path in paths)
    assert not any("kubeoptix-core-ai-2-global-ca.yaml" in path for path in paths)
    assert not any("kubeoptix-core-ai-2-sys-config.yaml" in path for path in paths)
    assert not any("/apps/__sem_app__/" in path for path in paths)
    assert not any("/apps/_no_app_/" in path for path in paths)
    assert not any("/apps/__no_app__/" in path for path in paths)


def test_select_architecture_manifests_can_include_common_ocp_by_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "services").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "services" / "openshift-service-ca.yaml").write_text(
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: openshift-service-ca\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("KUBEOPTIX_DIAGRAM_INCLUDE_COMMON_OCP", "true")
    manifests = select_architecture_manifests(ns)
    names = {path.name for path in manifests}
    assert "openshift-service-ca.yaml" in names


def test_select_architecture_manifests_env_include_overrides_exclude(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ns = tmp_path / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "services").mkdir(parents=True)

    (app / "deployments" / "backend-acesso-app.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "services" / "backend-acesso-app.yaml").write_text(
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: backend-acesso-app\n",
        encoding="utf-8",
    )
    (app / "services" / "legacy-service.yaml").write_text(
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: legacy-service\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("KUBEOPTIX_DIAGRAM_EXCLUDE_PATH_REGEX", ".*/services/.*")
    monkeypatch.setenv(
        "KUBEOPTIX_DIAGRAM_INCLUDE_PATH_REGEX",
        ".*/services/backend-acesso-app\\.yaml$",
    )
    manifests = select_architecture_manifests(ns)
    names = {path.name for path in manifests}
    assert "backend-acesso-app.yaml" in names
    assert "legacy-service.yaml" not in names


def test_select_architecture_manifests_empty_for_missing_dir(tmp_path: Path) -> None:
    assert select_architecture_manifests(tmp_path / "missing") == ()


@pytest.mark.skipif(
    not TRAINING_NAMESPACE_ROOT.is_dir(),
    reason="Base de treinamento plfat-tbforte ausente",
)
def test_select_architecture_manifests_plfat_includes_routes() -> None:
    manifests = select_architecture_manifests(TRAINING_NAMESPACE_ROOT)
    names = {path.name for path in manifests}

    assert "agenda.yaml" in names
    assert any("deployments" in str(path) for path in manifests)
    assert any("services" in str(path) for path in manifests)
    assert len(manifests) >= 30
