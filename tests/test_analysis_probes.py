"""Testes de análise de probes."""

from __future__ import annotations

from pathlib import Path

import pytest

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.probes import analyze_probes
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.node import WorkNodeBundle
from kubeoptix_core_ai.models.source import FieldRef
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle, ProbeSpec
from kubeoptix_core_ai.parsers.deployment import parse_deployment
from kubeoptix_core_ai.report.markdown import _action_plan_table

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def backend_workload():
    return parse_deployment(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app_group="backend-acesso-app",
    )


def test_probes_missing_on_backend(backend_workload) -> None:
    bundle = NamespaceWorkloadBundle(
        namespace="example-ns-prd",
        workloads=(backend_workload,),
    )
    ctx = AnalysisContext(bundle=bundle, nodes=())
    builder = FindingBuilder()
    analyze_probes(ctx, builder)

    categories = {f.category for f in builder.findings}
    assert "PROBE" in categories

    readiness = [f for f in builder.findings if "readiness" in f.analysis.lower()]
    assert readiness
    assert readiness[0].severity == Severity.HIGH  # 2 réplicas
    assert readiness[0].workload == "backend-acesso-app"
    assert readiness[0].evidence
    assert readiness[0].evidence[0].file_path

    liveness = [f for f in builder.findings if "livenessProbe" in f.analysis]
    assert liveness[0].severity == Severity.INFO
    assert "não comprova deadlock" in (liveness[0].limitation or "")


@pytest.mark.parametrize("kind", ["Job", "CronJob"])
def test_batch_workloads_do_not_get_service_readiness_findings(
    backend_workload, kind: str,
) -> None:
    workload = backend_workload.model_copy(update={"kind": kind})
    builder = FindingBuilder()

    analyze_probes(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace=workload.namespace,
                workloads=(workload,),
            ),
            nodes=(),
        ),
        builder,
    )

    assert not any(
        "não define readinessProbe" in finding.analysis
        for finding in builder.findings
    )


def test_probe_failures_are_correlated_with_events(backend_workload) -> None:
    source = backend_workload.source
    probe = ProbeSpec(
        probe_type="readinessProbe",
        handler_type="httpGet",
        path="/readyz",
        port=8081,
        period_seconds=10,
        timeout_seconds=2,
        failure_threshold=3,
        source=FieldRef(
            file_path=source.file_path,
            field_path="spec.template.spec.containers[0].readinessProbe",
        ),
    )
    container = backend_workload.containers[0].model_copy(
        update={"readiness_probe": probe}
    )
    workload = backend_workload.model_copy(update={"containers": (container,)})
    event = EventSpec(
        name="backend-unhealthy",
        namespace=workload.namespace,
        event_type="Warning",
        reason="Unhealthy",
        message="Readiness probe failed: HTTP probe failed with statuscode: 503",
        count=4,
        involved_kind="Pod",
        involved_name="backend-acesso-app-abc123-xyz789",
        source=source,
    )
    builder = FindingBuilder()

    analyze_probes(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace=workload.namespace,
                workloads=(workload,),
                events=(event,),
            ),
            nodes=(),
        ),
        builder,
    )

    correlated = next(
        finding
        for finding in builder.findings
        if "Events correlacionados" in finding.analysis
    )
    assert correlated.workload == workload.name
    assert "path=/readyz" in (correlated.evidence[1].value or "")
    assert "failureThreshold=3" in (correlated.evidence[1].value or "")
    assert "4 falha(s)" in correlated.analysis


@pytest.mark.parametrize(
    ("message", "probe_type"),
    [
        ("Startup probe failed: readiness probe returned 503", "startupProbe"),
        ("Readiness probe failed: HTTP 503", "readinessProbe"),
        ("Liveness probe failed: HTTP 503", "livenessProbe"),
        ("Health endpoint failed without identifying the probe", None),
    ],
)
def test_unhealthy_event_does_not_fan_out_to_other_probes(
    backend_workload, message: str, probe_type: str | None,
) -> None:
    container = backend_workload.containers[0].model_copy(update={
        f"{kind}_probe": ProbeSpec(
            probe_type=f"{kind}Probe", handler_type="httpGet",
            source=FieldRef(file_path=backend_workload.source.file_path,
                            field_path=f"spec.template.spec.containers[0].{kind}Probe"),
        )
        for kind in ("startup", "readiness", "liveness")
    })
    workload = backend_workload.model_copy(update={
        "containers": (container,),
    })
    event = EventSpec(
        name="unhealthy", namespace=workload.namespace, event_type="Warning",
        reason="Unhealthy", message=message, involved_kind="Pod",
        involved_name="backend-acesso-app-7dd76c8686-g7z2n", source=workload.source,
    )
    builder = FindingBuilder()

    analyze_probes(AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace=workload.namespace, workloads=(workload,), events=(event,),
        ),
        nodes=(),
    ), builder)

    if probe_type is None:
        assert builder.findings == ()
    else:
        finding, = builder.findings
        assert finding.evidence[1].description == f"Configuração de {probe_type}"
        action_plan = _action_plan_table((finding,), {})
        assert "nós distintos" not in action_plan
        if probe_type == "readinessProbe":
            assert "endpoints" in action_plan
            assert "reinicia" not in action_plan
