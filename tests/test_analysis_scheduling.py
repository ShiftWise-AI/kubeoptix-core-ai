"""Testes de correlação conservadora de scheduling."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.scheduling import analyze_scheduling
from kubeoptix_core_ai.analysis.workload_node import analyze_workload_node
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import (
    NamespaceWorkloadBundle,
    PodPlacement,
    Workload,
)
from kubeoptix_core_ai.normalize.workload import enrich_workload
from kubeoptix_core_ai.parsers.deployment import parse_deployment
from kubeoptix_core_ai.parsers.node import parse_node

FIXTURES = Path(__file__).parent / "fixtures"


def _source(kind: str, name: str) -> DataSourceRef:
    return DataSourceRef(
        file_path=f"/tmp/{name}.yaml",
        resource_kind=kind,
        resource_name=name,
        namespace="payments" if kind != "Node" else None,
    )


def test_pending_risk_preserves_taint_uncertainty() -> None:
    workload = Workload(
        namespace="payments",
        name="api",
        app_group="payments",
        kind="Deployment",
        replicas_desired=2,
        node_selector={"pool": "apps"},
        placements=(
            PodPlacement(
                pod_name="api-pending",
                workload_name="api",
                namespace="payments",
                phase="Pending",
                source=_source("Pod", "api-pending"),
            ),
        ),
        source=_source("Deployment", "api"),
    )
    node = WorkNode(
        name="worker-1",
        labels={"pool": "apps"},
        pool="apps",
        zone="zone-1",
        taints=(
            {"key": "dedicated", "value": "payments", "effect": "NoSchedule"},
        ),
        source=_source("Node", "worker-1"),
    )
    builder = FindingBuilder()

    analyze_scheduling(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="payments",
                workloads=(workload,),
            ),
            nodes=(node,),
        ),
        builder,
    )

    findings = builder.findings
    pool_finding = next(
        finding
        for finding in findings
        if finding.evidence
        and finding.evidence[0].description == "Pool compatível identificado"
    )
    pending_finding = next(
        finding
        for finding in findings
        if finding.evidence
        and finding.evidence[0].description == "Pods em Pending"
    )

    assert "worker-1" in str(pool_finding.evidence[0].value)
    assert pending_finding.severity.value == "HIGH"
    assert "não é inferido como causa" in str(pending_finding.limitation)


def test_pending_without_node_selector_is_still_reported() -> None:
    workload = Workload(
        namespace="payments",
        name="api",
        app_group="payments",
        kind="Deployment",
        replicas_desired=1,
        placements=(
            PodPlacement(
                pod_name="api-pending",
                workload_name="api",
                namespace="payments",
                phase="Pending",
                source=_source("Pod", "api-pending"),
            ),
        ),
        source=_source("Deployment", "api"),
    )
    node = WorkNode(
        name="worker-1",
        labels={},
        source=_source("Node", "worker-1"),
    )
    builder = FindingBuilder()

    analyze_scheduling(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="payments",
                workloads=(workload,),
            ),
            nodes=(node,),
        ),
        builder,
    )

    pending_finding = next(
        finding
        for finding in builder.findings
        if finding.evidence
        and finding.evidence[0].description == "Pods em Pending"
    )
    assert pending_finding.severity.value == "HIGH"
    assert "sem restrições" not in pending_finding.analysis


def test_single_worker_with_distribution_rules_reports_physical_limit() -> None:
    workload = Workload(
        namespace="payments",
        name="api",
        app_group="payments",
        kind="Deployment",
        replicas_desired=2,
        affinity={
            "podAntiAffinity": {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {"weight": 100, "podAffinityTerm": {}},
                ],
            },
        },
        placements=(
            PodPlacement(
                pod_name="api-0",
                workload_name="api",
                namespace="payments",
                node_name="worker-1",
                source=_source("Pod", "api-0"),
            ),
            PodPlacement(
                pod_name="api-1",
                workload_name="api",
                namespace="payments",
                node_name="worker-1",
                source=_source("Pod", "api-1"),
            ),
        ),
        source=_source("Deployment", "api"),
    )
    builder = FindingBuilder()

    analyze_workload_node(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(namespace="payments", workloads=(workload,)),
            nodes=(
                WorkNode(
                    name="worker-1",
                    role="worker",
                    source=_source("Node", "worker-1"),
                ),
            ),
        ),
        builder,
    )

    finding = next(
        finding
        for finding in builder.findings
        if finding.category == "WNODE" and "possui 2 pod(s)" in finding.analysis
    )
    assert finding.recommendation is None
    assert "apenas 1 worker node" in finding.analysis
    assert "fisicamente limitada" in finding.impact


def test_pool_request_ratio_is_omitted_without_workloads() -> None:
    node = parse_node(FIXTURES / "node_osc3dv0117.yaml")
    builder = FindingBuilder()

    analyze_workload_node(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="empty-ns",
                workloads=(),
            ),
            nodes=(node,),
        ),
        builder,
    )

    assert not any(
        "Requests do namespace representam" in finding.analysis
        for finding in builder.findings
    )


def test_pool_request_ratio_preserves_requests_and_percentages() -> None:
    workload = enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="backend-acesso-app",
        )
    )
    node = parse_node(FIXTURES / "node_osc3dv0117.yaml")
    builder = FindingBuilder()

    analyze_workload_node(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace=workload.namespace,
                workloads=(workload,),
            ),
            nodes=(node,),
        ),
        builder,
    )

    finding = next(
        finding
        for finding in builder.findings
        if "Requests do namespace representam" in finding.analysis
    )
    assert finding.evidence[0].value == "namespace=700m, pool=7500m"
    assert finding.evidence[1].value == "namespace=768Mi, pool=30972.10Mi"
    assert "9.33% CPU e 2.48% memória" in finding.analysis


def test_pool_request_ratio_is_omitted_when_requests_or_replicas_are_unknown() -> None:
    workload = enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="backend-acesso-app",
        )
    )
    workload = workload.model_copy(
        update={
            "replicas_desired": None,
            "total_cpu_request_per_pod_millicores": workload.total_cpu_request_per_pod_millicores,
            "total_memory_request_per_pod_bytes": workload.total_memory_request_per_pod_bytes,
        }
    )
    node = parse_node(FIXTURES / "node_osc3dv0117.yaml")
    builder = FindingBuilder()

    analyze_workload_node(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace=workload.namespace,
                workloads=(workload,),
            ),
            nodes=(node,),
        ),
        builder,
    )

    finding = next(
        finding
        for finding in builder.findings
        if "Cobertura de requests do namespace" in finding.analysis
    )
    assert "CPU indisponível" in finding.analysis
    assert "memória indisponível" in finding.analysis
    assert "réplicas indisponíveis" in finding.analysis
    assert finding.evidence[0].value.startswith("namespace=indisponível")
