"""Testes de precisão para request, limit e sinais de runtime."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.memory import analyze_memory
from kubeoptix_core_ai.analysis.resources import analyze_resources
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import (
    ContainerRuntimeStatus,
    NamespaceWorkloadBundle,
    PodPlacement,
)
from kubeoptix_core_ai.normalize.quantities import parse_memory_quantity
from kubeoptix_core_ai.normalize.workload import enrich_workload
from kubeoptix_core_ai.parsers.deployment import parse_deployment

FIXTURES = Path(__file__).parent / "fixtures"


def _workload():
    return enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="backend-acesso-app",
        )
    )


def test_low_memory_headroom_does_not_claim_oom_or_throttling() -> None:
    workload = _workload()
    source = workload.source
    container = workload.containers[0].model_copy(
        update={
            "memory_request": parse_memory_quantity(
                "800Mi",
                source=source,
                field_path="spec.template.spec.containers[0].resources.requests.memory",
            ),
            "memory_limit": parse_memory_quantity(
                "1Gi",
                source=source,
                field_path="spec.template.spec.containers[0].resources.limits.memory",
            ),
        }
    )
    workload = workload.model_copy(update={"containers": (container,)})
    builder = FindingBuilder()

    analyze_resources(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="example-ns-prd",
                workloads=(workload,),
            ),
            nodes=(),
        ),
        builder,
    )

    finding = next(
        finding
        for finding in builder.findings
        if finding.evidence[0].description == "Relação memória limit/request baixa"
    )
    text = " ".join(
        value or ""
        for value in (finding.analysis, finding.impact, finding.limitation)
    ).lower()
    assert "throttling" not in text
    assert "oom" not in text


def test_oom_requires_runtime_evidence() -> None:
    workload = _workload()
    container_status = ContainerRuntimeStatus(
        name=workload.containers[0].name,
        restart_count=2,
        last_state="terminated",
        last_reason="OOMKilled",
        last_exit_code=137,
    )
    placement = PodPlacement(
        pod_name="api-123",
        workload_name=workload.name,
        namespace=workload.namespace,
        container_statuses=(container_status,),
        source=DataSourceRef(
            file_path="/tmp/pod.yaml",
            resource_kind="Pod",
            resource_name="api-123",
        ),
    )
    workload = workload.model_copy(update={"placements": (placement,)})
    builder = FindingBuilder()

    analyze_memory(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="example-ns-prd",
                workloads=(workload,),
            ),
            nodes=(),
        ),
        builder,
    )

    finding = next(
        finding
        for finding in builder.findings
        if "evidência de término por OOM" in finding.analysis
    )
    assert finding.severity.value == "CRITICAL"
    assert "restartCount=2" in finding.evidence[0].value
