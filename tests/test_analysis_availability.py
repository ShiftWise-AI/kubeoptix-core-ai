"""Testes de disponibilidade, runtime e PodDisruptionBudget."""

from __future__ import annotations

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.replicas import analyze_replicas
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import (
    ContainerRuntimeStatus,
    NamespaceWorkloadBundle,
    PDBSpec,
    PodPlacement,
    Workload,
)

_SOURCE = DataSourceRef(
    file_path="/tmp/api.yaml",
    resource_kind="Deployment",
    resource_name="api",
)


def _workload() -> Workload:
    return Workload(
        namespace="payments",
        name="api",
        app_group="api",
        kind="Deployment",
        replicas_desired=1,
        replicas_current=1,
        replicas_ready=1,
        replicas_available=1,
        update_strategy="RollingUpdate",
        pod_template_labels={"app": "api"},
        source=_SOURCE,
    )


def _analyze(workload: Workload) -> tuple:
    builder = FindingBuilder()
    analyze_replicas(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace=workload.namespace,
                workloads=(workload,),
            ),
            nodes=(),
        ),
        builder,
    )
    return builder.findings


def test_single_replica_severity_depends_on_critical_service_label() -> None:
    regular = next(
        finding
        for finding in _analyze(_workload())
        if "opera com uma única réplica" in finding.analysis
    )
    critical_workload = _workload().model_copy(
        update={"pod_template_labels": {"app": "api", "service-tier": "tier-1"}}
    )
    critical = next(
        finding
        for finding in _analyze(critical_workload)
        if "opera com uma única réplica" in finding.analysis
    )

    assert regular.severity == Severity.MEDIUM
    assert critical.severity == Severity.HIGH
    assert "não prova de indisponibilidade atual" in (regular.limitation or "")


def test_pdb_zero_disruptions_and_missing_pdb_are_contextual() -> None:
    pdb = PDBSpec(
        name="api-pdb",
        min_available=1,
        disruptions_allowed=0,
        current_healthy=1,
        desired_healthy=1,
        expected_pods=1,
        source=DataSourceRef(
            file_path="/tmp/api-pdb.yaml",
            resource_kind="PodDisruptionBudget",
            resource_name="api-pdb",
        ),
    )
    blocked = next(
        finding
        for finding in _analyze(_workload().model_copy(update={"pdb": pdb}))
        if "deixa nenhuma ou potencialmente nenhuma" in finding.analysis
    )
    missing = next(
        finding
        for finding in _analyze(_workload())
        if "Nenhum PodDisruptionBudget" in finding.analysis
    )

    assert blocked.severity in (Severity.MEDIUM, Severity.HIGH)
    assert "disruptionsAllowed=0" in (blocked.evidence[0].value or "")
    assert missing.severity == Severity.INFO
    assert missing.limitation


def test_pod_not_ready_is_distinct_from_stuck_container() -> None:
    not_ready = PodPlacement(
        pod_name="api-not-ready",
        workload_name="api",
        namespace="payments",
        phase="Running",
        ready=False,
        source=DataSourceRef(
            file_path="/tmp/api-not-ready.yaml",
            resource_kind="Pod",
            resource_name="api-not-ready",
        ),
    )
    stuck = PodPlacement(
        pod_name="api-stuck",
        workload_name="api",
        namespace="payments",
        phase="Pending",
        ready=False,
        container_statuses=(
            ContainerRuntimeStatus(
                name="api",
                current_state="waiting",
                current_reason="CrashLoopBackOff",
                restart_count=4,
            ),
        ),
        source=DataSourceRef(
            file_path="/tmp/api-stuck.yaml",
            resource_kind="Pod",
            resource_name="api-stuck",
        ),
    )
    workload = _workload().model_copy(
        update={
            "replicas_desired": 2,
            "replicas_current": 2,
            "replicas_ready": 0,
            "replicas_available": 0,
            "placements": (not_ready, stuck),
        }
    )

    findings = _analyze(workload)

    assert any("explicitamente não ready" in f.analysis for f in findings)
    assert any("permanece em waiting" in f.analysis for f in findings)
    not_ready_finding = next(
        finding for finding in findings if "explicitamente não ready" in finding.analysis
    )
    stuck_finding = next(
        finding for finding in findings if "permanece em waiting" in finding.analysis
    )
    assert not_ready_finding.container is None
    assert stuck_finding.container == "api"
