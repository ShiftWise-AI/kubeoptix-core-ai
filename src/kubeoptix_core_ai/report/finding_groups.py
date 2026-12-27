"""Agrupamento conservador de findings equivalentes no relatório."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from kubeoptix_core_ai.models.finding import Finding, Severity
from kubeoptix_core_ai.report.i18n import certificate_message, format_locale_number, pluralize, translate_report

_NUMBER_RE = re.compile(r"`[^`]+`|(?<![\w-])\d+(?:[.,]\d+)?(?![\w-])")
_QUOTED_RE = re.compile(r"`([^`]+)`")
_REASON_RE = re.compile(r"(?:^|, )reason=([\w-]+)(?:,|$)")
_INVOLVED_RE = re.compile(r"(?:^|, )involved=([\w.-]+/[\w.-]+)(?:,|$)")
_MISSING_PROBE_RE = re.compile(r"O container `[^`]+` não define (readinessProbe|livenessProbe|startupProbe)\.")
_EVIDENCE_SOURCE_KINDS = {"Event", "PodLog", "PodMetrics", "MetricSeries"}
_CERT_CLASSIFICATION = re.compile(
    r"Digital certificate `[^`]+` was classified as ([A-Z_]+) risk, with quantum resistance ([A-Z_]+)\."
)
_CERT_LABELS = {
    "CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Medium", "LOW": "Low", "UNKNOWN": "Unknown",
    "QUANTUM_SAFE": "Quantum safe", "QUANTUM_HYBRID": "Hybrid", "QUANTUM_VULNERABLE": "Quantum vulnerable",
    "QUANTUM_LEGACY": "Legacy", "QUANTUM_UNKNOWN": "Unknown",
}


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


def report_rule_group(finding: Finding) -> tuple[object, ...]:
    if finding.category not in {"CERT", "NETPOL"} or not finding.rule_id:
        return ()
    return (
        finding.category, finding.namespace, finding.rule_id, finding.severity,
        finding.confidence, finding.evidence_status,
    )


def group_identical_res_findings(findings: Sequence[Finding]) -> list[tuple[Finding, ...]]:
    """Agrupa RES/ML equivalentes, sem misturar subtipos ou níveis de evidência."""
    groups: dict[tuple[object, ...], list[Finding]] = {}
    for finding in findings:
        reason = _reason(finding)
        key = (finding.id,)
        if rule_group := report_rule_group(finding):
            key = rule_group
        elif finding.id.startswith(("RES-", "ML-")) and (finding.category != "EVENT" or reason):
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
    if finding.affected_resources:
        return tuple(f"`{resource}`" for resource in dict.fromkeys(finding.affected_resources))
    if involved := _involved_resource(finding):
        return (f"`{involved}`",)
    sources = tuple(source for source in finding.sources if source.resource_kind not in _EVIDENCE_SOURCE_KINDS)
    if finding.category == "CERT" and sources:
        return tuple(dict.fromkeys(f"`{src.resource_kind}/{src.resource_name}`" for src in sources))
    if finding.category == "NETPOL" and finding.workload:
        kind = workload_kinds.get(finding.workload) or next((
            src.resource_kind for src in sources
            if src.resource_name == finding.workload and src.resource_kind != "NetworkPolicy"
        ), None)
        workload = f"{kind}/{finding.workload}" if kind else finding.workload
        policies = (
            f"`NetworkPolicy/{src.resource_name}`" for src in sources
            if src.resource_kind == "NetworkPolicy" and "UNCOVERED" not in (finding.rule_id or "")
        )
        return tuple(dict.fromkeys((f"`{workload}`", *policies)))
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
    if "BROAD-ALLOW" in rule or (
        finding.category == "NETPOL"
        and any(marker in text for marker in ("PEERS=*", "IPBLOCK ABERTO", "FAIXA AMPLA", "BROAD"))
    ):
        if "NETPOL-EGRESS" in rule or "EGRESS" in text:
            return "NETPOL_EGRESS_PERMISSIVE"
        return "NETPOL_INGRESS_PERMISSIVE"
    if "-UNCOVERED-" in rule or "UNCOVERED" in rule or "NETPOL-COLLECTION" in rule:
        if "NETPOL-EGRESS" in rule or "EGRESS" in text:
            return "NETPOL_EGRESS_MISSING"
        return "NETPOL_INGRESS_MISSING"
    if "-COVERED-" in rule or "COVERED" in rule or "-DEFAULT-DENY-" in rule or "DEFAULT-DENY" in rule:
        if "NETPOL-EGRESS" in rule or "EGRESS" in text:
            return "NETPOL_EGRESS_COVERED"
        return "NETPOL_INGRESS_COVERED"
    if "NETPOL-INGRESS" in rule:
        return "NETPOL_INGRESS"
    if "NETPOL-EGRESS" in rule:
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
        if "-CONFIGURATION" in rule:
            return "PROBE_INVALID_CONFIG"
        if "-EVENT" in rule or "FALHA DE PROBE" in text:
            return "PROBE_RUNTIME_FAILURE"
        if "PROBE-READINESS-MISSING" in rule or "READINESSPROBE" in text:
            return "READINESS_MISSING"
        if "PROBE-LIVENESS-MISSING" in rule or "LIVENESSPROBE" in text:
            return "LIVENESS_MISSING"
        if "PROBE-STARTUP-MISSING" in rule or "STARTUPPROBE" in text:
            return "STARTUP_MISSING"
    if finding.category == "SECRET":
        unresolved_markers = (
            "NÃO FOI CONFIRMADA",
            "NÃO FOI ENCONTRADO",
            "NÃO FORAM COLETADOS",
            "NÃO FOI COLETADO",
            "NÃO COLETADO",
            "NÃO DISPONÍVEL",
            "NÃO TEMOS",
            "AUSENTE",
            "MISSING",
            "UNRESOLVED",
        )
        if any(marker in text for marker in unresolved_markers):
            return "SECRET_UNRESOLVED_REFERENCE"
        return "SECRET_REFERENCE"
    if finding.category == "RBAC":
        if any(marker in rule for marker in ("UNRESOLVED", "COLLECTION")):
            return "RBAC_UNRESOLVED_REFERENCE"
        return "RBAC_PERMISSION"
    return "GENERIC"


def grouped_finding_analysis_locale(findings: Sequence[Finding], locale: str) -> str:
    primary = findings[0]
    if report_rule_group(primary):
        rule = primary.rule_id or ""
        count = format_locale_number(len(findings), locale, decimals=0)
        if primary.category == "CERT":
            resources = {resource for item in findings for resource in finding_resources(item, {})}
            if len(findings) == 1 and len(resources) <= 1:
                return translate_report(primary.analysis, locale)
            if rule == "CERT-QUANTUM-SAFE":
                message = (
                    "O certificado avaliado no inventário utiliza algoritmos resistentes a ataques quânticos (quantum-safe)."
                    if len(findings) == 1 else
                    "Os {count} certificados avaliados no inventário utilizam algoritmos resistentes a ataques quânticos (quantum-safe)."
                )
            elif rule == "CERT-QUANTUM-HIGH":
                message = (
                    "O certificado avaliado no inventário utiliza um algoritmo vulnerável à computação quântica ou chave de tamanho fraco."
                    if len(findings) == 1 else
                    "Os {count} certificados avaliados no inventário utilizam algoritmos vulneráveis à computação quântica ou chaves de tamanho fraco."
                )
            else:
                message = (
                    "{count} certificado no inventário; recursos distintos: {resources}."
                    if len(findings) == 1 else
                    "{count} certificados no inventário; recursos distintos: {resources}."
                )
            summary = translate_report(message, locale).format(
                count=count, resources=format_locale_number(len(resources), locale, decimals=0),
            )
            classes = Counter(
                match.groups() for item in findings if (match := _CERT_CLASSIFICATION.fullmatch(item.analysis))
            )
            if classes:
                def label(value: str) -> str:
                    return certificate_message(_CERT_LABELS[value], locale) if value in _CERT_LABELS else value

                distribution = ", ".join(
                    f"{label(risk)} / {label(resistance)}: {format_locale_number(total, locale, decimals=0)}"
                    for (risk, resistance), total in sorted(classes.items())
                )
                summary += " " + translate_report("Risco / resistência registrados: {classes}.", locale).format(
                    classes=distribution,
                )
            return summary
        direction = "Ingress" if rule.startswith("NETPOL-INGRESS-") else "Egress"
        if rule == "NETPOL-COLLECTION-001":
            message = primary.analysis if len(findings) == 1 else "A coleta não permite confirmar a cobertura por NetworkPolicy."
        elif "-BROAD-ALLOW-" in rule:
            message = "As regras declaradas permitem um escopo amplo de {direction}."
        elif "-UNCOVERED-" in rule:
            message = "Nenhuma NetworkPolicy coletada seleciona os pods afetados para {direction}."
        elif "-DEFAULT-DENY-" in rule:
            message = "As políticas selecionadas declaram default-deny para {direction}."
        elif "-COVERED-" in rule:
            message = "As políticas selecionadas declaram regras explícitas de {direction}."
        else:
            message = "Regra de NetworkPolicy: `{rule}`."
        workloads = {item.workload for item in findings if item.workload}
        if rule == "NETPOL-COLLECTION-001":
            workloads.update(src.resource_name for item in findings for src in item.sources)
        return (
            translate_report(message, locale).replace("{direction}", direction).replace("{rule}", rule)
            + " "
            + translate_report("{count} {workload_label}; ocorrências: {occurrences}.", locale).format(
                count=format_locale_number(len(workloads), locale, decimals=0),
                workload_label=pluralize(locale, len(workloads), "workload"),
                occurrences=count,
            )
        )
    if len(findings) == 1:
        return semantic_finding_template(primary, locale)
    if primary.category == "EVENT" and (reason := _reason(primary)):
        templates = {
            "pt-BR": "Os recursos listados registraram eventos Warning com reason `{reason}`.",
            "en-US": "The listed resources recorded Warning events with reason `{reason}`.",
            "es-ES": "Los recursos listados registraron eventos Warning con reason `{reason}`.",
            "it-IT": "Le risorse elencate hanno registrato eventi Warning con reason `{reason}`.",
        }
        return templates[locale].format(reason=reason)
    if primary.category == "MLSIM":
        templates = {
            "pt-BR": "Os pares de workloads listados apresentam perfis de features estruturadas similares.",
            "en-US": "The listed workload pairs have similar structured feature profiles.",
            "es-ES": "Los pares de workloads listados presentan perfiles de características estructuradas similares.",
            "it-IT": "Le coppie di workload elencate presentano profili di feature strutturate simili.",
        }
        return templates[locale]
    if primary.category == "PROBE":
        analysis = semantic_finding_template(primary, locale)
        if len(findings) > 1:
            suffix = (
                "occurrences" if locale.startswith("en")
                else "ocurrencias" if locale.startswith("es")
                else "occorrenze" if locale.startswith("it")
                else "ocorrências"
            )
            if not re.search(rf"\(\d+\s+{suffix}\)\s*$", analysis):
                analysis = f"{analysis.rstrip('.')} ({len(findings)} {suffix})"
        return analysis
    return semantic_finding_template(primary, locale)


def semantic_finding_template(finding: Finding, locale: str) -> str:
    subtype = finding_subtype(finding)
    templates: dict[str, dict[str, str]] = {
        "NETPOL_INGRESS_PERMISSIVE": {
            "pt-BR": "A NetworkPolicy de Ingress existe, mas possui uma regra permissiva que permite origens excessivamente amplas.",
            "en-US": "An Ingress NetworkPolicy exists, but has a permissive rule that allows overly broad sources.",
            "es-ES": "Existe una NetworkPolicy de Ingress, pero tiene una regla permisiva que permite orígenes excesivamente amplios.",
            "it-IT": "Esiste una NetworkPolicy Ingress, ma contiene una regola permissiva che consente origini eccessivamente ampie.",
        },
        "NETPOL_EGRESS_PERMISSIVE": {
            "pt-BR": "A NetworkPolicy de Egress existe, mas possui uma regra permissiva que permite destinos excessivamente amplos.",
            "en-US": "An Egress NetworkPolicy exists, but has a permissive rule that allows overly broad destinations.",
            "es-ES": "Existe una NetworkPolicy de Egress, pero tiene una regla permisiva que permite destinos excesivamente amplios.",
            "it-IT": "Esiste una NetworkPolicy Egress, ma contiene una regola permissiva che consente destinazioni eccessivamente ampie.",
        },
        "NETPOL_INGRESS_MISSING": {
            "pt-BR": "Não há uma NetworkPolicy de Ingress que cubra o tráfego permitido do workload.",
            "en-US": "There is no Ingress NetworkPolicy covering the workload's allowed traffic.",
            "es-ES": "No hay una NetworkPolicy de Ingress que cubra el tráfico permitido del workload.",
            "it-IT": "Non esiste una NetworkPolicy Ingress che copra il traffico consentito dal workload.",
        },
        "NETPOL_EGRESS_MISSING": {
            "pt-BR": "Não há uma NetworkPolicy de Egress que cubra as conexões de saída do workload.",
            "en-US": "There is no Egress NetworkPolicy covering the workload's outbound connections.",
            "es-ES": "No hay una NetworkPolicy de Egress que cubra las conexiones salientes del workload.",
            "it-IT": "Non esiste una NetworkPolicy Egress che copra le connessioni in uscita del workload.",
        },
        "NETPOL_INGRESS_COVERED": {
            "pt-BR": "A NetworkPolicy de Ingress cobre o workload, mas não confirma por si só restrições adequadas em todas as regras.",
            "en-US": "The Ingress NetworkPolicy covers the workload, but it does not by itself confirm adequate restrictions in every rule.",
            "es-ES": "La NetworkPolicy de Ingress cubre el workload, pero no confirma por sí sola restricciones adecuadas en todas las reglas.",
            "it-IT": "La NetworkPolicy Ingress copre il workload, ma da sola non conferma restrizioni adeguate in tutte le regole.",
        },
        "NETPOL_EGRESS_COVERED": {
            "pt-BR": "A NetworkPolicy de Egress cobre o workload, mas não confirma por si só restrições adequadas em todas as regras.",
            "en-US": "The Egress NetworkPolicy covers the workload, but it does not by itself confirm adequate restrictions in every rule.",
            "es-ES": "La NetworkPolicy de Egress cubre el workload, pero no confirma por sí sola restricciones adecuadas en todas las reglas.",
            "it-IT": "La NetworkPolicy Egress copre il workload, ma da sola non conferma restrizioni adeguate in tutte le regole.",
        },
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
        "PROBE_INVALID_CONFIG": {
            "pt-BR": "A probe está declarada, mas sua configuração possui parâmetros inválidos ou inconsistentes.",
            "en-US": "The probe is declared, but its configuration contains invalid or inconsistent parameters.",
            "es-ES": "La probe está declarada, pero su configuración contiene parámetros inválidos o inconsistentes.",
            "it-IT": "La probe è dichiarata, ma la sua configurazione contiene parametri non validi o incoerenti.",
        },
        "PROBE_RUNTIME_FAILURE": {
            "pt-BR": "A probe está declarada e falha na execução conforme os eventos coletados.",
            "en-US": "The probe is declared and is failing at runtime according to the collected events.",
            "es-ES": "La probe está declarada y falla en ejecución según los eventos recopilados.",
            "it-IT": "La probe è dichiarata e non riesce in fase di esecuzione secondo gli eventi raccolti.",
        },
        "SECRET_UNRESOLVED_REFERENCE": {
            "pt-BR": "A referência ao Secret não pode ser resolvida no snapshot coletado; a exposição ou o uso inseguro não pode ser confirmado.",
            "en-US": "The Secret reference cannot be resolved in the collected snapshot; unsafe exposure or usage cannot be confirmed.",
            "es-ES": "La referencia al Secret no puede resolverse en la instantánea recopilada; no puede confirmarse exposición ni uso inseguro.",
            "it-IT": "Il riferimento al Secret non può essere risolto nello snapshot raccolto; esposizione o utilizzo insicuro non possono essere confermati.",
        },
        "SECRET_REFERENCE": {
            "pt-BR": "Há uma exposição ou uso inseguro de Secret associado ao recurso.",
            "en-US": "The resource has an unsafe Secret exposure or usage.",
            "es-ES": "El recurso tiene una exposición o uso inseguro de un Secret.",
            "it-IT": "La risorsa presenta un'esposizione o un uso non sicuro di un Secret.",
        },
        "RBAC_UNRESOLVED_REFERENCE": {
            "pt-BR": "O objeto RBAC referenciado não pode ser resolvido no snapshot coletado; privilégio excessivo ou acesso confirmado não podem ser determinados.",
            "en-US": "The referenced RBAC object cannot be resolved in the collected snapshot; excessive privilege or confirmed access cannot be determined.",
            "es-ES": "El objeto RBAC referenciado no puede resolverse en la instantánea recopilada; no pueden determinarse privilegios excesivos ni acceso confirmado.",
            "it-IT": "L'oggetto RBAC referenziato non può essere risolto nello snapshot raccolto; privilegi eccessivi o accesso confermato non possono essere determinati.",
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
