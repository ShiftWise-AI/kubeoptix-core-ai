"""Análise de metadados e referências de Secrets sem reter conteúdo."""

from __future__ import annotations

from collections import defaultdict
import re

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.evidence import CollectionState
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.inventory import DependencyStatus
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef

_COMPLETE_STATES = {
    CollectionState.COLLECTED,
    CollectionState.EMPTY,
    CollectionState.NOT_FOUND,
}
_PLATFORM_MANAGED_SECRET_RE = re.compile(r"-(?:dockercfg|token)-[^/]+$", re.IGNORECASE)


def _is_platform_managed_secret(name: str) -> bool:
    return bool(_PLATFORM_MANAGED_SECRET_RE.search(name))


def _field_evidence(field_refs: tuple[FieldRef, ...]) -> tuple[EvidenceItem, ...]:
    return tuple(
        EvidenceItem(
            description="Campo utilizado na correlação da dependência",
            field_path=field.field_path,
            value=field.raw_value,
            file_path=field.file_path,
        )
        for field in field_refs
    )


def _secret_inventory_complete(ctx: AnalysisContext) -> bool:
    matching = [
        metadata
        for metadata in ctx.bundle.collection_metadata
        if metadata.domain in {"secret", "secrets", "configuration:secrets"}
    ]
    if matching:
        return all(metadata.state in _COMPLETE_STATES for metadata in matching)
    return bool(ctx.secrets)


def analyze_secrets(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    secret_sources: dict[str, list[DataSourceRef]] = defaultdict(list)
    for secret in ctx.secrets:
        secret_sources[secret.name].append(secret.source)
    for certificate in ctx.certificates:
        if certificate.namespace in {"", ctx.namespace} and certificate.source.resource_kind == "Secret":
            secret_sources[certificate.secret_name].append(certificate.source)
    references: dict[str, list[tuple[str, str]]] = defaultdict(list)
    workload_sources: dict[str, list[DataSourceRef]] = defaultdict(list)
    for workload in ctx.workloads:
        for reference in workload.resource_references:
            if reference.resource_kind == "Secret":
                references[reference.name].append((workload.name, reference.usage))
                workload_sources[reference.name].append(workload.source)

    platform_secret_refs: dict[str, set[str]] = defaultdict(set)
    platform_sources: dict[str, list[DataSourceRef]] = defaultdict(list)
    for service_account in ctx.service_accounts:
        for secret_name in service_account.image_pull_secret_names:
            if _is_platform_managed_secret(secret_name):
                platform_secret_refs[secret_name].add(
                    f"ServiceAccount/{service_account.name}"
                )
                platform_sources[secret_name].append(service_account.source)
    for edge in ctx.dependencies:
        if (
            edge.target_kind == "Secret"
            and edge.relation == "imagePullSecrets"
            and _is_platform_managed_secret(edge.target_name)
        ):
            platform_secret_refs[edge.target_name].add(
                f"{edge.source_kind}/{edge.source_name}"
            )
            platform_sources[edge.target_name].extend(edge.sources)

    for secret in ctx.secrets:
        if secret.name in platform_secret_refs:
            continue
        uses = sorted(set(references.get(secret.name, ())))
        usage_summary = (
            ", ".join(f"{workload}:{usage}" for workload, usage in uses)
            if uses
            else "nenhuma referência de workload coletada"
        )
        builder.add(
            category="SECRET",
            severity=Severity.INFO,
            confidence=Confidence.HIGH,
            namespace=ctx.namespace,
            evidence=(
                EvidenceItem(
                    description="Metadados e referenciadores do Secret",
                    value=(
                        f"name={secret.name}, type={secret.secret_type or '—'}, "
                        f"keys={','.join(secret.keys) or '—'}, usages={usage_summary}"
                    ),
                    file_path=secret.source.file_path,
                ),
            ),
            analysis=(
                f"Secret `{secret.name}` possui metadados e {len(secret.keys)} "
                f"chave(s); {usage_summary}."
            ),
            limitation=(
                "Somente nomes de chaves, tipo e referências foram preservados; "
                "nenhum valor de data/stringData é coletado ou exibido."
            ),
            affected_resources=(
                f"Secret/{secret.name}",
                *(f"{src.resource_kind}/{src.resource_name}" for src in workload_sources[secret.name]),
            ),
            sources=tuple(dict.fromkeys((secret.source, *workload_sources[secret.name]))),
        )

    known_secrets = set(secret_sources)
    for service_account in ctx.service_accounts:
        for relation, names in (
            ("imagePullSecrets", service_account.image_pull_secret_names),
        ):
            for secret_name in names:
                if _is_platform_managed_secret(secret_name):
                    continue
                missing = bool(ctx.secrets) and secret_name not in known_secrets
                builder.add(
                    category="SECRET",
                    severity=Severity.MEDIUM if missing else Severity.INFO,
                    confidence=Confidence.HIGH,
                    namespace=ctx.namespace,
                    evidence=(
                        EvidenceItem(
                            description="Secret referenciado por ServiceAccount",
                            value=f"ServiceAccount={service_account.name}, relation={relation}, Secret={secret_name}",
                            field_path=relation,
                            file_path=service_account.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"ServiceAccount `{service_account.name}` referencia "
                        f"Secret `{secret_name}` por `{relation}`."
                    ),
                    impact=(
                        "O pull de imagem do workload pode ficar sem a credencial de registry."
                        if missing
                        else None
                    ),
                    recommendation=(
                        "Confirmar o Secret de registry referenciado e corrigir a ServiceAccount "
                        "ou restaurar a credencial sem expor seu conteúdo."
                        if missing
                        else None
                    ),
                    limitation=(
                        "A referência não confirma que a ServiceAccount foi usada "
                        "por um workload nem que o conteúdo do Secret é válido."
                    ),
                    affected_resources=(f"ServiceAccount/{service_account.name}", f"Secret/{secret_name}"),
                    sources=tuple(dict.fromkeys((service_account.source, *secret_sources.get(secret_name, ())))),
                )

    for secret_name, referrers in sorted(platform_secret_refs.items()):
        builder.add(
            category="SECRET",
            severity=Severity.INFO,
            confidence=Confidence.HIGH,
            namespace=ctx.namespace,
            evidence=(
                EvidenceItem(
                    description="Secret de plataforma gerenciado automaticamente",
                    value=(
                        f"Secret={secret_name}, referências="
                        f"{','.join(sorted(referrers))}"
                    ),
                ),
            ),
            analysis=(
                f"Secret automático de registry/token `{secret_name}` referenciado "
                f"por {len(referrers)} origem(ns) do OpenShift."
            ),
            limitation=(
                "Referências automáticas gerenciadas pela plataforma são registradas "
                "informativamente, sem alerta de falha de correlação."
            ),
            affected_resources=(f"Secret/{secret_name}", *sorted(referrers)),
            sources=tuple(dict.fromkeys((*platform_sources[secret_name], *secret_sources.get(secret_name, ())))),
        )

    for external in ctx.external_secrets:
        if external.ready is False:
            severity = Severity.HIGH
            analysis = (
                f"ExternalSecret `{external.name}` não está Ready"
                f"{f' ({external.ready_reason})' if external.ready_reason else ''}."
            )
        elif external.ready is None:
            severity = Severity.INFO
            analysis = (
                f"ExternalSecret `{external.name}` foi coletado sem condição Ready confirmada."
            )
        else:
            severity = Severity.INFO
            analysis = f"ExternalSecret `{external.name}` está Ready."
        target = external.target_secret or external.name
        target_collected = target in known_secrets
        target_state = (
            str(target_collected).lower() if ctx.secrets else "indisponível"
        )
        if external.ready is True and ctx.secrets and not target_collected:
            severity = Severity.MEDIUM
            analysis += f" O Secret alvo `{target}` não foi encontrado no inventário coletado."
        builder.add(
            category="SECRET",
            severity=severity,
            confidence=Confidence.HIGH if external.ready is not None else Confidence.MEDIUM,
            namespace=ctx.namespace,
            evidence=(
                EvidenceItem(
                    description="Estado ExternalSecret e Secret alvo",
                    value=(
                        f"name={external.name}, ready={external.ready}, "
                        f"target={target}, targetCollected={target_state}, "
                        f"store={external.store_name or '—'}"
                    ),
                    file_path=external.source.file_path,
                ),
            ),
            analysis=analysis,
            impact=(
                "O Secret alvo pode estar ausente, desatualizado ou não materializado."
                if external.ready is False
                else None
            ),
            recommendation=(
                "Validar SecretStore, refresh e status do operador sem coletar valores."
                if external.ready is not True
                else (
                    "Confirmar a sincronização do ExternalSecret e restaurar o Secret alvo sem expor seu conteúdo."
                    if severity is Severity.MEDIUM
                    else None
                )
            ),
            limitation=(
                "O status externo não comprova que todos os campos remotos foram "
                "sincronizados; mensagens potencialmente sensíveis não são persistidas."
            ),
            affected_resources=(f"ExternalSecret/{external.name}", f"Secret/{target}"),
            sources=tuple(dict.fromkeys((external.source, *secret_sources.get(target, ())))),
        )

    inventory_complete = _secret_inventory_complete(ctx)
    for edge in ctx.dependencies:
        if (
            edge.target_kind != "Secret"
            or edge.status is DependencyStatus.MATCHED
            or (
                edge.relation == "imagePullSecrets"
                and _is_platform_managed_secret(edge.target_name)
            )
        ):
            continue
        builder.add(
            category="SECRET",
            severity=Severity.MEDIUM if inventory_complete else Severity.INFO,
            confidence=(
                Confidence.HIGH if inventory_complete else Confidence.LOW
            ),
            namespace=ctx.namespace,
            workload=edge.source_name if edge.source_kind != "ServiceAccount" else None,
            evidence=_field_evidence(edge.evidence),
            analysis=(
                f"`{edge.source_kind}/{edge.source_name}` referencia Secret "
                f"`{edge.target_name}` por `{edge.relation}`, mas a correlação "
                "não foi confirmada no inventário."
            ),
            impact=(
                "A referência pode impedir mount, envFrom, image pull ou "
                "materialização do Secret."
                if inventory_complete
                else None
            ),
            recommendation=(
                "Confirmar o Secret referenciado e corrigir a referência ou restaurar "
                "o Secret sem expor seu conteúdo."
            ),
            limitation=(
                "O Secret pode estar ausente ou não ter sido coletado; "
                "a análise não afirma conteúdo nem validade."
            ),
            affected_resources=(f"{edge.source_kind}/{edge.source_name}", f"Secret/{edge.target_name}"),
            sources=tuple(dict.fromkeys(edge.sources)),
        )
