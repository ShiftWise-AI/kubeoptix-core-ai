"""Extração de datasets numéricos a partir do assessment."""

from __future__ import annotations

from kubeoptix_core_ai.analysis.helpers import (
    derive_scheduling_pool_selector,
    format_cpu_millicores,
    format_memory_bytes,
    matching_nodes,
    pool_cpu_allocatable_millicores,
    pool_memory_allocatable_bytes,
)
from kubeoptix_core_ai.report.pipeline import AssessmentBundle
from kubeoptix_core_ai.visualization.models import ChartDataset, ChartPoint, ChartSeries
from kubeoptix_core_ai.visualization.provenance import calculated, from_field_ref
from kubeoptix_core_ai.models.workload import Workload


def _workload_cpu_request_m(workload: Workload) -> float | None:
    if workload.total_cpu_request_per_pod_millicores is None:
        return None
    return workload.total_cpu_request_per_pod_millicores


def _workload_cpu_limit_m(workload: Workload) -> float | None:
    if not workload.containers:
        return None
    total = 0.0
    for container in workload.containers:
        if container.cpu_limit is None:
            return None
        total += container.cpu_limit.normalized_value
    return total


def _workload_mem_request_bytes(workload: Workload) -> float | None:
    return workload.total_memory_request_per_pod_bytes


def _workload_mem_limit_bytes(workload: Workload) -> float | None:
    if not workload.containers:
        return None
    total = 0.0
    for container in workload.containers:
        if container.memory_limit is None:
            return None
        total += container.memory_limit.normalized_value
    return total


def _cpu_provenance(workload: Workload, attr: str) -> tuple:
    refs = []
    for container in workload.containers:
        qty = getattr(container, attr)
        if qty is not None:
            refs.append(from_field_ref(qty.source))
    return tuple(refs)


def _mem_provenance(workload: Workload, attr: str) -> tuple:
    return _cpu_provenance(workload, attr)


def _known_continuous_requests(
    workloads: tuple[Workload, ...],
    attr: str,
) -> tuple[float | None, bool]:
    total = 0.0
    known_workloads = 0
    partial = False
    for workload in workloads:
        if workload.kind in {"Job", "CronJob"}:
            partial = True
            continue
        if workload.replicas_desired is None or not workload.containers:
            partial = True
            continue
        quantities = tuple(
            quantity
            for container in workload.containers
            if (quantity := getattr(container, attr)) is not None
        )
        if len(quantities) != len(workload.containers):
            partial = True
        if not quantities:
            continue
        per_pod = sum(quantity.normalized_value for quantity in quantities)
        total += per_pod * workload.replicas_desired
        known_workloads += 1
    return (total if known_workloads else None), partial


def build_cpu_request_chart(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    points: list[ChartPoint] = []
    labels: list[str] = []
    for wl in workloads:
        value = _workload_cpu_request_m(wl)
        if value is None:
            continue
        labels.append(wl.name)
        points.append(
            ChartPoint(
                label=wl.name,
                value=value,
                unit="m",
                provenance=_cpu_provenance(wl, "cpu_request"),
            )
        )
    if not points:
        return None
    return ChartDataset(
        title="CPU request por workload (por pod)",
        question="Quanto de CPU cada workload reserva por pod?",
        x_labels=tuple(labels),
        y_axis_label="CPU (millicores)",
        x_axis_label="Workload",
        series=(
            ChartSeries(
                name="CPU request",
                points=tuple(points),
                series_type="bar",
            ),
        ),
    )


def build_cpu_limit_chart(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    points: list[ChartPoint] = []
    labels: list[str] = []
    for wl in workloads:
        value = _workload_cpu_limit_m(wl)
        if value is None:
            continue
        labels.append(wl.name)
        points.append(
            ChartPoint(
                label=wl.name,
                value=value,
                unit="m",
                provenance=_cpu_provenance(wl, "cpu_limit"),
            )
        )
    if not points:
        return None
    return ChartDataset(
        title="CPU limit por workload (por pod)",
        question="Qual o teto de CPU configurado por pod em cada workload?",
        x_labels=tuple(labels),
        y_axis_label="CPU (millicores)",
        x_axis_label="Workload",
        series=(
            ChartSeries(
                name="CPU limit",
                points=tuple(points),
                series_type="bar",
            ),
        ),
    )


def build_memory_request_chart(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    points: list[ChartPoint] = []
    labels: list[str] = []
    for wl in workloads:
        value = _workload_mem_request_bytes(wl)
        if value is None:
            continue
        labels.append(wl.name)
        points.append(
            ChartPoint(
                label=wl.name,
                value=value / (1024**2),
                unit="Mi",
                provenance=_mem_provenance(wl, "memory_request"),
            )
        )
    if not points:
        return None
    return ChartDataset(
        title="Memória request por workload (por pod)",
        question="Quanto de memória cada workload reserva por pod?",
        x_labels=tuple(labels),
        y_axis_label="Memória (MiB)",
        x_axis_label="Workload",
        series=(
            ChartSeries(
                name="Mem request",
                points=tuple(points),
                series_type="bar",
            ),
        ),
    )


def build_memory_limit_chart(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    points: list[ChartPoint] = []
    labels: list[str] = []
    for wl in workloads:
        value = _workload_mem_limit_bytes(wl)
        if value is None:
            continue
        labels.append(wl.name)
        points.append(
            ChartPoint(
                label=wl.name,
                value=value / (1024**2),
                unit="Mi",
                provenance=_mem_provenance(wl, "memory_limit"),
            )
        )
    if not points:
        return None
    return ChartDataset(
        title="Memória limit por workload (por pod)",
        question="Qual o teto de memória configurado por pod em cada workload?",
        x_labels=tuple(labels),
        y_axis_label="Memória (MiB)",
        x_axis_label="Workload",
        series=(
            ChartSeries(
                name="Mem limit",
                points=tuple(points),
                series_type="bar",
            ),
        ),
    )


def build_cpu_request_limit_chart(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    request_points: list[ChartPoint] = []
    limit_points: list[ChartPoint] = []
    labels: list[str] = []
    for wl in workloads:
        req = _workload_cpu_request_m(wl)
        lim = _workload_cpu_limit_m(wl)
        if req is None and lim is None:
            continue
        labels.append(wl.name)
        if req is not None:
            request_points.append(
                ChartPoint(
                    label=wl.name,
                    value=req,
                    unit="m",
                    provenance=_cpu_provenance(wl, "cpu_request"),
                )
            )
        if lim is not None:
            limit_points.append(
                ChartPoint(
                    label=wl.name,
                    value=lim,
                    unit="m",
                    provenance=_cpu_provenance(wl, "cpu_limit"),
                )
            )
    if not labels:
        return None
    return ChartDataset(
        title="CPU request × limit por workload (por pod)",
        question="Como request e limit de CPU se comparam em cada workload?",
        x_labels=tuple(labels),
        y_axis_label="CPU (millicores)",
        x_axis_label="Workload",
        series=(
            ChartSeries(name="Request", points=tuple(request_points), series_type="bar"),
            ChartSeries(name="Limit", points=tuple(limit_points), series_type="bar"),
        ),
    )


def build_memory_request_limit_chart(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    request_points: list[ChartPoint] = []
    limit_points: list[ChartPoint] = []
    labels: list[str] = []
    for wl in workloads:
        req = _workload_mem_request_bytes(wl)
        lim = _workload_mem_limit_bytes(wl)
        if req is None and lim is None:
            continue
        labels.append(wl.name)
        if req is not None:
            request_points.append(
                ChartPoint(
                    label=wl.name,
                    value=req / (1024**2),
                    unit="Mi",
                    provenance=_mem_provenance(wl, "memory_request"),
                )
            )
        if lim is not None:
            limit_points.append(
                ChartPoint(
                    label=wl.name,
                    value=lim / (1024**2),
                    unit="Mi",
                    provenance=_mem_provenance(wl, "memory_limit"),
                )
            )
    if not labels:
        return None
    return ChartDataset(
        title="Memória request × limit por workload (por pod)",
        question="Como request e limit de memória se comparam em cada workload?",
        x_labels=tuple(labels),
        y_axis_label="Memória (MiB)",
        x_axis_label="Workload",
        series=(
            ChartSeries(name="Request", points=tuple(request_points), series_type="bar"),
            ChartSeries(name="Limit", points=tuple(limit_points), series_type="bar"),
        ),
    )


def build_namespace_requests_vs_allocatable(bundle: AssessmentBundle) -> ChartDataset | None:
    workloads = bundle.context.workloads
    nodes = bundle.context.nodes
    wl_diag = bundle.diagnostic.workloads

    selector = derive_scheduling_pool_selector(tuple(w for w in workloads if w.in_active_reservation_scope))
    pool_nodes = matching_nodes(nodes, selector)
    unmatched_pool = bool(nodes) and not any(
        node.cpu_allocatable is not None or node.memory_allocatable is not None
        for node in pool_nodes
    )
    if unmatched_pool:
        pool_nodes = nodes
    cpu_nodes = tuple(node for node in pool_nodes if node.cpu_allocatable is not None)
    mem_nodes = tuple(node for node in pool_nodes if node.memory_allocatable is not None)
    pool_cpu = pool_cpu_allocatable_millicores(cpu_nodes)
    pool_mem = pool_memory_allocatable_bytes(mem_nodes)

    cpu_req = wl_diag.cpu_requests.total_normalized
    mem_req = wl_diag.memory_requests.total_normalized
    partial_requests = False
    if cpu_req is None:
        cpu_req, cpu_partial = _known_continuous_requests(workloads, "cpu_request")
        partial_requests |= cpu_partial and cpu_req is not None
    if mem_req is None:
        mem_req, memory_partial = _known_continuous_requests(workloads, "memory_request")
        partial_requests |= memory_partial and mem_req is not None

    labels: list[str] = []
    request_vals: list[float | None] = []
    capacity_vals: list[float] = []
    provenance: list = []

    if pool_cpu is not None:
        labels.append("CPU")
        request_vals.append(cpu_req)
        capacity_vals.append(pool_cpu)
        provenance.append(
            calculated(
                f"CPU request namespace: {wl_diag.cpu_requests.display if cpu_req is not None else 'indisponível'}; "
                f"allocatable pool: {format_cpu_millicores(pool_cpu)}",
            )
        )

    if pool_mem is not None:
        labels.append("Memória")
        request_vals.append(mem_req / (1024**2) if mem_req is not None else None)
        capacity_vals.append(pool_mem / (1024**2))
        provenance.append(
            calculated(
                f"Mem request namespace: {wl_diag.memory_requests.display if mem_req is not None else 'indisponível'}; "
                f"allocatable pool: {format_memory_bytes(pool_mem)}",
            )
        )

    if not labels:
        return None

    request_points = tuple(
        ChartPoint(label=label, value=val, unit="m" if label == "CPU" else "Mi", provenance=(prov,))
        for label, val, prov in zip(labels, request_vals, provenance)
        if val is not None
    )
    capacity_points = tuple(
        ChartPoint(label=label, value=val, unit="m" if label == "CPU" else "Mi", provenance=(prov,))
        for label, val, prov in zip(labels, capacity_vals, provenance)
    )

    y_label = "CPU (m) / Memória (MiB)"
    notes = []
    if partial_requests:
        notes.append(
            "Soma parcial de requests dos workloads contínuos ativos com réplicas conhecidas; "
            "Jobs e CronJobs sem réplicas fixas foram excluídos."
        )
    if unmatched_pool:
        notes.append("Pool compatível não identificado; capacidade dos nós coletados.")
    elif (
        (pool_cpu is not None and len(cpu_nodes) != len(pool_nodes))
        or (pool_mem is not None and len(mem_nodes) != len(pool_nodes))
    ):
        notes.append("Capacidade parcial: allocatable ausente em alguns nós.")

    return ChartDataset(
        title="Requests do namespace × capacidade allocatable do pool",
        question="Os requests agregados do namespace cabem no pool de scheduling relevante?",
        x_labels=tuple(labels),
        y_axis_label=y_label,
        x_axis_label="Recurso",
        series=(
            ChartSeries(name="Request namespace", points=request_points, series_type="bar"),
            ChartSeries(name="Allocatable pool", points=capacity_points, series_type="bar"),
        ),
        note=" ".join(notes) or None,
    )
