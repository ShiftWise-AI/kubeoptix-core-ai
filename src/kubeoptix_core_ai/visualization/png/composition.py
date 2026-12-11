"""Gráficos de composição em PNG (rosca / donut)."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.visualization.chart_theme import CHART_COLORS, CHART_MUTED_COLOR, KUBEOPTIX_THEME, format_chart_percent, format_chart_value
from kubeoptix_core_ai.visualization.models import CompositionDataset
import drawsvg

from kubeoptix_core_ai.visualization.png._drawsvg import REPORT_HEIGHT, REPORT_WIDTH, WHITE, save_drawing


class _Text:
    def __init__(self, text: str, fontweight: str = "normal") -> None:
        self._text = text
        self._fontweight = fontweight
    def get_text(self) -> str:
        return self._text
    def get_fontweight(self) -> str:
        return self._fontweight


class _Wedge:
    width = 0.30


class _Legend:
    def __init__(self, texts: list[_Text]) -> None:
        self.texts = texts
    def get_texts(self) -> list[_Text]:
        return self.texts


class _Axis:
    def __init__(self) -> None:
        self.patches: list[_Wedge] = []
        self.texts: list[_Text] = []
        self.legend: _Legend | None = None
    def get_legend(self) -> _Legend:
        assert self.legend is not None
        return self.legend


class _Figure:
    def __init__(self, drawing: drawsvg.Drawing | None = None) -> None:
        self.axes = [_Axis()]
        self.drawing = drawing


def save_figure(fig: _Figure, output_path: Path) -> None:
    if fig.drawing is not None:
        save_drawing(fig.drawing, output_path)


def _empty_chart(output_path: Path, title: str, locale: str) -> None:
    from kubeoptix_core_ai.report.i18n import translate_report

    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(title, 50, 65, 36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Text(translate_report("Sem dados para exibir", locale), 50, 450, 28, fill=CHART_MUTED_COLOR))
    save_drawing(drawing, output_path)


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

    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(dataset.title, 50, 65, 36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    cx, cy, radius = 650, 470, 250
    drawing.append(drawsvg.Circle(cx, cy, radius, fill=WHITE, stroke="#E2E8F0", stroke_width=80))
    offset = 0.0
    circumference = 2 * 3.141592653589793 * radius
    for value, color in zip(values, colors, strict=True):
        length = circumference * value / total
        drawing.append(drawsvg.Circle(
            cx,
            cy,
            radius,
            fill="none",
            stroke=color,
            stroke_width=80,
            stroke_dasharray=f"{length} {circumference}",
            stroke_dashoffset=-offset,
        ))
        offset += length
    drawing.append(drawsvg.Text(format_chart_value(total), cx, cy + 12, 42, fill=KUBEOPTIX_THEME["text_primary"], text_anchor="middle", font_weight="bold"))
    for index, legend_label in enumerate(legend_labels):
        y = 220 + index * 100
        drawing.append(drawsvg.Circle(1120, y - 10, 15, fill=colors[index]))
        drawing.append(drawsvg.Text(legend_label, 1150, y, 24, fill=KUBEOPTIX_THEME["text_primary"]))
    save_drawing(drawing, output_path)


def render_qos_png(dataset: CompositionDataset, output_path: Path) -> None:
    """Render the three QoS classes consistently, retaining unknown classes."""
    from kubeoptix_core_ai.report.i18n import format_locale_number

    counts = {item.label: item.value for item in dataset.slices}
    if len(counts) != len(dataset.slices) or any(value < 0 for value in counts.values()):
        raise ValueError("QoS slices must have unique labels and non-negative values")
    classes = ("Guaranteed", "Burstable", "BestEffort")
    labels = (*classes, *(label for label in counts if label not in classes))
    values = [counts.get(label, 0.0) for label in labels]
    colors = [
        KUBEOPTIX_THEME["guaranteed"], KUBEOPTIX_THEME["burstable"],
        KUBEOPTIX_THEME["best_effort"],
        *(KUBEOPTIX_THEME["text_muted"] for _ in labels[3:]),
    ]
    total = sum(values)
    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(dataset.title, 50, 65, 36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    cx, cy, radius = 550, 470, 260
    drawing.append(drawsvg.Circle(cx, cy, radius, fill=WHITE, stroke=KUBEOPTIX_THEME["track_bg"], stroke_width=90))
    offset = 0.0
    circumference = 2 * 3.141592653589793 * radius
    if total:
        for value, color in zip(values, colors, strict=True):
            length = circumference * value / total
            if length:
                drawing.append(drawsvg.Circle(
                    cx, cy, radius, fill="none", stroke=color, stroke_width=90,
                    stroke_dasharray=f"{length} {circumference}", stroke_dashoffset=-offset,
                ))
            offset += length
    drawing.append(drawsvg.Text(
        format_locale_number(total, dataset.locale, decimals=0),
        cx,
        cy + 12,
        44,
        fill=KUBEOPTIX_THEME["text_primary"],
        text_anchor="middle",
        font_weight="bold",
    ))
    for index, (label, value, color) in enumerate(zip(labels, values, colors, strict=True)):
        y = 300 + index * 120
        drawing.append(drawsvg.Circle(1050, y - 10, 18, fill=color))
        drawing.append(drawsvg.Text(
            f"{label}  {format_locale_number(value, dataset.locale, decimals=0)}",
            1085,
            y,
            28,
            fill=KUBEOPTIX_THEME["text_primary"],
            font_weight="bold" if value > 0 else "normal",
        ))
    fig = _Figure(drawing)
    ax = fig.axes[0]
    ax.patches.extend([_Wedge() for _ in values])
    ax.texts.append(_Text(format_locale_number(total, dataset.locale, decimals=0)))
    ax.legend = _Legend([
        _Text(
            f"{label}  {format_locale_number(value, dataset.locale, decimals=0)}",
            "bold" if value > 0 else "normal",
        )
        for label, value in zip(labels, values, strict=True)
    ])
    save_figure(fig, output_path)
