"""Maturity scores shared by the report prose and workload scorecard."""

from __future__ import annotations

from typing import Any

from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.workload import Workload
from kubeoptix_core_ai.report.pipeline import AssessmentBundle


def _finding_status(
    workload: Workload,
    findings: tuple[Any, ...],
    categories: tuple[str, ...],
) -> str | None:
    matching = [
        finding for finding in findings
        if finding.workload == workload.name and finding.category in categories
    ]
    if not matching:
        return None
    if any(finding.severity in (Severity.CRITICAL, Severity.HIGH) for finding in matching):
        return "Ausente"
    return "Parcial"


def _labels_match(labels: dict[str, str], match_labels: dict[str, str]) -> bool:
    return bool(match_labels) and all(labels.get(key) == value for key, value in match_labels.items())


def workload_maturity_statuses(
    workload: Workload,
    findings: tuple[Any, ...],
    bundle: AssessmentBundle | None,
) -> tuple[str, ...]:
    if workload.is_job_completed:
        return ("N/A",) * 6

    batch = workload.kind in {"Job", "CronJob"}
    qos_status = _finding_status(workload, findings, ("QOS", "RES"))
    qos = (workload.qos_class or "").lower()
    if qos_status is None:
        if qos == "guaranteed":
            qos_status = "OK"
        elif qos in ("burstable", "besteffort"):
            qos_status = "Parcial" if qos == "burstable" else "Ausente"
        else:
            qos_status = "Parcial"

    readiness_status = "N/A" if batch else _finding_status(workload, findings, ("PROBE",))
    if readiness_status is None:
        containers = workload.containers
        if containers:
            configured = sum(container.readiness_probe is not None for container in containers)
            readiness_status = "OK" if configured == len(containers) else (
                "Parcial" if configured else "Ausente"
            )
        else:
            readiness_status = "Ausente"

    liveness_status = _finding_status(workload, findings, ("PROBE",))
    if liveness_status is None:
        containers = workload.containers
        if containers:
            configured = sum(container.liveness_probe is not None for container in containers)
            liveness_status = "OK" if configured == len(containers) else (
                "Parcial" if configured else "Ausente"
            )
        else:
            liveness_status = "Ausente"

    netpol_status = _finding_status(workload, findings, ("NETPOL",))
    if netpol_status is None:
        network_policies = bundle.context.bundle.network_policies if bundle is not None else ()
        matching_policies = [
            policy for policy in network_policies
            if not policy.pod_selector.match_labels
            or _labels_match(workload.pod_template_labels, policy.pod_selector.match_labels)
        ]
        netpol_status = "OK" if matching_policies else "Ausente"

    security_status = _finding_status(workload, findings, ("SCC", "SECURITY"))
    if security_status is None:
        containers = workload.containers
        if containers:
            configured = sum(
                container.security_context is not None
                or workload.pod_security_context is not None
                for container in containers
            )
            security_status = "OK" if configured == len(containers) else (
                "Parcial" if configured else "Ausente"
            )
        elif workload.pod_security_context is not None:
            security_status = "OK"
        else:
            security_status = "Ausente"

    anti_affinity_status = "N/A" if batch else _finding_status(workload, findings, ("SCHED", "WNODE"))
    if anti_affinity_status is None:
        anti_affinity_status = (
            "OK" if isinstance(workload.affinity, dict)
            and isinstance(workload.affinity.get("podAntiAffinity"), dict)
            else "Ausente"
        )

    return (
        qos_status,
        readiness_status,
        liveness_status,
        netpol_status,
        security_status,
        anti_affinity_status,
    )


def maturity_score(statuses: tuple[str, ...]) -> int | None:
    weights = {"OK": 1.0, "Parcial": 0.5, "Ausente": 0.0}
    points = [weights[status] for status in statuses if status != "N/A"]
    return round(sum(points) * 100 / len(points)) if points else None


def workload_maturity_scores(bundle: AssessmentBundle) -> tuple[tuple[str, int], ...]:
    findings = bundle.analysis.findings
    return tuple(
        (workload.name, score)
        for workload in bundle.context.workloads
        if (score := maturity_score(workload_maturity_statuses(workload, findings, bundle))) is not None
    )
