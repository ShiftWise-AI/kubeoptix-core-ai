"""Testes do renderizador PNG."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from kubeoptix_core_ai.report.i18n import SUPPORTED_LOCALES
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
from kubeoptix_core_ai.visualization.png import PngRenderer
from kubeoptix_core_ai.visualization.png.assets import safe_asset_filename
from kubeoptix_core_ai.visualization.png import composition, numeric


def test_safe_asset_filename() -> None:
    assert safe_asset_filename("cpu_request") == "cpu_request.png"
    assert safe_asset_filename("ext_comm/route-a") == "ext_comm_route-a.png"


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
    assert (tmp_path / "cpu_request.svg").is_file()
    assert "1600" in (tmp_path / "cpu_request.svg").read_text(encoding="utf-8")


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
            DiagramNode(id="svc_a", node_type="service", label="Service/a"),
            DiagramNode(id="wl_a", node_type="workload", label="Deployment/a"),
        ),
        edges=(
            DiagramEdge(
                source_id="svc_a",
                target_id="wl_a",
                edge_type="selects",
            ),
        ),
    )
    renderer = PngRenderer(tmp_path)
    rel = renderer.render_flowchart("comm", dataset)
    assert rel == "comm.png"
    assert (tmp_path / "comm.png").is_file()


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_capacity_bars_are_normalized_and_display_actual_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locale: str,
) -> None:
    labels = ("CPU", "Memory", "Zero")
    dataset = ChartDataset(
        title="Capacity", question="Test", x_labels=labels, y_axis_label="",
        locale=locale,
        series=(
            ChartSeries(name="requests", points=(
                ChartPoint(label="CPU", value=9000, unit="m"),
                ChartPoint(label="Memory", value=1, unit="Mi"),
                ChartPoint(label="Zero", value=1, unit="m"),
            )),
            ChartSeries(name="allocatable", points=(
                ChartPoint(label="CPU", value=7800, unit="m"),
                ChartPoint(label="Memory", value=50000, unit="Mi"),
                ChartPoint(label="Zero", value=0, unit="m"),
            )),
        ),
    )
    saved = []
    save = numeric.save_figure

    def capture(fig, path):
        saved.append(fig)
        save(fig, path)

    monkeypatch.setattr(numeric, "save_figure", capture)
    path = tmp_path / "capacity.png"
    numeric.render_capacity_png(dataset, path)
    ax = saved[0].axes[0]
    assert [patch.get_width() for patch in ax.patches] == [100, 100, 100, 1.5, 100]
    text = " ".join(item.get_text() for item in ax.texts)
    assert ("115.38%" if locale == "en-US" else "115,38%") in text
    assert ("7,800m" if locale == "en-US" else "7.800m") in text
    assert "1 Mi" in text
    assert {"pt-BR": "Indisponível", "en-US": "Unavailable", "es-ES": "No disponible", "it-IT": "Non disponibile"}[locale] in text
    with Image.open(path) as image:
        assert image.size == (1600, 900)
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
@pytest.mark.parametrize("slices", [
    (PieSlice(label="Burstable", value=2), PieSlice(label="Other", value=1)),
    (),
])
def test_qos_legend_keeps_all_classes_and_unknowns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locale: str, slices: tuple[PieSlice, ...],
) -> None:
    dataset = CompositionDataset(title="QoS", question="Test", slices=slices, locale=locale)
    saved = []
    save = composition.save_figure

    def capture(fig, path):
        saved.append(fig)
        save(fig, path)

    monkeypatch.setattr(composition, "save_figure", capture)
    path = tmp_path / "qos.png"
    composition.render_qos_png(dataset, path)
    ax = saved[0].axes[0]
    assert all(wedge.width == pytest.approx(0.30) for wedge in ax.patches)
    legend = ax.get_legend().get_texts()
    assert [text.get_text().split()[0] for text in legend[:3]] == ["Guaranteed", "Burstable", "BestEffort"]
    assert [text.get_fontweight() for text in legend[:3]] == (["normal", "bold", "normal"] if slices else ["normal"] * 3)
    assert any(text.get_text() == ("3" if slices else "0") for text in ax.texts)
    if slices:
        assert legend[3].get_text() == "Other  1"
        assert legend[3].get_fontweight() == "bold"
    with Image.open(path) as image:
        assert image.size == (1600, 900)
        assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
