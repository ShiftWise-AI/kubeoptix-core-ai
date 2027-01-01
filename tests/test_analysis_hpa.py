"""Testes determinísticos de análise de HPA."""

from __future__ import annotations

from pathlib import Path

import pytest

from kubeoptix_core_ai.analysis.autoscaling import analyze_autoscaling
from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.events import analyze_events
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
from kubeoptix_core_ai.report.i18n import translate_report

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
    metrics_failure = next(
        finding
        for finding in builder.findings
        if "ScalingActive=False" in finding.analysis
    )
    expected_impacts = {
        "pt-BR": "não consegue calcular as réplicas desejadas",
        "en-US": "cannot compute target replicas",
        "es-ES": "no puede calcular las réplicas objetivo",
        "it-IT": "non può calcolare le repliche target",
    }
    assert metrics_failure.impact
    assert metrics_failure.impact not in {"Não determinado com os dados disponíveis.", "—"}
    for locale, expected in expected_impacts.items():
        assert expected in translate_report(metrics_failure.impact, locale)


@pytest.mark.parametrize(
    ("reason", "resource", "failure"),
    [
        ("FailedGetResourceMetric", "cpu", "unable to fetch metrics from resource metrics API"),
        ("FailedComputeMetricsReplicas", "memory", "no response from pods.metrics.k8s.io"),
    ],
)
def test_hpa_event_distinguishes_metrics_api_from_missing_request(
    reason: str, resource: str, failure: str,
) -> None:
    workload = _workload_with_hpa(HPASpec(
        name="api-autoscaler", metrics=[f"{resource}:70%"], source=_HPA_SOURCE,
    ))
    assert all(getattr(container, f"{resource}_request") is not None
               for container in workload.containers)
    event = EventSpec(
        name="api-event", namespace=workload.namespace, event_type="Warning",
        reason=reason, message=f"failed to get {resource} utilization: {failure}",
        involved_kind="HorizontalPodAutoscaler", involved_name="api-autoscaler",
        source=_HPA_SOURCE,
    )
    prior_event = event.model_copy(update={
        "name": "prior-event", "message": f"missing request for {resource}",
    })
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace=workload.namespace, workloads=(workload,),
            events=(prior_event, event),
        ),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_events(ctx, builder)

    assert len(builder.findings) == 2
    api_failure = next(f for f in builder.findings if failure in (f.evidence[1].value or ""))
    assert api_failure.workload == workload.name
    assert "API de métricas" in (api_failure.impact or "")
    assert "Metrics Server" in (api_failure.recommendation or "")
    assert "request" not in (api_failure.recommendation or "")
    request_failure = next(f for f in builder.findings if f != api_failure)
    assert "Definir" in (request_failure.recommendation or "")
