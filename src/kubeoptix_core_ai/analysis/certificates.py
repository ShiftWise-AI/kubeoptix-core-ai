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
EXPIRING_CRITICAL_DAYS = 7
EXPIRING_HIGH_DAYS = 30
EXPIRING_MEDIUM_DAYS = 60
EXPIRING_LOW_DAYS = 90
CERTIFICATE_RULE_VERSION = "certificate-intelligence/v1"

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
    if not value:
        return QuantumResistance.QUANTUM_NOT_APPLICABLE
    if "HYBRID" in value:
        return QuantumResistance.QUANTUM_HYBRID
    classical = (
        "RSA", "ECC", "ECPUBLICKEY", "ECDSA", "ECDH", "ED25519",
        "ED448", "X25519", "X448", "DIFFIEHELLMAN",
    )
    if any(name in value for name in classical) or value.startswith("DSA") or value in ("DH", "DHKEY"):
        return QuantumResistance.QUANTUM_VULNERABLE
    if any(name in value for name in ("MLDSA", "SLHDSA")):
        return QuantumResistance.QUANTUM_RESISTANT_COMPONENT
    if "MLKEM" in value:
        return QuantumResistance.QUANTUM_UNKNOWN
    if any(name in value for name in ("SHA1", "MD5", "DSA")):
        return QuantumResistance.QUANTUM_LEGACY
    if "SHA" in value:
        return QuantumResistance.QUANTUM_NOT_APPLICABLE
    return QuantumResistance.QUANTUM_NOT_APPLICABLE


def quantum_resistance(certificate: CertificateSpec) -> QuantumResistance:
    public = quantum_component(certificate.public_key_algorithm)
    signature = quantum_component(certificate.signature_algorithm)
    if QuantumResistance.QUANTUM_HYBRID in (public, signature):
        return QuantumResistance.QUANTUM_HYBRID
    if QuantumResistance.QUANTUM_VULNERABLE in (public, signature):
        return QuantumResistance.QUANTUM_VULNERABLE
    if QuantumResistance.QUANTUM_LEGACY in (public, signature):
        return QuantumResistance.QUANTUM_LEGACY
    if public == QuantumResistance.QUANTUM_RESISTANT_COMPONENT and signature == QuantumResistance.QUANTUM_RESISTANT_COMPONENT:
        return QuantumResistance.QUANTUM_SAFE
    return QuantumResistance.QUANTUM_UNKNOWN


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


def detailed_lifecycle_status(
    certificate: CertificateSpec,
    now: datetime | None = None,
) -> CertificateLifecycleStatus:
    """Return the specification's expiration bands while preserving the legacy value."""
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
    if not_after is None:
        return CertificateLifecycleStatus.UNKNOWN
    days = (not_after - now).total_seconds() / 86400
    if days <= EXPIRING_CRITICAL_DAYS:
        return CertificateLifecycleStatus.EXPIRING_CRITICAL
    if days <= EXPIRING_HIGH_DAYS:
        return CertificateLifecycleStatus.EXPIRING_HIGH
    if days <= EXPIRING_MEDIUM_DAYS:
        return CertificateLifecycleStatus.EXPIRING_MEDIUM
    if days <= EXPIRING_LOW_DAYS:
        return CertificateLifecycleStatus.EXPIRING_LOW
    return CertificateLifecycleStatus.VALID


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
    elif resistance in (
        QuantumResistance.QUANTUM_SAFE, QuantumResistance.QUANTUM_RESISTANT_COMPONENT,
    ):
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
    if resistance in (
        QuantumResistance.QUANTUM_SAFE,
        QuantumResistance.QUANTUM_RESISTANT_COMPONENT,
        QuantumResistance.QUANTUM_HYBRID,
    ):
        if not certificate.public_key_algorithm or not certificate.signature_algorithm:
            return CertificateRisk.UNKNOWN, legacy, tuple(evidence)
        return CertificateRisk.LOW, legacy, tuple(evidence)
    if resistance in (
        QuantumResistance.QUANTUM_NOT_APPLICABLE,
        QuantumResistance.QUANTUM_UNKNOWN,
    ):
        if not certificate.public_key_algorithm and not certificate.signature_algorithm:
            return CertificateRisk.UNKNOWN, legacy, tuple(evidence)
        return CertificateRisk.MEDIUM, legacy, tuple(evidence)
    return CertificateRisk.UNKNOWN, legacy, tuple(evidence)


def _risk_band(score: int) -> CertificateRisk:
    if score >= 81:
        return CertificateRisk.CRITICAL
    if score >= 61:
        return CertificateRisk.HIGH
    if score >= 41:
        return CertificateRisk.MEDIUM
    if score >= 21:
        return CertificateRisk.LOW
    return CertificateRisk.LOW


def calculate_certificate_scores(
    certificate: CertificateSpec,
    *,
    now: datetime | None = None,
) -> tuple[int, int, int, int, int, float, str, tuple[str, ...]]:
    lifecycle = detailed_lifecycle_status(certificate, now)
    resistance = quantum_resistance(certificate)
    legacy = is_legacy_algorithm(certificate)
    weak = weak_key(certificate)

    conventional = 0
    rules: list[str] = []
    if lifecycle in (CertificateLifecycleStatus.EXPIRED, CertificateLifecycleStatus.NOT_YET_VALID):
        conventional += 30
        rules.append("lifecycle-invalid:+30")
    if weak:
        conventional += 35
        rules.append("weak-key:+35")
    if legacy:
        conventional += 30
        rules.append("legacy-signature:+30")
    if certificate.chain_verified is False:
        conventional += 25
        rules.append("invalid-chain:+25")
    conventional = min(100, conventional)

    quantum = 0
    public = quantum_component(certificate.public_key_algorithm)
    signature = quantum_component(certificate.signature_algorithm)
    if public == QuantumResistance.QUANTUM_VULNERABLE:
        quantum += 35
        rules.append("traditional-public-key:+35")
    if signature == QuantumResistance.QUANTUM_VULNERABLE:
        quantum += 30
        rules.append("traditional-signature:+30")
    if certificate.chain_verified is False:
        quantum += 20
        rules.append("vulnerable-issuer-chain:+20")
    if resistance == QuantumResistance.QUANTUM_UNKNOWN:
        quantum += 15
        rules.append("unknown-properties:+15")
    if resistance == QuantumResistance.QUANTUM_SAFE:
        quantum = max(0, quantum - 30)
        rules.append("verified-pqc:-30")
    quantum = min(100, quantum)

    if lifecycle == CertificateLifecycleStatus.EXPIRED:
        lifecycle_score = 100
    elif lifecycle == CertificateLifecycleStatus.NOT_YET_VALID:
        lifecycle_score = 80
    elif lifecycle == CertificateLifecycleStatus.EXPIRING_CRITICAL:
        lifecycle_score = 90
    elif lifecycle == CertificateLifecycleStatus.EXPIRING_HIGH:
        lifecycle_score = 70
    elif lifecycle == CertificateLifecycleStatus.EXPIRING_MEDIUM:
        lifecycle_score = 50
    elif lifecycle == CertificateLifecycleStatus.EXPIRING_LOW:
        lifecycle_score = 30
    elif lifecycle == CertificateLifecycleStatus.VALID:
        lifecycle_score = 10
    else:
        lifecycle_score = 50

    present_fields = sum(bool(value) for value in (
        certificate.subject, certificate.issuer, certificate.serial,
        certificate.public_key_algorithm, certificate.signature_algorithm,
        certificate.not_before, certificate.not_after,
    ))
    data_completeness = present_fields / 6
    if certificate.key_size is not None or certificate.curve:
        data_completeness = min(1.0, data_completeness + 1 / 6)
    if certificate.chain_verified is not None:
        data_completeness = min(1.0, data_completeness + 1 / 6)

    hygiene = 0
    if certificate.is_self_signed:
        hygiene += 20
    if certificate.chain_verified is False:
        hygiene += 30
    if certificate.workloads:
        hygiene -= 10
    if not certificate.workloads:
        hygiene += 25
    hygiene = min(100, max(0, hygiene + (0 if certificate.not_after else 25)))

    overall = round(
        conventional * 0.35
        + quantum * 0.35
        + lifecycle_score * 0.20
        + hygiene * 0.10
    )
    if data_completeness < 0.5:
        confidence = "LOW"
    elif data_completeness < 0.8:
        confidence = "MEDIUM"
    else:
        confidence = "HIGH"
    data_completeness = min(1.0, round(data_completeness, 2))
    return conventional, quantum, lifecycle_score, hygiene, overall, data_completeness, confidence, tuple(rules)


def assess_certificate(certificate: CertificateSpec, now: datetime | None = None) -> CertificateAssessment:
    lifecycle = lifecycle_status(certificate, now)
    lifecycle_band = detailed_lifecycle_status(certificate, now)
    resistance = quantum_resistance(certificate)
    risk, legacy, evidence = classify_risk(certificate, now=now)
    scores = calculate_certificate_scores(certificate, now=now)
    return CertificateAssessment(
        certificate=certificate,
        lifecycle_status=lifecycle,
        lifecycle_band=lifecycle_band,
        quantum_resistance=resistance,
        risk=risk,
        legacy=legacy,
        weak_key=weak_key(certificate),
        currently_secure=False if lifecycle in (CertificateLifecycleStatus.EXPIRED, CertificateLifecycleStatus.NOT_YET_VALID) or legacy else None,
        hndl_sensitive=False,
        evidence=evidence,
        conventional_security_score=scores[0],
        quantum_risk_score=scores[1],
        lifecycle_risk_score=scores[2],
        certificate_hygiene_score=scores[3],
        overall_certificate_risk_score=scores[4],
        data_completeness=scores[5],
        confidence=scores[6],
        scoring_rules=scores[7],
    )


def build_certificate_readiness(
    assessments: tuple[CertificateAssessment, ...],
    *,
    now: datetime | None = None,
) -> CertificateReadiness:
    total = len(assessments)
    if not total:
        return CertificateReadiness()

    assessment_now = now or datetime.now(timezone.utc)
    if assessment_now.tzinfo is None:
        assessment_now = assessment_now.replace(tzinfo=timezone.utc)

    def pct(count: int) -> float:
        return round(count * 100.0 / total, 1)

    unique = len({
        a.certificate.fingerprint or (
            a.certificate.namespace,
            a.certificate.subject,
            a.certificate.issuer,
            a.certificate.serial,
        )
        for a in assessments
    })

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
            QuantumResistance.QUANTUM_SAFE,
            QuantumResistance.QUANTUM_HYBRID,
        )
    )
    insufficient_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_UNKNOWN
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
            CertificateLifecycleStatus.EXPIRING_CRITICAL,
            CertificateLifecycleStatus.EXPIRING_HIGH,
            CertificateLifecycleStatus.EXPIRING_MEDIUM,
            CertificateLifecycleStatus.EXPIRING_LOW,
            CertificateLifecycleStatus.NOT_YET_VALID,
        )
    )
    known_expiration = tuple(
        a for a in assessments if a.certificate.not_after is not None
    )
    def days_until(a: CertificateAssessment) -> float:
        not_after = a.certificate.not_after
        if not_after is None:
            return float("inf")
        if not_after.tzinfo is None:
            not_after = not_after.replace(tzinfo=timezone.utc)
        return (not_after - assessment_now).total_seconds() / 86400
    expiring_7 = sum(
        1 for a in known_expiration
        if 0 <= days_until(a) <= 7
    )
    expiring_30 = sum(
        1 for a in known_expiration
        if 0 <= days_until(a) <= 30
    )
    expiring_60 = sum(
        1 for a in known_expiration
        if 0 <= days_until(a) <= 60
    )
    expiring_90 = sum(
        1 for a in known_expiration
        if 0 <= days_until(a) <= 90
    )
    normalized = tuple(a.certificate.signature_algorithm or "" for a in assessments)
    sha1_count = sum("SHA1" in normalize_algorithm(v) for v in normalized)
    md5_count = sum("MD5" in normalize_algorithm(v) for v in normalized)
    vulnerable_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_VULNERABLE
    )
    safe_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_SAFE
    )
    hybrid_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_HYBRID
    )
    legacy_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_LEGACY
    )
    unknown_count = sum(
        1 for a in assessments
        if a.quantum_resistance == QuantumResistance.QUANTUM_UNKNOWN
    )
    classified_count = safe_count + hybrid_count + vulnerable_count + legacy_count
    namespaces = {a.certificate.namespace for a in assessments}
    workloads = {
        workload
        for a in assessments
        for workload in a.certificate.workloads
    }

    risk_by_namespace: dict[str, dict[str, int]] = {}
    for assessment in assessments:
        namespace = assessment.certificate.namespace
        distribution = risk_by_namespace.setdefault(namespace, {})
        key = assessment.risk.value
        distribution[key] = distribution.get(key, 0) + 1

    weighted_readiness = (
        safe_count * 100
        + hybrid_count * 75
        + legacy_count * 35
        + vulnerable_count * 20
        + unknown_count * 0
    )
    quantum_readiness_score = round(weighted_readiness / total)
    if classified_count == 0:
        quantum_readiness_classification = "UNKNOWN"
    elif quantum_readiness_score >= 80:
        quantum_readiness_classification = "READY"
    elif quantum_readiness_score >= 60:
        quantum_readiness_classification = "PARTIALLY_READY"
    elif quantum_readiness_score >= 40:
        quantum_readiness_classification = "AT_RISK"
    else:
        quantum_readiness_classification = "NOT_READY"
    quantum_readiness_factors = tuple(
        factor for factor in (
            f"{safe_count} quantum-safe certificates"
            if safe_count else "",
            f"{hybrid_count} hybrid certificates"
            if hybrid_count else "",
            f"{vulnerable_count} quantum-vulnerable certificates"
            if vulnerable_count else "",
            f"{legacy_count} legacy certificates"
            if legacy_count else "",
            f"{unknown_count} unknown certificates"
            if unknown_count else "",
        )
        if factor
    )

    return CertificateReadiness(
        total=total,
        unique_certificates=unique,
        namespaces_with_certificates=len(namespaces),
        workloads_with_certificates=len(workloads),
        unclassified_certificates=unknown_count,
        expired_certificates=sum(
            1 for a in assessments
            if a.lifecycle_status == CertificateLifecycleStatus.EXPIRED
        ),
        not_yet_valid_certificates=sum(
            1 for a in assessments
            if a.lifecycle_status == CertificateLifecycleStatus.NOT_YET_VALID
        ),
        expiring_within_7_days=expiring_7,
        expiring_within_30_days=expiring_30,
        expiring_within_60_days=expiring_60,
        expiring_within_90_days=expiring_90,
        certificates_without_expiration_metadata=sum(
            1 for a in assessments if a.certificate.not_after is None
        ),
        weak_key_certificates=sum(1 for a in assessments if a.weak_key),
        deprecated_signature_certificates=sha1_count + md5_count,
        certificates_using_sha1=sha1_count,
        certificates_using_md5=md5_count,
        invalid_certificate_chains=sum(
            1 for a in assessments if a.certificate.chain_verified is False
        ),
        self_signed_certificates=sum(
            1 for a in assessments if a.certificate.is_self_signed is True
        ),
        quantum_safe_certificates=safe_count,
        quantum_hybrid_certificates=hybrid_count,
        quantum_legacy_certificates=legacy_count,
        quantum_unknown_certificates=unknown_count,
        pqc_adoption_percentage=pct(safe_count + hybrid_count),
        quantum_vulnerability_percentage=pct(vulnerable_count),
        quantum_inventory_coverage=round(classified_count * 100.0 / total, 1),
        rsa_percent=pct(rsa_count),
        ecc_percent=pct(ecc_count),
        legacy_percent=pct(legacy_count),
        post_quantum_percent=pct(pq_count),
        insufficient_percent=pct(insufficient_count),
        quantum_vulnerable_count=quantum_vulnerable,
        lifecycle_attention_count=lifecycle_attention,
        hndl_count=sum(1 for a in assessments if a.hndl_sensitive),
        quantum_readiness_score=quantum_readiness_score,
        quantum_readiness_classification=quantum_readiness_classification,
        quantum_readiness_factors=quantum_readiness_factors,
        risk_by_namespace=risk_by_namespace,
    )


def analyze_certificates(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    assessments = tuple(assess_certificate(c) for c in ctx.assessment_certificates)
    detected_at = datetime.now(timezone.utc).isoformat()
    for assessment in assessments:
        certificate = assessment.certificate
        quantum_safe = (
            assessment.quantum_resistance == QuantumResistance.QUANTUM_SAFE
            and assessment.lifecycle_status == CertificateLifecycleStatus.VALID
            and assessment.risk == CertificateRisk.LOW
            and certificate.chain_verified is not False
        )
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
        certificate_id = certificate.fingerprint or certificate.name
        if quantum_safe:
            rule_id = "CERT-QUANTUM-SAFE"
            priority = None
        elif assessment.risk == CertificateRisk.CRITICAL:
            rule_id = "CERT-LIFECYCLE-CRITICAL"
            priority = "IMMEDIATE"
        elif assessment.risk == CertificateRisk.HIGH:
            rule_id = "CERT-QUANTUM-HIGH"
            priority = "SHORT_TERM"
        elif assessment.risk == CertificateRisk.UNKNOWN:
            rule_id = "CERT-METADATA-UNKNOWN"
            priority = "MEDIUM_TERM"
        else:
            rule_id = "CERT-SECURITY-INFO"
            priority = "LONG_TERM"
        builder.add(
            category="CERT",
            certificate_id=certificate_id,
            rule_id=rule_id,
            rule_version=CERTIFICATE_RULE_VERSION,
            remediation_priority=priority,
            detected_at=detected_at,
            severity=Severity.INFO if quantum_safe else severity,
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
            impact=None if quantum_safe else (
                "Current cryptographic compromise or delayed quantum-safe migration "
                "may expose affected services and long-lived confidential data."
            ),
            recommendation=None if quantum_safe else (
                "Renew or replace the certificate, modernize the PKI and TLS stack, "
                "and evaluate standardized ML-DSA, SLH-DSA and ML-KEM migration options."
            ),
            limitation=(
                "Validate end-to-end TLS compatibility, including clients, servers and the trust chain."
                if quantum_safe else
                "X.509 certificate metadata alone does not prove TLS protocol, "
                "client, server, library or PKI quantum readiness."
            ),
            sources=(certificate.source,),
        )
