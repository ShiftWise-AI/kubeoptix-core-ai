"""Testes de correlação conservadora de scheduling."""

from __future__ import annotations

from pathlib import Path

import pytest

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
from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.report.markdown import _SourceRegistry, _action_plan_table, _prioritized_findings_section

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


def test_aggregate_scheduling_finding_preserves_namespace_traceability() -> None:
    constrained = Workload(
        namespace="payments",
        name="api",
        app_group="payments",
        kind="Deployment",
        node_selector={"pool": "apps"},
        source=_source("Deployment", "api"),
    )
    unrestricted = Workload(
        namespace="payments",
        name="worker",
        app_group="payments",
        kind="Deployment",
        source=_source("Deployment", "worker"),
    )
    builder = FindingBuilder()

    analyze_scheduling(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="payments",
                workloads=(constrained, unrestricted),
            ),
            nodes=(),
        ),
        builder,
    )

    finding = next(item for item in builder.findings if item.id == "RES-SCHED-001")
    rendered = _prioritized_findings_section((finding,), _SourceRegistry(()), "en-US", ())

    assert finding.affected_resources == ("Namespace/payments",)
    assert {source.resource_name for source in finding.sources} == {"api", "worker"}
    assert "`Namespace/payments`" in rendered
    assert "`S-" in rendered and "| — |" not in rendered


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


@pytest.mark.parametrize(("locale", "action", "criterion", "analysis"), [
    ("pt-BR", "Documentar a limitação de nó único", "Registrar a limitação de nó único", "possui 2 pods no nó"),
    ("en-US", "Document the single-node limitation", "Record the single-node limitation", "has 2 pods on node"),
    ("es-ES", "Documentar la limitación de un solo nodo", "Registrar la limitación de un solo nodo", "tiene 2 pods en el nodo"),
    ("it-IT", "Documentare il limite del nodo singolo", "Registrare il limite del nodo singolo", "ha 2 pod sul nodo"),
])
def test_single_worker_with_distribution_rules_reports_physical_limit(
    locale: str, action: str, criterion: str, analysis: str,
) -> None:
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
        if finding.category == "WNODE" and "possui 2 pods" in finding.analysis
    )
    assert "apenas 1 nó worker" in finding.analysis
    assert "fisicamente limitada" in finding.impact
    details = _prioritized_findings_section((finding,), _SourceRegistry(()), locale, (workload,))
    plan = translate_report(_action_plan_table((finding,), {}, locale, (workload,)), locale)
    assert analysis in details
    assert action in details and action in plan
    assert criterion in plan and "oc get pods -o wide" not in plan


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


def test_aggregate_worknode_findings_preserve_node_and_namespace_sources() -> None:
    base = enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="payments",
        )
    )
    node = parse_node(FIXTURES / "node_osc3dv0117.yaml").model_copy(
        update={"name": "worker-1", "role": "worker"}
    )
    workloads = tuple(
        base.model_copy(update={
            "name": name,
            "node_selector": {},
            "replicas_desired": 2,
            "placements": tuple(
                PodPlacement(
                    pod_name=f"{name}-{index}",
                    workload_name=name,
                    namespace="payments",
                    node_name=node.name,
                    source=_source("Pod", f"{name}-{index}"),
                )
                for index in range(2)
            ),
            "source": _source("Deployment", name),
        })
        for name in ("api", "worker")
    )
    builder = FindingBuilder()

    analyze_workload_node(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="payments",
                workloads=workloads,
            ),
            nodes=(node,),
        ),
        builder,
    )

    cross_workload = next(
        item for item in builder.findings if item.id == "RES-WNODE-003"
    )
    pool_summary = next(
        item for item in builder.findings if item.id == "RES-WNODE-004"
    )
    assert cross_workload.affected_resources == ("Node/worker-1",)
    assert any(source.resource_kind == "Node" for source in cross_workload.sources)
    assert set(pool_summary.affected_resources) == {
        "Namespace/payments", "Node/worker-1",
    }
    assert any(source.resource_kind == "Node" for source in pool_summary.sources)

    cross_rendered = _prioritized_findings_section(
        (cross_workload,), _SourceRegistry(()), "en-US", workloads,
    )
    pool_rendered = _prioritized_findings_section(
        (pool_summary,), _SourceRegistry(()), "en-US", workloads,
    )
    assert "`Node/worker-1`" in cross_rendered and "`S-" in cross_rendered
    assert "`Namespace/payments`" in pool_rendered
    assert "`Node/worker-1`" in pool_rendered and "`S-" in pool_rendered


@pytest.mark.parametrize(("count", "expected"), [
    (1, ("1 nó", "1 node", "1 nodo", "1 nodo")),
    (2, ("2 nós", "2 nodes", "2 nodos", "2 nodi")),
])
def test_pool_request_ratio_preserves_requests_and_percentages(count: int, expected: tuple[str, ...]) -> None:
    workload = enrich_workload(
        parse_deployment(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app_group="backend-acesso-app",
        )
    )
    node = parse_node(FIXTURES / "node_osc3dv0117.yaml")
    cron = workload.model_copy(update={"kind": "CronJob", "name": "nightly", "replicas_desired": None})
    job = workload.model_copy(update={"kind": "Job", "name": "done", "job_completed": True})
    builder = FindingBuilder()

    analyze_workload_node(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace=workload.namespace,
                workloads=(workload, cron, job),
            ),
            nodes=tuple(node.model_copy(update={"name": f"worker-{i}"}) for i in range(count)),
        ),
        builder,
    )

    finding = next(
        finding
        for finding in builder.findings
        if "Requests do namespace representam" in finding.analysis
    )
    assert finding.evidence[0].value == f"namespace=700m, pool={count * 7500}m"
    assert finding.evidence[1].value.startswith("namespace=768Mi, pool=")
    if count == 1:
        assert "9.33% CPU e 2.48% memória" in finding.analysis
    for locale, noun in zip(("pt-BR", "en-US", "es-ES", "it-IT"), expected, strict=True):
        analysis = translate_report(finding.analysis, locale)
        assert f"({noun}, pool" in analysis
        assert "`done`, `nightly`" in analysis
        if locale != "pt-BR":
            assert "Excluídos" not in analysis and "representam" not in analysis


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
