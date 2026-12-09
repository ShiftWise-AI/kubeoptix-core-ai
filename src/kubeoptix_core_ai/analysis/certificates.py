"""Centralized certificate lifecycle and quantum-readiness rules."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.certificate import (
    CertificateAssessment,
    CertificateLifecycleStatus,
    CertificateReadiness,
    CertificateRisk,
    CertificateSpec,
    QuantumResistance,
)
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity


EXPIRING_SOON_DAYS = 30

LEGACY_RSA_KEY_MIN = 2048
LEGACY_ECC_CURVES = frozenset({"secp192r1", "prime192v1", "sect163k1", "sect163r2"})
WEAK_ECC_CURVES = frozenset({"secp192r1", "prime192v1"})


def normalize_algorithm(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]+", "", (value or "").upper())


def is_legacy_algorithm(certificate: CertificateSpec) -> bool:
    signature = normalize_algorithm(certificate.signature_algorithm)
    public = normalize_algorithm(certificate.public_key_algorithm)
    curve = normalize_algorithm(certificate.curve)
    if any(token in signature for token in ("SHA1", "MD5")):
        return True
    if public in ("DSA", "DSAPUBLICKEY") or (
        "DSA" in signature and not any(x in signature for x in ("ECDSA", "MLDSA", "SLHDSA"))
    ):
        return True
    if "RSA" in public and certificate.key_size is not None and certificate.key_size < LEGACY_RSA_KEY_MIN:
        return True
    if "ECC" in public or "ECDSA" in public or "ECDH" in public or curve:
        return bool(curve and any(curve == normalize_algorithm(v) for v in LEGACY_ECC_CURVES))
    return False


def quantum_component(algorithm: str | None) -> QuantumResistance:
    value = normalize_algorithm(algorithm)
    classical = ("RSA", "ECC", "ECPUBLICKEY", "ECDSA", "ECDH", "ED25519", "ED448", "DIFFIEHELLMAN")
    if any(name in value for name in classical) or value.startswith("DSA") or value == "DH":
        return QuantumResistance.QUANTUM_VULNERABLE
    if any(name in value for name in ("MLDSA", "SLHDSA")):
        return QuantumResistance.QUANTUM_RESISTANT_COMPONENT
    return QuantumResistance.QUANTUM_NOT_APPLICABLE


def quantum_resistance(certificate: CertificateSpec) -> QuantumResistance:
    public = quantum_component(certificate.public_key_algorithm)
    signature = quantum_component(certificate.signature_algorithm)
    if QuantumResistance.QUANTUM_VULNERABLE in (public, signature):
        return QuantumResistance.QUANTUM_VULNERABLE
    if QuantumResistance.QUANTUM_RESISTANT_COMPONENT in (public, signature):
        return QuantumResistance.QUANTUM_RESISTANT_COMPONENT
    return QuantumResistance.QUANTUM_NOT_APPLICABLE


def lifecycle_status(certificate: CertificateSpec, now: datetime | None = None) -> CertificateLifecycleStatus:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    not_before = certificate.not_before
    not_after = certificate.not_after
    if not_before and not_before.tzinfo is None:
        not_before = not_before.replace(tzinfo=timezone.utc)
    if not_after and not_after.tzinfo is None:
        not_after = not_after.replace(tzinfo=timezone.utc)
    if not_after is not None and now > not_after:
        return CertificateLifecycleStatus.EXPIRED
    if not_before is not None and now < not_before:
        return CertificateLifecycleStatus.NOT_YET_VALID
    if not_after is not None and now + timedelta(days=EXPIRING_SOON_DAYS) >= not_after:
        return CertificateLifecycleStatus.EXPIRING_SOON
    if not_before is not None or not_after is not None:
        return CertificateLifecycleStatus.VALID
    return CertificateLifecycleStatus.UNKNOWN


def weak_key(certificate: CertificateSpec) -> bool:
    public = normalize_algorithm(certificate.public_key_algorithm)
    curve = normalize_algorithm(certificate.curve)
    if "MLDSA" in public or "SLHDSA" in public:
        return False
    if "RSA" in public:
        return certificate.key_size is not None and certificate.key_size < 2048
    if public in ("DSA", "DSAPUBLICKEY"):
        return True
    if ("ECC" in public or "ECDSA" in public or "ECDH" in public or curve):
        return bool(curve and any(curve == normalize_algorithm(v) for v in WEAK_ECC_CURVES))
    return False


def classify_risk(
    certificate: CertificateSpec,
    *,
    now: datetime | None = None,
    expiring_days: int = EXPIRING_SOON_DAYS,
) -> tuple[CertificateRisk, bool, tuple[str, ...]]:
    lifecycle = lifecycle_status(certificate, now)
    resistance = quantum_resistance(certificate)
    legacy = is_legacy_algorithm(certificate)
    weak = weak_key(certificate)
    evidence: list[str] = []

    signature = normalize_algorithm(certificate.signature_algorithm)
    public = normalize_algorithm(certificate.public_key_algorithm)
    if lifecycle == CertificateLifecycleStatus.EXPIRED:
        evidence.append("The certificate is expired.")
    if lifecycle == CertificateLifecycleStatus.NOT_YET_VALID:
        evidence.append("The certificate is not yet valid.")
    if lifecycle == CertificateLifecycleStatus.EXPIRING_SOON:
        evidence.append(f"The certificate expires within {expiring_days} days.")
    if any(token in signature for token in ("SHA1", "MD5")):
        evidence.append("The signature algorithm is legacy or cryptographically weak.")
    if weak:
        evidence.append("The public-key size or curve is inadequately weak.")
    if legacy and not weak:
        evidence.append("A legacy cryptographic algorithm is identified.")
    if resistance == QuantumResistance.QUANTUM_VULNERABLE:
        evidence.append("The certificate includes a signature or public-key mechanism vulnerable to Shor's algorithm.")
    elif resistance == QuantumResistance.QUANTUM_RESISTANT_COMPONENT:
        evidence.append("A standardized post-quantum cryptographic component is identified.")
    elif resistance == QuantumResistance.QUANTUM_HYBRID:
        evidence.append("A hybrid traditional/post-quantum configuration is identified.")
    if not evidence:
        evidence.append("Certificate metadata is insufficient for a complete cryptographic classification.")

    post_quantum = "MLDSA" in public or "SLHDSA" in public or "MLDSA" in signature or "SLHDSA" in signature
    insecure_signature = (
        any(token in signature for token in ("SHA1", "MD5"))
        or (public in ("DSA", "DSAPUBLICKEY") and not post_quantum)
    )
    if lifecycle == CertificateLifecycleStatus.EXPIRED or insecure_signature or weak:
        return CertificateRisk.CRITICAL if lifecycle == CertificateLifecycleStatus.EXPIRED or insecure_signature else CertificateRisk.HIGH, legacy, tuple(evidence)
    if legacy or resistance == QuantumResistance.QUANTUM_VULNERABLE:
        return CertificateRisk.HIGH, legacy, tuple(evidence)
    if resistance in (QuantumResistance.QUANTUM_RESISTANT_COMPONENT, QuantumResistance.QUANTUM_HYBRID):
        if not certificate.public_key_algorithm or not certificate.signature_algorithm:
            return CertificateRisk.UNKNOWN, legacy, tuple(evidence)
        return CertificateRisk.LOW, legacy, tuple(evidence)
    if resistance == QuantumResistance.QUANTUM_NOT_APPLICABLE:
        if not certificate.public_key_algorithm and not certificate.signature_algorithm:
            return CertificateRisk.UNKNOWN, legacy, tuple(evidence)
        return CertificateRisk.MEDIUM, legacy, tuple(evidence)
    return CertificateRisk.UNKNOWN, legacy, tuple(evidence)


def assess_certificate(certificate: CertificateSpec, now: datetime | None = None) -> CertificateAssessment:
    lifecycle = lifecycle_status(certificate, now)
    resistance = quantum_resistance(certificate)
    risk, legacy, evidence = classify_risk(certificate, now=now)
    return CertificateAssessment(
        certificate=certificate,
        lifecycle_status=lifecycle,
        quantum_resistance=resistance,
        risk=risk,
        legacy=legacy,
        weak_key=weak_key(certificate),
        currently_secure=False if lifecycle in (CertificateLifecycleStatus.EXPIRED, CertificateLifecycleStatus.NOT_YET_VALID) or legacy else None,
        hndl_sensitive=False,
        evidence=evidence,
    )


def build_certificate_readiness(assessments: tuple[CertificateAssessment, ...]) -> CertificateReadiness:
    total = len(assessments)
    if not total:
        return CertificateReadiness()

    def pct(count: int) -> float:
        return round(count * 100.0 / total, 1)

    rsa_count = sum(
        1 for a in assessments
        if "RSA" in normalize_algorithm(a.certificate.public_key_algorithm)
    )
    ecc_count = sum(
        1 for a in assessments
        if any(v in normalize_algorithm(a.certificate.public_key_algorithm) for v in ("ECC", "ECDSA", "ECDH", "ECPUBLICKEY"))
    )
    legacy_count = sum(1 for a in assessments if a.legacy)
    pq_count = sum(
        1 for a in assessments
        if a.quantum_resistance in (
            QuantumResistance.QUANTUM_RESISTANT_COMPONENT,
            QuantumResistance.QUANTUM_HYBRID,
        )
    )
    insufficient_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_NOT_APPLICABLE
    )
    quantum_vulnerable = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_VULNERABLE
    )
    lifecycle_attention = sum(
        1 for a in assessments
        if a.lifecycle_status in (
            CertificateLifecycleStatus.EXPIRED,
            CertificateLifecycleStatus.EXPIRING_SOON,
            CertificateLifecycleStatus.NOT_YET_VALID,
        )
    )

    risk_by_namespace: dict[str, dict[str, int]] = {}
    for assessment in assessments:
        namespace = assessment.certificate.namespace
        distribution = risk_by_namespace.setdefault(namespace, {})
        key = assessment.risk.value
        distribution[key] = distribution.get(key, 0) + 1

    return CertificateReadiness(
        total=total,
        rsa_percent=pct(rsa_count),
        ecc_percent=pct(ecc_count),
        legacy_percent=pct(legacy_count),
        post_quantum_percent=pct(pq_count),
        insufficient_percent=pct(insufficient_count),
        quantum_vulnerable_count=quantum_vulnerable,
        lifecycle_attention_count=lifecycle_attention,
        hndl_count=sum(1 for a in assessments if a.hndl_sensitive),
        risk_by_namespace=risk_by_namespace,
    )


def analyze_certificates(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    assessments = tuple(assess_certificate(c) for c in ctx.certificates)
    for assessment in assessments:
        certificate = assessment.certificate
        severity = {
            CertificateRisk.CRITICAL: Severity.CRITICAL,
            CertificateRisk.HIGH: Severity.HIGH,
            CertificateRisk.MEDIUM: Severity.MEDIUM,
            CertificateRisk.LOW: Severity.LOW,
            CertificateRisk.UNKNOWN: Severity.INFO,
        }[assessment.risk]
        workload = certificate.workloads[0] if certificate.workloads else None
        evidence = tuple(
            EvidenceItem(description=item, field_path="certificate metadata")
            for item in assessment.evidence
        )
        builder.add(
            category="CERT",
            severity=severity,
            confidence=(
                Confidence.HIGH
                if certificate.public_key_algorithm or certificate.signature_algorithm
                else Confidence.LOW
            ),
            namespace=certificate.namespace,
            workload=workload,
            evidence=evidence,
            analysis=(
                f"Digital certificate `{certificate.secret_name}` was classified as "
                f"{assessment.risk.value} risk, with quantum resistance "
                f"{assessment.quantum_resistance.value}."
            ),
            impact=(
                "Current cryptographic compromise or delayed quantum-safe migration "
                "may expose affected services and long-lived confidential data."
            ),
            recommendation=(
                "Renew or replace the certificate, modernize the PKI and TLS stack, "
                "and evaluate standardized ML-DSA, SLH-DSA and ML-KEM migration options."
            ),
            limitation=(
                "X.509 certificate metadata alone does not prove TLS protocol, "
                "client, server, library or PKI quantum readiness."
            ),
            sources=(certificate.source,),
        )
