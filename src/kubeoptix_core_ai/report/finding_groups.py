"""Agrupamento conservador de findings equivalentes no relatório."""

from __future__ import annotations

import re
from collections.abc import Sequence

from kubeoptix_core_ai.models.finding import Finding, Severity

_NUMBER_RE = re.compile(r"`[^`]+`|(?<![\w-])\d+(?:[.,]\d+)?(?![\w-])")
_QUOTED_RE = re.compile(r"`([^`]+)`")
_REASON_RE = re.compile(r"(?:^|, )reason=([\w-]+)(?:,|$)")
_INVOLVED_RE = re.compile(r"(?:^|, )involved=([\w.-]+/[\w.-]+)(?:,|$)")
_MISSING_PROBE_RE = re.compile(r"O container `[^`]+` não define (readinessProbe|livenessProbe|startupProbe)\.")
_EVIDENCE_SOURCE_KINDS = {"Event", "PodLog", "PodMetrics", "MetricSeries"}


def _evidence_match(finding: Finding, pattern: re.Pattern[str]) -> str | None:
    for item in finding.evidence:
        if item.value and (match := pattern.search(item.value)):
            return match[1]
    return None


def _reason(finding: Finding) -> str | None:
    return _evidence_match(finding, _REASON_RE)


def _involved_resource(finding: Finding) -> str | None:
    return _evidence_match(finding, _INVOLVED_RE) if finding.category in {"EVENT", "PROBE"} else None


def _analysis_template(finding: Finding) -> str:
    resources = {finding.workload, finding.container, _involved_resource(finding)}
    for source in finding.sources:
        resources.update((source.resource_name, f"{source.resource_kind}/{source.resource_name}"))
    if finding.category == "MLSIM":
        for item in finding.evidence:
            if item.description == "Par de workloads" and item.value:
                resources.update(item.value.split(" ↔ "))

    return _QUOTED_RE.sub(
        lambda match: "`<recurso>`" if match[1] in resources else match[0],
        finding.analysis,
    )


def group_identical_res_findings(findings: Sequence[Finding]) -> list[tuple[Finding, ...]]:
    """Agrupa RES/ML equivalentes, sem misturar subtipos ou níveis de evidência."""
    groups: dict[tuple[object, ...], list[Finding]] = {}
    for finding in findings:
        reason = _reason(finding)
        key = (finding.id,)
        if finding.id.startswith(("RES-", "ML-")) and (finding.category != "EVENT" or reason):
            template = _NUMBER_RE.sub(
                lambda match: match[0] if match[0].startswith("`") else "<n>",
                _analysis_template(finding),
            )
            key = (
                finding.category, finding.rule_id, template, reason,
                finding.severity, finding.confidence, finding.evidence_status,
                tuple(item.description for item in finding.evidence),
                finding.impact, finding.recommendation, finding.limitation,
            )
        groups.setdefault(key, []).append(finding)
    return [tuple(sorted(members, key=lambda item: item.id)) for members in groups.values()]


def finding_resources(
    finding: Finding, workload_kinds: dict[str, str],
) -> tuple[str, ...]:
    if involved := _involved_resource(finding):
        return (f"`{involved}`",)
    sources = tuple(source for source in finding.sources if source.resource_kind not in _EVIDENCE_SOURCE_KINDS)
    if finding.workload:
        kind = next(
            (source.resource_kind for source in sources if source.resource_name == finding.workload),
            workload_kinds.get(finding.workload),
        )
        name = f"{kind}/{finding.workload}" if kind else finding.workload
        if finding.container:
            return (f"`{name}` (container: `{finding.container}`)",)
        if kind:
            return (f"`{name}`",)
    return tuple(f"`{source.resource_kind}/{source.resource_name}`" for source in sources)


def grouped_finding_analysis(findings: Sequence[Finding]) -> str:
    primary = findings[0]
    if len(findings) == 1:
        return primary.analysis
    if primary.category == "EVENT" and (reason := _reason(primary)):
        return f"Os recursos listados registraram eventos Warning com reason `{reason}`."
    if primary.category == "PROBE" and (match := _MISSING_PROBE_RE.fullmatch(primary.analysis)):
        return f"Containers sem `{match[1]}` configurada"
    if primary.category == "MLSIM":
        return "Os pares de workloads listados apresentam perfis de features estruturadas similares."
    if all(item.analysis == primary.analysis for item in findings) and (
        _analysis_template(primary) == primary.analysis
    ):
        summary = primary.analysis
    else:
        summary = "; ".join(dict.fromkeys(item.description for item in primary.evidence))
        if reason := _reason(primary):
            summary += f" (`{reason}`)"
    return f"Constatação comum aos recursos listados: {summary}" if summary else (
        "Os recursos listados compartilham a mesma constatação; consulte as evidências individuais."
    )


def finding_section_ids(findings: Sequence[Finding]) -> dict[str, str]:
    """Mapeia cada finding ao ID da seção Markdown correspondente."""
    return {
        finding.id: group[0].id
        for group in group_identical_res_findings(findings)
        for finding in group
    }


def severity_sort_key(findings: Sequence[Finding]) -> tuple[int, str]:
    order = {
        Severity.CRITICAL: 0,
        Severity.HIGH: 1,
        Severity.MEDIUM: 2,
        Severity.LOW: 3,
        Severity.INFO: 4,
    }
    primary = findings[0]
    return order[primary.severity], primary.id
