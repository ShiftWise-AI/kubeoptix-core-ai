"""Bloqueios contra vazamento de idioma e desalinhamento de i18n."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.report.i18n import (
    CHARTS_AND_CAPTIONS,
    SUPPORTED_LOCALES,
    translate_report,
)
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from tests.conftest import EXAMPLE_NAMESPACE


PT_FORBIDDEN_MARKERS = (
    "Porta",
    "exposição HTTP",
    "nenhuma evidenciada",
    "grupo(s)",
    "indício(s)",
    "nó(s)",
    "CRÍTICO",
    "MÉDIO",
    "BAIXO",
    "Indisponível",
    "Nenhum dado disponível",
    "Legenda de probes",
    "A condição representa o estado no momento da coleta.",
    "Não determinado com os dados disponíveis.",
    "Validar a evidência antes de definir uma ação.",
    "A conclusão está limitada aos artefatos disponíveis nesta coleta.",
    "Evidência observada",
    "Achados Informativos",
    "Nenhum finding registrado.",
    "Recursos afetados",
    "Fonte(s)",
    "Estado da evidência",
    "Ocorrências",
    "CPU request não configurado",
    "Memory request não configurada",
    "CPU limit não configurado",
    "Memory limit não configurada",
    "não define CPU request",
    "não define memory request",
    "não define CPU limit",
    "não define memory limit",
    "sem NetworkPolicy",
    "Risco potencial de indisponibilidade",
    "Réplica única é uma exposição",
    "disrupções",
    "Sem topologia",
    "Uso/backup",
    "Status do router",
    "| Operador |",
    "agrupadas",
    "não configurado",
    "Não há",
    "No há",
    "Replicas desejadas",
    "nó=",
    "arquivos=",
    "unidades",
    "indícios",
    "Métodos estatísticos robustos",
    "CSV instalado",
    "Package (canal)",
    "Origem",
    "Destino",
    "1 nó",
    "Reasons Warning (contagem acumulada)",
    "CRDs não coletados ou vazios podem ocultar estado de operadores",
    "Nenhum container do namespace possui métricas válidas",
    "CPU e memória reais não podem ser usadas para dimensionamento",
    "Limitações gerais",
    "[drawsvg] e [resvg-py]",
)
LOCALE_VALID_MARKER_OVERLAPS = {
    "es-ES": {"| Operador |", "CSV instalado", "Destino", "unidades"},
    "it-IT": {"Porta"},
}

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def analysis_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    namespace = base / EXAMPLE_NAMESPACE
    app = namespace / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )
    pods = namespace / "resources" / "pods"
    pods.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods / "pod.yaml")
    metrics = namespace / "resources" / "pods.metrics.k8s.io"
    metrics.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "pod_metrics_backend_acesso_app.yaml",
        metrics / "m.yaml",
    )
    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_generated_report_has_no_pt_br_markers(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=True)
    report = MarkdownReportGenerator(locale).generate(bundle)

    def marker_pattern(marker: str) -> str:
        pattern = re.escape(marker)
        if marker[0].isalnum():
            pattern = rf"(?<!\w){pattern}"
        if marker[-1].isalnum():
            pattern = rf"{pattern}(?!\w)"
        return pattern

    leaked_markers = [
        marker for marker in PT_FORBIDDEN_MARKERS
        if marker not in LOCALE_VALID_MARKER_OVERLAPS.get(locale, set())
        and re.search(marker_pattern(marker), report)
    ]
    assert not leaked_markers, (
        f"Portuguese markers in {locale}: {leaked_markers}; "
        f"lines: {[line for line in report.splitlines() if any(re.search(marker_pattern(marker), line) for marker in leaked_markers)]}"
    )
    if locale != "en-US":
        assert "### General limitations" not in report
        assert "| Domain | State | Reason | Effect on conclusion |" not in report
        assert "Runtime metrics" not in report
        assert "Suggested namespace redistribution" not in report


@pytest.mark.parametrize(
    ("locale", "tools", "methods"),
    (
        (
            "pt-BR",
            "[drawsvg](https://pypi.org/project/drawsvg/) e [resvg-py](https://pypi.org/project/resvg-py/).",
            "Métodos estatísticos robustos (z-score via mediana/MAD, IQR, distância ao centroide, similaridade por cosseno e regressão temporal)",
        ),
        (
            "en-US",
            "[drawsvg](https://pypi.org/project/drawsvg/) and [resvg-py](https://pypi.org/project/resvg-py/).",
            "Robust statistical methods (median/MAD z-score, IQR, centroid distance, cosine similarity and temporal regression)",
        ),
        (
            "es-ES",
            "[drawsvg](https://pypi.org/project/drawsvg/) y [resvg-py](https://pypi.org/project/resvg-py/).",
            "Métodos estadísticos robustos (z-score mediante mediana/MAD, IQR, distancia al centroide, similitud coseno y regresión temporal)",
        ),
        (
            "it-IT",
            "[drawsvg](https://pypi.org/project/drawsvg/) e [resvg-py](https://pypi.org/project/resvg-py/).",
            "Metodi statistici robusti (z-score tramite mediana/MAD, IQR, distanza dal centroide, similarità coseno e regressione temporale)",
        ),
    ),
)
def test_appendix_b_references_are_localized(
    locale: str,
    tools: str,
    methods: str,
) -> None:
    source_tools = (
        "[drawsvg](https://pypi.org/project/drawsvg/) e "
        "[resvg-py](https://pypi.org/project/resvg-py/)."
    )
    source_methods = (
        "Métodos estatísticos robustos (z-score via mediana/MAD, IQR, "
        "distância ao centroide, similaridade por cosseno e regressão temporal)"
    )

    assert translate_report(source_tools, locale) == tools
    assert translate_report(source_methods, locale) == methods


@pytest.mark.parametrize(
    ("locale", "grouped", "ml_summary", "reference"),
    (
        (
            "pt-BR",
            "2 ocorrências agrupadas",
            "2 indícios estatísticos complementares — interpretar como hipóteses para investigação, não como defeitos confirmados.",
            "(ver ML-MLFLEET-001)",
        ),
        (
            "en-US",
            "2 grouped occurrences",
            "2 complementary statistical indicators — interpret them as hypotheses for investigation, not confirmed defects.",
            "(see ML-MLFLEET-001)",
        ),
        (
            "es-ES",
            "2 ocurrencias agrupadas",
            "2 indicios estadísticos complementarios: interpretarlos como hipótesis de investigación, no como defectos confirmados.",
            "(ver ML-MLFLEET-001)",
        ),
        (
            "it-IT",
            "2 occorrenze raggruppate",
            "2 indicazioni statistiche complementari: interpretarle come ipotesi da approfondire, non come difetti confermati.",
            "(vedi ML-MLFLEET-001)",
        ),
    ),
)
def test_ml_group_and_reference_fragments_are_localized(
    locale: str,
    grouped: str,
    ml_summary: str,
    reference: str,
) -> None:
    assert translate_report(f"2 {translate_report('ocorrências agrupadas', locale)}", locale) == grouped
    source_ml_summary = (
        "2 indícios estatísticos complementares — interpretar como hipóteses "
        "para investigação, não como defeitos confirmados."
    )
    assert translate_report(source_ml_summary, locale) == ml_summary
    assert translate_report("(ver ML-MLFLEET-001)", locale) == reference


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_crd_and_runtime_metric_limitations_are_localized(locale: str) -> None:
    source = "\n".join((
        "CRDs não coletados ou vazios podem ocultar estado de operadores e recursos de plataforma.",
        "Nenhum container do namespace possui métricas válidas utilizáveis em PodMetrics.",
        "CPU e memória reais não podem ser usadas para dimensionamento; a análise fica limitada a requests e limits declarados.",
    ))

    translated = translate_report(source, locale)

    assert "CRDs não coletados" not in translated
    assert "Nenhum container do namespace" not in translated
    assert "CPU e memória reais" not in translated


@pytest.mark.parametrize(
    ("locale", "expected"),
    (
        (
            "pt-BR",
            (
                "Uso/backup", "Status do router", "Origem", "Destino", "Operador",
                "CSV instalado", "Versão", "Package (canal)", "unidades",
                "disrupções", "1 nó", "Sem topologia",
                "Reasons Warning (contagem acumulada)", "Motivo", "Qtd.",
            ),
        ),
        (
            "en-US",
            (
                "Usage/backup", "Router status", "Source", "Destination", "Operator",
                "Installed CSV", "Version", "Package (channel)", "units",
                "disruptions", "1 node", "No topology",
                "Warning Reasons (cumulative count)", "Reason", "Count",
            ),
        ),
        (
            "es-ES",
            (
                "Uso/copia de seguridad", "Estado del router", "Origen", "Destino",
                "Operador", "CSV instalado", "Versión", "Paquete (canal)",
                "unidades", "interrupciones", "1 nodo", "Sin topología",
                "Razones Warning (conteo acumulado)", "Razón", "Cantidad",
            ),
        ),
        (
            "it-IT",
            (
                "Utilizzo/backup", "Stato del router", "Origine", "Destinazione",
                "Operatore", "CSV installato", "Versione", "Pacchetto (canale)",
                "unità", "interruzioni", "1 nodo", "Senza topologia",
                "Motivi Warning (conteggio cumulativo)", "Motivo", "Quantità",
            ),
        ),
    ),
)
def test_section_headers_and_notes_are_localized(
    locale: str,
    expected: tuple[str, ...],
) -> None:
    source_labels = (
        "Uso/backup", "Status do router", "Origem", "Destino", "Operador",
        "CSV instalado", "Versão", "Package (canal)", "unidades",
        "disrupções", "1 nó", "Sem topologia",
        "Reasons Warning (contagem acumulada)", "Motivo", "Qtd.",
    )
    assert tuple(translate_report(label, locale) for label in source_labels) == expected

    source_notes = "\n".join((
        "2 CSV(s) com reason `Copied` são cópias cluster-wide no namespace — o upgrade é do administrador do cluster, não do dono deste namespace. A tabela abaixo não se repete como inventário de aplicação.",
        "Comparação com `currentCSV` do **canal padrão** do PackageManifest. Não há Subscription neste dump; o canal realmente instalado pode diferir do default.",
        "PackageManifest representa catálogo; CSV representa estado de instalação.",
    ))
    translated_notes = translate_report(source_notes, locale)
    if locale != "pt-BR":
        assert "CSV(s) com reason" not in translated_notes
        assert "Comparação com `currentCSV`" not in translated_notes
        assert "PackageManifest representa catálogo" not in translated_notes


def _leaf_paths(value: object, prefix: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    if isinstance(value, dict):
        paths: set[tuple[str, ...]] = set()
        for key, child in value.items():
            paths.update(_leaf_paths(child, prefix + (str(key),)))
        return paths
    return {prefix}


def test_chart_locale_key_parity_is_exact() -> None:
    paths_by_locale = {
        locale: _leaf_paths(CHARTS_AND_CAPTIONS[locale])
        for locale in SUPPORTED_LOCALES
    }
    expected = paths_by_locale["pt-BR"]
    for locale in SUPPORTED_LOCALES:
        assert paths_by_locale[locale] == expected


def test_translate_report_does_not_fallback_to_another_language() -> None:
    source = "X-KubeOptix-Untranslated-Key"
    for locale in SUPPORTED_LOCALES:
        assert translate_report(source, locale) == source
