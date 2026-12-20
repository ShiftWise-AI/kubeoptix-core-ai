"""Testes de integração das visualizações no relatório Markdown."""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.models.evidence import Confidence
from kubeoptix_core_ai.models.finding import Finding, Severity
from kubeoptix_core_ai.models.finding import EvidenceItem
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.visualization.builders import build_all_visualizations
from kubeoptix_core_ai.visualization.models import VisualizationStatus
from kubeoptix_core_ai.visualization.pipeline import VisualizationPipeline
from kubeoptix_core_ai.visualization.png.assets import safe_asset_filename
from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"
OTHER_NAMESPACE = "other-ns-prd"


@pytest.fixture
def full_analysis_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    ns = base / EXAMPLE_NAMESPACE
    app = ns / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    (app / "services").mkdir(parents=True)
    (app / "routes").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )
    shutil.copy(
        FIXTURES / "service_backend_acesso_app.yaml",
        app / "services" / "backend-acesso-app.yaml",
    )
    shutil.copy(
        FIXTURES / "route_backend_acesso_app.yaml",
        app / "routes" / "backend-acesso-app.yaml",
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


def test_visualization_bundle_includes_numeric_and_flowcharts(
    full_analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=full_analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    assets_dir = tmp_path / "viz_assets"
    viz = VisualizationPipeline().build(
        bundle,
        assets_dir=assets_dir,
        assets_prefix="viz_assets",
    )

    available = [v for v in viz.visualizations if v.status == VisualizationStatus.AVAILABLE]
    assert any(v.id == "cpu_request" for v in available)
    for v in available:
        assert v.image_relpath
        assert v.provenance

    flowcharts = [v for v in viz.visualizations if v.dataset_kind == "flowchart"]
    assert flowcharts
    for v in flowcharts:
        if v.status == VisualizationStatus.AVAILABLE:
            assert v.diagram_engine == "drawsvg"
            assert v.image_relpath
            assert v.yaml_sources
        else:
            assert v.unavailable_reason
    assert list(assets_dir.glob("*.png"))


def test_markdown_contains_png_images(
    full_analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=full_analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    assets_dir = tmp_path / "assets"
    md = MarkdownReportGenerator().generate(bundle, assets_dir=assets_dir)

    capacity_alt = CHARTS_AND_CAPTIONS["pt-BR"]["figures"]["fig_capacity"]["alt"]
    assert f"![{capacity_alt}][fig-capacity]" in md
    assert "data:image/png;base64," in md
    assert "### Visualização do namespace" not in md
    assert list(assets_dir.glob("*.png"))


def test_external_communication_skipped_without_routes(tmp_path: Path) -> None:
    base = tmp_path / "metadados"
    ns = base / OTHER_NAMESPACE
    app = ns / "apps" / "other-api"
    (app / "deployments").mkdir(parents=True)
    deployment = FIXTURES / "deployment_backend_acesso_app.yaml"
    content = deployment.read_text(encoding="utf-8")
    content = content.replace("example-ns-prd", OTHER_NAMESPACE)
    content = content.replace("backend-acesso-app", "other-api")
    (app / "deployments" / "other-api.yaml").write_text(content, encoding="utf-8")

    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")

    config = AnalyzerConfig(workloads_base=base, worknodes_path=nodes)
    bundle = AssessmentPipeline(config).run(OTHER_NAMESPACE)
    viz = build_all_visualizations(bundle)
    ext = next(
        (v for v in viz.visualizations if v.id == "external_communication"),
        None,
    )
    if ext is None:
        ext = next(
            (v for v in viz.visualizations if v.section == "communication_external"),
            None,
        )
    assert ext is not None
    assert ext.status == VisualizationStatus.UNAVAILABLE


def test_warning_events_drive_event_chain_from_aggregated_reasons(
    full_analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=full_analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    event = EventSpec(
        name="failed-metric",
        namespace=EXAMPLE_NAMESPACE,
        event_type="Warning",
        reason="FailedGetResourceMetric",
        count=461,
        involved_kind="Deployment",
        involved_name="backend-acesso-app",
        source=DataSourceRef(
            file_path="resources/events/event.yaml",
            resource_kind="Event",
            resource_name="failed-metric",
            namespace=EXAMPLE_NAMESPACE,
        ),
    )
    inventory = bundle.context.bundle.model_copy(update={"events": (event,)})
    bundle = replace(bundle, context=replace(bundle.context, bundle=inventory))
    assets_dir = tmp_path / "events-assets"

    VisualizationPipeline().build(bundle, assets_dir=assets_dir)

    svg = (assets_dir / "event_chain.svg").read_text(encoding="utf-8")
    assert "FailedGetResourceMetric" in svg
    assert "461" in svg
    markdown = MarkdownReportGenerator().generate(bundle, assets_dir=assets_dir)
    event_alt = CHARTS_AND_CAPTIONS["pt-BR"]["figures"]["fig_event_chain"]["alt"]
    assert f"![{event_alt}][fig-event-chain]" in markdown


def test_besteffort_namespace_omits_sizing_chart(
    full_analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=full_analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    workloads = tuple(
        workload.model_copy(update={
            "containers": tuple(
                container.model_copy(update={
                    "cpu_request": None,
                    "cpu_limit": None,
                    "memory_request": None,
                    "memory_limit": None,
                })
                for container in workload.containers
            ),
            "qos_class": "BestEffort",
        })
        for workload in bundle.context.workloads
    )
    inventory = bundle.context.bundle.model_copy(update={"workloads": workloads})
    bundle = replace(bundle, context=replace(bundle.context, bundle=inventory))
    assets_dir = tmp_path / "besteffort-assets"

    VisualizationPipeline().build(bundle, assets_dir=assets_dir)
    markdown = MarkdownReportGenerator().generate(bundle, assets_dir=assets_dir)

    assert not (assets_dir / "workload_sizing.png").exists()
    assert "100% QoS BestEffort" in markdown


def test_ml_chart_omits_fleet_scale_without_fleet_findings(
    full_analysis_tree: Path, tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=full_analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    finding = Finding(
        id="ML-MLCLUST-001",
        category="MLCLUST",
        severity=Severity.INFO,
        confidence=Confidence.MEDIUM,
        namespace=EXAMPLE_NAMESPACE,
        workload="backend-acesso-app",
        evidence=(
            EvidenceItem(
                description="Composição dos grupos",
                value="[backend-acesso-app]",
            ),
        ),
        analysis="Grupo estatístico local.",
    )
    report = bundle.analysis.model_copy(
        update={"findings": (finding,), "ml_enabled": True}
    )
    bundle = replace(bundle, analysis=report)
    assets_dir = tmp_path / "ml-assets"

    VisualizationPipeline().build(bundle, assets_dir=assets_dir)

    texts = {
        text.text
        for text in ET.parse(assets_dir / "ml_insights.svg").findall(
            ".//{http://www.w3.org/2000/svg}text"
        )
    }
    assert "P10" not in texts
    assert "P50" not in texts
    assert "P90" not in texts


def test_report_flowcharts_export_svg_and_png(
    full_analysis_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=full_analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    assets_dir = tmp_path / "viz_assets"

    viz = VisualizationPipeline().build(
        bundle,
        assets_dir=assets_dir,
        assets_prefix="viz_assets",
    )

    for section in (
        "workloads", "communication_external", "communication_internal",
        "communication_dependencies", "workload_node",
    ):
        diagrams = viz.by_section(section)
        assert diagrams
        for diagram in diagrams:
            assert diagram.status == VisualizationStatus.AVAILABLE
            assert diagram.diagram_engine == "drawsvg"
            png = assets_dir / safe_asset_filename(diagram.id)
            assert png.is_file()
            assert png.with_suffix(".svg").is_file()
