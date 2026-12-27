"""Testes do diagrama de arquitetura do namespace."""

from __future__ import annotations

import re
import shutil
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import yaml
from PIL import Image

from kubeoptix_core_ai.analysis.namespace_partition import (
    ProposedNamespace,
    propose_namespace_partition_from_context,
)
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.models.source import FieldRef
from kubeoptix_core_ai.models.storage import VolumeSpec
from kubeoptix_core_ai.report.i18n import (
    CHARTS_AND_CAPTIONS,
    SUPPORTED_LOCALES,
    translate_report,
)
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.visualization.datasets.architecture import (
    build_namespace_architecture_diagram,
    build_proposed_namespace_architecture_diagram,
    build_report_architecture_diagram,
)
from kubeoptix_core_ai.visualization.markdown import embed_markdown_images
from kubeoptix_core_ai.visualization.models import (
    DiagramEdge,
    DiagramNode,
    FlowchartDataset,
)
from kubeoptix_core_ai.visualization.pipeline import report_assets_prefix
from kubeoptix_core_ai.visualization.png.architecture import render_architecture_png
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
    original = bundle.context.workloads[0]
    workload = original.model_copy(update={
        "referenced_configmaps": ("app-config", "kube-root-ca.crt", "openshift-service-ca.crt"),
        "referenced_secrets": ("app-secret", "default-token-123", "default-dockercfg-123"),
        "volumes": (VolumeSpec(
            name="data", volume_type="persistentVolumeClaim", claim_name="assessment-data",
            source=FieldRef.from_source(original.source, "spec.template.spec.volumes[0]"),
        ),),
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
    } == {"ConfigMap/app-config", "Secret/app-secret", "PVC/assessment-data"}
    assert not any("-ca.crt" in label or "default-" in label for label in labels.values())
    assert diagram.subgraphs[0].title.endswith("osc3dv0117")
    path = tmp_path / "architecture.png"
    render_architecture_png(diagram, path, locale)
    svg = ET.parse(path.with_suffix(".svg"))
    svg_root = svg.getroot()
    svg_width = float(svg_root.attrib["width"])
    svg_height = float(svg_root.attrib["height"])
    assert svg_width == 1480
    assert [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", svg_root.attrib["viewBox"])] == [
        0, 0, 1480, svg_height,
    ]
    svg_text = [part.text for part in svg.findall(".//{http://www.w3.org/2000/svg}text")]
    assert svg_text[0] == translate_report("Arquitetura declarada do namespace", locale).upper()
    assert all(
        translate_report(label, locale) in svg_text
        for label in (
            "Rota", "Serviço", "Carga de trabalho", "Config. e armazenamento",
            "Namespace", "Fluxo de Tráfego", "Dependência / Montagem",
        )
    )
    legend_y = svg_height - 64
    assert any(
        rect.get("x") == "36" and float(rect.get("y", "0")) == legend_y
        and rect.get("width") == "1408" and rect.get("height") == "46"
        for rect in svg.findall(".//{http://www.w3.org/2000/svg}rect")
    )
    unmatched_cards = [
        rect for rect in svg.findall(".//{http://www.w3.org/2000/svg}rect")
        if rect.get("stroke") == "#EA580C"
        and rect.get("stroke-dasharray") == "5,4"
    ]
    assert len([card for card in unmatched_cards if card.get("rx") == "10"]) == 3
    with Image.open(path) as image:
        assert image.width == 1800 and image.height >= 680
        assert abs(image.height - svg_height * 1800 / 1480) <= 1
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
        colors = {color for _, color in image.convert("RGB").getcolors(image.width * image.height)}
        assert {(245, 243, 255), (240, 253, 250), (239, 246, 255)} <= colors


def test_architecture_extends_for_dense_fanout_without_false_ingress(tmp_path: Path) -> None:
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
        nodes=(route, service, *workloads, config),
        edges=(
            DiagramEdge(source_id=route.id, target_id=service.id, edge_type="routes_to"),
            *(DiagramEdge(source_id=service.id, target_id=node.id, edge_type="selects") for node in workloads[:-1]),
            DiagramEdge(source_id=workloads[-1].id, target_id=config.id, edge_type="references"),
            DiagramEdge(source_id=route.id, target_id=config.id, edge_type="references"),
        ),
    )
    path = tmp_path / "fanout.png"
    render_architecture_png(diagram, path, "en-US")

    svg = ET.parse(path.with_suffix(".svg"))
    ns = {"s": "http://www.w3.org/2000/svg"}
    text = [part.text for part in svg.findall(".//s:text", ns)]
    assert sum(value.startswith("Route: ") for value in text) == 1
    assert sum(value.startswith("Service: ") for value in text) == 1
    assert sum(value.startswith("Deployment: ") for value in text) == len(workloads)
    assert any("app-8" in value for value in text)
    assert any(
        value.startswith("ConfigMap: ") and value.endswith("configuration-w…")
        for value in text
    )
    workload_cards = [
        rect for rect in svg.findall(".//s:rect", ns)
        if rect.get("fill") == "#EFF6FF" and float(rect.attrib["width"]) > 100
    ]
    bounds = [(float(rect.attrib["y"]), float(rect.attrib["height"])) for rect in workload_cards]
    assert len(bounds) == len(workloads)
    assert all(top + height < next_top for (top, height), (next_top, _) in pairwise(bounds))
    cards = [
        tuple(float(rect.attrib[key]) for key in ("x", "y", "width", "height"))
        for rect in svg.findall(".//s:rect", ns)
        if rect.get("rx") == "10" and float(rect.attrib["x"]) >= 200
    ]
    columns = sorted({(x, x + width) for x, _, width, _ in cards})
    assert len(columns) == 4
    assert columns == [(235.0, 450.0), (505.0, 725.0), (805.0, 1085.0), (1165.0, 1444.0)]
    assert any(line.startswith("→ ConfigMap/") for line in text)
    paths = [
        path for path in svg.findall(".//s:path[@fill='none']", ns)
        if path.get("stroke") in {"#64748B", "#EA580C"}
    ]
    assert paths
    for connection in paths:
        coords = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", connection.attrib["d"])]
        for (x1, y1), (x2, y2) in pairwise(zip(coords[::2], coords[1::2], strict=True)):
            assert x1 == x2 or y1 == y2
            for x, y, width, height in cards:
                assert not (
                    x < max(x1, x2) and min(x1, x2) < x + width
                    and y < max(y1, y2) and min(y1, y2) < y + height
                )
    with Image.open(path) as image:
        assert image.width == 1800 and image.height > 900


def test_architecture_without_routes_starts_without_external_client(tmp_path: Path) -> None:
    service = DiagramNode(id="service", node_type="service", label="Service/api")
    workload = DiagramNode(id="workload", node_type="workload", label="Deployment/api")
    platform_config = DiagramNode(
        id="platform-config", node_type="config", label="ConfigMap/kube-root-ca.crt",
    )
    diagram = FlowchartDataset(
        title="Namespace architecture",
        question="Resource dependencies",
        nodes=(service, workload, platform_config),
        edges=(DiagramEdge(source_id=service.id, target_id=workload.id, edge_type="selects"),),
    )
    path = tmp_path / "without-routes.png"
    render_architecture_png(diagram, path, "en-US")

    svg = ET.parse(path.with_suffix(".svg"))
    ns = {"s": "http://www.w3.org/2000/svg"}
    text = [part.text for part in svg.findall(".//s:text", ns)]
    assert "External client" not in text
    assert "kube-root-ca.crt" not in text
    assert any(value.startswith("Service: ") for value in text)
    assert any(value.startswith("Deployment: ") for value in text)
    service_card = next(
        rect for rect in svg.findall(".//s:rect", ns)
        if rect.get("rx") == "10" and rect.get("stroke") == "#0D9488"
    )
    workload_card = next(
        rect for rect in svg.findall(".//s:rect", ns)
        if rect.get("rx") == "10" and rect.get("stroke") == "#2563EB"
    )
    assert service_card.get("x") == "505"
    assert workload_card.get("x") == "805"
    with Image.open(path) as image:
        assert image.width == 1800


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
    root = crowded_namespace_tree / "crowded-ns" / "apps"
    for index in range(7):
        name = f"standalone-{index}"
        _write_deployment(root / name / "deployments" / f"{name}.yaml", name, "crowded-ns")
    _write_service(root / "standalone-0" / "services" / "standalone-0.yaml", "standalone-0", "crowded-ns")
    _write_route(root / "standalone-0" / "routes" / "public.yaml", "public", "crowded-ns", "standalone-0")
    config = AnalyzerConfig(
        workloads_base=crowded_namespace_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run("crowded-ns")
    partition = propose_namespace_partition_from_context(bundle.context)
    assert partition.should_split is True
    assert any(f.category == "ARCH" for f in bundle.analysis.findings)

    assets = tmp_path / report_assets_prefix("crowded-ns")
    md = MarkdownReportGenerator().generate(bundle, assets_dir=assets)
    overview_start = md.index("## 13. Arquitetura e dependências")
    cpu_start = md.index("## 14. Findings priorizados")
    overview = md[overview_start:cpu_start]
    assert "### Redistribuição sugerida do namespace" in overview or "Namespace sugerido" in overview
    assert "Grupo de aplicação" in overview
    assert "Namespace sugerido" in overview
    assert "Os números nas setas" not in overview
    assert "aparecem apenas na tabela" in overview
    assert len(partition.groups) > 6
    embedded = embed_markdown_images(md, markdown_dir=assets.parent)
    assert "[fig-arch]: data:image/png;base64," in embedded
    for group in partition.groups:
        assert f"`{group.suggested_name}`" in overview
        png = assets / f"proposed_ns_{group.slug}.png"
        has_diagram = len(group.workload_names) > 1 or group.workload_names == ("standalone-0",)
        figure_alt = CHARTS_AND_CAPTIONS["pt-BR"]["figures"]["fig_proposed_ns"]["alt"]
        assert (
            f"![{figure_alt}][fig-proposed-ns-{group.slug}]" in overview
        ) == has_diagram
        assert png.is_file() == has_diagram
        assert (f"[fig-proposed-ns-{group.slug}]: data:image/png;base64," in embedded) == has_diagram
        if has_diagram:
            with Image.open(png) as image:
                assert image.width == 1800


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
    assert {node.label for node in diagram.nodes if node.node_type == "workload"} == {
        f"Deployment/{name}" for name in proposal.workload_names
    }


@pytest.mark.parametrize(("locale", "singleton", "dependencies", "arch_acceptance", "guard_acceptance"), (
    ("pt-BR", "Um workload isolado no grafo", "Dependências declaradas por", "Validar os grupos com", "Confirmar que o Pod recebe"),
    ("en-US", "An isolated workload in the graph", "Dependencies declared by", "Validate the groups with", "Confirm that the Pod receives"),
    ("es-ES", "Un workload aislado en el grafo", "Dependencias declaradas por", "Validar los grupos con", "Confirmar que el Pod recibe"),
    ("it-IT", "Un workload isolato nel grafo", "Dipendenze dichiarate da", "Verificare i gruppi con", "Verificare che il Pod riceva"),
))
def test_unlabeled_architecture_findings_and_plan(
    crowded_namespace_tree: Path, tmp_path: Path, locale: str, singleton: str, dependencies: str,
    arch_acceptance: str, guard_acceptance: str,
) -> None:
    apps = crowded_namespace_tree / "crowded-ns" / "apps"
    bucket = apps / "__no_app__"
    (apps / "frontend").rename(bucket)
    shutil.copytree(apps / "batch", bucket, dirs_exist_ok=True)
    shutil.rmtree(apps / "batch")
    manifest = bucket / "deployments" / "web-0.yaml"
    document = yaml.safe_load(manifest.read_text())
    document["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "BACKEND_URL", "value": "https://web-1:8080"},
        {"name": "SELF_URL", "value": "https://web-0:8080"},
    ]
    manifest.write_text(yaml.safe_dump(document))
    config = AnalyzerConfig(workloads_base=crowded_namespace_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run("crowded-ns", enable_ml=False)
    md = MarkdownReportGenerator(locale).generate(bundle)
    section = md.split("\n## 13.", 1)[1].split("\n## 14.", 1)[0]
    assert singleton in section and "__no_app__" not in section
    assert "Diagrama de arquitetura" not in section or locale == "pt-BR"
    arch = md.split("#### RES-ARCH-001", 1)[1].split("\n####", 1)[0]
    plural = "workload" if locale == "it-IT" else "workloads"
    assert f"`crowded-ns-web` (2 {plural}: `web-0`, `web-1`)" in arch
    assert "`crowded-ns-job-0` (1 workload: `job-0`)" in arch
    assert "``" not in arch and "`Namespace/crowded-ns`" in arch
    guard = md.split("#### RES-WORKLOAD-001", 1)[1].split("\n####", 1)[0]
    assert f"{dependencies} `web-0`: `Service/web-1`." in guard
    assert "Service/web-0" not in guard
    plan = md.split("\n## 15.", 1)[1].split("\n## 16.", 1)[0]
    assert any("RES-ARCH-001" in line and arch_acceptance in line for line in plan.splitlines())
    assert any("RES-WORKLOAD-001" in line and guard_acceptance in line for line in plan.splitlines())


def test_split_inventory_matches_collected_dependencies_and_localizes_rationale(
    crowded_namespace_tree: Path, tmp_path: Path,
) -> None:
    root = crowded_namespace_tree / "crowded-ns"
    for index in (0, 1):
        workload = root / "apps" / "frontend" / "deployments" / f"web-{index}.yaml"
        document = yaml.safe_load(workload.read_text())
        spec = document["spec"]["template"]["spec"]
        spec["volumes"] = [
            {"name": "data", "persistentVolumeClaim": {"claimName": "web-data"}},
            {"name": "config", "configMap": {"name": "web-config"}},
            {"name": "missing", "secret": {"secretName": "missing-secret"}},
        ]
        workload.write_text(yaml.safe_dump(document))

    def write(directory: str, kind: str, name: str, api: str, spec: dict) -> None:
        path = root / "resources" / directory / f"{name}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump({
            "apiVersion": api, "kind": kind, "metadata": {"name": name, "namespace": "crowded-ns"}, "spec": spec,
        }))

    write("persistentvolumeclaims", "PersistentVolumeClaim", "web-data", "v1", {})
    write("configmaps", "ConfigMap", "web-config", "v1", {})
    write("secrets", "Secret", "ingress-tls", "v1", {})
    write("secrets", "Secret", "orphan", "v1", {})
    write("horizontalpodautoscalers.autoscaling", "HorizontalPodAutoscaler", "web", "autoscaling/v2", {
        "scaleTargetRef": {"kind": "Deployment", "name": "web-0"}, "minReplicas": 1, "maxReplicas": 3,
    })
    write("poddisruptionbudgets.policy", "PodDisruptionBudget", "web", "policy/v1", {
        "selector": {"matchLabels": {"app": "web-0"}}, "minAvailable": 1,
    })
    write("ingresses.networking.k8s.io", "Ingress", "web", "networking.k8s.io/v1", {
        "defaultBackend": {"service": {"name": "web-0", "port": {"number": 8080}}},
        "tls": [{"secretName": "ingress-tls"}],
    })
    config = AnalyzerConfig(workloads_base=crowded_namespace_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run("crowded-ns", enable_ml=False)
    partition = propose_namespace_partition_from_context(bundle.context)
    group = next(group for group in partition.groups if "web-0" in group.workload_names)
    diagram = build_proposed_namespace_architecture_diagram(bundle, group)
    assert diagram is not None
    labels = {node.id: node.label for node in diagram.nodes}
    pairs = {(labels[edge.source_id], labels[edge.target_id]) for edge in diagram.edges}
    assert ("Ingress/web", "Secret/ingress-tls") in pairs
    assert ("Ingress/web", "Service/web-0") in pairs
    assert "Secret/orphan" not in labels.values()
    assert {node.label for node in diagram.nodes if "unmatched" in node.details} == {"Secret/missing-secret"}

    md = MarkdownReportGenerator("en-US").generate(bundle, assets_dir=tmp_path / "assets")
    section = md.split(f"#### Proposed architecture — `{group.suggested_name}`", 1)[1].split("\n#### ", 1)[0]
    assert "shared PVC" in section and "shared_pvc" not in md
    assert "**YAML inventory:** Workloads: 3 | Pods: 0 | Networking: 5 | Storage: 1 | Config: 2 | Autoscalers/PDB: 2" in section


def test_proposed_architecture_shows_call_to_service_in_another_group(
    crowded_namespace_tree: Path, tmp_path: Path,
) -> None:
    source = crowded_namespace_tree / "crowded-ns" / "apps" / "frontend" / "deployments" / "web-0.yaml"
    document = yaml.safe_load(source.read_text())
    document["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "API_URL", "value": "http://web-1:8080"},
    ]
    source.write_text(yaml.safe_dump(document))
    config = AnalyzerConfig(workloads_base=crowded_namespace_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run("crowded-ns", enable_ml=False)
    caller = ProposedNamespace("new-front", "front", "API", ("web-0",), "")
    target = ProposedNamespace("new-back", "back", "API", ("web-1",), "")
    diagram = build_proposed_namespace_architecture_diagram(bundle, caller, "en-US", groups=(caller, target))
    assert diagram is not None
    external = next(node for node in diagram.nodes if node.node_type == "external_service")
    assert external.label == "Service/web-1"
    assert external.details == ("Namespace: new-back", "Cross-namespace call")
    assert any(edge.target_id == external.id and edge.communication_scope == "cross_namespace" for edge in diagram.edges)
    assert not any(node.label == "Deployment/web-1" for node in diagram.nodes)
    path = tmp_path / "cross-namespace.png"
    render_architecture_png(diagram, path, "en-US")
    svg = ET.parse(path.with_suffix(".svg"))
    ns = {"s": "http://www.w3.org/2000/svg"}
    external_card = svg.find(".//s:rect[@rx='10'][@stroke-dasharray='6,4'][@stroke='#0D9488']", ns)
    workload_card = svg.find(".//s:rect[@rx='10'][@fill='#EFF6FF']", ns)
    assert external_card is not None and workload_card is not None
    assert float(external_card.attrib["x"]) < float(workload_card.attrib["x"])


def test_internal_service_calls_connect_workload_cards(
    crowded_namespace_tree: Path, tmp_path: Path,
) -> None:
    source = crowded_namespace_tree / "crowded-ns" / "apps" / "frontend" / "deployments" / "web-0.yaml"
    document = yaml.safe_load(source.read_text())
    document["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "API_URL", "value": "http://web-1:8080"},
    ]
    source.write_text(yaml.safe_dump(document))
    config = AnalyzerConfig(workloads_base=crowded_namespace_tree, worknodes_path=tmp_path / "worknodes")
    bundle = AssessmentPipeline(config).run("crowded-ns", enable_ml=False)
    diagram = build_report_architecture_diagram(bundle, "en-US")
    assert diagram is not None
    caller_id, target_id = "workload:Deployment:web-0", "workload:Deployment:web-1"
    assert any(
        edge.source_id == caller_id and edge.target_id == target_id and edge.edge_type == "calls"
        for edge in diagram.edges
    )

    path = tmp_path / "internal-call.png"
    render_architecture_png(diagram, path, "en-US")
    svg = ET.parse(path.with_suffix(".svg"))
    ns = {"s": "http://www.w3.org/2000/svg"}
    call_paths = [
        element for element in svg.findall(".//s:path[@fill='none']", ns)
        if element.get("stroke") == "#64748B"
        and element.get("stroke-width") == "1.6"
        and re.search(r"M(?:805|945)(?:\.0)?,", element.get("d", ""))
    ]
    assert call_paths
    for element in call_paths:
        coords = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", element.attrib["d"])]
        assert all(
            x1 == x2 or y1 == y2
            for (x1, y1), (x2, y2) in pairwise(zip(coords[::2], coords[1::2], strict=True))
        )


def test_proposed_namespace_viz_uses_architecture_layout() -> None:
    assert layout_profile_for_viz("proposed_ns_frontend") == "architecture"
    assert layout_profile_for_viz("cpu_request") == "diagram"
