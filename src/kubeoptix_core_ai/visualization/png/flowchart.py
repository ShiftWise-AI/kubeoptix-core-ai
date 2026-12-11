"""Flowchart PNG rendering with drawsvg."""

from __future__ import annotations

from pathlib import Path

import drawsvg

from kubeoptix_core_ai.visualization.models import FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import report_canvas, save_drawing

_NODE_COLORS = {
    "route": ("#F5F3FF", "#7C3AED"),
    "service": ("#F0FDFA", "#0D9488"),
    "deployment": ("#EFF6FF", "#2563EB"),
    "workload": ("#EFF6FF", "#2563EB"),
    "config": ("#F8FAFC", "#64748B"),
    "secret": ("#F8FAFC", "#64748B"),
    "external": ("#F8FAFC", "#64748B"),
}


def _empty_chart(output_path: Path, title: str, locale: str) -> None:
    from kubeoptix_core_ai.report.i18n import translate_report

    drawing = report_canvas()
    drawing.append(drawsvg.Text(title, x=50, y=65, font_size=36, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(
        translate_report("Sem dados para exibir", locale),
        x=50,
        y=450,
        font_size=28,
        fill="#64748B",
    ))
    save_drawing(drawing, output_path)


def render_flowchart_png(dataset: FlowchartDataset, output_path: Path) -> None:
    """Gera um flowchart PNG horizontal a partir do conjunto de dados."""
    if not dataset.nodes:
        _empty_chart(output_path, dataset.title, dataset.locale)
        return

    drawing = report_canvas()
    drawing.append(drawsvg.Text(dataset.title, x=50, y=65, font_size=36, fill="#0F172A", font_weight="bold"))

    node_count = len(dataset.nodes)
    column_width = min(300, 1300 / max(node_count, 1))
    for index, node in enumerate(dataset.nodes):
        x = 80 + index * column_width
        y = 330
        face, border = _NODE_COLORS.get(node.node_type, ("#F8FAFC", "#CBD5E1"))
        drawing.append(drawsvg.Rectangle(x, y, min(260, column_width - 20), 150, rx=16, fill=face, stroke=border, stroke_width=3))
        drawing.append(drawsvg.Text(
            node.label, x=x + min(260, column_width - 20) / 2, y=y + 84,
            font_size=20, fill="#0F172A", text_anchor="middle",
        ))
        if index:
            drawing.append(drawsvg.Line(x - 40, y + 75, x - 10, y + 75, stroke="#64748B", stroke_width=4))
    save_drawing(drawing, output_path)
