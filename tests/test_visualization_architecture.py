"""Testes do diagrama de arquitetura do namespace."""

from __future__ import annotations

import shutil
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image

from kubeoptix_core_ai.analysis.namespace_partition import (
    propose_namespace_partition_from_context,
)
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.report.i18n import SUPPORTED_LOCALES
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.visualization.datasets.architecture import (
    build_namespace_architecture_diagram,
    build_proposed_namespace_architecture_diagram,
    build_report_architecture_diagram,
)
from kubeoptix_core_ai.visualization.models import (
    DiagramEdge,
    DiagramNode,
    FlowchartDataset,
)
from kubeoptix_core_ai.visualization.png.architecture import (
    _architecture_lanes,
    render_architecture_png,
)
from kubeoptix_core_ai.visualization.png.export_config import layout_profile_for_viz
from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def architecture_tree(tmp_path: Path) -> Path:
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

    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


def test_architecture_diagram_focuses_on_communication(
    architecture_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=architecture_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    diagram = build_namespace_architecture_diagram(bundle)

    assert diagram is not None
    labels = {n.label for n in diagram.nodes}
    assert any(label.startswith("Pod/") for label in labels)
    assert any("inst." in label for label in labels)
    assert any(label.startswith("Service/") for label in labels)
    assert any(label.startswith("Route/") for label in labels)
    assert not any(label.startswith("Secret/") for label in labels)
    assert not any(label.startswith("Image/") for label in labels)
    assert not any(label.startswith("Registry/") for label in labels)
    assert not any(label.startswith("ConfigMap/") for label in labels)


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_report_architecture_uses_observed_relationships_and_theme(
    architecture_tree: Path, tmp_path: Path, locale: str,
) -> None:
    config = AnalyzerConfig(workloads_base=architecture_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=False)
    workload = bundle.context.workloads[0].model_copy(update={
        "referenced_configmaps": ("app-config",),
        "referenced_secrets": ("app-secret",),
    })
    inventory = bundle.context.bundle.model_copy(update={"workloads": (workload,)})
    bundle = replace(bundle, context=replace(bundle.context, bundle=inventory))
    diagram = build_report_architecture_diagram(bundle, locale)
    assert diagram is not None
    labels = {node.id: node.label for node in diagram.nodes}
    pairs = {(labels[edge.source_id], labels[edge.target_id]) for edge in diagram.edges}
    deployment = f"{workload.kind}/{workload.name}"
    assert (deployment, "ConfigMap/app-config") in pairs
    assert (deployment, "Secret/app-secret") in pairs
    assert any(edge.edge_type == "routes_to" for edge in diagram.edges)
    assert any(edge.edge_type == "selects" for edge in diagram.edges)
    assert any("example-backend.apps.cluster.local" in node.details for node in diagram.nodes if node.node_type == "route")
    assert any("8081 → 8081" in detail for node in diagram.nodes if node.node_type == "service" for detail in node.details)
    assert any("registry.example.com:4567/example/backend:v2026.06.12" in node.details for node in diagram.nodes if node.node_type == "workload")
    assert {
        node.label for node in diagram.nodes if "unmatched" in node.details
    } == {"ConfigMap/app-config", "Secret/app-secret"}
    assert diagram.subgraphs[0].title.endswith("osc3dv0117")
    lanes = _architecture_lanes(diagram)
    assert any(lane.route and lane.service and lane.workload and len(lane.configs) == 2 for lane in lanes)
    path = tmp_path / "architecture.png"
    render_architecture_png(diagram, path, locale)
    svg = ET.parse(path.with_suffix(".svg"))
    unmatched_cards = [
        rect for rect in svg.findall(".//{http://www.w3.org/2000/svg}rect")
        if rect.get("stroke") == "#EA580C"
        and rect.get("stroke-dasharray") == "6,4"
    ]
    assert unmatched_cards
    with Image.open(path) as image:
        assert image.width == 1600 and 420 <= image.height <= 900
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
        colors = {color for _, color in image.convert("RGB").getcolors(image.width * image.height)}
        assert {(245, 243, 255), (240, 253, 250), (239, 246, 255)} <= colors


def test_architecture_extends_for_dense_fanout_without_false_ingress(tmp_path: Path) -> None:
    client = DiagramNode(id="client", node_type="external", label="External client")
    route = DiagramNode(id="route", node_type="route", label="Route/shared")
    service = DiagramNode(id="service", node_type="service", label="Service/shared")
    workloads = tuple(
        DiagramNode(id=f"workload-{i}", node_type="workload", label=f"Deployment/app-{i}")
        for i in range(9)
    )
    config = DiagramNode(
        id="config", node_type="config", label="ConfigMap/configuration-with-a-name-longer-than-a-card",
    )
    diagram = FlowchartDataset(
        title="Namespace architecture", question="Ingress and dependencies",
        nodes=(client, route, service, *workloads, config),
        edges=(
            DiagramEdge(source_id=client.id, target_id=route.id, edge_type="ingress"),
            DiagramEdge(source_id=route.id, target_id=service.id, edge_type="routes_to"),
            *(DiagramEdge(source_id=service.id, target_id=node.id, edge_type="selects") for node in workloads[:-1]),
            DiagramEdge(source_id=workloads[-1].id, target_id=config.id, edge_type="references"),
        ),
    )
    path = tmp_path / "fanout.png"
    render_architecture_png(diagram, path, "en-US")

    svg = ET.parse(path.with_suffix(".svg"))
    ns = {"s": "http://www.w3.org/2000/svg"}
    text = [part.text for part in svg.findall(".//s:text", ns)]
    assert text.count("External client") == text.count("Route:") == text.count("Service:") == 1
    assert text.count("Deployment:") == len(workloads)
    assert "app-8" in text
    assert "".join(line for line in text if line and (line.startswith("configuration-") or line.endswith("-a-card"))) == (
        "configuration-with-a-name-longer-than-a-card"
    )
    workload_cards = [
        rect for rect in svg.findall(".//s:rect", ns)
        if rect.get("fill") == "#EFF6FF" and float(rect.attrib["width"]) > 100
    ]
    bounds = [(float(rect.attrib["y"]), float(rect.attrib["height"])) for rect in workload_cards]
    assert len(bounds) == len(workloads)
    assert all(top + height < next_top for (top, height), (next_top, _) in pairwise(bounds))
    with Image.open(path) as image:
        assert image.width == 1600 and image.height > 900
        top, height = bounds[-2]
        assert image.getpixel((922, round(top + height / 2))) == (100, 116, 139)
        top, height = bounds[-1]
        # The orphan workload only has an outbound ConfigMap reference.
        assert image.getpixel((922, round(top + height / 2))) == (248, 250, 252)


def test_architecture_section_in_namespace_overview(
    architecture_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=architecture_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    assets_dir = tmp_path / "assets"
    md = MarkdownReportGenerator().generate(bundle, assets_dir=assets_dir)

    overview_start = md.index("## 13. Arquitetura e dependências")
    cpu_start = md.index("## 14. Findings priorizados")
    overview = md[overview_start:cpu_start]

    assert "## 13. Arquitetura e dependências" in md
    assert "## 5. Recursos e capacidade" in md
    assert "```text" not in overview
    assert "### Arquitetura reversa (fallback textual)" not in overview
    assert (
        "Diagrama gerado a partir dos manifests YAML" in overview
        or "Diagrama de arquitetura indisponível" in overview
        or "Fluxo de entrada, Service e dependências internas" in overview
    )
    if (
        "![Arquitetura do namespace]" in overview
        or 'alt="Arquitetura do namespace"' in overview
    ):
        assert (assets_dir / "namespace_architecture.png").is_file()


def test_architecture_without_proven_relations_returns_none(tmp_path: Path) -> None:
    base = tmp_path / "metadados"
    ns = base / "empty-ns"
    ns.mkdir(parents=True)

    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "node.yaml")

    config = AnalyzerConfig(workloads_base=base, worknodes_path=nodes)
    bundle = AssessmentPipeline(config).run("empty-ns")

    assert build_namespace_architecture_diagram(bundle) is None

    md = MarkdownReportGenerator().generate(bundle)
    assert (
        "Não foram identificadas relações de comunicação suficientes no inventário YAML"
        in md
    )


def _write_deployment(path: Path, name: str, namespace: str, *, kind: str = "Deployment") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""apiVersion: apps/v1
kind: {kind}
metadata:
  name: {name}
  namespace: {namespace}
spec:
  replicas: 1
  selector:
    matchLabels:
      app: {name}
  template:
    metadata:
      labels:
        app: {name}
    spec:
      containers:
      - name: app
        image: example/{name}:1
        resources:
          requests:
            cpu: 10m
            memory: 32Mi
""",
        encoding="utf-8",
    )


def _write_service(path: Path, name: str, namespace: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""apiVersion: v1
kind: Service
metadata:
  name: {name}
  namespace: {namespace}
spec:
  selector:
    app: {name}
  ports:
  - port: 8080
    targetPort: 8080
""",
        encoding="utf-8",
    )


def _write_route(path: Path, name: str, namespace: str, target: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""apiVersion: route.openshift.io/v1
kind: Route
metadata:
  name: {name}
  namespace: {namespace}
spec:
  host: {name}.example.com
  to:
    kind: Service
    name: {target}
  tls:
    termination: edge
""",
        encoding="utf-8",
    )


@pytest.fixture
def crowded_namespace_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    ns_name = "crowded-ns"
    ns = base / ns_name
    frontend = ns / "apps" / "frontend"
    batch = ns / "apps" / "batch"
    for index in range(3):
        _write_deployment(
            frontend / "deployments" / f"web-{index}.yaml",
            f"web-{index}",
            ns_name,
        )
        _write_service(
            frontend / "services" / f"web-{index}.yaml",
            f"web-{index}",
            ns_name,
        )
        _write_deployment(
            batch / "deployments" / f"job-{index}.yaml",
            f"job-{index}",
            ns_name,
        )
    _write_route(frontend / "routes" / "web-public.yaml", "web-public", ns_name, "web-0")
    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


def test_architecture_section_suggests_namespace_split(
    crowded_namespace_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=crowded_namespace_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run("crowded-ns")
    partition = propose_namespace_partition_from_context(bundle.context)
    assert partition.should_split is True
    assert any(f.category == "ARCH" for f in bundle.analysis.findings)

    assets = tmp_path / "assets"
    md = MarkdownReportGenerator().generate(bundle, assets_dir=assets)
    overview_start = md.index("## 13. Arquitetura e dependências")
    cpu_start = md.index("## 14. Findings priorizados")
    overview = md[overview_start:cpu_start]
    assert "### Redistribuição sugerida do namespace" in overview or "Namespace sugerido" in overview
    assert "Grupo de aplicação" in overview
    assert "Namespace sugerido" in overview
    for group in partition.groups:
        assert f"`{group.suggested_name}`" in overview
        png = assets / f"proposed_ns_{group.slug}.png"
        assert png.name in overview
        assert png.is_file()
        assert png.with_suffix(".svg").is_file()


@pytest.mark.parametrize("locale", ["pt-BR", "en-US", "es-ES", "it-IT"])
def test_architecture_finding_links_match_localized_heading(
    crowded_namespace_tree: Path, tmp_path: Path, locale: str,
) -> None:
    from tests.test_report_markdown import _validate_with_pandoc

    if not shutil.which("pandoc"):
        pytest.skip("Pandoc is required to validate links")
    config = AnalyzerConfig(
        workloads_base=crowded_namespace_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run("crowded-ns", enable_ml=False)
    markdown = MarkdownReportGenerator(locale).generate(bundle)
    assert "### RES-ARCH-" in markdown
    _validate_with_pandoc(markdown, tmp_path)


def test_proposed_architecture_diagram_keeps_group_workloads(
    crowded_namespace_tree: Path, tmp_path: Path
) -> None:
    config = AnalyzerConfig(
        workloads_base=crowded_namespace_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run("crowded-ns")
    partition = propose_namespace_partition_from_context(bundle.context)
    assert partition.groups
    proposal = partition.groups[0]
    diagram = build_proposed_namespace_architecture_diagram(bundle, proposal)
    assert diagram is not None
    pod_labels = [node.label for node in diagram.nodes if node.label.startswith("Pod/")]
    assert len(pod_labels) == len(proposal.workload_names)
    assert all(any(name in label for label in pod_labels) for name in proposal.workload_names)


def test_proposed_namespace_viz_uses_architecture_layout() -> None:
    assert layout_profile_for_viz("proposed_ns_frontend") == "architecture"
    assert layout_profile_for_viz("cpu_request") == "diagram"
