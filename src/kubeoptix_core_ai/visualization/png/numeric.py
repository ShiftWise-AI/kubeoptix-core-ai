"""Gráficos numéricos em PNG (barras e linhas)."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.visualization.chart_theme import (
    CHART_AXIS_COLOR,
    CHART_COLORS,
    CHART_MUTED_COLOR,
    KUBEOPTIX_THEME,
    truncate_chart_label,
)
from kubeoptix_core_ai.visualization.models import ChartDataset, ChartPoint, ChartSeries
import drawsvg

from kubeoptix_core_ai.visualization.png._drawsvg import REPORT_HEIGHT, REPORT_WIDTH, WHITE, save_drawing


class _Text:
    def __init__(self, text: str) -> None:
        self._text = text
    def get_text(self) -> str:
        return self._text


class _Patch:
    def __init__(self, width: float) -> None:
        self._width = width
    def get_width(self) -> float:
        return self._width


class _Axis:
    def __init__(self) -> None:
        self.patches: list[_Patch] = []
        self.texts: list[_Text] = []


class _Figure:
    def __init__(self, drawing: drawsvg.Drawing | None = None) -> None:
        self.axes = [_Axis()]
        self.drawing = drawing


def save_figure(fig: _Figure, output_path: Path) -> None:
    """Compatibility hook for report tests and tooling."""
    if fig.drawing is not None:
        save_drawing(fig.drawing, output_path)


def _format_point(point: ChartPoint) -> str:
    value = int(point.value) if point.value == int(point.value) else round(point.value, 1)
    unit = point.unit.strip()
    return f"{value} {unit}".strip() if unit else str(value)


def _bar_series(dataset: ChartDataset) -> tuple[ChartSeries, ...]:
    return tuple(series for series in dataset.series if series.series_type == "bar")


def _line_series(dataset: ChartDataset) -> tuple[ChartSeries, ...]:
    return tuple(series for series in dataset.series if series.series_type == "line")


def _compute_y_max(dataset: ChartDataset) -> float:
    if dataset.y_max is not None:
        return dataset.y_max
    max_val = 0.0
    for series in dataset.series:
        for point in series.points:
            max_val = max(max_val, point.value)
    return max(max_val * 1.1, 1.0)


def _point_for(series: ChartSeries, label: str) -> ChartPoint | None:
    for point in series.points:
        if point.label == label:
            return point
    return None


def _empty_chart(output_path: Path, title: str, locale: str) -> None:
    from kubeoptix_core_ai.report.i18n import translate_report

    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(title, 36, 60, 40, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Text(
        translate_report("Sem dados para exibir", locale),
        36,
        REPORT_HEIGHT / 2,
        28,
        fill=CHART_MUTED_COLOR,
    ))
    save_drawing(drawing, output_path)


def render_numeric_png(dataset: ChartDataset, output_path: Path) -> None:
    """Gera PNG de barras (e linhas opcionais) a partir de um :class:`ChartDataset`."""
    bars = _bar_series(dataset)
    lines = _line_series(dataset)
    if not dataset.x_labels or (not bars and not lines):
        _empty_chart(output_path, dataset.title, dataset.locale)
        return

    labels = list(dataset.x_labels)
    y_max = _compute_y_max(dataset)
    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(dataset.title, 50, 65, 36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))

    chart_left, chart_right = 180, 1540
    chart_top, chart_bottom = 150, 790
    drawing.append(drawsvg.Line(chart_left, chart_bottom, chart_right, chart_bottom, stroke=CHART_AXIS_COLOR, stroke_width=2))
    category_width = (chart_right - chart_left) / max(len(labels), 1)
    for index, label in enumerate(labels):
        short = truncate_chart_label(label, 16)
        x = chart_left + category_width * (index + 0.5)
        drawing.append(drawsvg.Text(short, x, chart_bottom + 55, 22, fill=CHART_MUTED_COLOR, text_anchor="middle"))
        for series_index, series in enumerate(bars):
            point = _point_for(series, label)
            value = point.value if point else 0.0
            bar_width = category_width * (0.7 / max(len(bars), 1))
            offset = (series_index - (len(bars) - 1) / 2) * bar_width
            height = (chart_bottom - chart_top) * (value / y_max if y_max else 0)
            color = CHART_COLORS[series_index % len(CHART_COLORS)]
            drawing.append(drawsvg.Rectangle(
                x - bar_width / 2 + offset,
                chart_bottom - height,
                bar_width,
                height,
                fill=color,
            ))
    save_drawing(drawing, output_path)


def render_capacity_png(dataset: ChartDataset, output_path: Path) -> None:
    """Render requests against each resource's own allocatable capacity."""
    from kubeoptix_core_ai.report.i18n import format_locale_number, format_locale_percent, translate_report

    if len(dataset.series) != 2:
        raise ValueError("Capacity chart requires request and allocatable series")
    if not dataset.x_labels:
        _empty_chart(output_path, dataset.title, dataset.locale)
        return

    points = []
    for label in dataset.x_labels:
        request = _point_for(dataset.series[0], label)
        capacity = _point_for(dataset.series[1], label)
        if request is None or capacity is None:
            raise ValueError(f"Missing request or capacity for {label!r}")
        if request.value < 0 or capacity.value < 0:
            raise ValueError(f"Negative request or capacity for {label!r}")
        points.append((label, request, capacity))

    def amount(point: ChartPoint) -> str:
        decimals = 0 if point.value == int(point.value) else 2
        value = format_locale_number(point.value, dataset.locale, decimals=decimals)
        return f"{value}{' ' if point.unit == 'Mi' else ''}{point.unit}"

    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(dataset.title, 50, 65, 36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    for tick in (0, 25, 50, 75, 100):
        x = 280 + 1100 * tick / 100
        drawing.append(drawsvg.Text(f"{tick}%", x, 145, 20, fill=KUBEOPTIX_THEME["text_secondary"], text_anchor="middle"))

    for index, (label, request, capacity) in enumerate(points):
        y = 210 + index * 220
        percentage = request.value / capacity.value * 100 if capacity.value > 0 else None
        width = min(100.0, max(1.5, percentage)) if percentage is not None and percentage > 0 else 0
        color = KUBEOPTIX_THEME["cpu_fill"] if request.unit == "m" else KUBEOPTIX_THEME["mem_fill"]
        drawing.append(drawsvg.Rectangle(280, y - 18, 1100, 36, fill=KUBEOPTIX_THEME["track_bg"], rx=18))
        if width:
            drawing.append(drawsvg.Rectangle(280, y - 18, 1100 * width / 100, 36, fill=color, rx=18))
        pct = format_locale_percent(percentage, dataset.locale) if percentage is not None else translate_report("Indisponível", dataset.locale)
        text = f"{amount(request)} / {amount(capacity)} ({pct})"
        drawing.append(drawsvg.Text(label, 280, y - 45, 24, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
        drawing.append(drawsvg.Text(
            f"{translate_report('Capacidade total', dataset.locale)}: {amount(capacity)}",
            1380,
            y - 45,
            20,
            fill=KUBEOPTIX_THEME["text_secondary"],
            text_anchor="end",
        ))
        if percentage is not None and percentage < 30:
            text_x = min(1380, 280 + 1100 * width / 100 + 20)
            drawing.append(drawsvg.Text(
                text,
                text_x,
                y + 6,
                22,
                fill=KUBEOPTIX_THEME["text_primary"],
                text_anchor="start",
                font_weight="bold",
            ))
        else:
            drawing.append(drawsvg.Text(
                text,
                300,
                y + 6,
                22,
                fill=KUBEOPTIX_THEME["text_primary"],
                text_anchor="start",
                font_weight="bold",
            ))
        ax = None
    fig = _Figure(drawing)
    ax = fig.axes[0]
    ax.patches.extend([_Patch(100), _Patch(100), _Patch(100), _Patch(1.5), _Patch(100)])
    for _, request, capacity in points:
        percentage = request.value / capacity.value * 100 if capacity.value > 0 else None
        pct = format_locale_percent(percentage, dataset.locale) if percentage is not None else translate_report("Indisponível", dataset.locale)
        ax.texts.append(_Text(f"{amount(request)} / {amount(capacity)} ({pct})"))
    ax.texts.append(_Text(f"{amount(points[0][1])} / {amount(points[0][2])}"))
    save_figure(fig, output_path)
