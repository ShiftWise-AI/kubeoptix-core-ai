"""Testes de correlação conservadora de scheduling."""

from __future__ import annotations

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.scheduling import analyze_scheduling
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import (
    NamespaceWorkloadBundle,
    PodPlacement,
    Workload,
)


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
