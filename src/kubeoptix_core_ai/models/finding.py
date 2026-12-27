"""Modelo de findings de análise."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    Confidence,
    EvidenceStatus,
)
from kubeoptix_core_ai.models.source import DataSourceRef


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class EvidenceItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    description: str
    field_path: str | None = None
    value: str | None = None
    file_path: str | None = None
    container: str | None = None

    @field_validator("description")
    @classmethod
    def require_description(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evidence description must not be empty")
        return value


class Finding(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    category: str
    certificate_id: str | None = None
    rule_id: str | None = None
    rule_version: str | None = None
    remediation_priority: str | None = None
    detected_at: str | None = None
    severity: Severity
    confidence: Confidence
    evidence_status: EvidenceStatus = EvidenceStatus.NOT_EVALUATED
    namespace: str
    workload: str | None = None
    container: str | None = None
    evidence: tuple[EvidenceItem, ...] = ()
    analysis: str
    impact: str | None = None
    recommendation: str | None = None
    limitation: str | None = None
    affected_resources: tuple[str, ...] = ()
    sources: tuple[DataSourceRef, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def require_minimum_evidence(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value

        evidence = value.get("evidence") or ()
        sources = value.get("sources") or ()
        if not evidence and not sources:
            raise ValueError("findings require at least one evidence item or source")

        if value.get("evidence_status") is None:
            confidence = value.get("confidence")
            confidence_value = (
                confidence.value if isinstance(confidence, Confidence) else confidence
            )
            status_by_confidence = {
                Confidence.HIGH.value: EvidenceStatus.CONFIRMED,
                Confidence.MEDIUM.value: EvidenceStatus.PROBABLE,
                Confidence.LOW.value: EvidenceStatus.INVESTIGATION,
            }
            value = {
                **value,
                "evidence_status": status_by_confidence.get(
                    confidence_value, EvidenceStatus.NOT_EVALUATED
                ),
            }
        return value


class AnalysisReport(BaseModel):
    """Resultado consolidado da análise de um namespace."""

    namespace: str
    findings: tuple[Finding, ...] = ()
    limitations: tuple[str, ...] = ()
    collection_metadata: tuple[CollectionMetadata, ...] = ()
    workloads_analyzed: int = 0
    worknodes_considered: int = 0
    ml_enabled: bool = False

    @property
    def finding_count(self) -> int:
        return len(self.findings)

    def by_category(self, category: str) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.category == category)

    def by_severity(self, severity: Severity) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity == severity)
