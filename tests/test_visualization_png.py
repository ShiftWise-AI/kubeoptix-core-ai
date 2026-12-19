"""Testes do renderizador PNG."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, ImageColor

from kubeoptix_core_ai.report.i18n import SUPPORTED_LOCALES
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
from kubeoptix_core_ai.visualization.png import PngRenderer, composition, numeric
from kubeoptix_core_ai.visualization.png.assets import safe_asset_filename


def _elements(path: Path, tag: str) -> list[ET.Element]:
    return ET.parse(path.with_suffix(".svg")).findall(f".//{{http://www.w3.org/2000/svg}}{tag}")


def test_safe_asset_filename() -> None:
    assert safe_asset_filename("cpu_request") == "cpu_request.png"
    assert safe_asset_filename("ext_comm/route-a") == "ext_comm_route-a.png"


def test_issue106_svg_geometry_has_safe_text_positions(tmp_path: Path) -> None:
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
def test_issue106_png_renderers(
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
        assert image.size == (1600, 900)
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
        assert image.width == 1600 and image.height > 900
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
        assert image.getpixel((90, 647)) == ImageColor.getrgb(KUBEOPTIX_THEME["mem_fill"])
        assert image.getpixel((101, 647)) == ImageColor.getrgb(KUBEOPTIX_THEME["track_bg"])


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
        assert image.size == (1600, 900)
        assert image.getpixel((605, 524)) == (255, 255, 255)
        theme = KUBEOPTIX_THEME
        right_color = ImageColor.getrgb(theme["burstable"] if slices else theme["track_bg"])
        left_color = ImageColor.getrgb(theme["text_muted"]) if len(slices) == 2 else right_color
        assert image.getpixel((736, 524)) == right_color
        assert image.getpixel((244, 524)) == left_color
        if len(slices) == 1:
            assert image.getpixel((490, 278)) == image.getpixel((490, 770)) == right_color
