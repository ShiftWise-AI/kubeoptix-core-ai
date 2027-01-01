"""Testes do renderizador PNG."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, ImageColor, ImageFont

from kubeoptix_core_ai.diagnostic.aggregator import summarize_workloads
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.inventory import (
    EventSpec,
    RouteSpec,
    ServicePortSpec,
    ServiceSpec,
)
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.security import (
    LabelSelectorSpec,
    NetworkPolicyPeerSpec,
    NetworkPolicyRuleSpec,
    NetworkPolicySpec,
)
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import ContainerSpec, Workload
from kubeoptix_core_ai.normalize.quantities import parse_cpu_quantity, parse_memory_quantity
from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS, SUPPORTED_LOCALES
from kubeoptix_core_ai.report.markdown import _workload_scorecard_summary, _workloads_tables
from kubeoptix_core_ai.report.certificate_dashboard import (
    CertificateDashboard,
    render_certificate_dashboard,
)
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.models import (
    ChartDataset,
    ChartPoint,
    ChartSeries,
    CompositionDataset,
    DiagramEdge,
    DiagramNode,
    FlowchartDataset,
    PieSlice,
)
from kubeoptix_core_ai.visualization.datasets.numeric import build_namespace_requests_vs_allocatable
from kubeoptix_core_ai.visualization.png import PngRenderer, composition, numeric, report_charts
from kubeoptix_core_ai.visualization.png.assets import safe_asset_filename


def _elements(path: Path, tag: str) -> list[ET.Element]:
    return ET.parse(path.with_suffix(".svg")).findall(f".//{{http://www.w3.org/2000/svg}}{tag}")


def test_safe_asset_filename() -> None:
    assert safe_asset_filename("cpu_request") == "cpu_request.png"
    assert safe_asset_filename("ext_comm/route-a") == "ext_comm_route-a.png"


def test_workload_sizing_memory_request_and_limit_use_distinct_bar_colors(tmp_path: Path) -> None:
    workload = _workload("application-api")
    source = workload.source
    container = workload.containers[0].model_copy(update={
        "memory_request": parse_memory_quantity(
            "256Mi",
            source=source,
            field_path="spec.template.spec.containers[0].resources.requests.memory",
        ),
        "memory_limit": parse_memory_quantity(
            "512Mi",
            source=source,
            field_path="spec.template.spec.containers[0].resources.limits.memory",
        ),
    })
    workload = workload.model_copy(update={"containers": (container,)})
    bundle = _bundle(workloads=(workload,))

    renderer = PngRenderer(tmp_path)
    renderer.render_workload_sizing("pt-BR", bundle=bundle)

    svg = tmp_path / "workload_sizing.svg"
    drawing = ET.parse(svg)
    memory_rectangles = [
        element for element in drawing.findall(".//{http://www.w3.org/2000/svg}rect")
        if element.get("fill") in ("#99F6E4", "#0D9488")
        and float(element.get("width", "0")) > 20
    ]
    fills = {element.get("fill") for element in memory_rectangles}
    widths = {
        element.get("fill"): float(element.get("width", "0"))
        for element in memory_rectangles
    }
    heights = {
        element.get("fill"): float(element.get("height", "0"))
        for element in memory_rectangles
    }

    assert fills == {"#99F6E4", "#0D9488"}
    assert widths["#99F6E4"] > widths["#0D9488"]
    assert heights == {"#99F6E4": 20, "#0D9488": 20}


@pytest.mark.parametrize("row_count", (1, 4, 10))
def test_workload_sizing_raster_contains_workload_rows(tmp_path: Path, row_count: int) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    remaining = tuple(_workload(f"other-{index}") for index in range(row_count - 1))
    report_charts.render_workload_sizing_png(_bundle(workloads=(_workload("first"), *remaining)), first)
    report_charts.render_workload_sizing_png(_bundle(workloads=(_workload("second"), *remaining)), second)

    with Image.open(first) as image:
        assert image.height == 190 + row_count * 52 + 36
    assert first.read_bytes() != second.read_bytes()


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_workload_sizing_uses_section5_geometry_and_localized_best_effort_badges(
    tmp_path: Path, locale: str,
) -> None:
    workload_name = "application-workload-name-too-long"
    labels = CHARTS_AND_CAPTIONS[locale]["section5_svg"]
    path = tmp_path / "workload_sizing.png"
    report_charts.render_workload_sizing_png(
        _bundle(workloads=(_workload(workload_name),)), path, locale=locale,
    )
    root = ET.parse(path.with_suffix(".svg")).getroot()
    texts = root.findall(".//{http://www.w3.org/2000/svg}text")
    texts_by_value: dict[str, list[ET.Element]] = {}
    for element in texts:
        texts_by_value.setdefault("".join(element.itertext()), []).append(element)

    assert root.get("width") == "1400"
    assert float(root.get("height", "0")) == 278
    assert texts_by_value[labels["sizing_title"]][0].get("x") == "40"
    assert texts_by_value[labels["cpu_panel_title"]][0].get("x") == "236"
    assert texts_by_value[labels["mem_panel_title"]][0].get("x") == "748"
    request_x = {236, 748}
    limit_x = {
        bar_x + max(175, int(len(labels["legend_request"]) * 7.6) + 32)
        for bar_x in (236, 748)
    }
    assert {element.get("x") for element in texts_by_value[labels["legend_request"]]} == {
        str(x + 18) for x in request_x
    }
    assert {element.get("x") for element in texts_by_value[labels["legend_limit"]]} == {
        str(x + 18) for x in limit_x
    }
    swatches = [
        element for element in root.findall(".//{http://www.w3.org/2000/svg}rect")
        if element.get("width") == "12" and element.get("height") == "12"
    ]
    assert {element.get("x") for element in swatches} == {
        *(str(x) for x in request_x), *(str(x) for x in limit_x),
    }
    workload_label = texts_by_value["application-workload-n…"][0]
    assert workload_label.attrib["x"] == "222"
    assert workload_label.attrib["text-anchor"] == "end"
    assert workload_label.attrib["font-family"] == "DejaVu Sans Mono"

    badges = [
        element for element in root.findall(".//{http://www.w3.org/2000/svg}rect")
        if element.get("fill") == "#FEF3C7"
    ]
    badge_w = max(184, int(len(labels["no_req_lim_badge"]) * 7.2) + 22)
    assert {(element.get("x"), element.get("width"), element.get("height")) for element in badges} == {
        ("236", str(badge_w), "22"), ("748", str(badge_w), "22"),
    }
    badge_labels = [
        element for element in texts if "".join(element.itertext()) == labels["no_req_lim_badge"]
    ]
    assert {element.get("x") for element in badge_labels} == {
        str(x + badge_w / 2) for x in (236, 748)
    }
    assert {element.get("y") for element in badge_labels} == {"196.85"}
    guide_lines = [
        element for element in root.findall(".//{http://www.w3.org/2000/svg}path")
        if element.get("stroke") == "#F1F5F9"
    ]
    assert len(guide_lines) == 2
    assert {element.get("d") for element in guide_lines} == {
        "M40,218 L680,218", "M720,218 L1360,218",
    }
    zero_axes = [
        element for element in root.findall(".//{http://www.w3.org/2000/svg}path")
        if element.get("stroke") == "#CBD5E1"
    ]
    assert {element.get("d") for element in zero_axes} == {
        "M236,166 L236,242", "M748,166 L748,242",
    }


def test_workload_sizing_bars_start_at_the_aligned_panel_origins(tmp_path: Path) -> None:
    workload = _workload("api")
    container = workload.containers[0].model_copy(update={
        "cpu_request": parse_cpu_quantity(
            "100m", source=workload.source, field_path="resources.requests.cpu",
        ),
        "cpu_limit": parse_cpu_quantity(
            "200m", source=workload.source, field_path="resources.limits.cpu",
        ),
        "memory_request": parse_memory_quantity(
            "128Mi", source=workload.source, field_path="resources.requests.memory",
        ),
        "memory_limit": parse_memory_quantity(
            "256Mi", source=workload.source, field_path="resources.limits.memory",
        ),
    })
    workload = workload.model_copy(update={"containers": (container,)})
    path = tmp_path / "sizing-bars.png"
    report_charts.render_workload_sizing_png(_bundle(workloads=(workload,)), path)
    rects = _elements(path, "rect")
    for color, expected_x in (
        ("#2563EB", "236"), ("#93C5FD", "236"),
        ("#0D9488", "748"), ("#99F6E4", "748"),
    ):
        bars = [
            element for element in rects
            if element.get("fill") == color and float(element.get("width", "0")) > 20
        ]
        assert bars
        assert {element.get("x") for element in bars} == {expected_x}


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_section5_chart_labels_come_from_locale_catalog(tmp_path: Path, locale: str) -> None:
    labels = CHARTS_AND_CAPTIONS[locale]["section5_svg"]
    sizing_path = tmp_path / "sizing.png"
    quota_path = tmp_path / "quota.png"
    report_charts.render_workload_sizing_png(_bundle(), sizing_path, locale=locale)
    quota_bundle = SimpleNamespace(
        analysis=SimpleNamespace(findings=()),
        context=SimpleNamespace(workloads=(), events=(), resource_quotas=()),
    )
    report_charts.render_quota_saturation_png(quota_bundle, quota_path, locale=locale)

    sizing_texts = {
        "".join(element.itertext())
        for element in _elements(sizing_path, "text")
    }
    quota_texts = {
        "".join(element.itertext())
        for element in _elements(quota_path, "text")
    }
    for key in (
        "sizing_title", "sizing_subtitle", "cpu_panel_title", "mem_panel_title",
        "legend_request", "legend_limit", "no_req_lim_badge",
    ):
        assert labels[key] in sizing_texts
    for key in (
        "quota_title", "quota_subtitle", "quota_leg_normal", "quota_leg_warn",
        "quota_leg_crit", "quota_leg_threshold",
    ):
        assert labels[key] in quota_texts


def test_report_charts_svg_geometry_has_safe_text_positions(tmp_path: Path) -> None:
    renderer = PngRenderer(tmp_path)
    for method_name in (
        "render_findings_pareto",
        "render_workload_scorecard",
        "render_workload_sizing",
        "render_quota_saturation",
        "render_network_exposure",
        "render_event_chain",
        "render_ml_insights",
    ):
        getattr(renderer, method_name)("pt-BR")
    for svg in tmp_path.glob("*.svg"):
        drawing = ET.parse(svg)
        for text in drawing.findall(".//{http://www.w3.org/2000/svg}text"):
            assert float(text.get("x", "24")) >= 24
        assert drawing.getroot().get("width") == "1400"


def test_quota_saturation_uses_dynamic_canvas_tracks_and_alert_marker(tmp_path: Path) -> None:
    quota = SimpleNamespace(
        hard={"secrets": "20", "pods": "50", "requests.cpu": "10"},
        used={"secrets": "12", "pods": "10", "requests.cpu": "8"},
    )
    bundle = SimpleNamespace(
        analysis=SimpleNamespace(findings=()),
        context=SimpleNamespace(
            workloads=(),
            events=(),
            resource_quotas=(quota,),
        ),
    )

    path = tmp_path / "quota_saturation.png"
    report_charts.render_quota_saturation_png(bundle, path, locale="pt-BR")

    svg = tmp_path / "quota_saturation.svg"
    drawing = ET.parse(svg)
    root = drawing.getroot()
    assert root.get("width") == "1400"
    assert float(root.get("height")) == pytest.approx(402)

    tracks = [
        element for element in drawing.findall(".//{http://www.w3.org/2000/svg}rect")
        if element.get("fill") == "#F1F5F9" and element.get("height") == "22"
    ]
    assert len(tracks) == 3
    assert all(float(element.get("x")) == 236 for element in tracks)
    assert all(float(element.get("width")) == 960 for element in tracks)

    fills = {
        element.get("fill"): float(element.get("width", "0"))
        for element in drawing.findall(".//{http://www.w3.org/2000/svg}rect")
        if element.get("fill") in ("#2563EB", "#D97706", "#DC2626")
        and element.get("height") == "22"
    }
    assert fills["#D97706"] == pytest.approx(576)
    assert fills["#2563EB"] == pytest.approx(192)
    assert fills["#DC2626"] == pytest.approx(768)

    alert_lines = [
        element for element in drawing.findall(".//{http://www.w3.org/2000/svg}path")
        if element.get("stroke") == "#DC2626"
        and element.get("stroke-dasharray") == "6,4"
        and element.get("d", "").startswith("M1004")
    ]
    assert len(alert_lines) == 1
    assert alert_lines[0].get("d", "").startswith("M1004")
    assert alert_lines[0].get("stroke-width") == "1.8"

    texts = {
        "".join(element.itertext()): element
        for element in drawing.findall(".//{http://www.w3.org/2000/svg}text")
    }
    assert texts["secrets"].get("x") == "222"
    assert texts["secrets"].get("text-anchor") == "end"
    assert texts["12 / 20 (60%)"].get("x") == "1212"
    assert texts["12 / 20 (60%)"].get("text-anchor") == "start"
    assert texts["Normal (< 60%)"].get("x") == "254"
    assert texts["Atenção (60%–79%)"].get("x") == "458"
    assert texts["Crítico (>= 80%)"].get("x") == "678"
    assert texts["Limiar de alerta (80%)"].get("x") == "898"
    assert {"0%", "20%", "40%", "60%", "80%", "100%"} <= set(texts)

    texts = {
        "".join(element.itertext())
        for element in drawing.findall(".//{http://www.w3.org/2000/svg}text")
    }
    assert {
        "Limiar de alerta (80%)", "12 / 20 (60%)", "10 / 50 (20%)",
        "8 / 10 (80%)", "secrets", "pods", "requests.cpu",
    } <= texts


def test_network_exposure_diagram_uses_three_columns_and_orthogonal_links(
    tmp_path: Path,
) -> None:
    workload = _workload("application-api").model_copy(update={
        "pod_template_labels": {"app": "api"},
        "replicas_desired": 2,
        "replicas_ready": 1,
    })
    route = RouteSpec(
        name="api-route",
        namespace="ns",
        host="api.example.test",
        target_service="application-api",
        tls_termination="edge",
        source=DataSourceRef(
            file_path="/tmp/route.yaml", resource_kind="Route", resource_name="api-route",
        ),
    )
    service = ServiceSpec(
        name="application-api",
        namespace="ns",
        service_type="ClusterIP",
        selector={"app": "api"},
        ports=(ServicePortSpec(port=8080, protocol="TCP"),),
        source=DataSourceRef(
            file_path="/tmp/service.yaml",
            resource_kind="Service",
            resource_name="application-api",
        ),
    )
    network_policy = NetworkPolicySpec(
        name="api-policy",
        namespace="ns",
        pod_selector=LabelSelectorSpec(match_labels={"app": "api"}),
        policy_types=("Ingress", "Egress"),
        ingress=(NetworkPolicyRuleSpec(peers=(
            NetworkPolicyPeerSpec(
                pod_selector=LabelSelectorSpec(match_labels={"app": "frontend"}),
            ),
        )),),
        egress=(NetworkPolicyRuleSpec(),),
        source=DataSourceRef(
            file_path="/tmp/policy.yaml",
            resource_kind="NetworkPolicy",
            resource_name="api-policy",
        ),
    )
    bundle = SimpleNamespace(context=SimpleNamespace(
        namespace="ns",
        routes=(route,),
        services=(service,),
        workloads=(workload,),
        network_policies=(network_policy,),
    ))

    output = tmp_path / "network_exposure.png"
    report_charts.render_network_exposure_png(bundle, output)
    drawing = ET.parse(output.with_suffix(".svg"))
    root = drawing.getroot()
    texts = {
        "".join(element.itertext())
        for element in drawing.findall(".//{http://www.w3.org/2000/svg}text")
    }

    assert root.get("width") == "1400"
    assert "WORKLOADS" in texts
    assert {"HTTPS", "TLS: edge", "Porta: 443", "ClusterIP", "Porta: 8080/TCP"} <= texts
    assert "Pods: 1/2" in texts
    assert "Ingress Policy: Restrito" in texts
    assert "Egress Policy: Desprotegido" in texts
    icon_classes = {
        element.get("class", "")
        for element in drawing.findall(".//{http://www.w3.org/2000/svg}svg")
    }
    assert {
        "lucide lucide-cloud-cog",
        "lucide lucide-network",
        "lucide lucide-boxes",
        "lucide lucide-lock-keyhole",
        "lucide lucide-circle-check",
        "lucide lucide-triangle-alert",
    } <= icon_classes

    rectangles = drawing.findall(".//{http://www.w3.org/2000/svg}rect")
    assert any(
        element.get("stroke") == "#2563EB"
        and float(element.get("x", "0")) == 45
        and float(element.get("width", "0")) == 320
        for element in rectangles
    )
    assert any(
        element.get("stroke") == "#7C3AED"
        and float(element.get("x", "0")) == 435
        and float(element.get("width", "0")) == 300
        for element in rectangles
    )
    assert any(
        element.get("stroke") == "#CBD5E1"
        and element.get("stroke-dasharray") == "8 6"
        and float(element.get("x", "0")) == 805
        and float(element.get("width", "0")) == 550
        for element in rectangles
    )

    connectors = [
        element for element in drawing.findall(".//{http://www.w3.org/2000/svg}path")
        if element.get("stroke") in {"#2563EB", "#7C3AED"}
        and element.get("d", "").startswith(("M365,", "M735,"))
    ]
    assert len(connectors) == 2
    assert all(
        "H" in element.get("d", "")
        and "V" in element.get("d", "")
        and not any(command in element.get("d", "") for command in ("C", "Q", "S"))
        for element in connectors
    )


def test_network_exposure_long_text_stays_inside_cards_and_badges(
    tmp_path: Path,
) -> None:
    long_name = "stateful-workload-name-with-a-long-descriptive-suffix"
    workload = _workload(long_name, "StatefulSet").model_copy(update={
        "pod_template_labels": {"app": "long"},
        "replicas_desired": 120,
        "replicas_ready": 117,
    })
    route = RouteSpec(
        name="long-route",
        namespace="ns",
        host="very-long-external-host-name-for-network-exposure.example.test",
        target_service=long_name,
        tls_termination="reencrypt",
        source=DataSourceRef(
            file_path="/tmp/route.yaml", resource_kind="Route", resource_name="long-route",
        ),
    )
    service = ServiceSpec(
        name=long_name,
        namespace="ns",
        service_type="LoadBalancer",
        selector={"app": "long"},
        ports=tuple(
            ServicePortSpec(port=port, protocol="TCP")
            for port in (8080, 8081, 8082, 8083, 8084)
        ),
        source=DataSourceRef(
            file_path="/tmp/service.yaml",
            resource_kind="Service",
            resource_name=long_name,
        ),
    )
    bundle = SimpleNamespace(context=SimpleNamespace(
        namespace="ns",
        routes=(route,),
        services=(service,),
        workloads=(workload,),
        network_policies=(),
    ))
    output = tmp_path / "long_network_exposure.png"
    report_charts.render_network_exposure_png(bundle, output)
    drawing = ET.parse(output.with_suffix(".svg"))
    texts = drawing.findall(".//{http://www.w3.org/2000/svg}text")
    bold_fonts = {
        11: ImageFont.truetype("DejaVuSans-Bold.ttf", 11),
        15: ImageFont.truetype("DejaVuSans-Bold.ttf", 15),
        16: ImageFont.truetype("DejaVuSans-Bold.ttf", 16),
    }
    regular_fonts = {
        13: ImageFont.truetype("DejaVuSans.ttf", 13),
    }

    route_title = next(text for text in texts if (text.text or "").startswith("Route:"))
    service_title = next(text for text in texts if (text.text or "").startswith("svc/"))
    workload_title = next(text for text in texts if (text.text or "").startswith("StatefulSet:"))
    pods_label = next(text for text in texts if (text.text or "").startswith("Pods:"))
    assert float(route_title.get("x", "0")) + bold_fonts[16].getlength(route_title.text or "") <= 45 + 320 - 12
    assert float(service_title.get("x", "0")) + bold_fonts[16].getlength(service_title.text or "") <= 435 + 300 - 12
    pods_start = float(pods_label.get("x", "0")) - regular_fonts[13].getlength(pods_label.text or "")
    assert float(workload_title.get("x", "0")) + bold_fonts[15].getlength(workload_title.text or "") <= pods_start - 12

    rectangles = drawing.findall(".//{http://www.w3.org/2000/svg}rect")
    for text in texts:
        if not (text.text or "").startswith(("Ingress Policy:", "Egress Policy:")):
            continue
        x, y = float(text.get("x", "0")), float(text.get("y", "0"))
        badge = next(
            rect for rect in rectangles
            if rect.get("fill") in {"#DCFCE7", "#FFEDD5"}
            and float(rect.get("x", "0")) <= x
            and float(rect.get("x", "0")) + float(rect.get("width", "0")) >= x
            and float(rect.get("y", "0")) <= y <= float(rect.get("y", "0")) + 22
        )
        text_width = bold_fonts[11].getlength(text.text or "")
        assert x + text_width <= float(badge.get("x", "0")) + float(badge.get("width", "0")) - 6


def test_network_exposure_canvas_height_tracks_largest_workload_stack(
    tmp_path: Path,
) -> None:
    workloads = tuple(
        _workload(f"api-{index}").model_copy(update={
            "pod_template_labels": {"app": "api"},
            "replicas_desired": 1,
            "replicas_ready": 1,
        })
        for index in range(4)
    )
    bundle = SimpleNamespace(context=SimpleNamespace(
        namespace="ns",
        routes=(),
        services=(),
        workloads=workloads,
        network_policies=(),
    ))
    output = tmp_path / "network_exposure.png"

    report_charts.render_network_exposure_png(bundle, output)

    root = ET.parse(output.with_suffix(".svg")).getroot()
    assert float(root.get("height", "0")) == 734
    with Image.open(output) as image:
        assert image.size == (1400, 734)


@pytest.mark.parametrize(
    ("method_name", "filename"),
    (
        ("render_findings_pareto", "findings_pareto.png"),
        ("render_workload_scorecard", "workload_scorecard.png"),
        ("render_workload_sizing", "workload_sizing.png"),
        ("render_quota_saturation", "quota_saturation.png"),
        ("render_network_exposure", "network_exposure.png"),
        ("render_event_chain", "event_chain.png"),
        ("render_ml_insights", "ml_insights.png"),
    ),
)
def test_report_charts_png_renderers(
    tmp_path: Path, method_name: str, filename: str,
) -> None:
    renderer = PngRenderer(tmp_path)
    rel = getattr(renderer, method_name)("pt-BR")
    assert rel == filename
    png = tmp_path / filename
    assert png.is_file()
    with Image.open(png) as image:
        assert image.width >= 1280
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)


def test_workload_maturity_score_and_status_palette() -> None:
    assert report_charts._maturity_score(("OK", "OK", "OK", "OK", "OK", "OK")) == 100
    assert report_charts._maturity_score(("OK", "OK", "OK", "OK", "OK", "Parcial")) == 92
    assert report_charts._maturity_score(("N/A",) * 6) is None
    assert report_charts._maturity_score(("OK", "N/A", "Parcial", "OK", "Ausente", "N/A")) == 62
    assert report_charts._MATURITY_COLORS == {
        "OK": ("#DCFCE7", "#15803D"),
        "Parcial": ("#FEF3C7", "#B45309"),
        "Ausente": ("#FFEDD5", "#C2410C"),
        "N/A": ("#F1F5F9", "#64748B"),
    }


def test_render_numeric_png(tmp_path: Path) -> None:
    dataset = ChartDataset(
        title="CPU request",
        question="Test",
        x_labels=("wl-a", "wl-b"),
        y_axis_label="millicores",
        series=(
            ChartSeries(
                name="Request",
                points=(
                    ChartPoint(label="wl-a", value=100, unit="m"),
                    ChartPoint(label="wl-b", value=200, unit="m"),
                ),
            ),
        ),
    )
    renderer = PngRenderer(tmp_path, path_prefix="assets")
    rel = renderer.render_numeric("cpu_request", dataset)
    assert rel == "assets/cpu_request.png"
    assert (tmp_path / "cpu_request.png").is_file()
    assert (tmp_path / "cpu_request.png").stat().st_size > 0
    title = _elements(tmp_path / "cpu_request.png", "text")[0]
    assert title.text == dataset.title
    assert float(title.get("y", "0")) > float(title.get("font-size", "0"))
    assert all(12 <= float(text.get("font-size", "0")) <= 60 for text in _elements(tmp_path / "cpu_request.png", "text"))


def test_render_composition_png(tmp_path: Path) -> None:
    dataset = CompositionDataset(
        title="QoS",
        question="Test",
        slices=(
            PieSlice(label="Burstable", value=2),
            PieSlice(label="Guaranteed", value=1),
        ),
    )
    renderer = PngRenderer(tmp_path)
    rel = renderer.render_composition("qos", dataset)
    assert rel == "qos.png"
    assert (tmp_path / "qos.png").is_file()


def test_render_flowchart_png(tmp_path: Path) -> None:
    dataset = FlowchartDataset(
        title="Comm",
        question="Test",
        nodes=(
            DiagramNode(id="orphan", node_type="workload", label="Deployment/isolated"),
            DiagramNode(id="svc_a", node_type="service", label="Service/a"),
            DiagramNode(id="wl_a", node_type="workload", label="Deployment/a"),
            DiagramNode(id="node_a", node_type="node", label="Node/worker-a"),
        ),
        edges=(
            DiagramEdge(
                source_id="svc_a",
                target_id="wl_a",
                edge_type="selects",
                label="selector",
            ),
            DiagramEdge(source_id="wl_a", target_id="node_a", edge_type="scheduled_on"),
            DiagramEdge(source_id="wl_a", target_id="node_a", edge_type="scheduled_on"),
        ),
    )
    renderer = PngRenderer(tmp_path)
    rel = renderer.render_flowchart("comm", dataset)
    assert rel == "comm.png"
    png = tmp_path / "comm.png"
    with Image.open(png) as image:
        assert image.size == (1400, 788)
    paths = _elements(png, "path")
    assert sum(path.get("fill") == "none" for path in paths) == 2
    assert sum(path.attrib["d"].endswith("Z") for path in paths) == 2
    texts = {text.text for text in _elements(png, "text")}
    assert {"Deployment/isolated", "Node/worker-a", "1. selector"} <= texts


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_capacity_bars_are_normalized_and_display_actual_values(
    tmp_path: Path, locale: str,
) -> None:
    labels = ("CPU", "Memory", "Zero")
    dataset = ChartDataset(
        title="Capacity", question="Test", x_labels=labels, y_axis_label="",
        locale=locale,
        series=(
            ChartSeries(name="requests", points=(
                ChartPoint(label="CPU", value=9000, unit="m"),
                ChartPoint(label="Memory", value=288, unit="Mi"),
                ChartPoint(label="Zero", value=1, unit="m"),
            )),
            ChartSeries(name="allocatable", points=(
                ChartPoint(label="CPU", value=7800, unit="m"),
                ChartPoint(label="Memory", value=23572, unit="Mi"),
                ChartPoint(label="Zero", value=0, unit="m"),
            )),
        ),
    )
    path = tmp_path / "capacity.png"
    numeric.render_capacity_png(dataset, path)
    rectangles = _elements(path, "rect")
    widths = [float(rect.get("width", "0")) for rect in rectangles if rect.get("fill") == KUBEOPTIX_THEME["track_bg"]]
    assert len(widths) == 3 and widths[0] == widths[1] == widths[2]
    fills = [rect for rect in rectangles if rect.get("clip-path")]
    assert [float(rect.get("width", "0")) / widths[0] for rect in fills] == pytest.approx([1.0, 288 / 23572])
    labels = {item.text: item for item in _elements(path, "text")}
    assert [tick for tick in labels if tick and tick.endswith("%")] == [f"{i}%" for i in range(0, 101, 20)]
    cpu = "9,000m / 7,800m (115.38%)" if locale == "en-US" else "9.000m / 7.800m (115,38%)"
    memory = "288Mi / 23,572Mi (1.22%)" if locale == "en-US" else "288Mi / 23.572Mi (1,22%)"
    assert float(labels[cpu].get("x", "0")) > float(fills[0].get("x", "0"))
    assert float(labels[memory].get("x", "0")) > float(fills[1].get("x", "0")) + float(fills[1].get("width", "0"))
    unavailable = {"pt-BR": "Indisponível", "en-US": "Unavailable", "es-ES": "No disponible", "it-IT": "Non disponibile"}
    assert f"1m / 0m ({unavailable[locale]})" in labels
    with Image.open(path) as image:
        assert image.size == (1400, numeric.capacity_chart_height(3))
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
        assert image.getpixel((55, 236)) == ImageColor.getrgb(KUBEOPTIX_THEME["mem_fill"])
        assert image.getpixel((70, 236)) == ImageColor.getrgb(KUBEOPTIX_THEME["track_bg"])


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_capacity_chart_renders_zero_requests_compactly(tmp_path: Path, locale: str) -> None:
    dataset = ChartDataset(
        title="Capacity", question="Test", x_labels=("CPU", "Memory"), y_axis_label="", locale=locale,
        series=(
            ChartSeries(name="requests", points=(
                ChartPoint(label="CPU", value=0, unit="m"),
                ChartPoint(label="Memory", value=0, unit="Mi"),
            )),
            ChartSeries(name="allocatable", points=(
                ChartPoint(label="CPU", value=7800, unit="m"),
                ChartPoint(label="Memory", value=23571.95, unit="Mi"),
            )),
        ),
    )
    path = tmp_path / "capacity.png"
    numeric.render_capacity_png(dataset, path)
    texts = {item.text for item in _elements(path, "text")}
    zero = "0.00%" if locale == "en-US" else "0,00%"
    cpu, mem = ("7,800m", "23,572Mi") if locale == "en-US" else ("7.800m", "23.572Mi")
    assert {f"0m / {cpu} ({zero})", f"0Mi / {mem} ({zero})"} <= texts
    with Image.open(path) as image:
        assert image.size == (1400, 320)


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
@pytest.mark.parametrize("slices", [
    (PieSlice(label="Burstable", value=9),),
    (PieSlice(label="Burstable", value=2), PieSlice(label="Other", value=1)),
    (),
])
def test_qos_legend_keeps_all_classes_and_unknowns(
    tmp_path: Path, locale: str, slices: tuple[PieSlice, ...],
) -> None:
    dataset = CompositionDataset(title="QoS", question="Test", slices=slices, locale=locale)
    path = tmp_path / "qos.png"
    composition.render_qos_png(dataset, path)
    texts = _elements(path, "text")
    legend = [text for text in texts if text.text and text.text.endswith("%)")]
    assert [(text.text or "").split(":")[0] for text in legend[:3]] == ["Guaranteed", "Burstable", "BestEffort"]
    assert [text.get("font-weight") for text in legend[:3]] == (
        ["normal", "bold", "normal"] if slices else ["normal"] * 3
    )
    assert str(int(sum(slice_.value for slice_ in slices))) in {text.text for text in texts}
    if len(slices) == 1:
        assert legend[1].text == "Burstable: 9 (100%)"
    if len(slices) == 2:
        expected = "Other: 1 (33.3%)" if locale == "en-US" else "Other: 1 (33,3%)"
        assert legend[3].text == expected
    with Image.open(path) as image:
        assert image.size == (1400, composition.QOS_HEIGHT)
        assert image.getpixel((300, 210)) == (255, 255, 255)
        theme = KUBEOPTIX_THEME
        right_color = ImageColor.getrgb(theme["burstable"] if slices else theme["track_bg"])
        left_color = ImageColor.getrgb(theme["text_muted"]) if len(slices) == 2 else right_color
        assert image.getpixel((334, 210)) == right_color
        assert image.getpixel((126, 210)) == left_color
        if len(slices) == 1:
            assert image.getpixel((230, 106)) == image.getpixel((230, 314)) == right_color


def _source(name: str) -> DataSourceRef:
    return DataSourceRef(file_path=f"/tmp/{name}.yaml", resource_kind="Workload", resource_name=name)


def _workload(name: str, kind: str = "Deployment") -> Workload:
    return Workload(
        namespace="ns", name=name, app_group=name, kind=kind, replicas_desired=1,
        containers=(ContainerSpec(name="app", source=_source(name)),), source=_source(name),
    )


def _finding(category: str, severity: Severity = Severity.INFO, workload: str | None = None, evidence=()):
    return SimpleNamespace(
        id=f"ML-{category}", category=category, severity=severity, workload=workload,
        evidence=tuple(SimpleNamespace(description=d, value=v) for d, v in evidence),
    )


def _bundle(*, findings=(), workloads=(), events=()):
    context = SimpleNamespace(workloads=tuple(workloads), events=tuple(events))
    return SimpleNamespace(analysis=SimpleNamespace(findings=tuple(findings)), context=context)


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("pt-BR", "🟢 Concluído"),
        ("en-US", "🟢 Completed"),
        ("es-ES", "🟢 Completado"),
        ("it-IT", "🟢 Completato"),
    ],
)
def test_completed_job_scorecard_shows_completed_state(locale: str, expected: str) -> None:
    job = _workload("batch", "Job").model_copy(update={
        "job_completed": True,
        "replicas_current": 0,
    })

    assert report_charts._workload_status(job, (), "REPLICA", locale) == expected


@pytest.mark.parametrize(("locale", "average_label"), [
    ("pt-BR", "Média Global"), ("en-US", "Overall average"),
    ("es-ES", "Media global"), ("it-IT", "Media globale"),
])
def test_batch_controls_are_not_scored_as_failures(tmp_path: Path, locale: str, average_label: str) -> None:
    job = _workload("finished", "Job").model_copy(update={"job_completed": True})
    cron = _workload("nightly", "CronJob").model_copy(update={"qos_class": "Guaranteed"})
    bundle = _bundle(workloads=(job, cron))
    bundle.context.bundle = SimpleNamespace(network_policies=())

    path = tmp_path / "scorecard.png"
    report_charts.render_workload_scorecard_png(bundle, path, locale=locale)
    labels = [element.text for element in _elements(path, "text")]
    assert f"{average_label}: 25%" in labels
    assert sum(bool(label and label.startswith("HPA, PDB,") and label.endswith("N/A")) for label in labels) == 2
    assert "1/4" in labels and "0/6" not in labels and "0%" not in labels
    assert "25%" in _workload_scorecard_summary(bundle, locale)
    assert "N/A" in _workload_scorecard_summary(_bundle(workloads=(job,)), locale)

    compute, placement = _workloads_tables((job, cron))
    assert compute.count("⚪ R: N/A") == 2 and compute.count(" · ⚪ N/A") == 1
    assert placement.count("⚪ N/A / ⚪ N/A") == 2


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_findings_pareto_keeps_top_nine_and_merges_tail(tmp_path: Path, locale: str) -> None:
    findings = [_finding("CRIT", Severity.CRITICAL)] + [
        _finding(f"CAT{index:02d}", Severity.LOW) for index in range(11)
    ]
    rows = report_charts.pareto_rows(tuple(findings), locale)
    others = {"pt-BR": "Outras (3)", "en-US": "Others (3)", "es-ES": "Otras (3)", "it-IT": "Altre (3)"}
    assert len(rows) == 10 and rows[0][0] == "CRIT" and rows[-1][0] == others[locale]
    assert sum(rows[-1][1].values()) == 3
    path = tmp_path / "pareto.png"
    report_charts.render_findings_pareto_png(_bundle(findings=findings), path, locale=locale)
    legend_labels = CHARTS_AND_CAPTIONS[locale]["severity_legend"]
    rendered_labels = {element.text for element in _elements(path, "text")}
    assert set(legend_labels.values()) <= rendered_labels
    with Image.open(path) as image:
        assert image.width == 1400 and image.height <= report_charts.PARETO_MAX_HEIGHT


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_event_chain_groups_by_reason_and_cause_with_full_names(
    tmp_path: Path, locale: str,
) -> None:
    long_name = "postgresql-statefulset-with-a-very-long-descriptive-name-primary"
    events = [
        EventSpec(
            name=f"e{index}", namespace="ns", event_type="Warning", reason="FailedMount", count=2,
            message="MountVolume.SetUp failed for volume data", involved_kind="Pod", involved_name=f"{long_name}-{index}", source=_source("event"),
        )
        for index in range(2)
    ]
    bundle = _bundle(workloads=[_workload(long_name, "StatefulSet")], events=events)
    bundle.context.event_workload_name = lambda event: long_name
    rows = report_charts.event_chain_rows(bundle)
    assert rows == [("FailedMount", "Falha de anexação ou montagem de volume", 4, [f"StatefulSet/{long_name}"])]
    path = tmp_path / "events.png"
    report_charts.render_event_chain_png(bundle, path, locale=locale)
    lines = [text.text or "" for text in _elements(path, "text") if text.get("font-family") == "DejaVu Sans Mono"]
    assert "".join(lines).count(long_name) == 1 and "…" not in "".join(lines)
    assert max(len(line) for line in lines) * 13 * 0.61 < (1400 - 64 - 88) / 3 - 28
    labels = CHARTS_AND_CAPTIONS[locale]["event_chain_svg"]
    text_elements = _elements(path, "text")
    texts = {element.text for element in text_elements}
    assert labels["subtitle"] in texts
    assert labels["critical_badge"] in texts
    assert labels["warning_badge"] in texts
    kind_text = next(element for element in text_elements if element.text == "STATEFULSET")
    kind_badge = next(
        rect for rect in _elements(path, "rect")
        if rect.get("fill") == "#475569" and rect.get("x") == "1075"
    )
    expected_kind_width = max(92, int(len("STATEFULSET") * 8.2) + 20)
    assert kind_badge.get("width") == str(expected_kind_width)
    assert float(kind_text.get("x", "0")) + expected_kind_width / 2 <= 955 + 390


@pytest.mark.parametrize(
    ("locale", "permissive", "no_policy"),
    [
        ("pt-BR", "Ingress: Permissivo", "Ingress: Sem Policy"),
        ("en-US", "Ingress: Permissive", "Ingress: No Policy"),
        ("es-ES", "Ingress: Permisivo", "Ingress: Sin política"),
        ("it-IT", "Ingress: Permissivo", "Ingress: Nessuna policy"),
    ],
)
def test_network_exposure_distinguishes_permissive_and_missing_ingress_policy(
    tmp_path: Path, locale: str, permissive: str, no_policy: str,
) -> None:
    selected = _workload("selected").model_copy(update={
        "pod_template_labels": {"app": "selected"},
    })
    uncovered = _workload("uncovered").model_copy(update={
        "pod_template_labels": {"app": "uncovered"},
    })
    policy = NetworkPolicySpec(
        name="allow-all", namespace="ns",
        pod_selector=LabelSelectorSpec(match_labels={"app": "selected"}),
        policy_types=("Ingress",),
        ingress=(NetworkPolicyRuleSpec(),),
        source=DataSourceRef(
            file_path="/tmp/allow-all.yaml",
            resource_kind="NetworkPolicy",
            resource_name="allow-all",
        ),
    )
    bundle = SimpleNamespace(context=SimpleNamespace(
        namespace="ns", routes=(), services=(), workloads=(selected, uncovered),
        network_policies=(policy,),
    ))
    path = tmp_path / f"network-{locale}.png"
    report_charts.render_network_exposure_png(bundle, path, locale=locale)

    texts = {element.text for element in _elements(path, "text")}
    assert permissive in texts and no_policy in texts
    rectangles = _elements(path, "rect")
    for label, expected_fill in ((permissive, "#FEF3C7"), (no_policy, "#FFEDD5")):
        text = next(item for item in _elements(path, "text") if item.text == label)
        badge = next(
            rect for rect in rectangles
            if rect.get("fill") == expected_fill
            and float(rect.get("x", "0")) <= float(text.get("x", "0"))
            and float(rect.get("y", "0")) < float(text.get("y", "0"))
        )
        assert badge.get("fill") == expected_fill


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_ml_insights_lists_every_workload_and_flags_batch_exclusion(tmp_path: Path, locale: str) -> None:
    workloads = [_workload(name) for name in ("api", "web", "worker", "lonely")] + [_workload("nightly", "CronJob")]
    for index in (0, 4):
        workload = workloads[index]
        container = workload.containers[0].model_copy(update={
            "cpu_request": parse_cpu_quantity("100m", source=workload.source, field_path="resources.requests.cpu"),
        })
        workloads[index] = workload.model_copy(update={"containers": (container,)})
    findings = [
        _finding("MLCLUST", evidence=(("Composição dos grupos", "[api, web]; [worker]"),)),
        _finding("MLFLEET", workload="api", evidence=(("Feature: cpu_request_m", "valor=900m, P10=100m, P50=110m, P90=500m"),)),
    ]
    path = tmp_path / "ml.png"
    report_charts.render_ml_insights_png(_bundle(findings=findings, workloads=workloads), path, locale=locale)
    texts = [text.text or "" for text in _elements(path, "text")]
    for name in ("api", "web", "worker", "lonely", "nightly"):
        assert f"• {name}" in texts
    assert report_charts._t("Workloads contínuos avaliados: {count}.", locale).format(count=1) in texts
    assert any(
        report_charts._t("Clusters de Perfil de Recursos (K-Means & Isolation Forest)", locale) in text
        for text in texts
    )
    assert any(
        report_charts._t("Posicionamento na Frota (Percentis P10 / P50 / P90)", locale) in text
        for text in texts
    )
    assert not any("…" in text for text in texts)
    labels = [text for text in _elements(path, "text") if (text.text or "").startswith(("P10 ", "P50 ", "P90 "))]
    assert len(labels) == 3
    assert labels[0].get("text-anchor") == "end"
    assert float(labels[1].get("y", "0")) > float(labels[0].get("y", "0"))
    panels = [
        rect for rect in _elements(path, "rect")
        if rect.get("rx") == "10" and rect.get("stroke") == "#E2E8F0"
    ]
    assert len(panels) == 4
    assert any(circle.get("fill") == "#EA580C" for circle in _elements(path, "circle"))


def test_ml_insights_renders_anomaly_score_and_each_fleet_metric(tmp_path: Path) -> None:
    findings = [
        _finding("MLCLUST", evidence=(("Composição dos grupos", "[api, worker]; [web]"),)),
        _finding("MLANOM", workload="api", evidence=(("Isolation Forest", "decision_function=-0.143, contamination=0.1"),)),
        _finding("MLFLEET", workload="api", evidence=(
            ("Feature: cpu_request_m", "valor=900m, P10=100m, P50=300m, P90=700m"),
            ("Feature: mem_request_mib", "valor=512Mi, P10=128Mi, P50=256Mi, P90=768Mi"),
        )),
    ]
    path = tmp_path / "ml-metrics.png"
    report_charts.render_ml_insights_png(
        _bundle(findings=findings, workloads=[_workload("api"), _workload("worker"), _workload("web")]),
        path,
    )
    texts = [text.text or "" for text in _elements(path, "text")]
    svg = ET.parse(path.with_suffix(".svg"))

    assert "Anomalia (-0.143)" in texts
    assert "CPU · api" in texts and "Memória · api" in texts
    assert {"Workload: api · 900m", "P10 100m", "P50 300m", "P90 700m"} <= set(texts)
    assert {"Workload: api · 512Mi", "P10 128Mi", "P50 256Mi", "P90 768Mi"} <= set(texts)
    rects = _elements(path, "rect")
    panels = [
        rect for rect in rects
        if rect.get("rx") == "10" and rect.get("stroke") == "#E2E8F0"
    ]
    assert len(panels) == 4
    top, left, right, fleet = panels
    assert left.get("y") == right.get("y")
    assert top.get("width") == fleet.get("width")
    assert float(top.attrib["y"]) + float(top.attrib["height"]) < float(fleet.attrib["y"])
    assert float(fleet.attrib["y"]) + float(fleet.attrib["height"]) < float(svg.getroot().attrib["height"])
    assert svg.getroot().get("width") == "1400"
    assert rects[0].get("fill") == "#FFFFFF"
    bands = [rect for rect in rects if rect.get("fill") == "#DBEAFE" and rect.get("stroke") is None]
    pins = [circle for circle in _elements(path, "circle") if circle.get("fill") == "#EA580C" and circle.get("r") == "8"]
    medians = [line for line in _elements(path, "path") if line.get("stroke") == "#1D4ED8" and line.get("stroke-width") == "2"]
    for band, pin, median, pin_fraction, median_fraction in zip(
        bands, pins, medians, (800 / 600, 384 / 640), (200 / 600, 128 / 640), strict=True,
    ):
        x, width = float(band.attrib["x"]), float(band.attrib["width"])
        assert float(pin.attrib["cx"]) == pytest.approx(x + width * pin_fraction)
        assert float(pin.attrib["cy"]) == pytest.approx(float(band.attrib["y"]) + float(band.attrib["height"]) / 2)
        median_x = float(re.search(r"-?\d+(?:\.\d+)?", median.attrib["d"])[0])
        assert median_x == pytest.approx(x + width * median_fraction)


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_ml_insights_legends_match_cluster_and_fleet_symbols(tmp_path: Path, locale: str) -> None:
    findings = [
        _finding("MLCLUST", evidence=(("Composição dos grupos", "[api, web]; [worker]"),)),
        _finding("MLFLEET", workload="api", evidence=(("Feature: replicas", "valor=5, P10=1, P50=2, P90=3"),)),
    ]
    path = tmp_path / "legends.png"
    report_charts.render_ml_insights_png(_bundle(findings=findings), path, locale=locale)
    labels = CHARTS_AND_CAPTIONS[locale]["section14"]
    texts = {element.text for element in _elements(path, "text")}
    assert labels["kmeans_leg_group"].format(n=1) + " (2)" in texts
    assert labels["kmeans_leg_singleton"] in texts
    assert labels["kmeans_features_note"] in texts
    assert all(labels[key] in texts for key in (
        "fleet_leg_band", "fleet_leg_median", "fleet_leg_outlier", "fleet_leg_deviation",
    ))
    rects = _elements(path, "rect")
    group_chip = next(rect for rect in rects if rect.get("rx") == "3" and rect.get("stroke") == "#94A3B8")
    group_pills = [rect for rect in rects if rect.get("rx") == "12" and rect.get("fill") == group_chip.get("fill")]
    assert len(group_pills) == 2
    assert any(rect.get("fill") == "#F1F5F9" and rect.get("stroke") == "#64748B" and rect.get("rx") == "12" for rect in rects)
    assert any(rect.get("fill") == "#DBEAFE" and rect.get("stroke") == "#93C5FD" for rect in rects)
    assert any(rect.get("fill") == "#F97316" and rect.get("height") == "6" for rect in rects)
    assert any(circle.get("fill") == "#EA580C" and circle.get("r") == "5" for circle in _elements(path, "circle"))
    assert any(line.get("stroke") == "#1D4ED8" and line.get("stroke-width") == "2.5" for line in _elements(path, "path"))


@pytest.mark.parametrize(
    ("percentiles", "expected"),
    [
        ("P10=1, P50=1, P90=1", ("P10/P50/P90 = 1",)),
        ("P10=1, P50=1, P90=3", ("P10 1", "P50 1", "P90 3")),
        ("P10=1, P50=3, P90=3", ("P10 1", "P50 3", "P90 3")),
        ("P10=1, P50=1.01, P90=1.02", ("P10 1", "P50 1.01", "P90 1.02")),
    ],
)
def test_ml_percentile_labels_do_not_collide(
    tmp_path: Path, percentiles: str, expected: tuple[str, ...],
) -> None:
    path = tmp_path / "percentiles.png"
    finding = _finding("MLFLEET", workload="api", evidence=(("Feature: replicas", f"valor=100, {percentiles}"),))
    report_charts.render_ml_insights_png(_bundle(findings=[finding]), path)
    labels = [
        element for element in _elements(path, "text")
        if (element.text or "").startswith(("P10 ", "P50 ", "P90 ", "P10/P50/P90"))
    ]
    assert tuple(element.text for element in labels) == expected
    coordinates = {(element.get("x"), element.get("y")) for element in labels}
    assert len(coordinates) == len(labels)
    if len(labels) == 3:
        p10, p50, p90 = labels
        assert float(p50.attrib["y"]) > float(p10.attrib["y"])
        if float(p90.attrib["x"]) - float(p50.attrib["x"]) < 52:
            assert p90.get("text-anchor") == "start"
            assert float(p90.attrib["y"]) < float(p50.attrib["y"])
        if float(p50.attrib["x"]) - float(p10.attrib["x"]) < 52:
            assert p10.get("text-anchor") == "end"


def test_ml_insights_keeps_long_anomalous_workload_inside_one_of_three_cards(tmp_path: Path) -> None:
    workload = "worker-" * 20 + "anomalous"
    findings = [
        _finding("MLCLUST", evidence=(("Composição dos grupos", f"[api]; [{workload}]; [web]"),)),
        _finding("MLANOM", workload=workload, evidence=(("Isolation Forest", "decision_function=-0.221"),)),
    ]
    path = tmp_path / "ml-long-name.png"
    report_charts.render_ml_insights_png(_bundle(findings=findings), path)

    rects = _elements(path, "rect")
    _, *cards = [rect for rect in rects if rect.get("stroke") == "#E2E8F0"]
    assert len(cards) == 3 and len({card.get("y") for card in cards}) == 1
    middle = cards[1]
    chip = [rect for rect in rects if rect.get("fill") == "#F1F5F9" and rect.get("rx") == "12"][1]
    badge = next(rect for rect in rects if rect.get("fill") == "#FFF7ED")
    assert float(chip.attrib["height"]) > 25
    assert float(badge.attrib["x"]) + float(badge.attrib["width"]) < (
        float(middle.attrib["x"]) + float(middle.attrib["width"])
    )
    text = [item.text or "" for item in _elements(path, "text") if item.get("fill") == "#1D4ED8"]
    assert "".join(text[1:-1]).removeprefix("•").strip() == workload
    assert "Anomalia (-0.221)" in [item.text for item in _elements(path, "text")]


def test_ml_fleet_panel_text_positions_do_not_collide(tmp_path: Path) -> None:
    findings = [
        _finding(
            "MLFLEET",
            workload="api",
            evidence=(
                ("Feature: cpu_request_m", "valor=900m, P10=100m, P50=300m, P90=700m"),
                ("Feature: mem_request_mib", "valor=512Mi, P10=128Mi, P50=256Mi, P90=768Mi"),
            ),
        ),
    ]
    path = tmp_path / "ml-fleet-collision.png"
    report_charts.render_ml_insights_png(
        _bundle(findings=findings, workloads=[_workload("api")]),
        path,
    )

    texts = _elements(path, "text")
    positions = [(text.get("x"), text.get("y")) for text in texts]
    assert len(positions) == len(set(positions))


def test_ml_insights_omits_fleet_panel_without_fleet_findings(tmp_path: Path) -> None:
    path = tmp_path / "ml-no-fleet.png"
    report_charts.render_ml_insights_png(
        _bundle(findings=(), workloads=[_workload("api")]),
        path,
    )

    texts = [text.text or "" for text in _elements(path, "text")]
    assert not any("Posicionamento na Frota" in text for text in texts)
    labels = CHARTS_AND_CAPTIONS["pt-BR"]["section14"]
    assert labels["kmeans_leg_outside"] in texts
    rectangles = _elements(path, "rect")
    assert any(
        rect.get("fill") == "#EFF6FF" and rect.get("stroke") == "none"
        for rect in rectangles
    )
    assert any(
        rect.get("fill") == "#EFF6FF" and rect.get("rx") == "12"
        for rect in rectangles
    )
    assert len([
        rect for rect in _elements(path, "rect")
        if rect.get("rx") == "10" and rect.get("stroke") == "#E2E8F0"
    ]) == 1


def test_ml_insights_does_not_plot_malformed_fleet_values(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "ml-invalid-fleet.png"
    finding = _finding("MLFLEET", workload="api", evidence=(
        ("Feature: cpu_request_m", "valor=900m, P10=100m, P50=300m, P90=700Mi"),
    ))
    report_charts.render_ml_insights_png(_bundle(findings=[finding]), path)

    assert "Evidência MLFLEET inválida para api (cpu_request_m)" in caplog.text
    assert not _elements(path, "circle")


def test_capacity_dataset_treats_best_effort_requests_as_zero() -> None:
    node_source = DataSourceRef(file_path="/tmp/crc.yaml", resource_kind="Node", resource_name="crc")
    node = WorkNode(
        name="crc", source=node_source,
        cpu_allocatable=parse_cpu_quantity("7800m", source=node_source, field_path="status.allocatable.cpu"),
        memory_allocatable=parse_memory_quantity("24137677Ki", source=node_source, field_path="status.allocatable.memory"),
    )
    workloads = (_workload("cert-manager"), _workload("cert-manager-webhook"))
    bundle = SimpleNamespace(
        context=SimpleNamespace(workloads=workloads, nodes=(node,)),
        diagnostic=SimpleNamespace(workloads=summarize_workloads(workloads)),
    )
    dataset = build_namespace_requests_vs_allocatable(bundle)
    assert dataset is not None and dataset.x_labels == ("CPU", "Memória")
    assert [point.value for point in dataset.series[0].points] == [0.0, 0.0]
    assert dataset.series[1].points[0].value == 7800


def test_capacity_dataset_includes_partial_multicontainer_requests() -> None:
    node_source = DataSourceRef(file_path="/tmp/node.yaml", resource_kind="Node", resource_name="node")
    node = WorkNode(
        name="node", source=node_source,
        cpu_allocatable=parse_cpu_quantity("1000m", source=node_source, field_path="status.allocatable.cpu"),
        memory_allocatable=parse_memory_quantity("1Gi", source=node_source, field_path="status.allocatable.memory"),
    )
    workload = _workload("api")
    app = workload.containers[0].model_copy(update={
        "cpu_request": parse_cpu_quantity("100m", source=workload.source, field_path="requests.cpu"),
        "memory_request": parse_memory_quantity("128Mi", source=workload.source, field_path="requests.memory"),
    })
    workload = workload.model_copy(update={
        "replicas_desired": 2,
        "containers": (app, ContainerSpec(name="sidecar", source=workload.source)),
    })
    workloads = (workload,)
    bundle = SimpleNamespace(
        context=SimpleNamespace(workloads=workloads, nodes=(node,)),
        diagnostic=SimpleNamespace(workloads=summarize_workloads(workloads)),
    )

    dataset = build_namespace_requests_vs_allocatable(bundle)

    assert dataset is not None
    assert [point.value for point in dataset.series[0].points] == [200.0, 256.0]


def test_capacity_chart_uses_known_continuous_requests_when_batch_replicas_are_unknown(
    tmp_path: Path,
) -> None:
    source = DataSourceRef(file_path="/tmp/node.yaml", resource_kind="Node", resource_name="node")
    node = WorkNode(
        name="node", source=source,
        cpu_allocatable=parse_cpu_quantity("1000m", source=source, field_path="status.allocatable.cpu"),
        memory_allocatable=parse_memory_quantity("1Gi", source=source, field_path="status.allocatable.memory"),
    )
    continuous = _workload("api").model_copy(update={"replicas_desired": 2})
    continuous_container = continuous.containers[0].model_copy(update={
        "cpu_request": parse_cpu_quantity(
            "100m", source=continuous.source, field_path="resources.requests.cpu",
        ),
    })
    sidecar = continuous.containers[0].model_copy(update={"name": "sidecar", "cpu_request": None})
    continuous = continuous.model_copy(update={"containers": (continuous_container, sidecar)})
    batch = _workload("nightly", "Job").model_copy(update={"replicas_desired": None})
    batch_container = batch.containers[0].model_copy(update={
        "cpu_request": parse_cpu_quantity(
            "500m", source=batch.source, field_path="resources.requests.cpu",
        ),
    })
    batch = batch.model_copy(update={"containers": (batch_container,)})
    workloads = (continuous, batch)
    bundle = SimpleNamespace(
        context=SimpleNamespace(workloads=workloads, nodes=(node,)),
        diagnostic=SimpleNamespace(workloads=summarize_workloads(workloads)),
    )

    dataset = build_namespace_requests_vs_allocatable(bundle)

    assert dataset is not None
    assert dataset.series[0].points[0].value == 200
    assert dataset.note is not None and "Soma parcial" in dataset.note
    path = tmp_path / "partial-capacity.png"
    numeric.render_capacity_png(dataset, path)
    text = {element.text for element in _elements(path, "text")}
    assert "200m / 1.000m (20,00%)" in text
    assert any("Soma parcial de requests" in (item or "") for item in text)


def test_capacity_chart_preserves_unknown_requests_and_partial_nodes(tmp_path: Path) -> None:
    source = DataSourceRef(file_path="/tmp/node.yaml", resource_kind="Node", resource_name="node")
    node = WorkNode(
        name="node", source=source,
        cpu_allocatable=parse_cpu_quantity("1000m", source=source, field_path="status.allocatable.cpu"),
    )
    unknown_node = WorkNode(name="unknown", source=source)
    workload = _workload("api").model_copy(update={"replicas_desired": None})
    workloads = (workload,)
    bundle = SimpleNamespace(
        context=SimpleNamespace(workloads=workloads, nodes=(node, unknown_node)),
        diagnostic=SimpleNamespace(workloads=summarize_workloads(workloads)),
    )

    dataset = build_namespace_requests_vs_allocatable(bundle)

    assert dataset is not None
    assert dataset.x_labels == ("CPU",)
    assert dataset.series[0].points == ()
    assert dataset.note == "Capacidade parcial: allocatable ausente em alguns nós."
    path = tmp_path / "capacity.png"
    numeric.render_capacity_png(dataset, path)
    texts = [element.text for element in _elements(path, "text")]
    assert any("Indisponível /" in (text or "") for text in texts)

    bundle.context.nodes = (unknown_node,)
    assert build_namespace_requests_vs_allocatable(bundle) is None


@pytest.mark.parametrize(
    ("locale", "safe_label", "vulnerable_label"),
    [
        ("pt-BR", "Resistente a ataques quânticos", "Vulnerável a ataques quânticos"),
        ("en-US", "Quantum-Safe", "Quantum-Vulnerable"),
        ("es-ES", "Resistente a ataques cuánticos", "Vulnerable a ataques cuánticos"),
        ("it-IT", "Resistente agli attacchi quantistici", "Vulnerabile agli attacchi quantistici"),
    ],
)
def test_certificate_dashboard_legend_is_localized(
    tmp_path: Path, locale: str, safe_label: str, vulnerable_label: str,
) -> None:
    quantum = {
        "QUANTUM_SAFE": 1,
        "QUANTUM_HYBRID": 0,
        "QUANTUM_VULNERABLE": 1,
        "QUANTUM_LEGACY": 0,
        "QUANTUM_UNKNOWN": 0,
    }
    expiration = {
        "Expired": 0, "0–7 days": 0, "8–30 days": 0, "31–60 days": 0,
        "61–90 days": 0, "More than 90 days": 2, "Unknown": 0,
    }
    data = CertificateDashboard(
        total=2, quantum=quantum, expiration=expiration, namespaces=(),
        algorithms={key: () for key in quantum},
    )
    path = tmp_path / f"certificate-{locale}.png"

    render_certificate_dashboard(data, path, locale)

    texts = {element.text or "" for element in _elements(path, "text")}
    assert any(text.startswith(f"{safe_label}:") for text in texts)
    assert any(text.startswith(f"{vulnerable_label}:") for text in texts)
