"""Gráficos numéricos em PNG (barras e linhas)."""

from __future__ import annotations

from math import isfinite
from pathlib import Path

import drawsvg

from kubeoptix_core_ai.visualization.chart_theme import (
    CHART_AXIS_COLOR,
    CHART_COLORS,
    CHART_MUTED_COLOR,
    KUBEOPTIX_THEME,
    truncate_chart_label,
)
from kubeoptix_core_ai.visualization.models import ChartDataset, ChartPoint, ChartSeries
from kubeoptix_core_ai.visualization.png._drawsvg import (
    REPORT_HEIGHT,
    WHITE,
    report_canvas,
    save_drawing,
)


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

    drawing = report_canvas()
    drawing.append(drawsvg.Text(title, x=60, y=65, font_size=36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Text(
        translate_report("Sem dados para exibir", locale),
        x=60,
        y=REPORT_HEIGHT / 2,
        font_size=28,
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
    drawing = report_canvas()
    drawing.append(drawsvg.Text(dataset.title, x=50, y=65, font_size=36, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))

    chart_left, chart_right = 180, 1540
    chart_top, chart_bottom = 150, 790
    drawing.append(drawsvg.Line(chart_left, chart_bottom, chart_right, chart_bottom, stroke=CHART_AXIS_COLOR, stroke_width=2))
    category_width = (chart_right - chart_left) / max(len(labels), 1)
    for index, label in enumerate(labels):
        short = truncate_chart_label(label, 16)
        x = chart_left + category_width * (index + 0.5)
        drawing.append(drawsvg.Text(short, x=x, y=chart_bottom + 55, font_size=22, fill=CHART_MUTED_COLOR, text_anchor="middle"))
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
    from kubeoptix_core_ai.report.i18n import (
        format_locale_number,
        format_locale_percent,
        translate_report,
    )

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
        if any(not isfinite(point.value) or point.value < 0 for point in (request, capacity)):
            raise ValueError(f"Invalid request or capacity for {label!r}")
        points.append((label, request, capacity))

    def amount(point: ChartPoint) -> str:
        decimals = 0 if point.value == int(point.value) else 2
        return f"{format_locale_number(point.value, dataset.locale, decimals=decimals)}{point.unit}"

    theme = KUBEOPTIX_THEME
    left, right = 80, 1520
    row_step, bar_height = 236, 96
    extra_height = max(0, len(points) - 2) * row_step
    axis_y = 764 + extra_height
    drawing = report_canvas(REPORT_HEIGHT + extra_height)
    drawing.append(drawsvg.Text(
        dataset.title, x=left, y=122, font_size=39, fill=theme["text_primary"], font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        translate_report("Requests em relação à capacidade allocatable do pool (0% a 100%)", dataset.locale),
        x=left, y=176, font_size=27, fill=theme["text_secondary"],
    ))
    drawing.append(drawsvg.Line(left, axis_y, right, axis_y, stroke=theme["cluster_border"], stroke_width=3))
    for tick in range(0, 101, 20):
        x = left + (right - left) * tick / 100
        drawing.append(drawsvg.Line(
            x, 252, x, axis_y, stroke=theme["grid"], stroke_width=2, stroke_dasharray="8 8",
        ))
        drawing.append(drawsvg.Line(x, axis_y - 6, x, axis_y + 15, stroke=theme["cluster_border"], stroke_width=2))
        drawing.append(drawsvg.Text(
            f"{tick}%", x=x, y=axis_y + 50, font_size=27, fill=theme["text_secondary"], text_anchor="middle",
        ))

    for index, (label, request, capacity) in enumerate(points):
        y = 364 + index * row_step + (row_step / 2 if len(points) == 1 else 0)
        percentage = request.value / capacity.value * 100 if capacity.value > 0 else None
        fill_width = (right - left) * min(percentage, 100.0) / 100 if percentage is not None else 0
        color = theme["cpu_fill"] if request.unit == "m" else theme["mem_fill"]
        drawing.append(drawsvg.Rectangle(left, y, right - left, bar_height, fill=theme["track_bg"], rx=18))
        if fill_width > 0:
            track = drawsvg.ClipPath()
            track.append(drawsvg.Rectangle(left, y, right - left, bar_height, rx=18))
            drawing.append(drawsvg.Rectangle(left, y, fill_width, bar_height, fill=color, clip_path=track))
        drawing.append(drawsvg.Text(label, x=left, y=y - 33, font_size=32, fill=theme["text_primary"], font_weight="bold"))
        drawing.append(drawsvg.Text(
            f"{translate_report('Capacidade total do pool', dataset.locale)}: {amount(capacity)}",
            x=right, y=y - 33, font_size=27, fill=theme["text_secondary"], text_anchor="end",
        ))
        if percentage is None:
            pct = translate_report("Indisponível", dataset.locale)
        else:
            pct = format_locale_percent(percentage, dataset.locale)
        inside_fill = percentage is not None and percentage >= 30
        drawing.append(drawsvg.Text(
            f"{amount(request)} / {amount(capacity)} ({pct})",
            x=left + 24 + (0 if inside_fill else fill_width),
            y=y + 59, font_size=30, fill=WHITE if inside_fill else color, font_weight="bold",
        ))
    save_drawing(drawing, output_path)
