from __future__ import annotations

import base64
import re
import shutil
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

import yaml
import pytest
from PIL import Image, ImageColor

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.discovery.inventory import scan_namespace_files
from kubeoptix_core_ai.discovery.scanner import discover_namespace
from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.analysis.certificates import (
    analyze_certificates,
    assess_certificate,
    build_certificate_readiness,
    detailed_lifecycle_status,
    is_legacy_algorithm,
    lifecycle_status,
    quantum_resistance,
)
from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.certificate import (
    CertificateLifecycleStatus,
    CertificateRisk,
    CertificateSpec,
    QuantumResistance,
)
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.inventory import SecretReference
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle
from kubeoptix_core_ai.parsers.certificate import (
    parse_certificate_metadata,
    parse_certificate_secret,
)
from kubeoptix_core_ai.report.markdown import (
    MarkdownReportGenerator,
    _certificate_assessment_section,
    write_assessment_pdf,
)
from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.report.certificate_dashboard import build_certificate_dashboard, render_certificate_dashboard
from kubeoptix_core_ai.visualization.markdown import embed_markdown_images


@pytest.fixture
def collected_certificates(tmp_path: Path) -> AnalyzerConfig:
    root = tmp_path / "assessment" / "test-ns"
    for kind, name, key, index, expiry in (
        ("secrets", "Certificates", "tls.crt", 1, "Jan  1 00:00:00 2020 GMT"),
        ("secrets", "Certificates", "tls.crt", 2, "Jan  1 00:00:00 2099 GMT"),
        ("routes", "api", "certificate", 1, "Jan  1 00:00:00 2099 GMT"),
        ("configmaps", "ca", "ca.crt", 1, "Jan  1 00:00:00 2099 GMT"),
    ):
        run = "run-b" if kind == "routes" else "run-a"
        path = root / "resources" / "certificates" / run / kind / name / f"{key}-{index}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"namespace=test-ns\nresource={kind}/{name}\nkey={key}\ncertificate_index={index}\n"
            "subject=CN=Certificates,O=Example\nissuer=CN=Example CA\nserial=ABC123\n"
            f"notBefore=Jan  1 00:00:00 2019 GMT\nnotAfter={expiry}\n"
            "sha256 Fingerprint=AA:BB:CC\nX509v3 Subject Alternative Name:\n"
            "    DNS:Certificates.example, DNS:other.example, IP Address:10.0.0.1\n"
            "private_key=PRIVATE_DATA_MUST_NOT_BE_REPORTED\n",
            encoding="utf-8",
        )
    (root / "resources" / "certificates" / "broken.txt").write_text(
        "invalid metadata", encoding="utf-8"
    )
    nodes = tmp_path / "nodes"
    nodes.mkdir()
    return AnalyzerConfig(workloads_base=root.parent, worknodes_path=nodes)


def test_recursive_certificate_ingestion_and_progress(collected_certificates) -> None:
    root = collected_certificates.namespace_path("test-ns")
    paths = discover_namespace(root)
    inventory = scan_namespace_files(root)
    progress: list[tuple[int, int]] = []
    bundle = WorkloadLoader(collected_certificates).load_namespace(
        "test-ns", on_file_processed=lambda done, total: progress.append((done, total))
    )

    assert len(paths.certificate_files) == 5
    assert inventory.files_to_process_count == 5
    assert paths.processable_file_count == 5
    assert progress == [(i, 5) for i in range(1, 6)]
    assert len(bundle.certificates) == 4
    assert len(bundle.parse_errors) == 1
    assert len(bundle.processed_files) == 4
    secrets = [c for c in bundle.certificates if c.source.resource_kind == "Secret"]
    assert {c.certificate_index for c in secrets} == {1, 2}
    assert len({c.name for c in secrets}) == 2
    leaf = next(c for c in secrets if c.certificate_index == 1)
    assert leaf.common_name == "Certificates"
    assert leaf.serial == "ABC123"
    assert leaf.fingerprint == "AA:BB:CC"
    assert leaf.sans == ("DNS:Certificates.example", "DNS:other.example", "IP Address:10.0.0.1")
    assert leaf.not_after == datetime(2020, 1, 1, tzinfo=timezone.utc)
    assert leaf.public_key_algorithm is None
    assert leaf.signature_algorithm is None
    assert leaf.is_self_signed is None
    assert not leaf.usages
    route = next(c for c in bundle.certificates if c.source.resource_kind == "Route")
    assert route.usages == ("Ingress / Route",)
    assert route.usage_confidence == "HIGH"
    assert any(c.source.resource_kind == "ConfigMap" for c in bundle.certificates)


def test_platform_ca_metadata_is_retained_but_not_assessed(
    collected_certificates: AnalyzerConfig,
) -> None:
    root = collected_certificates.namespace_path("test-ns")
    for name in ("openshift-service-ca.crt", "kube-root-ca.crt"):
        path = root / "resources" / "certificates" / "run-a" / "configmaps" / name / "ca.crt-1.txt"
        path.parent.mkdir(parents=True)
        path.write_text(
            f"namespace=test-ns\nresource=configmaps/{name}\nkey=ca.crt\n"
            "certificate_index=1\nsubject=CN=platform\n"
            "notAfter=Jan  1 00:00:00 2020 GMT\n",
            encoding="utf-8",
        )
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    assert len(bundle.context.certificates) == 6
    assert len(bundle.context.assessment_certificates) == 4
    findings = [finding for finding in bundle.analysis.findings if finding.category == "CERT"]
    assert len(findings) == 4
    assert all(finding.sources[0].resource_name not in {
        "openshift-service-ca.crt", "kube-root-ca.crt",
    } for finding in findings)
    markdown = MarkdownReportGenerator("en-US").generate(bundle)
    section = markdown.split("### 10.4. ", 1)[1].split("\n---", 1)[0]
    assert "**Certificates identified:** 4" in section
    assert "excluded from this assessment" in section
    assert "configmaps/openshift-service-ca.crt/ca.crt#1" not in section
    assert "configmaps/kube-root-ca.crt/ca.crt#1" not in section
    appendix = MarkdownReportGenerator("en-US").generate_appendix(bundle)
    assert "configmaps/openshift-service-ca.crt" in appendix


@pytest.mark.parametrize(
    ("locale", "message"),
    [
        ("pt-BR", "Nenhum certificado permanece no escopo"),
        ("en-US", "No certificates remain in scope"),
        ("es-ES", "No quedan certificados en el alcance"),
        ("it-IT", "Nessun certificato rimane nell'ambito"),
    ],
)
def test_only_platform_certificates_report_exclusion(
    collected_certificates: AnalyzerConfig, locale: str, message: str,
) -> None:
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    source = DataSourceRef(
        file_path="platform.yaml", resource_kind="ConfigMap",
        resource_name="openshift-service-ca.crt", namespace="test-ns",
    )
    platform = bundle.context.certificates[0].model_copy(update={"source": source})
    context = type(bundle.context)(
        bundle=bundle.context.bundle.model_copy(update={"certificates": (platform,)}),
        nodes=bundle.context.nodes,
    )
    section = _certificate_assessment_section(context, locale, bundle.generated_at)
    assert message in section
    assert "openshift-service-ca.crt" in section
    assert "| Certificate |" not in section


@pytest.mark.parametrize(
    ("locale", "title", "inventory_title", "unknown", "expired"),
    [
        ("pt-BR", "Segurança de certificados digitais e prontidão quântica", "Inventário de certificados", "Desconhecido", "Expirado"),
        ("en-US", "Digital Certificate Security & Quantum Readiness", "Certificate Inventory", "Unknown", "Expired"),
        ("es-ES", "Seguridad de certificados digitales y preparación cuántica", "Inventario de certificados", "Desconocido", "Caducado"),
        ("it-IT", "Sicurezza dei certificati digitali e preparazione quantistica", "Inventario dei certificati", "Sconosciuto", "Scaduto"),
    ],
)
def test_collected_certificate_report_is_localized(
    collected_certificates, locale, title, inventory_title, unknown, expired,
) -> None:
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    markdown = MarkdownReportGenerator(locale).generate(bundle)
    section = markdown.split("### 10.4. ", 1)[1].split("\n---", 1)[0]
    assert section.startswith(title)
    assert f"#### {inventory_title}" in section
    assert unknown in section
    assert expired in section
    assert "secrets/Certificates/tls.crt#1" in section
    assert "secrets/Certificates/tls.crt#2" in section
    assert "routes/api/certificate#1" in section
    assert "configmaps/ca/ca.crt#1" in section
    assert "Certificates (secrets/Certificates/tls.crt#1)" in section
    assert "AA:BB:CC" not in markdown
    assert "ABC123" not in markdown
    assert "2020-01-01T00:00:00+00:00" in section
    assert "QUANTUM_NOT_APPLICABLE" not in markdown
    assert "QUANTUM_RESISTANT_COMPONENT" not in markdown
    assert "PRIVATE_DATA_MUST_NOT_BE_REPORTED" not in markdown
    if locale != "en-US":
        assert "The certificate is expired." not in section
        assert "Certificate Inventory" not in section
        assert "Unknown" not in section

    empty_ctx = type(bundle.context)(
        bundle=bundle.context.bundle.model_copy(update={"certificates": ()}),
        nodes=bundle.context.nodes,
    )
    empty = _certificate_assessment_section(empty_ctx, locale, bundle.generated_at)
    assert title in empty
    assert "resources/certificates/" in empty
    if locale != "en-US":
        assert "No digital certificate metadata" not in empty


@pytest.mark.parametrize(
    ("status", "color", "label"),
    [
        (QuantumResistance.QUANTUM_SAFE, "#20a15a", "Quantum safe"),
        (QuantumResistance.QUANTUM_HYBRID, "#2775cf", "Hybrid"),
        (QuantumResistance.QUANTUM_VULNERABLE, "#d62727", "Quantum vulnerable"),
        (QuantumResistance.QUANTUM_LEGACY, "#c07116", "Legacy"),
        (QuantumResistance.QUANTUM_UNKNOWN, "#818181", "Unknown"),
        (QuantumResistance.QUANTUM_NOT_APPLICABLE, "#818181", "Unknown"),
    ],
)
def test_certificate_table_status_uses_dashboard_color(
    collected_certificates: AnalyzerConfig,
    monkeypatch: pytest.MonkeyPatch,
    status: QuantumResistance,
    color: str,
    label: str,
) -> None:
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    certificate = bundle.context.certificates[0]
    assessment = assess_certificate(certificate, now=bundle.generated_at).model_copy(
        update={"quantum_resistance": status},
    )
    monkeypatch.setattr(
        "kubeoptix_core_ai.report.markdown.assess_certificate",
        lambda certificate, *, now: assessment,
    )
    section = _certificate_assessment_section(bundle.context, "en-US", bundle.generated_at)
    expected_token = "🟢" if status == QuantumResistance.QUANTUM_SAFE else "🟠"
    assert f"{expected_token} {label}" in section


def test_certificate_status_icons_export_to_pdf(
    collected_certificates: AnalyzerConfig, tmp_path: Path,
) -> None:
    if not shutil.which("pandoc") or not shutil.which("xelatex"):
        pytest.skip("Pandoc and XeLaTeX are required for PDF export")
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    pdf = write_assessment_pdf(bundle, tmp_path / "report", locale="en-US")
    assert pdf.read_bytes().startswith(b"%PDF-")


def test_collector_sha256_fingerprint_key_is_case_insensitive(tmp_path: Path) -> None:
    path = tmp_path / "cert.txt"
    path.write_text(
        "namespace=test-ns\nresource=secrets/tls\nkey=tls.crt\ncertificate_index=1\n"
        "subject=CN=example\nissuer=CN=issuer\n"
        "SHA256 Fingerprint=AA:BB:CC\n",
        encoding="utf-8",
    )
    certificate = parse_certificate_metadata(path, "test-ns")
    assert certificate.fingerprint == "AA:BB:CC"


@pytest.mark.parametrize("bad_value", ["invalid date", "Feb 30 00:00:00 2026 GMT"])
def test_malformed_collector_dates_are_reported(tmp_path: Path, bad_value: str) -> None:
    path = tmp_path / "cert.txt"
    path.write_text(f"resource=secrets/tls\nnotAfter={bad_value}\n", encoding="utf-8")
    with pytest.raises(ParseError, match="Invalid certificate validity date"):
        parse_certificate_metadata(path, "test-ns")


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

    assert quantum_resistance(pq) == QuantumResistance.QUANTUM_SAFE
    assert assess_certificate(pq).risk == CertificateRisk.LOW
    assert quantum_resistance(unknown) == QuantumResistance.QUANTUM_UNKNOWN
    assert assess_certificate(unknown).risk == CertificateRisk.UNKNOWN


@pytest.mark.parametrize("algorithm", ["ML-DSA-65", "SLH-DSA-SHA2-128s"])
def test_valid_quantum_safe_certificate_only_notes_tls_compatibility(algorithm: str) -> None:
    now = datetime.now(timezone.utc)
    pq = certificate(
        public_key_algorithm=algorithm, signature_algorithm=algorithm,
        not_before=now - timedelta(days=1), not_after=now + timedelta(days=120),
    )
    builder = FindingBuilder()
    analyze_certificates(AnalysisContext(
        bundle=NamespaceWorkloadBundle(namespace=pq.namespace, workloads=(), certificates=(pq,)),
        nodes=(),
    ), builder)

    finding, = builder.findings
    assert finding.severity.value == "INFO"
    assert finding.impact is None
    assert finding.recommendation is None
    assert finding.remediation_priority is None
    assert "end-to-end TLS compatibility" in (finding.limitation or "")
    assert all("Shor" not in item.description and "insufficient" not in item.description
               for item in finding.evidence)


def test_readiness_aggregates_percentages_and_risk_by_namespace() -> None:
    rsa = assess_certificate(certificate(public_key_algorithm="RSA", key_size=2048))
    pq = assess_certificate(certificate(
        public_key_algorithm="ML-DSA-65",
        signature_algorithm="ML-DSA-65",
    ))

    readiness = build_certificate_readiness((rsa, pq))

    assert readiness.total == 2
    assert readiness.rsa_percent == 50.0
    assert readiness.post_quantum_percent == 50.0
    assert readiness.quantum_vulnerable_count == 1
    assert readiness.quantum_readiness_score == 60
    assert readiness.quantum_readiness_classification == "PARTIALLY_READY"
    assert readiness.risk_by_namespace["test-ns"]["HIGH"] == 1


def test_certificate_dashboard_expiration_windows_and_unknowns() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    offsets = (-1, 0, 7, 7.5, 30, 60, 90, 91)
    assessments = tuple(
        assess_certificate(
            certificate(not_after=now + timedelta(days=offset), public_key_algorithm="RSA"),
            now=now,
        )
        for offset in offsets
    ) + (assess_certificate(certificate(), now=now),)
    dashboard = build_certificate_dashboard(assessments, now)

    assert list(dashboard.expiration.values()) == [1, 2, 2, 1, 1, 1, 1]
    assert dashboard.quantum["QUANTUM_VULNERABLE"] == 8
    assert dashboard.quantum["QUANTUM_UNKNOWN"] == 1
    assert dashboard.namespaces == (("test-ns", 8, 1, "CRITICAL"),)


def test_certificate_dashboard_layout_preserves_all_classifications(tmp_path: Path) -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    entries = (
        (QuantumResistance.QUANTUM_SAFE, "ML-DSA-65", -1),
        (QuantumResistance.QUANTUM_VULNERABLE, "RSA", 0),
        (QuantumResistance.QUANTUM_VULNERABLE, "ECDSA", 30),
        (QuantumResistance.QUANTUM_HYBRID, "hybrid", 30.5),
        (QuantumResistance.QUANTUM_LEGACY, "legacy", 60),
        (QuantumResistance.QUANTUM_UNKNOWN, None, 90),
        (QuantumResistance.QUANTUM_SAFE, "ML-DSA-65", 91),
        (QuantumResistance.QUANTUM_UNKNOWN, None, None),
    )
    assessments = tuple(
        assess_certificate(
            certificate(
                public_key_algorithm=algorithm,
                not_after=now + timedelta(days=offset) if offset is not None else None,
            ),
            now=now,
        ).model_copy(update={"quantum_resistance": status})
        for status, algorithm, offset in entries
    )
    dashboard = build_certificate_dashboard(assessments, now)
    assert dashboard.algorithms["QUANTUM_VULNERABLE"] == ("ECDSA", "RSA")
    assert dashboard.algorithms["QUANTUM_SAFE"] == ("ML-DSA-65",)
    path = tmp_path / "dashboard.png"
    render_certificate_dashboard(dashboard, path, "pt-BR")

    with Image.open(path) as image:
        assert image.size == (1400, 640)
    svg = ElementTree.parse(path.with_suffix(".svg")).getroot()
    rectangles = svg.findall(".//{http://www.w3.org/2000/svg}rect")
    assert [
        (rect.get("x"), rect.get("y"), rect.get("width"), rect.get("height"))
        for rect in rectangles if rect.get("fill") == "#F8FAFC"
    ] == [("40", "95", "418", "110"), ("491", "95", "418", "110"), ("942", "95", "418", "110")]
    texts = ["".join(node.itertext()) for node in svg.findall(".//{http://www.w3.org/2000/svg}text")]
    assert "Resistente a ataques quânticos: 2 (25%)" in texts
    assert "Vulnerável a ataques quânticos: 2 (25%)" in texts
    assert "Híbrido: 1 (12.5%)" in texts
    assert "Legado: 1 (12.5%)" in texts
    assert "Desconhecido: 2 (25%)" in texts
    assert "Algoritmos: ECDSA, RSA" in texts
    assert "≤ 30 dias" in texts
    assert "Expirado: 1  ·  Vencimento desconhecido: 1" in texts
    bars = [rect for rect in rectangles if rect.get("x") == "740" and rect.get("height") == "16"]
    assert [float(rect.get("width", "0")) for rect in bars] == [490, 490, 490, 490, 490, 245, 490, 245]
    expired_value = next(node for node in svg.findall(".//{http://www.w3.org/2000/svg}text")
                         if node.get("x") == "962" and "".join(node.itertext()) == "1")
    assert expired_value.get("fill") == "#DC2626"


@pytest.mark.parametrize(
    ("locale", "safe_label", "vulnerable_label"),
    [
        ("pt-BR", "Resistente a ataques quânticos", "Vulnerável a ataques quânticos"),
        ("en-US", "Quantum-Safe", "Quantum-Vulnerable"),
        ("es-ES", "Resistente a ataques cuánticos", "Vulnerable a ataques cuánticos"),
        ("it-IT", "Resistente agli attacchi quantistici", "Vulnerabile agli attacchi quantistici"),
    ],
)
def test_certificate_dashboard_empty_data_and_locales(
    tmp_path: Path, locale: str, safe_label: str, vulnerable_label: str,
) -> None:
    dashboard = build_certificate_dashboard((), datetime(2026, 1, 1, tzinfo=timezone.utc))
    path = tmp_path / f"{locale}.png"
    render_certificate_dashboard(dashboard, path, locale)
    svg = ElementTree.parse(path.with_suffix(".svg")).getroot()
    texts = svg.findall(".//{http://www.w3.org/2000/svg}text")
    expired_value = next(node for node in texts if node.get("x") == "962" and "".join(node.itertext()) == "0")
    assert expired_value.get("fill") == "#10B981"
    assert any(f"{safe_label}: 0 (0%)" in "".join(node.itertext()) for node in texts)
    assert any(f"{vulnerable_label}: 0 (0%)" in "".join(node.itertext()) for node in texts)
    if locale == "en-US":
        assert any("Executive dashboard · Certificate classification" in "".join(node.itertext()) for node in texts)


def test_certificate_dashboard_image_and_inventory(
    collected_certificates: AnalyzerConfig, tmp_path: Path,
) -> None:
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    section = _certificate_assessment_section(
        bundle.context, "pt-BR", bundle.generated_at,
        assets_dir=tmp_path / "assets",
    )
    labels = CHARTS_AND_CAPTIONS["pt-BR"]
    figure = labels["figures"]["fig_certificate_dashboard"]
    assert f"![{figure['alt']}][fig-certificate-dashboard]" in section
    assert f"{labels['common']['caption_prefix']}:* {figure['caption']}" in section
    assert (tmp_path / "assets" / "certificate-dashboard.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert "data:image/png;base64," in embed_markdown_images(
        section, markdown_dir=tmp_path, reference_dir=tmp_path / "assets",
    )
    assert "| Certificado | Namespace | Recurso | Workloads | Algoritmo | Válido até |" in section
    assert "| Certificado | Dias restantes | Estado do ciclo de vida | Classificação quântica |" in section
    assert "Chave pública: Desconhecido; Assinatura: Desconhecido" in section
    assert "Impressão digital" not in section
    assert "Número de série" not in section


def test_certificate_icons_use_footer_references_in_generated_report(
    collected_certificates: AnalyzerConfig, tmp_path: Path,
) -> None:
    from tests.test_report_markdown import _validate_with_pandoc

    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    markdown = MarkdownReportGenerator("en-US").generate(bundle)
    assert "data:image/png;base64," not in markdown.split("### 10.4.", 1)[1].split("\n---", 1)[0]
    assert re.search(r"[🟠🟢]", markdown)
    if shutil.which("pandoc"):
        _validate_with_pandoc(markdown, tmp_path)


def test_certificate_inventory_distinguishes_algorithm_components(
    collected_certificates: AnalyzerConfig,
) -> None:
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    certificates = (
        certificate(name="both", public_key_algorithm="RSA", signature_algorithm="sha256WithRSAEncryption"),
        certificate(name="key-only", public_key_algorithm="ML-DSA-65"),
        certificate(name="signature-only", signature_algorithm="ecdsa-with-SHA256"),
    )
    context = type(bundle.context)(
        bundle=bundle.context.bundle.model_copy(update={"certificates": certificates}),
        nodes=bundle.context.nodes,
    )
    section = _certificate_assessment_section(context, "pt-BR", bundle.generated_at)
    assert "Chave pública: RSA; Assinatura: sha256WithRSAEncryption" in section
    assert "Chave pública: ML-DSA-65; Assinatura: Desconhecido" in section
    assert "Chave pública: Desconhecido; Assinatura: ecdsa-with-SHA256" in section


def test_certificate_inventory_uses_evidenced_secret_workloads(
    collected_certificates: AnalyzerConfig,
) -> None:
    bundle = AssessmentPipeline(collected_certificates).run("test-ns", enable_ml=False)
    secret = next(c for c in bundle.context.certificates if c.source.resource_kind == "Secret")
    ref = SecretReference(
        name=secret.source.resource_name, usage="volume", workload="backend", source=secret.source,
    )
    context = type(bundle.context)(
        bundle=bundle.context.bundle.model_copy(update={"secret_references": (ref,)}),
        nodes=bundle.context.nodes,
    )
    section = _certificate_assessment_section(context, "pt-BR", bundle.generated_at)
    secret_row = next(line for line in section.splitlines() if secret.name in line)
    route_row = next(line for line in section.splitlines() if "routes/api/certificate#1" in line)
    assert "| Secret/Certificates | backend |" in secret_row
    assert "| Route/api | Desconhecido |" in route_row


def test_detailed_expiration_bands_are_configurable_and_independent() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    cases = (
        (5, CertificateLifecycleStatus.EXPIRING_CRITICAL),
        (20, CertificateLifecycleStatus.EXPIRING_HIGH),
        (45, CertificateLifecycleStatus.EXPIRING_MEDIUM),
        (75, CertificateLifecycleStatus.EXPIRING_LOW),
        (180, CertificateLifecycleStatus.VALID),
    )
    for days, expected in cases:
        assessed = certificate(not_after=now + timedelta(days=days))
        assert detailed_lifecycle_status(assessed, now) == expected


def test_risk_scores_are_explainable_and_normalized() -> None:
    weak = assess_certificate(certificate(
        public_key_algorithm="RSA",
        key_size=1024,
        signature_algorithm="SHA1WithRSA",
        chain_verified=False,
    ), now=datetime(2026, 1, 1, tzinfo=timezone.utc))

    assert 0 <= weak.conventional_security_score <= 100
    assert 0 <= weak.quantum_risk_score <= 100
    assert 0 <= weak.lifecycle_risk_score <= 100
    assert 0 <= weak.overall_certificate_risk_score <= 100
    assert 0 <= weak.data_completeness <= 1
    assert weak.scoring_rules
    assert weak.risk == CertificateRisk.CRITICAL


def test_mlkem_is_not_treated_as_certificate_signature_safeness() -> None:
    cert = certificate(
        public_key_algorithm="RSA",
        signature_algorithm="ML-KEM-768",
    )
    assert quantum_resistance(cert) == QuantumResistance.QUANTUM_VULNERABLE
