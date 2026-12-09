from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from kubeoptix_core_ai.analysis.certificates import (
    assess_certificate,
    build_certificate_readiness,
    is_legacy_algorithm,
    lifecycle_status,
    quantum_resistance,
)
from kubeoptix_core_ai.models.certificate import (
    CertificateLifecycleStatus,
    CertificateRisk,
    CertificateSpec,
    QuantumResistance,
)
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.parsers.certificate import parse_certificate_secret
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator


def certificate(**updates):
    values = {
        "name": "example",
        "namespace": "test-ns",
        "secret_name": "example",
        "source": DataSourceRef(
            file_path="/tmp/secret.yaml",
            resource_kind="Secret",
            resource_name="example",
            namespace="test-ns",
        ),
    }
    values.update(updates)
    return CertificateSpec(**values)


def test_certificate_metadata_is_parsed_without_private_key(tmp_path: Path) -> None:
    path = tmp_path / "resources" / "secrets" / "tls-secret.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        yaml.safe_dump({
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": "tls-secret",
                "namespace": "test-ns",
                "annotations": {
                    "kubeoptix.io/certificate-issuer": "Test CA",
                    "kubeoptix.io/certificate-common-name": "api.example",
                    "kubeoptix.io/certificate-public-key-algorithm": "RSA",
                    "kubeoptix.io/certificate-key-size": "2048",
                },
            },
            "type": "kubernetes.io/tls",
            "data": {"tls.key": "SECRET_MUST_NOT_BE_REPORTED"},
        }),
        encoding="utf-8",
    )

    parsed = parse_certificate_secret(path)

    assert parsed is not None
    assert parsed.secret_name == "tls-secret"
    assert parsed.issuer == "Test CA"
    assert parsed.common_name == "api.example"
    assert parsed.public_key_algorithm == "RSA"
    assert parsed.key_size == 2048


def test_expiration_and_expiring_soon_classification() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    expired = certificate(not_after=now - timedelta(days=1))
    soon = certificate(not_after=now + timedelta(days=10))

    assert lifecycle_status(expired, now) == CertificateLifecycleStatus.EXPIRED
    assert lifecycle_status(soon, now) == CertificateLifecycleStatus.EXPIRING_SOON


def test_legacy_sha1_and_weak_rsa_are_classified() -> None:
    weak = certificate(public_key_algorithm="RSA", key_size=1024, signature_algorithm="SHA1WithRSA")

    assert is_legacy_algorithm(weak)
    assert quantum_resistance(weak) == QuantumResistance.QUANTUM_VULNERABLE
    assessment = assess_certificate(weak)
    assert assessment.risk == CertificateRisk.CRITICAL


def test_post_quantum_component_and_unknown_metadata() -> None:
    pq = certificate(public_key_algorithm="ML-DSA-65", signature_algorithm="ML-DSA")
    unknown = certificate()

    assert quantum_resistance(pq) == QuantumResistance.QUANTUM_RESISTANT_COMPONENT
    assert assess_certificate(pq).risk == CertificateRisk.LOW
    assert quantum_resistance(unknown) == QuantumResistance.QUANTUM_NOT_APPLICABLE
    assert assess_certificate(unknown).risk == CertificateRisk.UNKNOWN


def test_readiness_aggregates_percentages_and_risk_by_namespace() -> None:
    rsa = assess_certificate(certificate(public_key_algorithm="RSA", key_size=2048))
    pq = assess_certificate(certificate(public_key_algorithm="ML-DSA-65"))

    readiness = build_certificate_readiness((rsa, pq))

    assert readiness.total == 2
    assert readiness.rsa_percent == 50.0
    assert readiness.post_quantum_percent == 50.0
    assert readiness.quantum_vulnerable_count == 1
    assert readiness.risk_by_namespace["test-ns"]["HIGH"] == 1
