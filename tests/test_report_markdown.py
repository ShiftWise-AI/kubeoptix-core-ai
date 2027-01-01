"""Testes do gerador de relatório Markdown."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import zipfile
from collections import Counter
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import yaml
from PIL import Image

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    CollectionState,
    Confidence,
    EvidenceProvenance,
    TemporalScope,
)
from kubeoptix_core_ai.models.finding import Finding, Severity
from kubeoptix_core_ai.models.inventory import (
    ConfigMapSpec,
    DependencyEdge,
    DependencyStatus,
    EventSpec,
    RouteSpec,
    SecretSpec,
    ServiceEndpointsSpec,
    ServiceSpec,
)
from kubeoptix_core_ai.models.quota import ResourceQuotaSpec
from kubeoptix_core_ai.models.security import LabelSelectorSpec, NetworkPolicySpec
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec, VolumeSpec
from kubeoptix_core_ai.models.workload import HPACondition, HPASpec
from kubeoptix_core_ai.report.finding_groups import finding_section_ids
from kubeoptix_core_ai.report.i18n import (
    CHARTS_AND_CAPTIONS,
    SUPPORTED_LOCALES,
    format_locale_number,
    translate_report,
)
from kubeoptix_core_ai.report.markdown import (
    _REDHAT_TECHNICAL_DOCUMENTATION,
    _SUPPLEMENTARY_TECHNICAL_DOCUMENTATION,
    REPORT_FILE_ENCODING,
    REPORT_FILE_LANGUAGE,
    MarkdownReportGenerator,
    _dependency_rows,
    _limitation_summary_rows,
    write_assessment_package,
    write_assessment_report,
)
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.visualization.datasets.numeric import (
    build_namespace_requests_vs_allocatable,
)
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


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_generated_report_has_no_portuguese_leaks(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    report = MarkdownReportGenerator(locale).generate(bundle)
    portuguese_terms = (
        "Reconciliação de Pods",
        "reexecutar a coleta",
        "Superprovisionamento",
        "Subprovisionamento",
        "Nenhuma referência",
        "Nenhum Event coletado",
        "Nenhum finding",
        "Avaliar aumento",
        "Avaliar redução",
        "No snapshot coletado",
        "exposição HTTP",
        "nenhuma evidenciada",
        "grupo(s)",
        "workload(s)",
        "Probes ausentes",
        "folga significativa",
        "confirme os achados",
        "Reexecutar a coleta",
        "Recursos alloc",
        "Região",
        "O namespace `example-ns-prd` apresenta",
        "1 workloads",
    )
    for term in portuguese_terms:
        assert term not in report

    runtime_headers = {
        "en-US": ("Pod", "Workload", "Container", "CPU usage", "Memory usage", "Timestamp"),
        "es-ES": ("Pod", "Workload", "Contenedor", "Uso de CPU", "Uso de memoria", "Timestamp"),
        "it-IT": ("Pod", "Workload", "Container", "Utilizzo CPU", "Utilizzo memoria", "Timestamp"),
    }[locale]
    assert "| " + " | ".join(runtime_headers) + " |" in report


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_section14_subsections_and_caption(
    analysis_tree: Path, tmp_path: Path, locale: str,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    ml_finding = bundle.analysis.findings[0].model_copy(update={
        "id": "ML-TEST-001", "category": "MLANOM",
    })
    bundle = replace(bundle, analysis=bundle.analysis.model_copy(update={
        "findings": (ml_finding,),
    }))
    markdown = MarkdownReportGenerator(locale).generate(bundle)
    labels = CHARTS_AND_CAPTIONS[locale]
    figure = labels["figures"]["fig_ml_insights_local_only"]
    positions = [
        markdown.index(f"### {labels['section14']['sub_ml_title']}"),
        markdown.index(labels["section14"]["sub_ml_intro"]),
        markdown.index(f"![{figure['alt']}][fig-ml-insights]"),
        markdown.index(figure["caption"]),
        markdown.index(f"### {labels['section14']['sub_findings_title']}"),
        markdown.index("#### ML-TEST-001"),
    ]
    assert positions == sorted(positions)
    assert "\n> " in markdown[positions[-2]:positions[-1]]


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_empty_namespace_suppresses_inapplicable_figures(
    analysis_tree: Path, tmp_path: Path, locale: str,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    ml_finding = bundle.analysis.findings[0].model_copy(update={
        "id": "ML-TEST-001", "category": "MLANOM",
    })
    empty = bundle.context.bundle.model_copy(update={
        "workloads": (), "services": (), "routes": (), "resource_quotas": (),
        "events": (), "certificates": (),
    })
    bundle = replace(
        bundle,
        context=replace(bundle.context, bundle=empty),
        analysis=bundle.analysis.model_copy(update={"findings": (ml_finding,)}),
    )
    output = tmp_path / locale
    assets = output / f"ml-{EXAMPLE_NAMESPACE}_assets"
    assets.mkdir(parents=True)
    for stem in ("workload_scorecard", "workload_sizing", "ns_requests_allocatable", "quota_saturation",
                 "network_exposure", "event_chain", "ml_insights", "certificate-dashboard"):
        (assets / f"{stem}.png").write_bytes(b"\x89PNG\r\n\x1a\nstale")
    markdown = write_assessment_report(bundle, output, locale=locale).read_text(encoding="utf-8")

    for figure in (
        "fig-workload-scorecard", "fig-workload-sizing", "fig-capacity", "fig-qos",
        "fig-ml-insights", "fig-quota-saturation", "fig-network-exposure",
        "fig-certificate-dashboard", "fig-event-chain",
    ):
        assert f"][{figure}]" not in markdown
        assert f"[{figure}]: data:image/png;base64," not in markdown
    common = CHARTS_AND_CAPTIONS[locale]["common"]
    assert common["not_applicable_no_workloads"] in markdown
    assert common["not_applicable_no_quota"] in markdown
    assert "Legenda de probes" not in markdown
    assert not re.search(r"^### 14\.2\b", markdown, re.MULTILINE)


def test_report_figure_captions_and_reference_definitions(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    markdown = write_assessment_report(
        bundle, tmp_path / "localized-report", locale="pt-BR",
    ).read_text(encoding="utf-8")

    definitions = list(re.finditer(
        r"(?m)^\[(fig-[^]]+)\]: data:image/png;base64,[A-Za-z0-9+/=]+$",
        markdown,
    ))
    assert definitions
    body = markdown[:definitions[0].start()]
    footer = markdown[definitions[0].start():]
    references = Counter(re.findall(r"!\[[^\]]*\]\[(fig-[^]]+)\]", body))
    defined = Counter(match.group(1) for match in definitions)
    assert references == defined
    assert all(count == 1 for count in references.values())
    assert all(
        not line.strip() or re.fullmatch(
            r"\[fig-[^]]+\]: data:image/png;base64,[A-Za-z0-9+/=]+", line,
        )
        for line in footer.splitlines()
    )

    labels = CHARTS_AND_CAPTIONS["pt-BR"]
    for figure_id in references:
        figure_key = (
            "fig_proposed_ns"
            if figure_id.startswith("fig-proposed-ns-")
            else figure_id.replace("-", "_")
        )
        figure = labels["figures"][figure_key]
        assert f"![{figure['alt']}][{figure_id}]" in body
        caption = f"_*{labels['common']['caption_prefix']}:* {figure['caption']}_"
        assert caption in body

    prose = re.sub(r"```[^\n]*\n[\s\S]*?```", "", markdown)
    assert not re.search(r"</?[A-Za-z][A-Za-z0-9:-]*(?:\s[^<>]*)?\s*/?>", prose)


@pytest.mark.parametrize("kind", ("service", "route", "ingress"))
def test_network_exposure_is_retained_without_workloads_when_entry_exists(
    analysis_tree: Path, tmp_path: Path, kind: str,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    source = DataSourceRef(
        file_path="entry.yaml", resource_kind=kind.title(), resource_name="entry",
        namespace=EXAMPLE_NAMESPACE,
    )
    services = (ServiceSpec(name="entry", namespace=EXAMPLE_NAMESPACE, source=source),) if kind == "service" else ()
    routes = (RouteSpec(name="entry", namespace=EXAMPLE_NAMESPACE, source=source),) if kind == "route" else ()
    if kind == "ingress":
        ingress_dir = analysis_tree / EXAMPLE_NAMESPACE / "resources" / "ingresses.networking.k8s.io"
        ingress_dir.mkdir(parents=True)
        (ingress_dir / "entry.yaml").write_text(yaml.safe_dump({
            "apiVersion": "networking.k8s.io/v1",
            "kind": "Ingress",
            "metadata": {"name": "entry", "namespace": EXAMPLE_NAMESPACE},
            "spec": {},
        }), encoding="utf-8")
    bundle = replace(bundle, context=replace(
        bundle.context,
        bundle=bundle.context.bundle.model_copy(update={
            "workloads": (), "services": services, "routes": routes,
        }),
    ))

    markdown = write_assessment_report(bundle, tmp_path / "output").read_text(encoding="utf-8")

    assert "][fig-network-exposure]" in markdown
    assert "[fig-network-exposure]: data:image/png;base64," in markdown
    assert "][fig-workload-scorecard]" not in markdown


def test_batch_uses_current_namespace_assets_and_fresh_payload(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    first = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    ml_finding = first.analysis.findings[0].model_copy(update={
        "id": "ML-TEST-001", "category": "MLANOM",
    })
    first = replace(first, analysis=first.analysis.model_copy(update={
        "findings": (*first.analysis.findings, ml_finding),
    }))
    workload = first.context.workloads[0].model_copy(update={
        "name": "different-workload", "namespace": OTHER_NAMESPACE,
    })
    second = replace(
        first,
        context=replace(first.context, bundle=first.context.bundle.model_copy(update={
            "namespace": OTHER_NAMESPACE, "workloads": (
                workload, workload.model_copy(update={"name": "another-workload"}),
            ),
        })),
        analysis=first.analysis.model_copy(update={
            "namespace": OTHER_NAMESPACE, "findings": (ml_finding,),
        }),
    )
    output = tmp_path / "batch"
    first_path = write_assessment_report(first, output, locale="pt-BR")
    second_path = write_assessment_report(second, output, locale="pt-BR")
    figure_hashes: dict[str, dict[str, str]] = {}

    for bundle, path in ((first, first_path), (second, second_path)):
        text = path.read_text(encoding="utf-8")
        namespace_hashes = {}
        for figure in ("findings_pareto", "workload_scorecard", "workload_sizing", "ml_insights"):
            ref = figure.replace("_", "-")
            match = re.search(rf"^\[fig-{ref}\]: data:image/png;base64,(\S+)$", text, re.MULTILINE)
            assert match is not None
            image = base64.b64decode(match.group(1))
            asset = (output / f"ml-{bundle.analysis.namespace}_assets" / f"{figure}.png").read_bytes()
            assert image == asset
            namespace_hashes[figure] = hashlib.sha256(image).hexdigest()
        body, _, footer = text.partition("\n[fig-")
        referenced = set(re.findall(r"!\[[^\]]*\]\[(fig-[^]]+)\]", body))
        defined = set(re.findall(r"(?m)^\[(fig-[^]]+)\]: data:image/png;base64,", "\n[fig-" + footer))
        assert referenced == defined
        figure_hashes[bundle.analysis.namespace] = namespace_hashes

    for figure in ("findings_pareto", "workload_scorecard", "workload_sizing", "ml_insights"):
        assert figure_hashes[EXAMPLE_NAMESPACE][figure] != figure_hashes[OTHER_NAMESPACE][figure]
    previous = (output / f"ml-{OTHER_NAMESPACE}_assets" / "workload_scorecard.png").read_bytes()
    write_assessment_report(second, output, locale="en-US")
    current = (output / f"ml-{OTHER_NAMESPACE}_assets" / "workload_scorecard.png").read_bytes()
    assert current != previous
    encoded = base64.b64encode(current).decode("ascii")
    assert f"[fig-workload-scorecard]: data:image/png;base64,{encoded}" in second_path.read_text(encoding="utf-8")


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
    assert "## 2. Escopo, coleta e qualidade dos dados" in md
    assert "## 3. Visão geral do namespace" in md
    assert "## 4. Inventário de workloads e dependências" in md
    assert "## 5. Recursos e capacidade" in md
    assert "## 10. Segurança e isolamento" in md
    assert "## 11. Observabilidade e eventos" in md
    assert "## 14. Findings priorizados" in md
    assert "## 15. Plano de ação" in md
    assert "## 16. Limitações e itens não avaliados" in md


    assert "## 17. Conclusão" in md
    assert "## Apêndice A — Registro de fontes e evidências" not in md
    appendix = MarkdownReportGenerator("pt-BR").generate_appendix(bundle)
    assert "## Apêndice A — Registro de fontes e evidências" in appendix
    assert "backend-acesso-app" in md
    assert "| Namespace | Gerado em |" in md
    assert "| Source ID |" not in md
    assert "| Source ID |" in appendix
    assert "request" in md.lower()
    assert "PodMetrics" in md or "uso real" in md.lower()
    assert "Principais achados" in md
    assert "Pool de scheduling relevante" in md
    assert "### Worknodes e topologia" in md
    assert "| Nó | Pool | Região | Zona | Datacenter | Papel | Recursos alloc |" in md
    assert "### Distribuição observada por datacenter" in md
    main = md
    assert "### Completude e frescor" not in main
    assert "### Completude e frescor" in appendix
    assert "### Perfis declarados de containers" in md
    assert "### HPA (Horizontal Pod Autoscaler)" in md
    assert "| Métrica | Request | Limit | Razão |" in md
    assert (
        "Os valores sugeridos reproduzem apenas requests e limits declarados nos "
        "manifests do assessment." in md
    )


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_partial_multicontainer_requests_are_consistent_in_report(
    analysis_tree: Path, tmp_path: Path, locale: str,
) -> None:
    deployment_path = (
        analysis_tree / EXAMPLE_NAMESPACE / "apps" / "backend-acesso-app"
        / "deployments" / "backend-acesso-app.yaml"
    )
    deployment = yaml.safe_load(deployment_path.read_text(encoding="utf-8"))
    deployment["spec"]["template"]["spec"]["containers"].append({
        "name": "sidecar", "image": "example/sidecar",
    })
    deployment_path.write_text(yaml.safe_dump(deployment), encoding="utf-8")
    node_path = tmp_path / "worknodes" / "osc3dv0117.yaml"
    node = yaml.safe_load(node_path.read_text(encoding="utf-8"))
    node["status"]["allocatable"]["cpu"] = "1000m"
    node["status"]["allocatable"]["memory"] = "1Gi"
    node_path.write_text(yaml.safe_dump(node), encoding="utf-8")
    (analysis_tree / EXAMPLE_NAMESPACE / "resources" / "pods.metrics.k8s.io" / "m.yaml").unlink()
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    assert not bundle.context.has_runtime_metrics

    cpu = next(f for f in bundle.analysis.findings if any(
        e.description == "CPU request total do namespace (derivado)" for e in f.evidence
    ))
    memory = next(f for f in bundle.analysis.findings if any(
        e.description == "Memory request total do namespace (derivado)" for e in f.evidence
    ))
    assert cpu.evidence[0].value == bundle.diagnostic.workloads.cpu_requests.display == "700m"
    assert memory.evidence[0].value == bundle.diagnostic.workloads.memory_requests.display == "768Mi"
    assert "parcialmente" in (bundle.diagnostic.workloads.cpu_requests.note or "")
    dataset = build_namespace_requests_vs_allocatable(bundle)
    assert dataset is not None
    assert [point.value for point in dataset.series[0].points] == [700.0, 768.0]
    path = write_assessment_report(bundle, tmp_path / locale, locale=locale)
    report = path.read_text(encoding="utf-8")
    section3 = re.split(r"^## 4\.", re.split(r"^## 3\.", report, maxsplit=1, flags=re.MULTILINE)[1], maxsplit=1, flags=re.MULTILINE)[0]
    section5 = re.split(r"^## 6\.", re.split(r"^## 5\.", report, maxsplit=1, flags=re.MULTILINE)[1], maxsplit=1, flags=re.MULTILINE)[0]
    section15 = re.split(r"^## 16\.", re.split(r"^## 15\.", report, maxsplit=1, flags=re.MULTILINE)[1], maxsplit=1, flags=re.MULTILINE)[0]
    assert "[fig-capacity]" in section3
    assert "700m" in section5 and "768Mi" in section5
    assert "| — |" not in section15
    assert not re.search(r"(?:Recursos|Resources|Risorse): —", section15)


@pytest.mark.parametrize(
    ("locale", "guide", "glossary", "disclaimer", "snapshot", "evidence", "recommendation", "no_guarantee", "not_responsible"),
    [
        ("pt-BR", "Como ler este relatório", "Siglas e acrônimos", "Isenção de responsabilidade e atualidade", "snapshot", "evidências", "recomendações", "não garantem", "não se responsabiliza"),
        ("en-US", "How to read this report", "Acronyms and abbreviations", "Disclaimer and currency", "snapshot", "evidence", "recommendations", "do not guarantee", "not responsible"),
        ("es-ES", "Cómo leer este informe", "Siglas y abreviaturas", "Exención de responsabilidad y actualidad", "instantánea", "evidencias", "recomendaciones", "no garantizan", "no se responsabiliza"),
        ("it-IT", "Come leggere questo rapporto", "Sigle e abbreviazioni", "Esclusione di responsabilità e aggiornamento", "istantanea", "evidenze", "raccomandazioni", "non garantiscono", "non è responsabile"),
    ],
)
def test_report_introduction_precedes_first_numbered_section(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
    guide: str,
    glossary: str,
    disclaimer: str,
    snapshot: str,
    evidence: str,
    recommendation: str,
    no_guarantee: str,
    not_responsible: str,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    md = MarkdownReportGenerator(locale).generate(bundle)

    guide_position = md.index(guide)
    first_section_position = md.index("## 1.")
    assert guide_position < first_section_position
    assert glossary in md
    assert disclaimer in md
    assert snapshot in md.lower()
    assert evidence in md.lower()
    assert recommendation in md.lower()
    assert no_guarantee in md.lower()
    assert not_responsible in md.lower()


def test_limitation_summary_groups_granular_manifest_entries() -> None:
    metadata = tuple(
        CollectionMetadata(
            domain=f"{domain}/{index}",
            state=CollectionState.NOT_AVAILABLE,
        )
        for domain in (
            "event",
            "packagemanifest",
            "controllerrevision",
            "customresourcedefinition",
        )
        for index in range(8)
    )

    rows = _limitation_summary_rows(metadata)

    assert len(rows) <= 15
    rendered = "\n".join(" | ".join(row) for row in rows)
    assert "event/" not in rendered
    assert "packagemanifest/" not in rendered


def test_limitation_summary_caps_more_than_fifteen_domains() -> None:
    metadata = tuple(
        CollectionMetadata(
            domain=f"dominio-{index}/recurso",
            state=CollectionState.NOT_AVAILABLE,
        )
        for index in range(18)
    )

    rows = _limitation_summary_rows(metadata)

    assert len(rows) == 15
    assert rows[-1][0] == "Outros domínios (4)"
    assert rows[-1][2] == "4 itens adicionais consolidados"


def test_external_crd_groups_share_one_limitation_even_for_metric_resources() -> None:
    groups = ("rook.io", "ceph.io", "velero.io", "metal3.io", "noobaa.io", "stackrox.io",
              "kiali.io", "dynatrace.com", "keycloak.org", "devfile.io", "cncf.io", "ovn.org")
    metadata = tuple(
        CollectionMetadata(domain=f"configuration:metrics.example.{group}", state=CollectionState.EMPTY)
        for group in groups
    )
    rows = _limitation_summary_rows(metadata)
    assert len(rows) == 1
    assert rows[0][0] == "CRDs de operadores e monitoramento (12 itens)"


@pytest.mark.parametrize(("locale", "expected"), [
    ("pt-BR", ("4 itens", "Coletado: 1", "Vazio: 1", "Não disponível: 1", "Não configurado: 1")),
    ("en-US", ("4 items", "Collected: 1", "Empty: 1", "Not available: 1", "Not configured: 1")),
    ("es-ES", ("4 elementos", "Recopilado: 1", "Vacío: 1", "No disponible: 1", "No configurado: 1")),
    ("it-IT", ("4 elementi", "Raccolto: 1", "Vuoto: 1", "Non disponibile: 1", "Non configurato: 1")),
])
def test_limitation_table_omits_complete_domains_and_consolidates_crds(
    locale: str, expected: tuple[str, ...],
) -> None:
    metadata = tuple(
        CollectionMetadata(domain=domain, state=state, completeness=1)
        for domain, state in (
            ("packagemanifests.packages.operators.coreos.com", CollectionState.COLLECTED),
            ("pods", CollectionState.COLLECTED),
            ("configuration:apimanager.3scale.net", CollectionState.NOT_CONFIGURED),
            ("servicemonitors.monitoring.coreos.com", CollectionState.EMPTY),
            ("prometheusrules.monitoring.openshift.io", CollectionState.NOT_AVAILABLE),
            ("customresourcedefinitions/widgets", CollectionState.COLLECTED),
        )
    )
    rows = _limitation_summary_rows(metadata)
    assert len(rows) == 1
    text = translate_report(" | ".join(rows[0]), locale)
    assert all(fragment in text for fragment in expected)
    assert "monitoring.coreos.com" not in text and "3scale.net" not in text


def test_markdown_paths_are_centralized_in_source_appendix(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    markdown = MarkdownReportGenerator("pt-BR").generate(bundle)
    main = markdown
    appendix = MarkdownReportGenerator("pt-BR").generate_appendix(bundle)

    source_path = bundle.context.workloads[0].source.file_path
    assert source_path not in main
    assert source_path not in appendix
    relative_path = Path(bundle.config.workloads_base.name) / Path(source_path).relative_to(
        bundle.config.workloads_base
    )
    assert str(relative_path) in appendix
    assert "Fontes" in main
    assert "`S-" in main
    assert "| Source ID |" in appendix
    assert "## Apêndice E — Evidências detalhadas por finding" in appendix


def test_markdown_redacts_sensitive_finding_values(
    analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    finding = bundle.analysis.findings[0]
    evidence = finding.evidence[0].model_copy(
        update={"description": "Secret token observado", "value": "super-secret-token"}
    )
    finding = finding.model_copy(update={"evidence": (evidence,)})
    bundle = replace(
        bundle,
        analysis=bundle.analysis.model_copy(update={"findings": (finding,)}),
    )

    markdown = MarkdownReportGenerator("pt-BR").generate(bundle)

    assert "super-secret-token" not in markdown
    assert "[redigido]" in markdown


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

    assert "| Métricas de runtime (1 item) | Parcial |" in markdown
    appendix = MarkdownReportGenerator("pt-BR").generate_appendix(bundle)
    assert "| unsupported_api | Não disponível |" in appendix
    assert "metrics.yaml" in appendix
    assert "items[0].containers[0].usage.cpu" in appendix
    assert "Snapshot pontual" in appendix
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
    sidecar = original.containers[0].model_copy(update={"name": "sidecar"})
    same = original.model_copy(update={"name": "other-app", "containers": (sidecar,)})
    changed_container = original.containers[0].model_copy(update={"cpu_request": None})
    bare = sidecar.model_copy(update={
        "cpu_request": None, "cpu_limit": None, "memory_request": None, "memory_limit": None,
    })
    changed = original.model_copy(update={"name": "third-app", "containers": (changed_container, bare)})
    workload_bundle = bundle.context.bundle.model_copy(update={"workloads": (original, same, changed)})
    bundle = replace(bundle, context=replace(bundle.context, bundle=workload_bundle))

    markdown = MarkdownReportGenerator("en-US").generate(bundle)
    profiles = markdown.split("### Declared container profiles", 1)[1].split(
        "### HPA (Horizontal Pod Autoscaler)", 1
    )[0]
    assert profiles.count("#### Profile P-") == 3
    first, second = profiles.split("#### Profile P-02", 1)
    assert "#### Profile P-01 — CPU 350m / 700m · Memory" in first
    assert f"`backend-acesso-app` (`{original.containers[0].name}`), `other-app` (`sidecar`)" in first
    assert "`third-app`" in second
    assert "#### Profile P-03 — No requests/limits" in second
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
    summary = markdown.split("## 1.", 1)[1].split("\n### ", 1)[0]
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
    assert f"## 15. {action_plan}" in md
    profile_headings = {"en-US": "Declared container profiles", "es-ES": "Perfiles declarados de contenedores", "it-IT": "Profili dichiarati dei container"}
    assert f"### {profile_headings[locale]}" in md
    assert resource_description in md
    assert re.search(r"^#### \w+ P-01 — CPU ", md, re.MULTILINE)
    assert "### HPA (Horizontal Pod Autoscaler)" in md
    assert "Nenhum HPA foi identificado." not in md
    assert "Os valores sugeridos reproduzem apenas" not in md
    assert "snapshots puntuais" not in md
    impact_labels = {
        "en-US": "Potential impact",
        "es-ES": "Impacto potencial",
        "it-IT": "Impatto potenziale",
    }
    assert f"**{impact_labels[locale]}**" in md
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


@pytest.mark.parametrize("locale", ["en-US", "es-ES", "it-IT"])
def test_markdown_new_sections_do_not_leak_portuguese_prose(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    markdown = MarkdownReportGenerator(locale).generate(bundle)

    for portuguese_text in (
        "Escopo e interpretação",
        "Efeito na conclusão",
        "PDB não correlacionado",
        "Scheduling, affinity e distribuição de pods",
        "Priorizar probes de saúde, distribuição de réplicas",
        "não comprova pressão persistente",
        "Pods dos workloads",
        "Workloads do namespace",
        "RBAC não coletada",
        "SCC não coletada",
        "NetworkPolicy não coletada",
        "A necessidade depende do tempo de inicialização",
        "Correlação workload × worknode |",
        "Operadores (OLM/CSV) e atualização de canal",
        "Comparação estatística entre workloads",
        "Detecção de anomalias estatísticas",
        "Comparação com percentis da frota corporativa",
        "Problema significativo que requer atenção prioritária",
        "Desvio relevante; planejar correção",
        "Informativo; sem ação obrigatória",
        " Não registrada |",
        " ou **Unknown**",
    ):
        assert portuguese_text not in markdown
    if locale == "en-US":
        assert "Motivo |" not in markdown
        assert "No registrado |" not in markdown
    elif locale == "es-ES":
        assert " | Motivo |" not in markdown
    else:
        assert "No registrado |" not in markdown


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


def test_write_assessment_package_contains_report_and_appendix(
    analysis_tree: Path,
    tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)

    package = write_assessment_package(bundle, tmp_path / "output")

    assert package == tmp_path / "output" / f"ml-{EXAMPLE_NAMESPACE}.zip"
    assert package.is_file()
    with zipfile.ZipFile(package) as archive:
        assert archive.namelist() == [
            f"ml-{EXAMPLE_NAMESPACE}.md",
            f"ml-{EXAMPLE_NAMESPACE}_appendix.md",
        ]


def test_write_assessment_package_includes_assets_when_not_inline(
    analysis_tree: Path,
    tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    output_dir = tmp_path / "output"
    assets_dir = output_dir / f"ml-{EXAMPLE_NAMESPACE}_assets"
    assets_dir.mkdir(parents=True)
    (assets_dir / "chart.png").write_bytes(b"png")

    package = write_assessment_package(
        bundle,
        output_dir,
        inline_images=False,
    )

    with zipfile.ZipFile(package) as archive:
        assert f"ml-{EXAMPLE_NAMESPACE}_assets/chart.png" in archive.namelist()


def test_write_assessment_report_invalidates_existing_package(
    analysis_tree: Path,
    tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    output_dir = tmp_path / "output"
    package = write_assessment_package(bundle, output_dir)
    assert package.is_file()

    write_assessment_report(bundle, output_dir)

    assert not package.exists()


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
    generator = MarkdownReportGenerator()
    md = generator.generate(bundle)
    appendix = generator.generate_appendix(bundle)

    refs_start = appendix.index("## Apêndice B — Fontes metodológicas e documentação")
    refs = appendix[refs_start:]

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
    assert refs.startswith("## Apêndice B — Fontes metodológicas e documentação")


def test_action_plan_section(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    assert "## 15. Plano de ação" in md
    assert "Lista consolidada" in md or "Prioridade" in md
    assert "| Prioridade | Ação |" in md

    section_ids = finding_section_ids(bundle.analysis.findings)
    assert section_ids


def test_structure_benchmark_accepts_new_report_order(analysis_tree: Path, tmp_path: Path) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    path = tmp_path / "report.md"
    generator = MarkdownReportGenerator("pt-BR")
    path.write_text(generator.generate(bundle), encoding="utf-8")
    path.with_name(path.stem + "_appendix.md").write_text(
        generator.generate_appendix(bundle),
        encoding="utf-8",
    )
    metrics = benchmark_report_structure(path, path)
    assert metrics["structure_score"] == 1.0
    assert metrics["sections_expected"] == 18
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
    appendix_path = path.with_name(path.stem + "_appendix.md")
    combined = markdown + "\n" + appendix_path.read_text(encoding="utf-8")
    headers, links, images = _validate_with_pandoc(combined, path.parent)
    assert images
    documentation = _REDHAT_TECHNICAL_DOCUMENTATION + _SUPPLEMENTARY_TECHNICAL_DOCUMENTATION
    assert {url for _, _, url in documentation}.issubset(links)
    assert "{REPORT_NAVIGATION}" not in markdown
    major_ids = {
        anchor
        for level, anchor in headers
        if level == 2 and anchor.split("-", 1)[0].isdigit()
    }
    major_headings = re.findall(r"^## (.+)$", markdown, re.MULTILINE)
    numbered_headings = [heading for heading in major_headings if re.match(r"^\d+\.", heading)]
    assert [heading.split(".", 1)[0] for heading in numbered_headings] == [
        str(number) for number in range(1, 18)
    ]
    navigation = markdown.split("\n## ", 1)[0]
    fragment_counts = Counter(unquote(anchor) for anchor in re.findall(r"\]\(#([^)]+)\)", navigation))
    assert all(fragment_counts[anchor] >= 1 for anchor in major_ids)
    appendix_title = {
        "pt-BR": "Apêndices",
        "en-US": "Appendices",
        "es-ES": "Apéndices",
        "it-IT": "Appendici",
    }[locale]
    main = markdown
    appendix = MarkdownReportGenerator(locale).generate_appendix(bundle)
    appendix_headings = re.findall(r"^## (.+)$", appendix, re.MULTILINE)
    assert len(appendix_headings) == 6
    assert all(source_id in appendix for source_id in ("S-001", "S-002"))
    assert re.search(r"^#### \w+ P-01 — CPU ", main, re.MULTILINE)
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


def test_markdown_acceptance_table_and_localization_invariants(
    analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    markdown = MarkdownReportGenerator("pt-BR").generate(bundle)

    from tests.test_report_markdown_pure import assert_pure_markdown

    assert_pure_markdown(markdown)
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line):
            assert line.count("|") - 1 <= 7
            assert index >= 2 and not lines[index - 2].strip()
    assert "#/routes/" not in markdown
    assert "Constatação comum aos recursos listados: Cadeia" not in markdown
    assert ": Réplicas desejadas" not in markdown
    assert ": Campo utilizado" not in markdown
    assert "(s)" not in markdown
    assert "matched" not in markdown
    assert "unmatched" not in markdown
    assert "routes_to" not in markdown
    assert "publishes_endpoints" not in markdown
    assert "0 CRITICAL" not in markdown

    section15 = markdown.split("## 15.", 1)[1].split("## 16.", 1)[0]
    expected_ids = {
        finding.id
        for finding in bundle.analysis.findings
        if finding.severity in (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM)
    }
    assert expected_ids and expected_ids.issubset(
        {finding_id for finding_id in expected_ids if finding_id in section15}
    )
    effort_header = next(
        (line for line in section15.splitlines() if "| Esforço |" in line),
        None,
    )
    if effort_header:
        effort_index = effort_header.count("|", 0, effort_header.index("Esforço"))
        for line in section15.splitlines():
            if line.startswith("| ") and "|---" not in line:
                cells = [cell.strip() for cell in line.strip("|").split("|")]
                if len(cells) > effort_index:
                    assert cells[effort_index] != "—"

    section16 = markdown.split("## 16.", 1)[1].split("## 17.", 1)[0]
    data_rows = [
        line for line in section16.splitlines()
        if line.startswith("| ")
        and not re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line)
        and not line.startswith("| Domínio ")
    ]
    assert len(data_rows) <= 15
    for suffix in (
        "*.ansible.com", "*.noobaa.io", "*.velero.io",
        "*.metal3.io", "*.coreos.com",
    ):
        assert suffix not in section16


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
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        if re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line):
            assert line.count("|") - 1 <= 7
            assert index >= 2 and not lines[index - 2].strip()
    limitations = re.split(r"^## 16\..+$", markdown, maxsplit=1, flags=re.MULTILINE)[1]
    limitations = re.split(r"^### .+$", limitations, maxsplit=1, flags=re.MULTILINE)[0]
    data_rows = [
        line
        for line in limitations.splitlines()
        if line.startswith("| ")
        and not re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", line)
    ]
    assert len(data_rows) <= 16
    assert "![" in markdown
    assert "[fig-capacity]" in markdown and "[fig-qos]" in markdown and "[fig-arch]" in markdown
    body = re.split(r"\n\[fig-[^]]+\]: data:image/png;base64,", markdown, maxsplit=1)[0]
    referenced = set(re.findall(r"!\[[^\]]*\]\[(fig-[^]]+)\]", body))
    definitions = set(re.findall(r"(?m)^\[(fig-[^]]+)\]: data:image/png;base64,", markdown))
    assert referenced == definitions
    data_lines = [line for line in markdown.splitlines() if "data:image/png;base64," in line]
    assert data_lines and all(re.fullmatch(r"\[fig-[^]]+\]: data:image/png;base64,[A-Za-z0-9+/=]+", line) for line in data_lines)
    assert not any(line.startswith("[fig-image") for line in data_lines)
    for line in data_lines:
        with Image.open(BytesIO(base64.b64decode(line.split(",", 1)[1]))) as image:
            assert (image.width in {1400, 1800} and image.height >= 260) or (
                image.size == (16, 9) and image.info["dpi"][0] == pytest.approx(200, abs=1)
            )
            assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
    first = markdown.index(data_lines[0])
    assert all(not line or line in data_lines for line in markdown[first:].splitlines())
    if shutil.which("pandoc"):
        _validate_with_pandoc(markdown, path.parent)


@pytest.mark.parametrize(
    ("locale", "question_prefix", "quota_percent", "summary_markers"),
    [
        ("pt-BR", "Qual é", "60,0", (
            "Contagem de findings", "Inventário", "Todos os workloads",
            "Maior reserva declarada", "Maiores saturações",
            "Route/Ingress declarados", "Cadeia observada",
        )),
        ("en-US", "How", "60.0", (
            "Finding count", "Inventory", "All workloads",
            "Largest declared CPU request", "Top saturation",
            "Declared Route/Ingress", "Observed chain",
        )),
        ("es-ES", "¿Cómo", "60,0", (
            "Recuento de hallazgos", "Inventario", "Todos los workloads",
            "Mayor reserva de CPU", "Mayor saturación",
            "Route/Ingress declarados", "Cadena observada",
        )),
        ("it-IT", "Come", "60,0", (
            "Conteggio dei finding", "Inventario", "Tutti i workload",
            "Richiesta CPU dichiarata più alta", "Saturazioni più alte",
            "Route/Ingress dichiarati", "Catena osservata",
        )),
    ],
)
def test_all_illustrations_have_localized_guide_and_observed_summary(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
    question_prefix: str,
    quota_percent: str,
    summary_markers: tuple[str, ...],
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

    app = analysis_tree / EXAMPLE_NAMESPACE / "apps" / "backend-acesso-app"
    ingress_dir = app / "ingresses"
    ingress_dir.mkdir(parents=True)
    (ingress_dir / "backend-ingress.yaml").write_text(
        yaml.safe_dump({
            "apiVersion": "networking.k8s.io/v1",
            "kind": "Ingress",
            "metadata": {"name": "backend-ingress", "namespace": EXAMPLE_NAMESPACE},
            "spec": {
                "tls": [{"hosts": ["example.test"], "secretName": "app-secret"}],
                "rules": [{
                    "host": "example.test",
                    "http": {"paths": [{
                        "path": "/",
                        "pathType": "Prefix",
                        "backend": {"service": {
                            "name": "backend-acesso-app",
                            "port": {"number": 8081},
                        }},
                    }]},
                }],
            },
        }),
        encoding="utf-8",
    )

    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    source = DataSourceRef(
        file_path="synthetic-observed-resource.yaml",
        resource_kind="TestResource",
        resource_name="issue-132-test",
        namespace=EXAMPLE_NAMESPACE,
    )
    workload = bundle.context.workloads[0]
    hpa = HPASpec(
        name="backend-hpa",
        conditions=(HPACondition(condition_type="ScalingActive", status="False"),),
        source=source.model_copy(update={
            "resource_kind": "HorizontalPodAutoscaler",
            "resource_name": "backend-hpa",
        }),
    )
    workload = workload.model_copy(update={
        "hpa": hpa,
        "referenced_configmaps": ("example-frontend",),
        "referenced_secrets": ("app-secret",),
        "volumes": (
            VolumeSpec(
                name="data",
                volume_type="persistentVolumeClaim",
                claim_name="backend-data",
                source=FieldRef(file_path=source.file_path, field_path="spec.volumes"),
            ),
        ),
    })
    quota_source = source.model_copy(update={
        "resource_kind": "ResourceQuota",
        "resource_name": "quota-main",
    })
    quota = ResourceQuotaSpec(
        name="quota-main",
        namespace=EXAMPLE_NAMESPACE,
        hard={"secrets": "20", "pods": "50", "requests.cpu": "500m"},
        used={"secrets": "12", "pods": "10", "requests.cpu": "250m"},
        source=quota_source,
    )
    network_policy = NetworkPolicySpec(
        name="default-deny",
        namespace=EXAMPLE_NAMESPACE,
        pod_selector=LabelSelectorSpec(),
        policy_types=("Ingress", "Egress"),
        source=source.model_copy(update={
            "resource_kind": "NetworkPolicy",
            "resource_name": "default-deny",
        }),
    )
    event = EventSpec(
        name="backend-hpa-warning",
        namespace=EXAMPLE_NAMESPACE,
        event_type="Warning",
        reason="FailedGetResourceMetric",
        count=921,
        involved_kind="HorizontalPodAutoscaler",
        involved_name="backend-hpa",
        source=source.model_copy(update={
            "resource_kind": "Event",
            "resource_name": "backend-hpa-warning",
        }),
    )
    context_bundle = bundle.context.bundle.model_copy(update={
        "workloads": (workload,),
        "resource_quotas": (quota,),
        "network_policies": (network_policy,),
        "events": (event,),
        "configmaps": (
            ConfigMapSpec(name="example-frontend", namespace=EXAMPLE_NAMESPACE, source=source),
        ),
        "secrets": (
            SecretSpec(name="app-secret", namespace=EXAMPLE_NAMESPACE, source=source),
        ),
        "pvcs": (
            PersistentVolumeClaimSpec(name="backend-data", namespace=EXAMPLE_NAMESPACE, source=source),
        ),
    })
    bundle = replace(bundle, context=replace(bundle.context, bundle=context_bundle))

    path = write_assessment_report(bundle, tmp_path / locale, locale=locale)
    markdown = path.read_text(encoding="utf-8")
    figure_ids = (
        "fig-findings-pareto",
        "fig-arch",
        "fig-workload-scorecard",
        "fig-workload-sizing",
        "fig-quota-saturation",
        "fig-network-exposure",
        "fig-event-chain",
    )
    question_sources = (
        "Qual é a concentração de volume e severidade dos riscos por domínio técnico no namespace?",
        "Como os fluxos de entrada, serviços internos, workloads e dependências de configuração/armazenamento se conectam no namespace?",
        "Qual é o nível de prontidão operacional de cada workload nos pilares avaliados (recursos/QoS, probes, disponibilidade e segurança)?",
        "Como as reservas (`requests`) e tetos (`limits`) de CPU e memória se distribuem entre os workloads do namespace?",
        "Qual é a taxa de ocupação atual das cotas de objetos e recursos impostas ao namespace?",
        "Qual é a superfície de exposição externa do namespace e quais workloads contam com isolamento por `NetworkPolicy`?",
        "Como os eventos `Warning` coletados se relacionam com falhas de componentes, sondas ou autoscaling no namespace?",
    )
    blocks = {}
    guides = {}
    captions = {}
    for figure_id in figure_ids:
        match = re.search(
            rf"^\*([^\n]+)\*\n\n!\[([^\n]+)\]\[{re.escape(figure_id)}\]"
            r"\n\n(_\*[^\n]+\* [^\n]+_)\n\n_([^\n]+)_",
            markdown,
            flags=re.MULTILINE,
        )
        assert match is not None, figure_id
        assert match.group(2)
        captions[figure_id] = match.group(3)
        blocks[figure_id] = match.group(4)
        guides[figure_id] = match.group(1)

    for figure_id, source_question, marker in zip(
        figure_ids, question_sources, summary_markers, strict=True,
    ):
        figure_key = figure_id.replace("-", "_")
        localized_figure = CHARTS_AND_CAPTIONS[locale]["figures"][figure_key]
        assert guides[figure_id] == translate_report(source_question, locale)
        assert localized_figure["caption"] in captions[figure_id]
        assert marker in blocks[figure_id]
        if locale != "pt-BR":
            assert guides[figure_id] != source_question
    assert guides["fig-findings-pareto"].startswith(question_prefix)
    assert "`quota-main/secrets`" in blocks["fig-quota-saturation"]
    assert f"{quota_percent}% (12/20)" in blocks["fig-quota-saturation"]
    assert (
        f"{format_locale_number(50, locale, decimals=1)}% (250m/500m)"
        in blocks["fig-quota-saturation"]
    )
    assert (
        f"{format_locale_number(20, locale, decimals=1)}% (10/50)"
        in blocks["fig-quota-saturation"]
    )
    assert re.search(r"ConfigMaps?: 1", blocks["fig-arch"])
    assert re.search(r"PVCs?: 1", blocks["fig-arch"])
    assert re.search(
        r"(?:Service-to-workload links|vínculos Service-workload|collegamenti Service-workload): 1",
        blocks["fig-arch"],
    )
    assert "PodMetrics/usage" in blocks["fig-workload-sizing"]
    assert "Ingress" in blocks["fig-network-exposure"]
    assert "1/1" in blocks["fig-network-exposure"]
    network_counts = {
        "pt-BR": "Route/Ingress declarados: 2; com TLS: 2; sem TLS: 0.",
        "en-US": "Declared Route/Ingress: 2; with TLS: 2; without TLS: 0.",
        "es-ES": "Route/Ingress declarados: 2; con TLS: 2; sin TLS: 0.",
        "it-IT": "Route/Ingress dichiarati: 2; con TLS: 2; senza TLS: 0.",
    }
    assert network_counts[locale] in blocks["fig-network-exposure"]
    assert "921x `FailedGetResourceMetric`" in blocks["fig-event-chain"]
    assert "ScalingActive=False" in blocks["fig-event-chain"]
    from tests.test_report_markdown_pure import assert_pure_markdown

    assert_pure_markdown(markdown)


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
    assert "`RES-" in markdown
    assert "## 14. Findings priorizados" in markdown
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
    app = analysis_tree / EXAMPLE_NAMESPACE / "apps" / "backend-acesso-app"
    deployment = app / "deployments" / "backend-acesso-app.yaml"
    manifest = yaml.safe_load(deployment.read_text(encoding="utf-8"))
    manifest["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {
            "name": f"VAR_{index}",
            "valueFrom": {"secretKeyRef": {"name": "app-secret", "key": key}},
        }
        for index, key in enumerate(("user", "host", "port", "host"))
    ]
    deployment.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    logs = app / "pod-logs" / "backend-acesso-app-7d89bd-abcde"
    logs.mkdir(parents=True)
    (logs / "sidecar.log").write_text("INFO ready\nERROR failed\n", encoding="utf-8")
    (logs / "sidecar.previous.log").write_text("ERROR previous\n", encoding="utf-8")
    (logs.parent / "legacy-pod-0.log").write_text("INFO ready\n", encoding="utf-8")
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
    observability = markdown.split("## 11.", 1)[1].split("## 12.", 1)[0]
    security = markdown.split("## 10.", 1)[1].split("## 11.", 1)[0]
    appendix = MarkdownReportGenerator("pt-BR").generate_appendix(bundle)
    assert "### Services" in inventory
    assert "| ConfigMap |" in security
    assert security.count("| `app-secret` | envKeyRef (3 chaves) | `backend-acesso-app` |") == 1
    assert "Warning" in observability
    assert "| Pod | Container | Linhas | Estado da coleta | Níveis detectados |" in observability
    assert "| `backend-acesso-app-7d89bd-abcde` | `sidecar` | 2 | Coletado | ERROR:1, INFO:1 |" in observability
    assert "| `backend-acesso-app-7d89bd-abcde` | `sidecar` (amostra anterior) | 1 | Coletado | ERROR:1 |" in observability
    assert "| `legacy-pod-0` | — | 1 | Coletado | INFO:1 |" in observability
    assert "| ConfigMap | Chaves |" not in appendix
    assert "service_backend_acesso_app.yaml" in appendix


def test_dependencies_prefer_slice_only_for_the_same_service_and_pod() -> None:
    edges = tuple(
        DependencyEdge(
            source_kind=kind, source_name=source, target_kind="Pod", target_name=pod,
            relation="targets", status=DependencyStatus.MATCHED, namespace=EXAMPLE_NAMESPACE,
        )
        for kind, source, pod in (
            ("Endpoints", "api", "api-0"), ("Endpoints", "api", "api-1"),
            ("Endpoints", "api-canary", "api-0"),
            ("EndpointSlice", "api-canary-xvz", "api-0"),
        )
    )
    endpoints = (ServiceEndpointsSpec(
        name="api-canary-xvz", namespace=EXAMPLE_NAMESPACE, service_name="api",
        resource_kind="EndpointSlice",
        source=DataSourceRef(file_path="slice.yaml", resource_kind="EndpointSlice", resource_name="api-canary-xvz"),
    ),)
    rows = _dependency_rows(edges, endpoints)
    assert [(source, target) for source, target, _, _ in rows] == [
        ("`Endpoints/api`", "`Pod/api-1`"),
        ("`Endpoints/api-canary`", "`Pod/api-0`"),
        ("`EndpointSlice/api-canary-xvz`", "`Pod/api-0`"),
    ]


@pytest.mark.parametrize(("locale", "node", "operator", "warning"), [
    ("pt-BR", "1 nó worker", "1 operador", "Eventos Warning"),
    ("en-US", "1 worker node", "1 operator", "Warning events"),
    ("es-ES", "1 nodo worker", "1 operador", "Eventos Warning"),
    ("it-IT", "1 nodo worker", "1 operatore", "Eventi Warning"),
])
def test_executive_summary_reports_only_observed_warning_reasons(
    analysis_tree: Path, tmp_path: Path, locale: str, node: str, operator: str, warning: str,
) -> None:
    config = AnalyzerConfig(workloads_base=analysis_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    events = tuple(
        EventSpec(
            name=reason, namespace=namespace, event_type=event_type, reason=reason,
            source=DataSourceRef(file_path="event.yaml", resource_kind="Event", resource_name=reason),
        )
        for namespace, event_type, reason in (
            (EXAMPLE_NAMESPACE, "Warning", "BackOff"),
            (EXAMPLE_NAMESPACE, "Normal", "Started"),
            (OTHER_NAMESPACE, "Warning", "FailedMount"),
        )
    )
    finding = Finding(
        id="RES-OPER-001", category="OPER", severity=Severity.MEDIUM, confidence=Confidence.HIGH,
        namespace=EXAMPLE_NAMESPACE, analysis="CSV: UpgradeAvailable",
        sources=(DataSourceRef(file_path="csv.yaml", resource_kind="ClusterServiceVersion", resource_name="example"),),
    )
    bundle = replace(
        bundle,
        context=replace(bundle.context, bundle=bundle.context.bundle.model_copy(update={"events": events})),
        analysis=bundle.analysis.model_copy(update={"findings": (finding,), "worknodes_considered": 1}),
    )
    report = MarkdownReportGenerator(locale).generate(bundle)
    narrative = report.split("\n## 1.", 1)[1].split("\n## 2.", 1)[0]
    assert f"**{node}**" in narrative
    assert re.search(rf"{re.escape(operator)}\b", narrative)
    assert f"**{warning}:** `BackOff`." in narrative
    assert "FailedMount" not in narrative and "Started" not in narrative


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
