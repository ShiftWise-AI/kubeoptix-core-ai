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
            if finding.id.startswith(("RES-SECRET-", "RES-RBAC-")):
                rule_template = re.sub(r"-\d{3}$", "", finding.id)
                key = (
                    finding.category, rule_template, finding_subtype(finding),
                    finding.severity,
                )
            else:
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
    return grouped_finding_analysis_locale(findings, "pt-BR")


def finding_subtype(finding: Finding) -> str:
    rule = (finding.rule_id or "").upper()
    text = " ".join(
        [finding.analysis]
        + [item.description for item in finding.evidence]
        + [item.value or "" for item in finding.evidence]
    ).upper()
    if "NETPOL-INGRESS" in rule or "INGRESS" in text:
        return "NETPOL_INGRESS"
    if "NETPOL-EGRESS" in rule or "EGRESS" in text:
        return "NETPOL_EGRESS"
    if "REPLICA-SINGLE" in rule:
        return "REPLICA_SINGLE"
    if "REPLICA-PDB-BLOCKED" in rule:
        return "PDB_BLOCKED"
    if "REPLICA-PDB-MISSING" in rule:
        return "PDB_MISSING"
    if finding.category == "QOS" and "BESTEFFORT" in text:
        return "QOS_BESTEFFORT"
    if finding.category == "PROBE":
        if "READINESSPROBE" in text:
            return "READINESS_MISSING"
        if "LIVENESSPROBE" in text:
            return "LIVENESS_MISSING"
        if "STARTUPPROBE" in text:
            return "STARTUP_MISSING"
    if finding.category == "SECRET":
        return "SECRET_REFERENCE"
    if finding.category == "RBAC":
        return "RBAC_PERMISSION"
    return "GENERIC"


def grouped_finding_analysis_locale(findings: Sequence[Finding], locale: str) -> str:
    primary = findings[0]
    if len(findings) == 1:
        return semantic_finding_template(primary, locale)
    if primary.category == "EVENT" and (reason := _reason(primary)):
        return f"Os recursos listados registraram eventos Warning com reason `{reason}`."
    if primary.category == "MLSIM":
        return "Os pares de workloads listados apresentam perfis de features estruturadas similares."
    if primary.category == "PROBE":
        analysis = semantic_finding_template(primary, locale)
        if len(findings) > 1:
            suffix = (
                "occurrences" if locale.startswith("en")
                else "ocurrencias" if locale.startswith("es")
                else "occorrenze" if locale.startswith("it")
                else "ocorrências"
            )
            analysis = f"{analysis.rstrip('.')} ({len(findings)} {suffix})"
        return analysis
    return semantic_finding_template(primary, locale)


def semantic_finding_template(finding: Finding, locale: str) -> str:
    subtype = finding_subtype(finding)
    templates: dict[str, dict[str, str]] = {
        "NETPOL_INGRESS": {
            "pt-BR": "Os workloads não possuem uma NetworkPolicy de Ingress que cubra seu tráfego permitido.",
            "en-US": "The workloads do not have an Ingress NetworkPolicy covering their allowed traffic.",
            "es-ES": "Los workloads no tienen una NetworkPolicy de Ingress que cubra su tráfico permitido.",
            "it-IT": "I workload non hanno una NetworkPolicy Ingress che copra il traffico consentito.",
        },
        "NETPOL_EGRESS": {
            "pt-BR": "Os workloads não possuem uma NetworkPolicy de Egress que cubra suas conexões de saída.",
            "en-US": "The workloads do not have an Egress NetworkPolicy covering their outbound connections.",
            "es-ES": "Los workloads no tienen una NetworkPolicy de Egress que cubra sus conexiones salientes.",
            "it-IT": "I workload non hanno una NetworkPolicy Egress che copra le connessioni in uscita.",
        },
        "REPLICA_SINGLE": {
            "pt-BR": "O workload opera com uma única réplica, sem redundância durante indisponibilidade ou rollout.",
            "en-US": "The workload runs with a single replica, with no redundancy during outages or rollouts.",
            "es-ES": "El workload opera con una sola réplica y sin redundancia durante interrupciones o despliegues.",
            "it-IT": "Il workload opera con una sola replica, senza ridondanza durante indisponibilità o rollout.",
        },
        "PDB_BLOCKED": {
            "pt-BR": "O PodDisruptionBudget permite zero disruptions (`disruptionsAllowed=0`), bloqueando evictions voluntárias.",
            "en-US": "The PodDisruptionBudget allows zero disruptions (`disruptionsAllowed=0`), blocking voluntary evictions.",
            "es-ES": "El PodDisruptionBudget permite cero disruptions (`disruptionsAllowed=0`) y bloquea evictions voluntarias.",
            "it-IT": "Il PodDisruptionBudget consente zero disruptions (`disruptionsAllowed=0`) e blocca le eviction volontarie.",
        },
        "PDB_MISSING": {
            "pt-BR": "Não existe um PodDisruptionBudget que proteja as réplicas durante evictions voluntárias.",
            "en-US": "There is no PodDisruptionBudget protecting replicas during voluntary evictions.",
            "es-ES": "No existe un PodDisruptionBudget que proteja las réplicas durante evictions voluntarias.",
            "it-IT": "Non esiste un PodDisruptionBudget che protegga le repliche durante eviction volontarie.",
        },
        "QOS_BESTEFFORT": {
            "pt-BR": "O workload usa a classe QoS BestEffort, pois não define requests e limits de recursos.",
            "en-US": "The workload uses the BestEffort QoS class because it defines no resource requests or limits.",
            "es-ES": "El workload usa la clase QoS BestEffort porque no define requests ni limits de recursos.",
            "it-IT": "Il workload usa la classe QoS BestEffort perché non definisce request o limit delle risorse.",
        },
        "READINESS_MISSING": {
            "pt-BR": "Containers sem `readinessProbe` configurada.",
            "en-US": "Containers without `readinessProbe` configured.",
            "es-ES": "Contenedores sin `readinessProbe` configurada.",
            "it-IT": "Container senza `readinessProbe` configurata.",
        },
        "LIVENESS_MISSING": {
            "pt-BR": "Containers sem `livenessProbe` configurada.",
            "en-US": "Containers without `livenessProbe` configured.",
            "es-ES": "Contenedores sin `livenessProbe` configurada.",
            "it-IT": "Container senza `livenessProbe` configurata.",
        },
        "STARTUP_MISSING": {
            "pt-BR": "Containers sem startupProbe configurada.",
            "en-US": "Containers without a startupProbe configured.",
            "es-ES": "Contenedores sin startupProbe configurada.",
            "it-IT": "Container senza startupProbe configurata.",
        },
        "SECRET_REFERENCE": {
            "pt-BR": "Há uma exposição ou uso inseguro de Secret associado ao recurso.",
            "en-US": "The resource has an unsafe Secret exposure or usage.",
            "es-ES": "El recurso tiene una exposición o uso inseguro de un Secret.",
            "it-IT": "La risorsa presenta un'esposizione o un uso non sicuro di un Secret.",
        },
        "RBAC_PERMISSION": {
            "pt-BR": "A configuração RBAC concede acesso equivalente a recursos sensíveis.",
            "en-US": "The RBAC configuration grants equivalent access to sensitive resources.",
            "es-ES": "La configuración RBAC concede acceso equivalente a recursos sensibles.",
            "it-IT": "La configurazione RBAC concede accesso equivalente a risorse sensibili.",
        },
    }
    if subtype in templates:
        return templates[subtype].get(locale, templates[subtype]["pt-BR"])
    return finding.analysis


def compact_finding_ids(findings: Sequence[Finding], locale: str) -> str:
    ids = [item.id if isinstance(item, Finding) else str(item) for item in findings]
    if not ids:
        return ""
    if len(ids) == 1:
        return ids[0]
    prefix = re.sub(r"-\d{3}$", "", ids[0])
    suffixes = [
        re.search(r"-(\d{3})$", item).group(1)
        if re.search(r"-(\d{3})$", item) else item
        for item in ids
    ]
    occurrences = "occurrences" if locale.startswith("en") else "ocurrencias" if locale.startswith("es") else "occorrenze" if locale.startswith("it") else "ocorrências"
    if all(re.search(r"-\d{3}$", item) for item in ids) and len({re.sub(r"-\d{3}$", "", item) for item in ids}) == 1:
        return f"{prefix}-{suffixes[0]}, " + ", ".join(suffixes[1:]) + f" — {len(ids)} {occurrences}"
    return ", ".join(f"`{item}`" for item in ids) + f" — {len(ids)} {occurrences}"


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
