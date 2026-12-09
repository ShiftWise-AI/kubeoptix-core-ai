"""Digital certificate inventory models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.source import DataSourceRef


class QuantumResistance(str, Enum):
    QUANTUM_VULNERABLE = "QUANTUM_VULNERABLE"
    QUANTUM_NOT_APPLICABLE = "QUANTUM_NOT_APPLICABLE"
    QUANTUM_RESISTANT_COMPONENT = "QUANTUM_RESISTANT_COMPONENT"
    QUANTUM_HYBRID = "QUANTUM_HYBRID"


class CertificateRisk(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class CertificateLifecycleStatus(str, Enum):
    EXPIRED = "EXPIRED"
    EXPIRING_SOON = "EXPIRING_SOON"
    NOT_YET_VALID = "NOT_YET_VALID"
    VALID = "VALID"
    UNKNOWN = "UNKNOWN"


class CertificateSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    secret_name: str
    resource_key: str | None = None
    certificate_index: int | None = None
    serial: str | None = None
    fingerprint: str | None = None
    certificate_type: str | None = None
    issuer: str | None = None
    subject: str | None = None
    common_name: str | None = None
    sans: tuple[str, ...] = ()
    signature_algorithm: str | None = None
    public_key_algorithm: str | None = None
    key_size: int | None = None
    curve: str | None = None
    not_before: datetime | None = None
    not_after: datetime | None = None
    certificate_chain: tuple[str, ...] = ()
    extensions: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    applications: tuple[str, ...] = ()
    workloads: tuple[str, ...] = ()
    usages: tuple[str, ...] = ()
    usage_confidence: str = "UNKNOWN"
    is_self_signed: bool | None = None
    chain_verified: bool | None = None
    trusted_ca: bool | None = None
    source: DataSourceRef


class CertificateAssessment(BaseModel):
    model_config = ConfigDict(frozen=True)

    certificate: CertificateSpec
    lifecycle_status: CertificateLifecycleStatus
    quantum_resistance: QuantumResistance
    risk: CertificateRisk
    legacy: bool = False
    weak_key: bool = False
    currently_secure: bool | None = None
    hndl_sensitive: bool = False
    evidence: tuple[str, ...] = ()


class CertificateReadiness(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int = 0
    rsa_percent: float = 0.0
    ecc_percent: float = 0.0
    legacy_percent: float = 0.0
    post_quantum_percent: float = 0.0
    insufficient_percent: float = 0.0
    quantum_vulnerable_count: int = 0
    lifecycle_attention_count: int = 0
    hndl_count: int = 0
    risk_by_namespace: dict[str, dict[str, int]] = Field(default_factory=dict)


# Compatibility names for callers that use a more descriptive inventory term.
DigitalCertificate = CertificateSpec
DigitalCertificateSpec = CertificateSpec
