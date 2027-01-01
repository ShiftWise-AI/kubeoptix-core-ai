"""Collected quantum evidence; operator statements are not independently verified."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TLSProbeObservation(BaseModel):
    status: str
    protocol: str | None = None
    cipher: str | None = None
    key_exchange: str | None = None
    verification_error: str | None = None
    failure_reason: str | None = None


class Observation(TLSProbeObservation):
    unverified_observation: TLSProbeObservation | None = None


class DeclarationValues(BaseModel):
    data_classification: str | None = None
    confidentiality_years: int | None = None


class HndlDeclarations(BaseModel):
    annotations: DeclarationValues | None = None
    operator_file: DeclarationValues | None = None


class RouteEvidence(BaseModel):
    name: str
    host: str | None = None
    tls_termination: str | None = None
    hndl_declarations: HndlDeclarations | None = None
    tls_observation: Observation | None = None


class ContainerEvidence(BaseModel):
    name: str
    type: str | None = None
    image: str | None = None
    image_id: str | None = None


class PodEvidence(BaseModel):
    name: str
    containers: tuple[ContainerEvidence, ...] = ()
    hndl_declarations: HndlDeclarations | None = None


class DeclaredEvidence(BaseModel):
    category: str
    subject: str
    status: str
    source: str
    observed_at: str
    details: dict[str, Any] = Field(default_factory=dict)
    references: tuple[str, ...] = ()


class ProbeSummary(BaseModel):
    status: str
    eligible: int | None = None
    attempted: int | None = None
    verified: int | None = None
    failed: int | None = None


class QuantumEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: int
    namespace: str
    collected_at: datetime
    source_path: str
    certificate_status: str
    tls_probe_enabled: bool | None = None
    readiness_summary: dict[str, Any] = Field(default_factory=dict)
    limitations: tuple[str, ...] = ()
    routes: tuple[RouteEvidence, ...] = ()
    pods: tuple[PodEvidence, ...] = ()
    tls_client: str | None = None
    tls_probe_summary: ProbeSummary | None = None
    declared_evidence: tuple[DeclaredEvidence, ...] = ()
    declared_evidence_coverage: dict[str, str] = Field(default_factory=dict)

    @field_validator("collected_at", mode="before")
    @classmethod
    def timestamp_is_text(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("collected_at must be an ISO 8601 timestamp")
        return value

    @field_validator("collected_at")
    @classmethod
    def timestamp_has_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("collected_at must include a timezone")
        return value
