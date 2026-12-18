"""Testes do motor de análise."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kubeoptix_core_ai.analysis.engine import AnalysisEngine
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.inventory import ConfigMapSpec
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle, Workload

from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def analysis_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    ns = base / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )
    pods = ns / "resources" / "pods"
    pods.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods / "pod.yaml")
    metrics = ns / "resources" / "pods.metrics.k8s.io"
    metrics.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_metrics_backend_acesso_app.yaml", metrics / "m.yaml")

    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


def test_analysis_engine_mini_tree(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    report = AnalysisEngine(config).analyze_namespace(EXAMPLE_NAMESPACE)

    assert report.workloads_analyzed == 1
    assert report.worknodes_considered == 1
    assert report.finding_count > 0

    categories = {f.category for f in report.findings}
    assert "PROBE" in categories
    assert "MEM" in categories
    assert "CPU" in categories

    for finding in report.findings:
        assert finding.id.startswith("RES-") or finding.id.startswith("ML-")
        assert finding.severity in Severity
        assert finding.analysis
        assert finding.confidence


def test_empty_input_is_not_reported_as_negative_findings() -> None:
    engine = AnalysisEngine(AnalyzerConfig(workloads_base=Path("/nonexistent")))
    result = engine.analyze_bundle(
        NamespaceWorkloadBundle(namespace="empty-ns", workloads=()),
        (),
        enable_ml=False,
    )

    assert result.report.findings == ()
    assert result.report.collection_metadata[0].state.value == "unknown"
    assert any("Worknodes não disponíveis" in item for item in result.report.limitations)


def test_unreferenced_configmap_is_not_reported_without_workloads() -> None:
    source = DataSourceRef(
        file_path="/tmp/rbac-fixture-config.yaml",
        resource_kind="ConfigMap",
        resource_name="rbac-fixture-config",
        namespace="havaster-rbac-analysis-lab",
    )
    configmap = ConfigMapSpec(
        name="rbac-fixture-config",
        namespace="havaster-rbac-analysis-lab",
        keys=("MODE",),
        source=source,
    )

    result = AnalysisEngine(AnalyzerConfig()).analyze_bundle(
        NamespaceWorkloadBundle(
            namespace="havaster-rbac-analysis-lab",
            workloads=(),
            configmaps=(configmap,),
        ),
        (),
        enable_ml=False,
    )

    assert "RES-CONFIG-001" not in {finding.id for finding in result.report.findings}
    assert not any(
        finding.evidence
        and finding.evidence[0].description == "ConfigMap sem referência em workloads"
        for finding in result.report.findings
    )
    assert result.context.configmaps == (configmap,)
    assert any(
        "referências a ConfigMaps" in limitation
        for limitation in result.report.limitations
    )


def test_unreferenced_configmap_is_reported_when_workloads_are_available() -> None:
    namespace = "configmap-analysis"
    workload = Workload(
        namespace=namespace,
        name="api",
        app_group="api",
        kind="Deployment",
        source=DataSourceRef(
            file_path="/tmp/api.yaml",
            resource_kind="Deployment",
            resource_name="api",
            namespace=namespace,
        ),
    )
    configmap = ConfigMapSpec(
        name="api-config",
        namespace=namespace,
        keys=("MODE",),
        source=DataSourceRef(
            file_path="/tmp/api-config.yaml",
            resource_kind="ConfigMap",
            resource_name="api-config",
            namespace=namespace,
        ),
    )

    result = AnalysisEngine(AnalyzerConfig()).analyze_bundle(
        NamespaceWorkloadBundle(
            namespace=namespace,
            workloads=(workload,),
            configmaps=(configmap,),
        ),
        (),
        enable_ml=False,
    )

    finding = next(
        finding for finding in result.report.findings if finding.id == "RES-CONFIG-001"
    )
    assert finding.evidence[0].description == "ConfigMap sem referência em workloads"
