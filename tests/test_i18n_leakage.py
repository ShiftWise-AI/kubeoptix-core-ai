"""Bloqueios contra vazamento de idioma e desalinhamento de i18n."""

from __future__ import annotations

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
)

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
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    report = MarkdownReportGenerator(locale).generate(bundle)

    for marker in PT_FORBIDDEN_MARKERS:
        assert marker not in report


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
