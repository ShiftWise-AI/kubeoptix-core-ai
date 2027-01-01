"""Análise de quotas e defaults admission com base no status efetivo."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity

_QUANTITY = re.compile(r"^([0-9]+(?:\.[0-9]+)?)([a-zA-Z]*)$")
_BINARY = {
    "Ki": 1024,
    "Mi": 1024**2,
    "Gi": 1024**3,
    "Ti": 1024**4,
    "Pi": 1024**5,
    "Ei": 1024**6,
}
_DECIMAL = {
    "k": 10**3,
    "K": 10**3,
    "M": 10**6,
    "G": 10**9,
    "T": 10**12,
    "P": 10**15,
    "E": 10**18,
}


def _quantity_value(resource: str, raw: str) -> Decimal | None:
    try:
        return Decimal(raw.strip())
    except InvalidOperation:
        pass
    match = _QUANTITY.match(raw.strip())
    if not match:
        return None
    try:
        value = Decimal(match.group(1))
    except InvalidOperation:
        return None
    suffix = match.group(2)
    if resource in {"cpu", "requests.cpu", "limits.cpu"}:
        if suffix == "u":
            return value / 1_000_000
        if suffix == "m":
            return value / 1000
        if suffix == "n":
            return value / 1_000_000_000
        if suffix:
            return None
        return value
    if not suffix:
        return value
    if suffix in _BINARY:
        return value * _BINARY[suffix]
    if suffix in _DECIMAL:
        return value * _DECIMAL[suffix]
    if suffix == "m":
        return value / 1000
    return None


def _values_summary(values: dict[str, str]) -> str:
    return ", ".join(f"{name}={value}" for name, value in sorted(values.items())) or "—"


def analyze_quota(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    for quota in ctx.resource_quotas:
        resources = sorted(set(quota.hard) | set(quota.used))
        for resource in resources:
            hard_raw = quota.hard.get(resource)
            used_raw = quota.used.get(resource)
            if hard_raw is None:
                builder.add(
                    category="QUOTA",
                    severity=Severity.INFO,
                    confidence=Confidence.MEDIUM,
                    namespace=ctx.namespace,
                    evidence=(
                        EvidenceItem(
                            description="Uso sem limite efetivo",
                            value=f"{resource}: used={used_raw}",
                            file_path=quota.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"A ResourceQuota `{quota.name}` informa uso de `{resource}`, "
                        "mas não contém limite efetivo."
                    ),
                    limitation=(
                        "Sem status.hard ou spec.hard não é possível calcular saturação."
                    ),
                    sources=(quota.source,),
                )
                continue
            if used_raw is None:
                builder.add(
                    category="QUOTA",
                    severity=Severity.INFO,
                    confidence=Confidence.MEDIUM,
                    namespace=ctx.namespace,
                    evidence=(
                        EvidenceItem(
                            description="Limite sem uso observado",
                            value=f"{resource}: hard={hard_raw}, used=indisponível",
                            file_path=quota.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"A ResourceQuota `{quota.name}` define `{resource}` como "
                        f"`{hard_raw}`, mas status.used não está disponível."
                    ),
                    limitation="O limite declarado é conhecido; a saturação não pode ser calculada.",
                    sources=(quota.source,),
                )
                continue

            hard = _quantity_value(resource, hard_raw)
            used = _quantity_value(resource, used_raw)
            ratio = used / hard * 100 if hard and used is not None and hard > 0 else None
            severity = Severity.INFO
            if ratio is not None:
                if ratio >= 100:
                    severity = Severity.HIGH
                elif ratio >= 90:
                    severity = Severity.MEDIUM
            builder.add(
                category="QUOTA",
                severity=severity,
                confidence=Confidence.HIGH if ratio is not None else Confidence.MEDIUM,
                namespace=ctx.namespace,
                evidence=(
                    EvidenceItem(
                        description="Uso efetivo e limite efetivo de quota",
                        value=(
                            f"{resource}: used={used_raw}, hard={hard_raw}"
                            + (
                                f", saturation={ratio.quantize(Decimal('0.1'))}%"
                                if ratio is not None
                                else ""
                            )
                        ),
                        file_path=quota.source.file_path,
                    ),
                ),
                analysis=(
                    f"Quota `{quota.name}` usa `{used_raw}` de `{hard_raw}` "
                    f"para `{resource}`"
                    + (
                        f"; saturação efetiva de {ratio.quantize(Decimal('0.1'))}%."
                        if ratio is not None
                        else "; os valores não permitiram calcular a saturação."
                    )
                ),
                impact=(
                    "Novos recursos abrangidos pela quota podem ser rejeitados."
                    if ratio is not None and ratio >= 100
                    else None
                ),
                recommendation=(
                    "Rever limites, consumo e capacidade antes de novas admissões."
                    if ratio is not None and ratio >= 90
                    else None
                ),
                limitation=(
                    "Status da ResourceQuota é um snapshot; a margem restante pode "
                    "mudar com recursos admitidos ou removidos."
                ),
                sources=(quota.source,),
            )

        if not resources:
            builder.add(
                category="QUOTA",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=ctx.namespace,
                evidence=(
                    EvidenceItem(
                        description="ResourceQuota sem valores",
                        value=quota.name,
                        file_path=quota.source.file_path,
                    ),
                ),
                analysis=f"A ResourceQuota `{quota.name}` não trouxe used/hard no snapshot.",
                limitation="Saturação não calculável sem status.hard e status.used.",
                sources=(quota.source,),
            )

    for limit_range in ctx.limit_ranges:
        if not limit_range.limits:
            builder.add(
                category="QUOTA",
                severity=Severity.INFO,
                confidence=Confidence.MEDIUM,
                namespace=ctx.namespace,
                evidence=(
                    EvidenceItem(
                        description="LimitRange sem regras",
                        value=limit_range.name,
                        file_path=limit_range.source.file_path,
                    ),
                ),
                analysis=(
                    f"LimitRange `{limit_range.name}` foi coletado sem regras "
                    "de admission."
                ),
                limitation="Defaults e restrições efetivos não podem ser determinados.",
                sources=(limit_range.source,),
            )
        for item in limit_range.limits:
            values = (
                f"default={{{_values_summary(item.default)}}}, "
                f"defaultRequest={{{_values_summary(item.default_request)}}}, "
                f"min={{{_values_summary(item.minimum)}}}, "
                f"max={{{_values_summary(item.maximum)}}}, "
                f"maxLimitRequestRatio={{{_values_summary(item.max_limit_request_ratio)}}}"
            )
            builder.add(
                category="QUOTA",
                severity=Severity.INFO,
                confidence=Confidence.HIGH,
                namespace=ctx.namespace,
                evidence=(
                    EvidenceItem(
                        description="Valores admission do LimitRange",
                        value=f"type={item.resource_type or '—'}, {values}",
                        file_path=limit_range.source.file_path,
                    ),
                ),
                analysis=(
                    f"LimitRange `{limit_range.name}` aplica valores de admission "
                    f"para `{item.resource_type or 'tipo não informado'}`: {values}."
                ),
                limitation=(
                    "Defaults e restrições de admission não equivalem a uso ou "
                    "capacidade efetivamente consumida pelo namespace."
                ),
                sources=(limit_range.source,),
            )
