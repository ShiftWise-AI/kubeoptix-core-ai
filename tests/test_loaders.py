"""Testes dos carregadores com fixtures locais."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.errors import ConfigurationError
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.loaders.worknode_loader import WorknodeLoader
from kubeoptix_core_ai.models.evidence import CollectionState
from kubeoptix_core_ai.normalize.qos import QOS_BURSTABLE
from kubeoptix_core_ai.parsers.hpa import parse_hpa
from kubeoptix_core_ai.parsers.pod import parse_pod

from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mini_namespace_tree(tmp_path: Path) -> Path:
    """Monta árvore mínima espelhando estrutura real de metadados."""
    ns_root = tmp_path / EXAMPLE_NAMESPACE
    app_dir = ns_root / "apps" / "backend-acesso-app"
    (app_dir / "deployments").mkdir(parents=True)
    (app_dir / "hpa").mkdir(parents=True)

    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app_dir / "deployments" / "backend-acesso-app.yaml",
    )

    pods_dir = ns_root / "resources" / "pods"
    pods_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods_dir / "pod.yaml")

    metrics_dir = ns_root / "resources" / "pods.metrics.k8s.io"
    metrics_dir.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "pod_metrics_backend_acesso_app.yaml",
        metrics_dir / "metrics.yaml",
    )

    hpa_content = """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: backend-acesso-app
  namespace: example-ns-prd
spec:
  minReplicas: 2
  maxReplicas: 5
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: backend-acesso-app
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
"""
    (app_dir / "hpa" / "backend-acesso-app.yaml").write_text(hpa_content, encoding="utf-8")

    return tmp_path


def test_workload_loader_integrates_placements_and_metrics(
    mini_namespace_tree: Path,
) -> None:
    config = AnalyzerConfig(workloads_base=mini_namespace_tree)
    bundle = WorkloadLoader(config).load_namespace(EXAMPLE_NAMESPACE)

    assert bundle.workload_count == 1
    assert not bundle.parse_errors

    workload = bundle.workloads[0]
    assert workload.name == "backend-acesso-app"
    assert workload.qos_class == QOS_BURSTABLE
    assert workload.total_cpu_request_per_pod_millicores == 350.0
    assert len(workload.placements) == 1
    assert workload.placements[0].node_name == "osc3dv0117"
    assert len(workload.metrics) == 1
    assert workload.hpa is not None
    assert workload.hpa.min_replicas == 2
    assert workload.hpa.metrics == ["cpu:70%"]


def test_workload_loader_attaches_havaster_collection_metadata(
    mini_namespace_tree: Path,
) -> None:
    manifest_path = (
        mini_namespace_tree
        / "_collection-metadata"
        / "run-current"
        / "manifest.json"
    )
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "collection_status": "incomplete",
                "scope": {
                    "namespaces": [EXAMPLE_NAMESPACE],
                    "expected_artifacts": [],
                },
                "sources": [
                    {"namespace": EXAMPLE_NAMESPACE, "status": "collected"},
                    {"namespace": EXAMPLE_NAMESPACE, "status": "not_available"},
                ],
            }
        ),
        encoding="utf-8",
    )

    bundle = WorkloadLoader(
        AnalyzerConfig(workloads_base=mini_namespace_tree)
    ).load_namespace(EXAMPLE_NAMESPACE)
    by_domain = {item.domain: item for item in bundle.collection_metadata}

    assert by_domain["collection_run"].state is CollectionState.PARTIAL
    assert by_domain["namespace"].state is CollectionState.PARTIAL
    assert by_domain["namespace"].completeness == 0.5


def test_workload_loader_reports_file_progress(
    mini_namespace_tree: Path,
) -> None:
    config = AnalyzerConfig(workloads_base=mini_namespace_tree)
    ticks: list[tuple[int, int]] = []

    WorkloadLoader(config).load_namespace(
        EXAMPLE_NAMESPACE,
        on_file_processed=lambda processed, total: ticks.append((processed, total)),
    )

    assert ticks
    assert ticks[0][0] == 1
    assert ticks[-1][0] == ticks[-1][1]
    assert all(total == ticks[0][1] for _, total in ticks)
    assert all(processed <= total for processed, total in ticks)


def test_worknode_loader(tmp_path: Path) -> None:
    nodes_dir = tmp_path / "worknodes"
    nodes_dir.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes_dir / "osc3dv0117.yaml")

    config = AnalyzerConfig(worknodes_path=nodes_dir)
    bundle = WorknodeLoader(config).load()

    assert bundle.node_count == 1
    assert bundle.nodes[0].name == "osc3dv0117"
    assert not bundle.parse_errors


def test_workload_loader_missing_namespace(tmp_path: Path) -> None:
    config = AnalyzerConfig(workloads_base=tmp_path)
    with pytest.raises(ConfigurationError):
        WorkloadLoader(config).load_namespace("inexistente")


def test_namespace_path_rejects_traversal(tmp_path: Path) -> None:
    config = AnalyzerConfig(workloads_base=tmp_path)
    with pytest.raises(ConfigurationError):
        config.namespace_path("../etc")
    with pytest.raises(ConfigurationError):
        config.namespace_path("foo/bar")


def test_hpa_parser_preserves_metrics_status_conditions_and_behavior(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hpa.yaml"
    path.write_text(
        """apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: api
  namespace: example-ns-prd
spec:
  minReplicas: 2
  maxReplicas: 8
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: api
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: AverageValue
        averageValue: 350m
  - type: Resource
    resource:
      name: memory
      target:
        type: Utilization
        averageUtilization: 70
  behavior:
    scaleDown:
      stabilizationWindowSeconds: 300
status:
  observedGeneration: 4
  lastScaleTime: "2026-12-18T10:00:00Z"
  currentReplicas: 3
  desiredReplicas: 4
  currentMetrics:
  - type: ""
  - type: Resource
    resource:
      name: cpu
      current:
        averageValue: 420m
  - type: Resource
    resource:
      name: memory
      current:
        averageValue: 640Mi
  conditions:
  - type: ScalingActive
    status: "True"
    reason: ValidMetricFound
""",
        encoding="utf-8",
    )

    hpa = parse_hpa(path)

    assert hpa.metrics == ["cpu:350m", "memory:70%"]
    assert hpa.current_metrics == ["cpu:420m", "memory:640Mi"]
    assert hpa.current_replicas == 3
    assert hpa.desired_replicas == 4
    assert hpa.observed_generation == 4
    assert hpa.behavior == {
        "scaleDown": {"stabilizationWindowSeconds": 300}
    }
    assert hpa.conditions[0].condition_type == "ScalingActive"
    assert hpa.conditions[0].status == "True"


def test_pod_parser_preserves_oom_termination_and_restart_evidence(
    tmp_path: Path,
) -> None:
    path = tmp_path / "pod.yaml"
    path.write_text(
        """apiVersion: v1
kind: Pod
metadata:
  name: api-123
  namespace: example-ns-prd
spec:
  nodeName: worker-1
status:
  containerStatuses:
  - name: api
    restartCount: 2
    lastState:
      terminated:
        reason: OOMKilled
        exitCode: 137
""",
        encoding="utf-8",
    )

    pod = parse_pod(path)

    assert len(pod.container_statuses) == 1
    assert pod.container_statuses[0].last_reason == "OOMKilled"
    assert pod.container_statuses[0].last_exit_code == 137
    assert pod.container_statuses[0].restart_count == 2
