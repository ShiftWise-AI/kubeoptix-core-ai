"""Testes de análise de memória com métricas."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.memory import analyze_memory
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle
from kubeoptix_core_ai.normalize.workload import enrich_workload
from kubeoptix_core_ai.parsers.deployment import parse_deployment
from kubeoptix_core_ai.parsers.pod_metrics import parse_pod_metrics

FIXTURES = Path(__file__).parent / "fixtures"


def test_memory_usage_above_request_finding() -> None:
    workload = enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="backend-acesso-app",
        )
    )
    metrics = parse_pod_metrics(FIXTURES / "pod_metrics_backend_acesso_app.yaml")
    workload = workload.model_copy(update={"metrics": (metrics,)})

    bundle = NamespaceWorkloadBundle(
        namespace="example-ns-prd",
        workloads=(workload,),
    )
    ctx = AnalysisContext(bundle=bundle, nodes=())
    builder = FindingBuilder()
    analyze_memory(ctx, builder)

    snapshot_findings = [
        f for f in builder.findings
        if f.category == "MEM" and "snapshot" in f.analysis.lower()
    ]
    assert len(snapshot_findings) == 1
    assert snapshot_findings[0].severity.value == "INFO"
    assert snapshot_findings[0].confidence.value == "MEDIUM"
    assert snapshot_findings[0].evidence[0].value is not None
    assert "841428Ki" in snapshot_findings[0].evidence[0].value
