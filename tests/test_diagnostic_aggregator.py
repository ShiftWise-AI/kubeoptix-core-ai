"""Testes do agregador de diagnóstico."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.diagnostic.aggregator import summarize_workloads, summarize_worknodes
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import ContainerSpec, PodPlacement, Workload
from kubeoptix_core_ai.normalize.quantities import parse_cpu_quantity, parse_memory_quantity
from kubeoptix_core_ai.parsers.deployment import parse_deployment
from kubeoptix_core_ai.parsers.node import parse_node

FIXTURES = Path(__file__).parent / "fixtures"


def _workload(
    name: str,
    *,
    replicas: int | None,
    cpu_requests: tuple[str | None, ...],
    memory_requests: tuple[str | None, ...] = (),
    cpu_limits: tuple[str | None, ...] = (),
    memory_limits: tuple[str | None, ...] = (),
) -> Workload:
    source = DataSourceRef(
        file_path=f"/tmp/{name}.yaml",
        resource_kind="Deployment",
        resource_name=name,
        namespace="test-ns",
    )
    containers = tuple(
        ContainerSpec(
            name=f"container-{index}",
            image="example/image",
            cpu_request=(
                parse_cpu_quantity(cpu, source=source, field_path="resources.requests.cpu")
                if cpu is not None else None
            ),
            memory_request=(
                parse_memory_quantity(memory, source=source, field_path="resources.requests.memory")
                if memory is not None else None
            ),
            cpu_limit=(
                parse_cpu_quantity(cpu_limit, source=source, field_path="resources.limits.cpu")
                if cpu_limit is not None else None
            ),
            memory_limit=(
                parse_memory_quantity(memory_limit, source=source, field_path="resources.limits.memory")
                if memory_limit is not None else None
            ),
            source=source,
        )
        for index, (cpu, memory, cpu_limit, memory_limit) in enumerate(
            zip(
                cpu_requests,
                memory_requests or (None,) * len(cpu_requests),
                cpu_limits or (None,) * len(cpu_requests),
                memory_limits or (None,) * len(cpu_requests),
            )
        )
    )
    return Workload(
        namespace="test-ns",
        name=name,
        app_group="test",
        kind="Deployment",
        replicas_desired=replicas,
        containers=containers,
        source=source,
    )


def test_summarize_workloads_backend_fixture() -> None:
    workload = parse_deployment(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app_group="backend-acesso-app",
    )

    summary = summarize_workloads((workload,))

    assert summary.workload_count == 1
    assert summary.container_count == 1
    assert summary.replicas_desired_total == 2
    assert summary.cpu_requests.available is True
    assert summary.cpu_requests.display == "700m"  # 350m x 2 réplicas
    assert summary.cpu_limits.display == "1400m"  # 700m x 2 réplicas
    assert summary.memory_requests.display == "768Mi"  # 384Mi x 2
    assert len(summary.cpu_requests.entries) == 1
    assert summary.cpu_requests.entries[0].value_raw == "350m"


def test_summarize_workloads_distinguishes_missing_partial_zero_and_replicas() -> None:
    missing = _workload("missing", replicas=2, cpu_requests=(None,))
    explicit_zero = _workload("zero", replicas=3, cpu_requests=("0",), memory_requests=("0",))
    partial = _workload(
        "partial", replicas=2, cpu_requests=("100m", None),
        memory_requests=("128Mi", None),
    )
    unknown_replicas = _workload("unknown", replicas=None, cpu_requests=("100m",))

    missing_summary = summarize_workloads((missing,))
    assert missing_summary.cpu_requests.available is True
    assert missing_summary.cpu_requests.total_normalized == 0.0
    assert missing_summary.cpu_requests.note is None

    zero_summary = summarize_workloads((explicit_zero,))
    assert zero_summary.cpu_requests.available is True
    assert zero_summary.cpu_requests.total_normalized == 0.0
    assert zero_summary.memory_requests.available is True
    assert zero_summary.memory_requests.total_normalized == 0.0

    partial_summary = summarize_workloads((partial,))
    assert partial_summary.cpu_requests.available is True
    assert partial_summary.cpu_requests.total_normalized == 200.0
    assert partial_summary.memory_requests.total_normalized == 256 * 1024**2
    assert "valores parcialmente disponíveis" in (partial_summary.cpu_requests.note or "")

    replica_summary = summarize_workloads((unknown_replicas,))
    assert replica_summary.cpu_requests.available is False
    assert replica_summary.cpu_requests.total_normalized is None
    assert "réplicas indisponíveis" in (replica_summary.cpu_requests.note or "")


def test_summarize_workloads_distinguishes_missing_partial_and_zero_limits() -> None:
    missing = _workload(
        "missing",
        replicas=2,
        cpu_requests=("100m",),
        memory_requests=("128Mi",),
    )
    partial = _workload(
        "partial",
        replicas=2,
        cpu_requests=("100m", "100m"),
        memory_requests=("128Mi", "128Mi"),
        cpu_limits=("500m", None),
        memory_limits=("256Mi", None),
    )
    explicit_zero = _workload(
        "zero",
        replicas=3,
        cpu_requests=("100m",),
        memory_requests=("128Mi",),
        cpu_limits=("0",),
        memory_limits=("0",),
    )
    explicit = _workload(
        "explicit",
        replicas=2,
        cpu_requests=("100m",),
        memory_requests=("128Mi",),
        cpu_limits=("500m",),
        memory_limits=("512Mi",),
    )

    missing_summary = summarize_workloads((missing,))
    assert missing_summary.cpu_limits.available is False
    assert missing_summary.cpu_limits.display == "indisponível"
    assert missing_summary.memory_limits.available is False
    assert missing_summary.memory_limits.display == "indisponível"

    partial_summary = summarize_workloads((partial,))
    assert partial_summary.cpu_limits.available is False
    assert partial_summary.cpu_limits.total_normalized is None
    assert "valores parcialmente disponíveis" in (partial_summary.cpu_limits.note or "")
    assert partial_summary.memory_limits.available is False

    zero_summary = summarize_workloads((explicit_zero,))
    assert zero_summary.cpu_limits.available is True
    assert zero_summary.cpu_limits.total_normalized == 0.0
    assert zero_summary.cpu_limits.display == "0m"
    assert zero_summary.memory_limits.available is True
    assert zero_summary.memory_limits.total_normalized == 0.0
    assert zero_summary.memory_limits.display == "0Mi"

    explicit_summary = summarize_workloads((explicit,))
    assert explicit_summary.cpu_limits.available is True
    assert explicit_summary.cpu_limits.total_normalized == 1000.0
    assert explicit_summary.cpu_limits.display == "1000m"
    assert explicit_summary.memory_limits.available is True
    assert explicit_summary.memory_limits.total_normalized == 1024**2 * 1024
    assert explicit_summary.memory_limits.display == "1024Mi"


def test_active_totals_exclude_only_finished_jobs_and_cronjob_templates() -> None:
    active = _workload(
        "running", replicas=1, cpu_requests=("50m",), cpu_limits=("150m",),
        memory_requests=("10Mi",), memory_limits=("20Mi",),
    ).model_copy(update={"kind": "Job"})
    done = active.model_copy(update={"name": "done", "job_completed": True})
    pod = PodPlacement(
        pod_name="finished-pod", workload_name="finished", namespace=active.namespace,
        phase="Succeeded", source=active.source,
    )
    finished = active.model_copy(update={"name": "finished", "placements": (pod,)})
    cron = active.model_copy(update={"kind": "CronJob", "name": "scheduled", "replicas_desired": None})

    summary = summarize_workloads((active, done, finished, cron))
    for total, expected in (
        (summary.cpu_requests, "50m"), (summary.memory_requests, "10Mi"),
        (summary.cpu_limits, "150m"), (summary.memory_limits, "20Mi"),
    ):
        assert total.available and total.display == expected
        assert total.note is not None and "`done`, `finished`, `scheduled`" in total.note
        assert [entry.workload for entry in total.entries] == ["running"]
    assert summarize_workloads((cron, done)).cpu_requests.total_normalized == 0


def test_summarize_worknodes_single_node() -> None:
    node = parse_node(FIXTURES / "node_osc3dv0117.yaml")
    summary = summarize_worknodes((node,))

    assert summary.worknode_count == 1
    assert summary.cpu_capacity.available is True
    assert summary.cpu_capacity.display == "8000m"
    assert summary.cpu_allocatable.display == "7500m"
    assert summary.memory_allocatable.available is True
    assert summary.memory_allocatable.entries[0].value_raw == "31715432Ki"
