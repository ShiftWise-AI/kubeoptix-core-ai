"""Testes determinísticos de análise de HPA."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.autoscaling import analyze_autoscaling
from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.replicas import analyze_replicas
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.workload import (
    HPACondition,
    HPASpec,
    NamespaceWorkloadBundle,
)
from kubeoptix_core_ai.normalize.workload import enrich_workload
from kubeoptix_core_ai.parsers.deployment import parse_deployment

FIXTURES = Path(__file__).parent / "fixtures"
_HPA_SOURCE = DataSourceRef(
    file_path="/tmp/hpa.yaml",
    resource_kind="HorizontalPodAutoscaler",
    resource_name="api",
)


def _workload_with_hpa(hpa: HPASpec):
    workload = enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="backend-acesso-app",
        )
    )
    return workload.model_copy(update={"hpa": hpa})


def test_hpa_without_status_is_only_an_informational_finding() -> None:
    workload = _workload_with_hpa(
        HPASpec(
            name="api",
            min_replicas=2,
            max_replicas=5,
            metrics=["cpu:70%", "memory:80%"],
            source=_HPA_SOURCE,
        )
    )
    workload = workload.model_copy(update={"replicas_desired": 1})
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="example-ns-prd",
            workloads=(workload,),
        ),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_autoscaling(ctx, builder)
    analyze_replicas(ctx, builder)

    status_findings = [
        finding
        for finding in builder.findings
        if finding.category == "HPA" and "status" in finding.analysis.lower()
    ]
    assert len(status_findings) == 1
    assert status_findings[0].severity.value == "INFO"
    assert status_findings[0].recommendation is None
    assert not [
        finding
        for finding in builder.findings
        if finding.category == "REPLICA"
        and "única réplica" in finding.analysis
    ]


def test_hpa_status_difference_is_not_treated_as_thrashing() -> None:
    workload = _workload_with_hpa(
        HPASpec(
            name="api",
            min_replicas=2,
            max_replicas=5,
            current_replicas=2,
            desired_replicas=4,
            current_metrics=["cpu:65%", "memory:640Mi"],
            source=_HPA_SOURCE,
        )
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="example-ns-prd",
            workloads=(workload,),
        ),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_autoscaling(ctx, builder)

    finding = next(
        finding
        for finding in builder.findings
        if "réplicas atuais e desejadas" in finding.analysis
    )
    assert finding.severity.value == "INFO"
    assert "não comprova thrashing" in (finding.limitation or "")


def test_hpa_behavior_and_scaling_history_keep_explicit_caveats() -> None:
    hpa = HPASpec(
        name="api",
        min_replicas=2,
        max_replicas=5,
        current_replicas=3,
        desired_replicas=3,
        behavior={"scaleDown": {"stabilizationWindowSeconds": 300}},
        conditions=(
            HPACondition(
                condition_type="ScalingActive",
                status="True",
            ),
        ),
        source=_HPA_SOURCE,
    )
    workload = _workload_with_hpa(hpa)
    event = EventSpec(
        name="api-rescale",
        namespace=workload.namespace,
        event_type="Normal",
        reason="SuccessfulRescale",
        message="New size: 3; reason: cpu resource utilization above target",
        count=4,
        involved_kind="HorizontalPodAutoscaler",
        involved_name="api",
        source=_HPA_SOURCE,
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace=workload.namespace,
            workloads=(workload,),
            events=(event,),
        ),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_autoscaling(ctx, builder)

    behavior = next(
        finding
        for finding in builder.findings
        if "políticas customizadas" in finding.analysis
    )
    history = next(
        finding
        for finding in builder.findings
        if "evento(s) de scaling" in finding.analysis
    )
    assert "thrashing" in (behavior.limitation or "")
    assert "histórico parcial" in (history.limitation or "")


def test_hpa_metrics_failure_does_not_suggest_scaling_in_progress() -> None:
    workload = _workload_with_hpa(
        HPASpec(
            name="api",
            current_replicas=2,
            desired_replicas=0,
            conditions=(
                HPACondition(
                    condition_type="ScalingActive",
                    status="False",
                    reason="FailedGetResourceMetric",
                ),
            ),
            source=_HPA_SOURCE,
        )
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="example-ns-prd",
            workloads=(workload,),
        ),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_autoscaling(ctx, builder)

    assert not [
        finding
        for finding in builder.findings
        if "scaling em progresso" in finding.analysis
    ]
    assert any(
        finding
        for finding in builder.findings
        if "ScalingActive=False" in finding.analysis
    )
