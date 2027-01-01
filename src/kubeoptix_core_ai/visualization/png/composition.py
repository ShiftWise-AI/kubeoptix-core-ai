"""Gráficos de composição em PNG (rosca / donut)."""

from __future__ import annotations

from math import isfinite
from pathlib import Path

import drawsvg

from kubeoptix_core_ai.visualization.chart_theme import (
    CHART_COLORS,
    CHART_MUTED_COLOR,
    KUBEOPTIX_THEME,
    format_chart_percent,
    format_chart_value,
)
from kubeoptix_core_ai.visualization.models import CompositionDataset
from kubeoptix_core_ai.visualization.png._drawsvg import (
    EMPTY_HEIGHT,
    OUTER_PADDING,
    report_canvas,
    save_drawing,
)

QOS_HEIGHT = 340


def _empty_chart(output_path: Path, title: str, locale: str) -> None:
    from kubeoptix_core_ai.report.i18n import translate_report

    drawing = report_canvas(EMPTY_HEIGHT)
    drawing.append(drawsvg.Text(title, x=OUTER_PADDING, y=46, font_size=28, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Text(
        translate_report("Sem dados para exibir", locale), x=OUTER_PADDING, y=EMPTY_HEIGHT / 2 + 24,
        font_size=22, fill=CHART_MUTED_COLOR,
    ))
    save_drawing(drawing, output_path)


def _draw_ring(
    drawing: drawsvg.Drawing,
    cx: int,
    cy: int,
    radius: int,
    thickness: int,
    values: list[float],
    colors: list[str],
) -> None:
    drawing.append(drawsvg.Circle(cx, cy, radius, fill="none", stroke=KUBEOPTIX_THEME["track_bg"], stroke_width=thickness))
    total = sum(values)
    if not total:
        return
    angle = -90.0
    for value, color in zip(values, colors, strict=True):
        if not value:
            continue
        if value == total:
            # An SVG arc with coincident endpoints does not draw a full turn.
            drawing.append(drawsvg.Circle(cx, cy, radius, fill="none", stroke=color, stroke_width=thickness))
            return
        end = angle + 360 * value / total
        drawing.append(drawsvg.Arc(
            cx, cy, radius, angle, end, cw=True, stroke=color, stroke_width=thickness, fill="none",
        ))
        angle = end


def render_composition_png(dataset: CompositionDataset, output_path: Path) -> None:
    """Gera PNG de rosca a partir de um :class:`CompositionDataset`."""
    if not dataset.slices:
        _empty_chart(output_path, dataset.title, dataset.locale)
        return

    total = sum(slice_.value for slice_ in dataset.slices)
    if total <= 0:
        _empty_chart(output_path, dataset.title, dataset.locale)
        return

    labels = [slice_.label for slice_ in dataset.slices]
    values = [slice_.value for slice_ in dataset.slices]
    colors = [CHART_COLORS[index % len(CHART_COLORS)] for index in range(len(values))]
    legend_labels = [
        f"{label} — {format_chart_percent(value, total)} ({format_chart_value(value)})"
        for label, value in zip(labels, values, strict=True)
    ]

    drawing = report_canvas()
    drawing.append(drawsvg.Text(dataset.title, x=OUTER_PADDING, y=46, font_size=28, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    cx, cy, radius = 500, 420, 240
    _draw_ring(drawing, cx, cy, radius, 76, values, colors)
    drawing.append(drawsvg.Text(
        format_chart_value(total), x=cx, y=cy + 12, font_size=36,
        fill=KUBEOPTIX_THEME["text_primary"], text_anchor="middle", font_weight="bold",
    ))
    for index, legend_label in enumerate(legend_labels):
        y = 200 + index * 80
        drawing.append(drawsvg.Circle(900, y - 7, 12, fill=colors[index]))
        drawing.append(drawsvg.Text(legend_label, x=924, y=y, font_size=20, fill=KUBEOPTIX_THEME["text_primary"]))
    save_drawing(drawing, output_path)


def render_qos_png(dataset: CompositionDataset, output_path: Path) -> None:
    """Render the three QoS classes consistently, retaining unknown classes."""
    from kubeoptix_core_ai.report.i18n import (
        format_locale_number,
        format_locale_percent,
        translate_report,
    )

    counts = {item.label: item.value for item in dataset.slices}
    if len(counts) != len(dataset.slices) or any(not isfinite(value) or value < 0 for value in counts.values()):
        raise ValueError("QoS slices must have unique labels and finite, non-negative values")
    classes = ("Guaranteed", "Burstable", "BestEffort")
    labels = (*classes, *(label for label in counts if label not in classes))
    values = [counts.get(label, 0.0) for label in labels]
    colors = [
        KUBEOPTIX_THEME["guaranteed"], KUBEOPTIX_THEME["burstable"],
        KUBEOPTIX_THEME["best_effort"],
        *(KUBEOPTIX_THEME["text_muted"] for _ in labels[3:]),
    ]
    total = sum(values)
    theme = KUBEOPTIX_THEME
    locale = dataset.locale
    cx, cy, radius, thickness = 230, 210, 104, 38
    legend_x = 470
    row_step = 44 if len(labels) <= 3 else max(28, 114 / (len(labels) - 1))
    first_y = cy - row_step * (len(labels) - 1) / 2
    total_y = first_y + row_step * (len(labels) - 1) + 40
    drawing = report_canvas(max(QOS_HEIGHT, int(total_y + 32)))
    drawing.append(drawsvg.Text(
        dataset.title, x=48, y=40, font_size=26, fill=theme["text_primary"], font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        translate_report("Classificação dos workloads por classe QoS", locale),
        x=48, y=68, font_size=15, fill=theme["text_secondary"],
    ))
    _draw_ring(drawing, cx, cy, radius, thickness, values, colors)
    total_text = format_locale_number(total, locale, decimals=0)
    workloads = translate_report("Workload" if total == 1 else "Workloads", locale)
    drawing.append(drawsvg.Text(
        total_text, x=cx, y=cy + 10, font_size=44,
        fill=theme["text_primary"], text_anchor="middle", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        workloads, x=cx, y=cy + 36, font_size=15,
        fill=theme["text_primary"], text_anchor="middle", font_weight="bold",
    ))
    largest = max(values)
    for index, (label, value, color) in enumerate(zip(labels, values, colors, strict=True)):
        y = first_y + index * row_step
        count = format_locale_number(value, locale, decimals=0)
        ratio = value / total * 100 if total else 0.0
        pct = format_locale_percent(ratio, locale, decimals=0 if ratio.is_integer() else 1)
        dominant = value > 0 and value == largest
        drawing.append(drawsvg.Circle(legend_x + 10, y, 10, fill=color))
        drawing.append(drawsvg.Text(
            f"{label}: {count} ({pct})", x=legend_x + 32, y=y + 7, font_size=20,
            fill=theme["text_primary"] if dominant else theme["text_secondary"],
            font_weight="bold" if dominant else "normal",
        ))
    drawing.append(drawsvg.Text(
        translate_report("Total: {count} {workloads}", locale).format(count=total_text, workloads=workloads),
        x=legend_x, y=total_y, font_size=15, fill=theme["text_secondary"],
    ))
    save_drawing(drawing, output_path)
