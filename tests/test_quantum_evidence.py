from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from kubeoptix_core_ai.analysis.certificates import assess_certificate, is_legacy_algorithm, quantum_component
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.discovery.inventory import scan_namespace_files
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.models.certificate import QuantumResistance
from kubeoptix_core_ai.models.quantum import Observation, QuantumEvidence, RouteEvidence, TLSProbeObservation
from kubeoptix_core_ai.parsers.quantum import parse_quantum_evidence
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.report.quantum import render_route_tls_observations


def snapshot(collected_at: str, *, algorithm: str = "rsaEncryption", schema_version: int = 2) -> dict:
    return {
        "schema_version": schema_version, "namespace": "sample", "collected_at": collected_at,
        "tls_client": "OpenSSL 3.2.0",
        "certificate_evidence": {"status": "collected", "certificates": [{
            "namespace": "sample", "resource": "secrets/web", "key": "tls.crt",
            "certificate_index": 1, "subject": "CN=web", "issuer": "CN=issuer",
            "not_before": "Jan  1 00:00:00 2025 GMT",
            "not_after": "Jan  1 00:00:00 2030 GMT",
            "serial": "AB", "sha256_fingerprint": "AA:BB",
            "signature_algorithm": "ecdsa-with-SHA256",
            "public_key_algorithm": algorithm, "public_key_details": "(2048 bit)",
            "extensions": {"subject_alternative_name": {"critical": False, "value": ["DNS:web.test"]}},
        }]},
        "tls_probe_summary": {"status": "completed", "eligible": 1, "attempted": 1, "verified": 1, "failed": 0},
        "routes": [{
            "name": "web", "host": "web.example", "tls_termination": "edge",
            "tls_observation": {"status": "verified", "protocol": "TLSv1.3", "cipher": "TLS_AES_256_GCM_SHA384",
                                "key_exchange": "X25519", "verification_error": None},
            "hndl_declarations": {
                "annotations": {"data_classification": "confidential", "confidentiality_years": 10},
                "operator_file": {"data_classification": "internal", "confidentiality_years": 5},
            },
        }],
        "pods": [{"name": "web-pod", "containers": [{"name": "web", "type": "containers",
                 "image": "example/web:v1", "image_id": "sha256:123"}], "hndl_declarations": None}],
        "declared_evidence": [{
            "category": "pki", "subject": "issuer", "status": "passed", "source": "operator",
            "observed_at": "2026-01-02T03:04:05Z",
            "details": {"operation": "revocation", "result": "success", "api_key": "do-not-print"},
            "references": ["report-1", "https://example.test/report?token=do-not-print"],
        }],
        "declared_evidence_coverage": {"pki": "provided"},
        "limitations": ["One connection only"],
    }


def write_run(root: Path, run: str, data: object) -> Path:
    path = root / "sample" / "resources" / "quantum-metadata" / run / "evidence.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def config_for(root: Path) -> AnalyzerConfig:
    nodes = root / "nodes"
    nodes.mkdir(exist_ok=True)
    return AnalyzerConfig(workloads_base=root, worknodes_path=nodes)


def test_latest_snapshot_not_random_id_and_no_cross_run_mixing(tmp_path: Path) -> None:
    write_run(tmp_path, "run-z", snapshot("2025-01-01T00:00:00Z", algorithm="ML-DSA-65"))
    latest = write_run(tmp_path, "run-a", snapshot("2026-01-01T00:00:00Z"))
    config = config_for(tmp_path)
    progress = []
    bundle = WorkloadLoader(config).load_namespace("sample", on_file_processed=lambda n, total: progress.append((n, total)))
    assert scan_namespace_files(tmp_path / "sample").files_to_process_count == 2
    assert progress[-1] == (2, 2)
    assert bundle.quantum_evidence is not None
    assert bundle.quantum_evidence.source_path == str(latest)
    assert len(bundle.certificates) == 1
    cert = bundle.certificates[0]
    assert cert.public_key_algorithm == "rsaEncryption"
    assert cert.signature_algorithm == "ecdsa-with-SHA256"
    assert cert.key_size == 2048
    assert cert.sans == ("DNS:web.test",)
    assert assess_certificate(cert, datetime(2026, 1, 1, tzinfo=timezone.utc)).quantum_resistance == QuantumResistance.QUANTUM_VULNERABLE
    assert not is_legacy_algorithm(cert)


def test_schema_v4_accepts_verified_unverified_and_failed(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z", schema_version=4)
    data["tls_probe_summary"] = {
        "status": "incomplete",
        "eligible": 3,
        "attempted": 3,
        "verified": 1,
        "failed": 2,
    }
    data["routes"][0]["tls_observation"] = {
        "status": "failed",
        "verification_error": None,
        "failure_reason": "connection refused",
        "unverified_observation": {
            "status": "unverified",
            "protocol": "TLSv1.3",
            "cipher": "TLS_AES_256_GCM_SHA384",
        },
    }
    path = write_run(tmp_path, "run-v4", data)

    evidence, certificates = parse_quantum_evidence(path, "sample")

    assert evidence.schema_version == 4
    assert evidence.tls_probe_summary is not None
    assert evidence.tls_probe_summary.verified == 1
    assert evidence.tls_probe_summary.failed == 2
    assert evidence.routes[0].tls_observation.status == "failed"
    assert evidence.routes[0].tls_observation.unverified_observation.status == "unverified"
    assert len(certificates) == 1


def test_quantum_snapshot_is_selected_from_latest_manifest_index(tmp_path: Path) -> None:
    stale = write_run(tmp_path, "run-old", snapshot("2025-01-01T00:00:00Z"))
    latest = write_run(tmp_path, "run-new", snapshot("2026-01-01T00:00:00Z"))
    manifest_dir = tmp_path / "_collection-metadata" / "run-current"
    manifest_dir.mkdir(parents=True)
    (manifest_dir / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "collected_at": "2026-01-01T00:00:00Z",
        "collection_status": "collected",
        "scope": {"namespaces": ["sample"], "expected_artifacts": []},
        "sources": [],
        "artifacts": [{
            "namespace": "sample",
            "path": latest.relative_to(tmp_path).as_posix(),
            "collection_status": "collected",
        }],
    }), encoding="utf-8")

    bundle = WorkloadLoader(config_for(tmp_path)).load_namespace("sample")

    assert bundle.quantum_evidence is not None
    assert bundle.quantum_evidence.source_path == str(latest)
    assert bundle.quantum_evidence.source_path != str(stale)


def test_snapshot_excludes_known_platform_configmaps_only(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    certificates = data["certificate_evidence"]["certificates"]
    original = certificates[0]
    for resource in (
        "configmaps/openshift-service-ca.crt",
        "configmaps/kube-root-ca.crt",
        "configmaps/app-openshift-service-ca.crt",
        "secrets/openshift-service-ca.crt",
    ):
        certificates.append({**original, "resource": resource, "key": "ca.crt"})
    write_run(tmp_path, "run-a", data)
    bundle = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    assert len(bundle.context.certificates) == 5
    assert {cert.source.resource_name for cert in bundle.context.assessment_certificates} == {
        "web", "app-openshift-service-ca.crt", "openshift-service-ca.crt",
    }
    findings = [finding for finding in bundle.analysis.findings if finding.category == "CERT"]
    assert len(findings) == 3
    assert {finding.sources[0].resource_kind for finding in findings} == {"ConfigMap", "Secret"}
    report = MarkdownReportGenerator("en-US").generate(bundle)
    section = report.split("### 10.4. ", 1)[1].split("\n---", 1)[0]
    assert "**Certificates identified:** 3" in section
    assert "configmaps/openshift-service-ca.crt/ca.crt#1" not in section
    assert "configmaps/app-openshift-service-ca.crt/ca.crt#1" in section
    assert "secrets/openshift-service-ca.crt/ca.crt#1" in section


@pytest.mark.parametrize("locale", ["pt-BR", "en-US", "es-ES", "it-IT"])
def test_report_realistic_snapshot_does_not_claim_verified_readiness(tmp_path: Path, locale: str) -> None:
    write_run(tmp_path, "run-a", snapshot("2026-01-01T00:00:00Z", algorithm="id-ecPublicKey"))
    bundle = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    report = MarkdownReportGenerator(locale).generate(bundle)
    section = report.split("### 10.4. ", 1)[1].split("\n---", 1)[0]
    assert "secrets/web/tls.crt#1" in section
    assert "id-ecPublicKey" in section and "ecdsa-with-SHA256" in section
    assert {
        "pt-BR": "| Algoritmo |", "en-US": "| Algorithm |",
        "es-ES": "| Algoritmo |", "it-IT": "| Algoritmo |",
    }[locale] in section
    assert "AA:BB" not in section
    assert "do-not-print" not in report
    assert {
        "pt-BR": "validação independente", "en-US": "independent validation",
        "es-ES": "validación independiente", "it-IT": "verifica indipendente",
    }[locale] in section


@pytest.mark.parametrize(
    ("additional", "expected_status", "protocol", "cipher", "key_exchange", "failure_reason"),
    [
        (None, None, None, None, None, None),
        ({"status": "handshake_or_verification_failed", "failure_reason": "connection refused"},
         "handshake_or_verification_failed", None, None, None, "connection refused"),
        ({"status": "unverified", "protocol": "TLSv1.3", "cipher": "TLS_AES_256_GCM_SHA384",
          "key_exchange": "X25519", "verification_error": "self-signed certificate"},
         "unverified", "TLSv1.3", "TLS_AES_256_GCM_SHA384", "X25519", None),
    ],
)
def test_route_tls_failures_and_additional_observation(
    tmp_path: Path, additional: dict | None, expected_status: str | None,
    protocol: str | None, cipher: str | None, key_exchange: str | None,
    failure_reason: str | None,
) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    observation = {
        "status": "handshake_or_verification_failed",
        "verification_error": "certificate expired",
        "failure_reason": "original probe failed",
    }
    if additional is not None:
        observation["unverified_observation"] = additional
    data["routes"][0]["tls_observation"] = observation
    write_run(tmp_path, "run-a", data)

    bundle = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    evidence = bundle.context.quantum_evidence
    assert evidence is not None
    parsed = evidence.routes[0].tls_observation
    assert parsed is not None
    assert parsed.status == "handshake_or_verification_failed"
    assert parsed.verification_error == "certificate expired"
    assert parsed.failure_reason == "original probe failed"
    if additional is None:
        assert parsed.unverified_observation is None
    else:
        fallback = parsed.unverified_observation
        assert fallback is not None
        assert (fallback.status, fallback.protocol, fallback.cipher, fallback.key_exchange, fallback.failure_reason) == (
            expected_status, protocol, cipher, key_exchange, failure_reason,
        )

    report = MarkdownReportGenerator("en-US").generate(bundle)
    section = report.split("#### Routes and TLS observations", 1)[1].split("\n---", 1)[0]
    assert "certificate expired" in section
    assert "original probe failed" in section
    assert section.count("certificate expired") == 1
    assert section.count("| Route | Host | Termination | Status |") == 1
    assert "| Route | Protocol | Cipher | Key exchange | Certificate signature |" in section
    assert "| web | unknown | unknown | unknown | unknown | unknown | certificate expired | original probe failed |" in section
    assert "weak key" not in section.lower()
    if additional is None:
        assert "Additional unverified observations" not in section
    else:
        fallback_section = section.split("Additional unverified observations", 1)[1]
        assert "does not authenticate the server" in fallback_section
        assert expected_status in fallback_section
        for value in (protocol, cipher, key_exchange, failure_reason, additional.get("verification_error")):
            if value:
                assert value in fallback_section


@pytest.mark.parametrize(
    ("locale", "disclaimer"),
    [
        ("en-US", "does not authenticate the server"),
        ("pt-BR", "não autentica o servidor"),
        ("es-ES", "no autentica al servidor"),
        ("it-IT", "non autentica il server"),
    ],
)
def test_unverified_tls_observation_disclaimer_is_localized(
    tmp_path: Path, locale: str, disclaimer: str,
) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    data["routes"][0]["tls_observation"] = {
        "status": "handshake_or_verification_failed",
        "unverified_observation": {"status": "unverified", "protocol": "TLSv1.3"},
    }
    write_run(tmp_path, "run-a", data)
    bundle = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    assert disclaimer in MarkdownReportGenerator(locale).generate(bundle)


@pytest.mark.parametrize("locale", ["pt-BR", "en-US", "es-ES", "it-IT"])
def test_route_table_only_shows_distinct_diagnostic_fields_and_rows(locale: str) -> None:
    observation = TLSProbeObservation(status="failed", verification_error="timeout", failure_reason="timeout")
    repeated = Observation(**observation.model_dump(), unverified_observation=observation)
    evidence = QuantumEvidence.model_validate({
        "namespace": "demo", "collected_at": "2026-01-01T00:00:00Z", "schema_version": 2,
        "source_path": "snapshot.json", "certificate_status": "not_collected",
        "routes": (RouteEvidence(name="route-a", tls_observation=repeated),),
    })
    section = render_route_tls_observations(evidence, locale)
    assert section.count("timeout") == 1
    assert "| timeout | — |" in section
    assert section.count("| route-a |") == 2  # status and diagnostics, no additional table

    changed = repeated.model_copy(update={"unverified_observation": observation.model_copy(
        update={"failure_reason": "different reason"},
    )})
    mixed = evidence.model_copy(update={"routes": (*evidence.routes, RouteEvidence(name="route-b", tls_observation=changed))})
    section = render_route_tls_observations(mixed, locale)
    assert section.count("| route-a |") == 2 and section.count("| route-b |") == 3
    assert "| timeout | different reason |" in section


def test_route_without_tls_observation_is_unknown(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    data["routes"][0]["tls_observation"] = None
    write_run(tmp_path, "run-a", data)
    bundle = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    assert bundle.context.quantum_evidence.routes[0].tls_observation is None
    report = MarkdownReportGenerator("en-US").generate(bundle)
    section = report.split("#### Routes and TLS observations", 1)[1].split("\n---", 1)[0]
    assert "unknown" in section
    assert "weak key" not in section.lower()
    assert "Additional unverified observations" not in section


def test_route_timeout_reason_is_reported_without_certificate_metadata(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    data["certificate_evidence"] = {"status": "not_collected", "certificates": []}
    data["routes"][0]["tls_observation"] = {
        "status": "timeout", "verification_error": None, "failure_reason": "TLS probe timed out",
    }
    write_run(tmp_path, "run-a", data)
    bundle = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    evidence = bundle.context.quantum_evidence
    assert evidence is not None
    observation = evidence.routes[0].tls_observation
    assert observation is not None
    assert observation.failure_reason == "TLS probe timed out"
    section = MarkdownReportGenerator("en-US").generate(bundle).split(
        "#### Routes and TLS observations", 1,
    )[1].split("\n---", 1)[0]
    assert "timeout" in section and "TLS probe timed out" in section
    assert "weak key" not in section.lower()


def test_harvester_schema_v3_nested_certificate_metadata_is_ingested(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z", algorithm="rsaEncryption")
    data["schema_version"] = 3
    data["tls_probe_enabled"] = True
    data["readiness_summary"] = {
        "status": "insufficient_metadata",
        "required_validation_coverage_percent": 0.0,
        "required_validations": ["clients", "servers", "tls_libraries", "pki"],
        "readiness_assessed": False,
    }
    record = data["certificate_evidence"]["certificates"][0]
    record["certificate_format"] = "PEM"
    record["public_key_oid"] = "1.2.840.113549.1.1.1"
    record["signature_algorithm_oid"] = "1.2.840.10045.4.3.2"
    record["validity"] = {
        "not_before": record["not_before"],
        "not_after": record["not_after"],
        "expiration_status": "VALID",
    }
    record["cryptographic_metadata"] = {
        "public_key_algorithm": "RSA",
        "public_key_size": 2048,
        "signature_algorithm": "ECDSA",
        "signature_hash_algorithm": "SHA-256",
        "named_curve": None,
        "public_key_oid": record["public_key_oid"],
        "signature_algorithm_oid": record["signature_algorithm_oid"],
    }
    record["chain_metadata"] = {
        "is_self_signed": False,
        "chain_validation_status": "unknown",
    }

    write_run(tmp_path, "run-v3", data)
    bundle = WorkloadLoader(config_for(tmp_path)).load_namespace("sample")

    assert bundle.quantum_evidence is not None
    assert bundle.quantum_evidence.schema_version == 3
    assert bundle.quantum_evidence.tls_probe_enabled is True
    assert bundle.quantum_evidence.readiness_summary["readiness_assessed"] is False
    assert len(bundle.certificates) == 1
    certificate = bundle.certificates[0]
    assert certificate.public_key_algorithm == "RSA"
    assert certificate.signature_algorithm == "ECDSA"
    assert certificate.key_size == 2048
    assert certificate.public_key_oid == "1.2.840.113549.1.1.1"
    assert certificate.signature_algorithm_oid == "1.2.840.10045.4.3.2"


def test_snapshot_secret_certificates_keep_workload_references(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    certificate = data["certificate_evidence"]["certificates"][0]
    data["certificate_evidence"]["certificates"].extend((
        {**certificate, "resource": "secrets/unreferenced"},
        {**certificate, "resource": "routes/web", "key": "certificate"},
    ))
    write_run(tmp_path, "run-a", data)

    workload_path = tmp_path / "sample/apps/web/deployments/web.yaml"
    workload_path.parent.mkdir(parents=True)
    workload_path.write_text(
        """\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  namespace: sample
spec:
  selector:
    matchLabels:
      app: web
  template:
    metadata:
      labels:
        app: web
    spec:
      containers:
        - name: web
          image: example/web:v1
      volumes:
        - name: tls
          secret:
            secretName: web
""",
        encoding="utf-8",
    )

    bundle = WorkloadLoader(config_for(tmp_path)).load_namespace("sample")

    by_resource = {
        f"{certificate.source.resource_kind}/{certificate.secret_name}": certificate
        for certificate in bundle.certificates
    }
    assert bundle.secret_references[0].name == "web"
    assert bundle.secret_references[0].workload == "web"
    assert by_resource["Secret/web"].workloads == ("web",)
    assert by_resource["Secret/unreferenced"].workloads == ()
    assert by_resource["Route/web"].workloads == ()


@pytest.mark.parametrize("invalid", ["invalid", "tie", "wrong-namespace"])
def test_ambiguous_or_invalid_snapshot_never_falls_back_to_older(tmp_path: Path, invalid: str) -> None:
    write_run(tmp_path, "run-a", snapshot("2026-01-01T00:00:00Z"))
    value = snapshot("2026-01-01T00:00:00Z")
    if invalid == "invalid":
        value["collected_at"] = "invalid"
    if invalid == "wrong-namespace":
        value["namespace"] = "other"
    write_run(tmp_path, "run-b", value)
    bundle = WorkloadLoader(config_for(tmp_path)).load_namespace("sample")
    assert bundle.quantum_evidence is None
    assert bundle.quantum_evidence_error
    assert not bundle.certificates
    assert bundle.parse_errors


def test_uncollected_certificates_are_not_replaced_by_old_files(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    data["certificate_evidence"] = {"status": "not_collected", "certificates": []}
    write_run(tmp_path, "run-a", data)
    old = tmp_path / "sample/resources/certificates/run-old/secrets/web/tls.crt-1.txt"
    old.parent.mkdir(parents=True)
    old.write_text("namespace=sample\nresource=secrets/web\nsubject=CN=old\n", encoding="utf-8")
    bundle = WorkloadLoader(config_for(tmp_path)).load_namespace("sample")
    assert bundle.quantum_evidence is not None
    assert bundle.quantum_evidence.certificate_status == "not_collected"
    assert not bundle.certificates
    assessment = AssessmentPipeline(config_for(tmp_path)).run("sample", enable_ml=False)
    report = MarkdownReportGenerator("pt-BR").generate(assessment)
    section = report.split("### 10.4. ", 1)[1].split("\n---", 1)[0]
    assert "**Estado da coleta de certificados:** Não coletados" in section
    assert "**Certificados identificados:** 0" not in section


@pytest.mark.parametrize(
    ("algorithm", "expected"),
    [
        ("id-ecPublicKey", QuantumResistance.QUANTUM_VULNERABLE),
        ("ecdsa-with-SHA256", QuantumResistance.QUANTUM_VULNERABLE),
        ("dsa_with_SHA256", QuantumResistance.QUANTUM_VULNERABLE),
        ("ML-DSA-65", QuantumResistance.QUANTUM_RESISTANT_COMPONENT),
        ("SHA-256", QuantumResistance.QUANTUM_NOT_APPLICABLE),
        (None, QuantumResistance.QUANTUM_NOT_APPLICABLE),
    ],
)
def test_certificate_components_classified_separately(algorithm, expected) -> None:
    assert quantum_component(algorithm) == expected


def test_snapshot_mixed_classical_key_and_pq_signature_is_not_pq_ready(tmp_path: Path) -> None:
    data = snapshot("2026-01-01T00:00:00Z")
    data["certificate_evidence"]["certificates"][0]["signature_algorithm"] = "ML-DSA-65"
    write_run(tmp_path, "run-a", data)
    cert, = WorkloadLoader(config_for(tmp_path)).load_namespace("sample").certificates
    assert assess_certificate(cert).quantum_resistance == QuantumResistance.QUANTUM_VULNERABLE


@pytest.mark.parametrize("algorithm", ["ML-DSA-65", "SLH-DSA-SHA2-128s"])
def test_post_quantum_certificate_snapshot_is_classified_safe(
    tmp_path: Path, algorithm: str,
) -> None:
    data = snapshot("2026-01-01T00:00:00Z", algorithm=algorithm)
    record = data["certificate_evidence"]["certificates"][0]
    record["public_key_algorithm"] = algorithm
    record["signature_algorithm"] = algorithm
    write_run(tmp_path, "run-a", data)

    cert, = WorkloadLoader(config_for(tmp_path)).load_namespace("sample").certificates

    assert assess_certificate(cert).quantum_resistance == QuantumResistance.QUANTUM_SAFE
