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
    EMPTY_HEIGHT,
    OUTER_PADDING,
    REPORT_HEIGHT,
    REPORT_WIDTH,
    WHITE,
    centered_text_y,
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

    drawing = report_canvas(EMPTY_HEIGHT)
    drawing.append(drawsvg.Text(title, x=OUTER_PADDING, y=46, font_size=28, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Text(
        translate_report("Sem dados para exibir", locale),
        x=OUTER_PADDING,
        y=EMPTY_HEIGHT / 2 + 24,
        font_size=22,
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
    drawing.append(drawsvg.Text(dataset.title, x=OUTER_PADDING, y=46, font_size=28, fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))

    chart_left, chart_right = 140, REPORT_WIDTH - 60
    chart_top, chart_bottom = 110, REPORT_HEIGHT - 100
    drawing.append(drawsvg.Line(chart_left, chart_bottom, chart_right, chart_bottom, stroke=CHART_AXIS_COLOR, stroke_width=2))
    category_width = (chart_right - chart_left) / max(len(labels), 1)
    for index, label in enumerate(labels):
        short = truncate_chart_label(label, 16)
        x = chart_left + category_width * (index + 0.5)
        drawing.append(drawsvg.Text(short, x=x, y=chart_bottom + 44, font_size=18, fill=CHART_MUTED_COLOR, text_anchor="middle"))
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


CAPACITY_ROW_STEP = 84
CAPACITY_BAR_HEIGHT = 40


def capacity_chart_height(row_count: int) -> int:
    """Two resources (CPU and memory) yield the compact 1400x320 canvas."""
    return _capacity_axis_y(row_count) + 56


def _capacity_axis_y(row_count: int) -> int:
    return 112 + (max(row_count, 1) - 1) * CAPACITY_ROW_STEP + 12 + CAPACITY_BAR_HEIGHT + 16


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
        if capacity is None:
            raise ValueError(f"Missing capacity for {label!r}")
        if any(not isfinite(point.value) or point.value < 0 for point in (capacity,) + ((request,) if request else ())):
            raise ValueError(f"Invalid request or capacity for {label!r}")
        points.append((label, request, capacity))

    def amount(point: ChartPoint) -> str:
        # MiB are displayed as whole units: sub-MiB precision adds noise, not signal.
        whole = point.unit == "Mi" or point.value == int(point.value)
        value = round(point.value) if point.unit == "Mi" else point.value
        return f"{format_locale_number(value, dataset.locale, decimals=0 if whole else 2)}{point.unit}"

    theme = KUBEOPTIX_THEME
    left, right = 48, REPORT_WIDTH - 48
    axis_y = _capacity_axis_y(len(points))
    drawing = report_canvas(capacity_chart_height(len(points)))
    drawing.append(drawsvg.Text(
        dataset.title, x=left, y=40, font_size=26, fill=theme["text_primary"], font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        dataset.note or translate_report("Requests em relação à capacidade allocatable do pool (0% a 100%)", dataset.locale),
        x=left, y=68, font_size=15, fill=theme["text_secondary"],
    ))
    drawing.append(drawsvg.Line(left, axis_y, right, axis_y, stroke=theme["cluster_border"], stroke_width=2))
    for tick in range(0, 101, 20):
        x = left + (right - left) * tick / 100
        drawing.append(drawsvg.Line(
            x, 88, x, axis_y, stroke=theme["grid"], stroke_width=1.5, stroke_dasharray="6 6",
        ))
        drawing.append(drawsvg.Line(x, axis_y - 4, x, axis_y + 10, stroke=theme["cluster_border"], stroke_width=2))
        drawing.append(drawsvg.Text(
            f"{tick}%", x=x, y=axis_y + 32, font_size=15, fill=theme["text_secondary"],
            text_anchor="start" if tick == 0 else "end" if tick == 100 else "middle",
        ))

    for index, (label, request, capacity) in enumerate(points):
        label_y = 112 + index * CAPACITY_ROW_STEP
        y = label_y + 12
        percentage = request.value / capacity.value * 100 if request is not None and capacity.value > 0 else None
        fill_width = (right - left) * min(percentage, 100.0) / 100 if percentage is not None else 0
        color = theme["cpu_fill"] if capacity.unit == "m" else theme["mem_fill"]
        drawing.append(drawsvg.Rectangle(left, y, right - left, CAPACITY_BAR_HEIGHT, fill=theme["track_bg"], rx=10))
        if fill_width > 0:
            track = drawsvg.ClipPath()
            track.append(drawsvg.Rectangle(left, y, right - left, CAPACITY_BAR_HEIGHT, rx=10))
            drawing.append(drawsvg.Rectangle(left, y, fill_width, CAPACITY_BAR_HEIGHT, fill=color, clip_path=track))
        drawing.append(drawsvg.Text(label, x=left, y=label_y, font_size=18, fill=theme["text_primary"], font_weight="bold"))
        drawing.append(drawsvg.Text(
            f"{translate_report('Capacidade total do pool', dataset.locale)}: {amount(capacity)}",
            x=right, y=label_y, font_size=15, fill=theme["text_secondary"], text_anchor="end",
        ))
        if percentage is None:
            pct = translate_report("Indisponível", dataset.locale)
        else:
            pct = format_locale_percent(percentage, dataset.locale)
        inside_fill = percentage is not None and percentage >= 30
        drawing.append(drawsvg.Text(
            f"{amount(request) if request is not None else translate_report('Indisponível', dataset.locale)} / {amount(capacity)} ({pct})",
            x=left + 16 + (0 if inside_fill else fill_width),
            y=centered_text_y(y, CAPACITY_BAR_HEIGHT, 18), font_size=18,
            fill=WHITE if inside_fill else color, font_weight="bold",
        ))
    save_drawing(drawing, output_path)
