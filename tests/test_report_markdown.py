"""Testes do gerador de relatório Markdown."""

from __future__ import annotations

import shutil
import json
import re
import subprocess
import base64
from collections import Counter
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import yaml
from PIL import Image

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.report.finding_groups import finding_section_ids
from kubeoptix_core_ai.report.i18n import SUPPORTED_LOCALES
from kubeoptix_core_ai.report.markdown import (
    REPORT_FILE_ENCODING,
    REPORT_FILE_LANGUAGE,
    _REDHAT_TECHNICAL_DOCUMENTATION,
    _SUPPLEMENTARY_TECHNICAL_DOCUMENTATION,
    MarkdownReportGenerator,
    write_assessment_report,
)
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    CollectionState,
    Confidence,
    EvidenceProvenance,
    TemporalScope,
)
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import HPASpec
from scripts.benchmark_report_structure import benchmark_report_structure

from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"
OTHER_NAMESPACE = "other-ns-prd"


@pytest.fixture
def analysis_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    ns = base / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )
    pods = ns / "resources" / "pods"
    pods.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods / "pod.yaml")
    metrics = ns / "resources" / "pods.metrics.k8s.io"
    metrics.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_metrics_backend_acesso_app.yaml", metrics / "m.yaml")

    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


def test_markdown_report_structure(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    assert md.startswith("---\n")
    assert f"lang: {REPORT_FILE_LANGUAGE}\n" in md
    assert "babel-lang: brazil\n" in md
    assert "# Relatório de Assessment" in md
    assert "## 1. Sumário executivo" in md
    assert "## 2. Plano de ação" in md
    assert "## 3. Arquitetura reversa e redistribuição" in md
    assert "## 4. Inventário de namespaces e workloads" in md
    assert "## 5. Recursos de CPU e memória" in md
    assert "## 7. Observabilidade (métricas, logs, monitoramento)" in md
    assert "## 8. Referências utilizadas" in md
    assert "backend-acesso-app" in md
    assert "| Namespace | Data de geração |" in md
    assert "**Fonte dos dados:**" in md
    assert "request" in md.lower()
    assert "PodMetrics" in md or "uso real" in md.lower()
    assert "Principais achados" in md
    assert "Pool de scheduling relevante" in md
    assert "### 4.3 Worknodes e topologia" in md
    assert "| Nó | Pool | Região | Zona | Datacenter | Papel | Recursos alloc |" in md
    assert "### 4.4 Distribuição observada por datacenter" in md
    assert "Estado da coleta e qualidade da evidência" in md
    assert "### Perfis declarados de containers" in md
    assert "### HPA (Horizontal Pod Autoscaler)" in md
    assert "| Métrica | Request | Limit | Razão |" in md
    assert (
        "Os valores sugeridos reproduzem apenas requests e limits declarados nos "
        "manifests do assessment." in md
    )


def test_markdown_renders_collection_provenance_and_snapshot_scope(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    metadata = CollectionMetadata(
        domain="PodMetrics",
        state=CollectionState.PARTIAL,
        collected_at="2026-12-18T10:00:00-03:00",
        temporal_scope=TemporalScope.SNAPSHOT,
        provenance=(
            EvidenceProvenance(
                source_file="resources/pods.metrics.k8s.io/metrics.yaml",
                field_path="items[0].containers[0].usage.cpu",
            ),
        ),
        completeness=0.5,
        confidence=Confidence.MEDIUM,
        limitation="Métrica pontual.",
    )
    report = bundle.analysis.model_copy(
        update={
            "collection_metadata": (
                metadata,
                CollectionMetadata(
                    domain="unsupported_api",
                    state=CollectionState.NOT_AVAILABLE,
                ),
            )
        }
    )
    bundle = replace(bundle, analysis=report)

    markdown = MarkdownReportGenerator("pt-BR").generate(bundle)

    assert "| PodMetrics | Parcial |" in markdown
    assert "| unsupported_api | Não disponível |" in markdown
    assert "metrics.yaml" in markdown
    assert "items[0].containers[0].usage.cpu" in markdown
    assert "Snapshot pontual" in markdown
    assert "Estado da evidência" in markdown


def test_resource_configuration_suggestions_use_declared_values_only(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    start = md.index("### Perfis declarados de containers")
    end = md.index("### HPA (Horizontal Pod Autoscaler)", start)
    suggestions = md[start:end]

    assert "| **CPU** | `350m` | `700m` | 2,0x |" in suggestions
    assert "| **Memória** | `384Mi` | `2Gi` | 5,3x |" in suggestions
    assert "```yaml" not in suggestions
    assert "resources:" not in suggestions
    assert "6365928n" not in suggestions
    assert "841428Ki" not in suggestions


def test_resource_suggestions_mark_missing_values_without_inventing_them(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    workload = bundle.context.workloads[0]
    container = workload.containers[0].model_copy(update={"cpu_request": None})
    workload = workload.model_copy(update={"containers": (container,)})
    workload_bundle = bundle.context.bundle.model_copy(update={"workloads": (workload,)})
    context = replace(bundle.context, bundle=workload_bundle)
    bundle = replace(bundle, context=context)

    md = MarkdownReportGenerator().generate(bundle)
    start = md.index("### Perfis declarados de containers")
    end = md.index("### HPA (Horizontal Pod Autoscaler)", start)
    suggestions = md[start:end]

    assert "| **CPU** | — | `700m` | — |" in suggestions
    assert "| **Memória** | `384Mi` | `2Gi` | 5,3x |" in suggestions
    assert "```yaml" not in suggestions


def test_container_profiles_deduplicate_and_preserve_distinct_values(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    original = bundle.context.workloads[0]
    same = original.model_copy(update={"name": "other-app"})
    changed_container = original.containers[0].model_copy(update={"cpu_request": None})
    changed = original.model_copy(update={"name": "third-app", "containers": (changed_container,)})
    workload_bundle = bundle.context.bundle.model_copy(update={"workloads": (original, same, changed)})
    bundle = replace(bundle, context=replace(bundle.context, bundle=workload_bundle))

    markdown = MarkdownReportGenerator("en-US").generate(bundle)
    profiles = markdown.split("### Declared container profiles", 1)[1].split(
        "### HPA (Horizontal Pod Autoscaler)", 1
    )[0]
    assert profiles.count("#### Profile `P-") == 2
    first, second = profiles.split("#### Profile `P-02`", 1)
    assert "`backend-acesso-app`, `other-app`" in first
    assert "`third-app`" in second
    assert "`350m`" in first
    assert "`700m`" in first
    assert "```yaml" not in profiles
    assert "resources:" not in profiles


def test_executive_summary_counts_and_orders_actual_severities(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    sample = bundle.analysis.findings[0]
    findings = tuple(
        sample.model_copy(update={"id": f"RES-TEST-{i:03d}", "severity": severity, "analysis": f"finding-{i}"})
        for i, severity in enumerate((Severity.LOW, Severity.MEDIUM, Severity.CRITICAL, Severity.HIGH), 1)
    )
    bundle = replace(bundle, analysis=bundle.analysis.model_copy(update={"findings": findings}))
    markdown = MarkdownReportGenerator("en-US").generate(bundle)
    summary = markdown.split("## 1.", 1)[1].split("## 2.", 1)[0]
    assert "| **4** | **1** | **1** | **1** | **1** |" in summary
    entries = [line for line in summary.splitlines() if line.startswith("1. ")]
    assert [line[3:4] for line in entries] == ["🔴", "🟠", "🟡", "🔵"]
    assert all(f"finding-{number}" in line for number, line in zip((3, 4, 2, 1), entries))


def test_hpa_suggestion_reproduces_only_supported_assessment_values(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    workload = bundle.context.workloads[0]
    hpa = HPASpec(
        name="backend-hpa",
        min_replicas=2,
        max_replicas=6,
        target_workload_name=workload.name,
        target_workload_kind="Deployment",
        metrics=["cpu:75%", "memory:80%"],
        source=workload.source,
    )
    workload = workload.model_copy(update={"hpa": hpa})
    workload_bundle = bundle.context.bundle.model_copy(update={"workloads": (workload,)})
    bundle = replace(bundle, context=replace(bundle.context, bundle=workload_bundle))

    markdown = MarkdownReportGenerator().generate(bundle)

    assert "kind: HorizontalPodAutoscaler" in markdown
    assert "apiVersion: autoscaling/v2" in markdown
    assert "  minReplicas: 2" in markdown
    assert "  maxReplicas: 6" in markdown
    assert "averageUtilization: 75" in markdown
    assert "averageUtilization: 80" in markdown
    assert "Justificativa:" in markdown
    hpa_yaml = markdown.split("### HPA (Horizontal Pod Autoscaler)", 1)[1]
    hpa_yaml = hpa_yaml.split("```yaml\n", 1)[1].split("\n```", 1)[0]
    manifest = yaml.safe_load(hpa_yaml)
    assert manifest["apiVersion"] == "autoscaling/v2"
    assert manifest["kind"] == "HorizontalPodAutoscaler"
    assert manifest["spec"]["scaleTargetRef"]["kind"] == "Deployment"
    assert manifest["spec"]["metrics"][0]["resource"]["name"] == "cpu"


def test_hpa_without_evidence_does_not_invent_configuration(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)

    markdown = MarkdownReportGenerator().generate(bundle)

    assert "Nenhum HPA foi identificado." in markdown
    assert "kind: HorizontalPodAutoscaler" not in markdown
    assert "minReplicas: 1" not in markdown
    assert "maxReplicas: 3" not in markdown


@pytest.mark.parametrize(
    (
        "locale",
        "title",
        "summary",
        "action_plan",
        "resource_heading",
        "resource_description",
        "resource_labels",
        "workload_label",
        "container_label",
    ),
    [
        (
            "en-US",
            "Assessment Report",
            "Executive summary",
            "Action plan",
            "Kubernetes/OpenShift configuration suggestions",
            "Suggested values reproduce only requests and limits declared in the assessment manifests. Usage metrics are point-in-time snapshots and cannot be used to calculate new sizing values; undeclared fields are marked unavailable and omitted from the YAML.",
            "| Field | Assessment value |",
            "Workload:",
            "Container:",
        ),
        (
            "es-ES",
            "Informe de evaluación",
            "Resumen ejecutivo",
            "Plan de acción",
            "Sugerencias de configuración de Kubernetes/OpenShift",
            "Los valores sugeridos reproducen únicamente los requests y limits declarados en los manifiestos de la evaluación. Las métricas de uso son instantáneas puntuales y no permiten calcular nuevos valores de dimensionamiento; los campos no declarados se indican como no disponibles y se omiten del YAML.",
            "| Campo | Valor en la evaluación |",
            "Workload:",
            "Contenedor:",
        ),
        (
            "it-IT",
            "Rapporto di valutazione",
            "Riepilogo esecutivo",
            "Piano d'azione",
            "Suggerimenti di configurazione Kubernetes/OpenShift",
            "I valori suggeriti riproducono esclusivamente request e limit dichiarati nei manifest dell'assessment. Le metriche di utilizzo sono snapshot puntuali e non consentono di calcolare nuovi valori di dimensionamento; i campi non dichiarati sono indicati come non disponibili e omessi dal YAML.",
            "| Campo | Valore nell'assessment |",
            "Workload:",
            "Container:",
        ),
    ],
)
def test_markdown_report_is_fully_localized(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
    title: str,
    summary: str,
    action_plan: str,
    resource_heading: str,
    resource_description: str,
    resource_labels: str,
    workload_label: str,
    container_label: str,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator(locale).generate(bundle)

    assert f"lang: {locale}" in md
    assert f"# {title}" in md
    assert f"## 1. {summary}" in md
    assert f"## 2. {action_plan}" in md
    profile_headings = {"en-US": "Declared container profiles", "es-ES": "Perfiles declarados de contenedores", "it-IT": "Profili dichiarati dei container"}
    assert f"### {profile_headings[locale]}" in md
    assert resource_description in md
    assert "#### " in md and "`P-01`" in md
    assert "`P-01`" in md
    assert "### HPA (Horizontal Pod Autoscaler)" in md
    assert "Nenhum HPA foi identificado." not in md
    assert "Os valores sugeridos reproduzem apenas" not in md
    assert "snapshots puntuais" not in md
    impact_labels = {
        "en-US": "Potential impact",
        "es-ES": "Impacto potencial",
        "it-IT": "Impatto potenziale",
    }
    assert f"**{impact_labels[locale]}:**" in md
    for portuguese_text in (
        "Este relatório foi produzido",
        "foi analisado com",
        "Tipos de artefato considerados",
        "Nenhum conteúdo de Secret",
        "Diagrama gerado a partir",
        "Uso real é",
        "**Evidências:**",
        "**Análise:**",
        "**Recomendação:**",
        "| Prioridade | Ação |",
        "Fontes consultadas para fundamentar",
    ):
        assert portuguese_text not in md


def test_markdown_distinguishes_usage_from_request(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    assert "request" in md.lower() and ("limit" in md.lower() or "PodMetrics" in md)
    assert "uso real" in md.lower() or "PodMetrics" in md


def test_write_assessment_report_filename(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    out = tmp_path / "output"
    path = write_assessment_report(bundle, out)

    assert path == out / f"ml-{EXAMPLE_NAMESPACE}.md"
    assert path.is_file()
    raw = path.read_bytes()
    content = raw.decode("utf-8")
    assert content.startswith("---\n")
    assert f"lang: {REPORT_FILE_LANGUAGE}\n" in content
    assert "# Relatório de Assessment" in content
    assert "Relatório" in content
    assert "Análise" in content or "análise" in content.lower()


def test_write_assessment_report_utf8_encoding(analysis_tree: Path, tmp_path: Path) -> None:
    assert REPORT_FILE_ENCODING == "utf-8"
    assert REPORT_FILE_LANGUAGE == "pt-BR"

    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    path = write_assessment_report(bundle, tmp_path / "out")

    raw = path.read_bytes()
    assert raw.decode("utf-8")  # levanta UnicodeDecodeError se não for UTF-8
    assert not raw.startswith(b"\xff\xfe")
    assert not raw.startswith(b"\xfe\xff")


def test_references_section(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    refs_start = md.index("## 8. Referências utilizadas")
    refs = md[refs_start:]

    assert "### Documentação técnica — Red Hat" in refs
    assert "### Documentação técnica complementar (upstream)" in refs
    assert "### Referências bibliográficas — Red Hat" in refs
    assert "### Referências bibliográficas complementares" in refs
    assert "### Ferramentas e métodos analíticos" in refs
    assert "drawsvg" in refs
    assert "resvg-py" in refs
    assert "Scikit-learn" in refs
    assert "Isolation Forest" in refs
    assert (
        "| CPU e memória (requests/limits) | "
        "[Red Hat OpenShift — Recursos de computação para scheduling]"
        "(https://docs.openshift.com/container-platform/latest/nodes/scheduling/nodes-scheduler-compute-resources.html) |"
    ) in refs
    assert "docs.openshift.com" in refs
    assert "OpenShift for Developers" in refs
    assert "Kubernetes Patterns" in refs
    assert "Site Reliability Engineering" in refs
    assert refs.startswith("## 8. Referências utilizadas")


def test_action_plan_section(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    assert "## 2. Plano de ação" in md
    assert "Lista consolidada" in md or "Prioridade" in md
    assert "| Prioridade | Ação |" in md

    section_ids = finding_section_ids(bundle.analysis.findings)
    assert section_ids


def test_structure_benchmark_accepts_new_report_order(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    path = tmp_path / "report.md"
    path.write_text(MarkdownReportGenerator("pt-BR").generate(bundle), encoding="utf-8")
    metrics = benchmark_report_structure(path, path)
    assert metrics["structure_score"] == 1.0
    assert metrics["sections_expected"] == 9
    assert metrics["architecture_ok"] is True


def _validate_with_pandoc(markdown: str, directory: Path) -> tuple[list[tuple[int, str]], list[str], list[str]]:
    result = subprocess.run(
        ["pandoc", "--from=gfm", "--to=json"],
        input=markdown, check=True, capture_output=True, text=True,
    )
    document = json.loads(result.stdout)
    headers: list[tuple[int, str]] = []
    header_texts: list[str] = []
    links: list[str] = []
    images: list[str] = []

    def visit(value: object) -> None:
        if isinstance(value, dict):
            kind = value.get("t")
            content = value.get("c")
            if kind == "Header":
                headers.append((content[0], content[1][0]))
                header_texts.append(json.dumps(content[2], ensure_ascii=False))
            elif kind == "Table":
                assert len(content[2]) <= 7, "table has more than seven columns"
            elif kind in ("Link", "Image"):
                (links if kind == "Link" else images).append(content[2][0])
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(document)
    ids = [anchor for _, anchor in headers]
    assert len(ids) == len(set(ids)), "duplicate identifiers"
    assert len(header_texts) == len(set(header_texts)), "ambiguous duplicate headings"
    for link in links:
        parsed = urlsplit(link)
        if not parsed.scheme and not parsed.netloc:
            if parsed.path:
                assert (directory / unquote(parsed.path)).is_file(), link
            elif parsed.fragment:
                assert unquote(parsed.fragment) in ids, link
    for image in images:
        parsed = urlsplit(image)
        if not parsed.scheme and not parsed.netloc:
            assert (directory / unquote(parsed.path)).is_file(), image
    return headers, links, images


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_report_navigation_and_assets_match_pandoc(
    analysis_tree: Path, tmp_path: Path, locale: str,
) -> None:
    if not shutil.which("pandoc"):
        pytest.skip("Pandoc is required to validate the GFM renderer")
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    path = write_assessment_report(bundle, tmp_path / locale, inline_images=False, locale=locale)
    markdown = path.read_text(encoding="utf-8")
    headers, links, images = _validate_with_pandoc(markdown, path.parent)
    assert images
    documentation = _REDHAT_TECHNICAL_DOCUMENTATION + _SUPPLEMENTARY_TECHNICAL_DOCUMENTATION
    assert {url for _, _, url in documentation}.issubset(links)
    assert "{REPORT_NAVIGATION}" not in markdown
    major_ids = {anchor for level, anchor in headers if level == 2}
    major_headings = re.findall(r"^## (.+)$", markdown, re.MULTILINE)
    assert [heading.split(".", 1)[0] for heading in major_headings] == list("123456789")
    navigation = markdown.split("\n## ", 1)[0]
    fragment_counts = Counter(unquote(anchor) for anchor in re.findall(r"\]\(#([^)]+)\)", navigation))
    assert all(fragment_counts[anchor] >= 1 for anchor in major_ids)
    appendix = markdown.split("## 9.", 1)[1]
    appendix_headers = [anchor for level, anchor in headers if level == 3 and anchor.startswith(
        ("detalhes-técnicos", "technical-details", "detalles-técnicos", "dettagli-tecnici")
    )]
    assert len(appendix_headers) >= 2
    for anchor in appendix_headers:
        assert sum(unquote(urlsplit(link).fragment) == anchor for link in links) >= 1
    appendix_sections = re.split(r"(?m)^### ", appendix)[1:]
    assert len(appendix_sections) == len(appendix_headers)
    for appendix_section in appendix_sections:
        backlink = re.search(r"\]\(#([^)]+)\)", appendix_section)
        assert backlink and unquote(backlink.group(1)) in major_ids
    main, appendix = markdown.split("## 9.", 1)
    assert "#### " in main and "`P-01`" in main
    assert "| `backend-acesso-app` | Deployment |" in main
    assert "resources.requests.cpu" not in appendix
    assert "containers[0].usage.memory" in appendix
    assert "containers[0].usage.memory" not in main
    main_section = markdown.split("\n## 1.", 1)[1].split("\n## 2.", 1)[0]
    assert "Report navigation" not in main_section
    assert "| `backend-acesso-app` | Deployment |" not in main_section
    for line in markdown.splitlines():
        if re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line):
            assert line.count("|") - 1 <= 7


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_inline_images_are_references_at_eof(
    analysis_tree: Path, tmp_path: Path, locale: str,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    path = write_assessment_report(bundle, tmp_path / locale, locale=locale)
    markdown = path.read_text(encoding="utf-8")
    from tests.test_report_markdown_pure import assert_pure_markdown

    assert_pure_markdown(markdown)
    for line in markdown.splitlines():
        if re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line):
            assert line.count("|") - 1 <= 7
    assert "![" in markdown
    assert "[fig-capacity]" in markdown and "[fig-qos]" in markdown and "[fig-arch]" in markdown
    data_lines = [line for line in markdown.splitlines() if "data:image/png;base64," in line]
    assert data_lines and all(re.fullmatch(r"\[fig-[^]]+\]: data:image/png;base64,[A-Za-z0-9+/=]+", line) for line in data_lines)
    for line in data_lines:
        with Image.open(BytesIO(base64.b64decode(line.split(",", 1)[1]))) as image:
            assert image.size == (1600, 900) or (
                image.size == (16, 9) and image.info["dpi"][0] == pytest.approx(200, abs=1)
            )
            assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
    first = markdown.index(data_lines[0])
    assert all(not line or line in data_lines for line in markdown[first:].splitlines())
    if shutil.which("pandoc"):
        _validate_with_pandoc(markdown, path.parent)


def test_grouped_findings_link_to_their_pandoc_heading(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    if not shutil.which("pandoc"):
        pytest.skip("Pandoc is required to validate the GFM renderer")
    deployment = analysis_tree / EXAMPLE_NAMESPACE / "apps" / "backend-acesso-app" / "deployments" / "backend-acesso-app.yaml"
    other = deployment.parent / "other.yaml"
    other.write_text(
        deployment.read_text(encoding="utf-8").replace("backend-acesso-app", "other-app"),
        encoding="utf-8",
    )
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    markdown = MarkdownReportGenerator("pt-BR").generate(bundle)
    assert "(2 workloads" in markdown
    _validate_with_pandoc(markdown, tmp_path)


def test_inventory_and_event_tables_stay_in_main_sections(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    resources = analysis_tree / EXAMPLE_NAMESPACE / "resources"
    for kind, filename in (
        ("services", "service_backend_acesso_app.yaml"),
        ("routes.route.openshift.io", "route_backend_acesso_app.yaml"),
        ("configmaps", "configmap_frontend.yaml"),
    ):
        folder = resources / kind
        folder.mkdir(parents=True)
        shutil.copy(FIXTURES / filename, folder / filename)
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    assert bundle.context.services and bundle.context.routes and bundle.context.configmaps
    event = EventSpec(
        name="event-test", namespace=EXAMPLE_NAMESPACE, reason="Warning",
        source=DataSourceRef(file_path="event.yaml", resource_kind="Event", resource_name="event-test"),
    )
    updated = bundle.context.bundle.model_copy(update={"events": (event,)})
    bundle = replace(bundle, context=replace(bundle.context, bundle=updated))
    markdown = MarkdownReportGenerator("pt-BR").generate(bundle)
    inventory = markdown.split("## 4.", 1)[1].split("## 5.", 1)[0]
    observability = markdown.split("## 7.", 1)[1].split("## 8.", 1)[0]
    security = markdown.split("## 6.", 1)[1].split("## 7.", 1)[0]
    appendix = markdown.split("## 9.", 1)[1]
    assert "### Services" in inventory and "### Routes" in inventory
    assert "| ConfigMap |" in security
    assert "Warning" in observability
    assert "| ConfigMap |" not in appendix
    assert "service_backend_acesso_app.yaml" in appendix


@pytest.mark.parametrize("markdown", [
    "# One\n\n[Missing](#absent)\n",
    "# One\n\n![Missing](missing.png)\n",
    "# One\n\n[Missing](missing.md)\n",
    "# Repeated\n\n# Repeated\n",
])
def test_pandoc_validation_rejects_broken_references_and_ambiguous_headings(
    tmp_path: Path, markdown: str,
) -> None:
    if not shutil.which("pandoc"):
        pytest.skip("Pandoc is required to validate the GFM renderer")
    with pytest.raises(AssertionError):
        _validate_with_pandoc(markdown, tmp_path)


def test_pandoc_validation_handles_accented_headings(tmp_path: Path) -> None:
    if not shutil.which("pandoc"):
        pytest.skip("Pandoc is required to validate the GFM renderer")
    markdown = "## Résumé e / avaliação\n\n[Details](#r%C3%A9sum%C3%A9-e--avalia%C3%A7%C3%A3o)\n"
    _validate_with_pandoc(markdown, tmp_path)
    with pytest.raises(AssertionError):
        _validate_with_pandoc(markdown.replace("--avalia", "-avalia"), tmp_path)
