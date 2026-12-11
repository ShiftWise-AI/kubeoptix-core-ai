"""Digital certificate inventory models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.source import DataSourceRef


class QuantumResistance(str, Enum):
    QUANTUM_SAFE = "QUANTUM_SAFE"
    QUANTUM_HYBRID = "QUANTUM_HYBRID"
    QUANTUM_VULNERABLE = "QUANTUM_VULNERABLE"
    QUANTUM_LEGACY = "QUANTUM_LEGACY"
    QUANTUM_UNKNOWN = "QUANTUM_UNKNOWN"
    # Backward-compatible names used by the initial implementation.
    QUANTUM_NOT_APPLICABLE = "QUANTUM_NOT_APPLICABLE"
    QUANTUM_RESISTANT_COMPONENT = "QUANTUM_RESISTANT_COMPONENT"


class CertificateRisk(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class CertificateLifecycleStatus(str, Enum):
    EXPIRED = "EXPIRED"
    EXPIRING_SOON = "EXPIRING_SOON"
    EXPIRING_CRITICAL = "EXPIRING_CRITICAL"
    EXPIRING_HIGH = "EXPIRING_HIGH"
    EXPIRING_MEDIUM = "EXPIRING_MEDIUM"
    EXPIRING_LOW = "EXPIRING_LOW"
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
    certificate_format: str | None = None
    certificate_id: str | None = None
    public_key_oid: str | None = None
    signature_algorithm_oid: str | None = None
    signature_hash_algorithm: str | None = None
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
    lifecycle_band: CertificateLifecycleStatus = CertificateLifecycleStatus.UNKNOWN
    quantum_resistance: QuantumResistance
    risk: CertificateRisk
    legacy: bool = False
    weak_key: bool = False
    currently_secure: bool | None = None
    hndl_sensitive: bool = False
    evidence: tuple[str, ...] = ()
    conventional_security_score: int = Field(ge=0, le=100, default=0)
    quantum_risk_score: int = Field(ge=0, le=100, default=0)
    lifecycle_risk_score: int = Field(ge=0, le=100, default=0)
    certificate_hygiene_score: int = Field(ge=0, le=100, default=0)
    overall_certificate_risk_score: int = Field(ge=0, le=100, default=0)
    data_completeness: float = Field(ge=0, le=1, default=0)
    confidence: str = "LOW"
    scoring_rules: tuple[str, ...] = ()


class CertificateReadiness(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int = 0
    unique_certificates: int = 0
    namespaces_with_certificates: int = 0
    workloads_with_certificates: int = 0
    unclassified_certificates: int = 0
    expired_certificates: int = 0
    not_yet_valid_certificates: int = 0
    expiring_within_7_days: int = 0
    expiring_within_30_days: int = 0
    expiring_within_60_days: int = 0
    expiring_within_90_days: int = 0
    certificates_without_expiration_metadata: int = 0
    weak_key_certificates: int = 0
    deprecated_signature_certificates: int = 0
    certificates_using_sha1: int = 0
    certificates_using_md5: int = 0
    invalid_certificate_chains: int = 0
    self_signed_certificates: int = 0
    quantum_safe_certificates: int = 0
    quantum_hybrid_certificates: int = 0
    quantum_legacy_certificates: int = 0
    quantum_unknown_certificates: int = 0
    pqc_adoption_percentage: float = 0.0
    quantum_vulnerability_percentage: float = 0.0
    quantum_inventory_coverage: float = 0.0
    rsa_percent: float = 0.0
    ecc_percent: float = 0.0
    legacy_percent: float = 0.0
    post_quantum_percent: float = 0.0
    insufficient_percent: float = 0.0
    quantum_vulnerable_count: int = 0
    lifecycle_attention_count: int = 0
    hndl_count: int = 0
    quantum_readiness_score: int = Field(ge=0, le=100, default=0)
    quantum_readiness_classification: str = "UNKNOWN"
    quantum_readiness_factors: tuple[str, ...] = ()
    risk_by_namespace: dict[str, dict[str, int]] = Field(default_factory=dict)


# Compatibility names for callers that use a more descriptive inventory term.
DigitalCertificate = CertificateSpec
DigitalCertificateSpec = CertificateSpec
