"""Gráficos de composição em PNG (rosca / donut)."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.visualization.chart_theme import CHART_COLORS, CHART_MUTED_COLOR, KUBEOPTIX_THEME, format_chart_percent, format_chart_value
from kubeoptix_core_ai.visualization.models import CompositionDataset
from kubeoptix_core_ai.visualization.png._mpl import matplotlib, save_figure  # noqa: F401
from kubeoptix_core_ai.visualization.png.export_config import COMPOSITION_FIGSIZE, EMPTY_CHART_FIGSIZE

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


def _empty_chart(output_path: Path, title: str, locale: str) -> None:
    from kubeoptix_core_ai.report.i18n import translate_report

    fig, ax = plt.subplots(figsize=EMPTY_CHART_FIGSIZE)
    ax.axis("off")
    ax.text(0.5, 0.5, translate_report("Sem dados para exibir", locale), ha="center", va="center", fontsize=12, color=CHART_MUTED_COLOR)
    ax.set_title(title, fontsize=12, fontweight="bold")
    fig.set_size_inches(8, 4.5)
    fig.tight_layout()
    save_figure(fig, output_path)
    plt.close(fig)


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

    fig, ax = plt.subplots(figsize=COMPOSITION_FIGSIZE)
    wedges, *_ = ax.pie(
        values,
        labels=None,
        colors=colors,
        startangle=90,
        wedgeprops={"width": 0.42, "edgecolor": "white", "linewidth": 1},
    )
    ax.legend(
        wedges,
        legend_labels,
        loc="center left",
        bbox_to_anchor=(1, 0.5),
        fontsize=9,
        frameon=False,
    )
    ax.text(0, 0, format_chart_value(total), ha="center", va="center", fontsize=14, fontweight="bold")
    ax.set_title(dataset.title, fontsize=12, fontweight="bold", pad=12)
    fig.set_size_inches(8, 4.5)
    fig.tight_layout()
    save_figure(fig, output_path)
    plt.close(fig)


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
    fig, ax = plt.subplots(figsize=(8, 4.5))
    fig.patch.set_facecolor(KUBEOPTIX_THEME["bg"])
    ax.set_facecolor(KUBEOPTIX_THEME["bg"])
    ax.pie(
        values if total else [1],
        colors=colors if total else [KUBEOPTIX_THEME["track_bg"]],
        startangle=90,
        wedgeprops={"width": 0.30, "edgecolor": KUBEOPTIX_THEME["bg"], "linewidth": 1},
    )
    ax.text(0, 0, format_locale_number(total, dataset.locale, decimals=0), ha="center", va="center",
            fontsize=23, fontweight="bold", color=KUBEOPTIX_THEME["text_primary"])
    handles = [
        Line2D([], [], linestyle="", marker="o", markersize=9, markerfacecolor=color, markeredgecolor=color)
        for color in colors
    ]
    legend = ax.legend(
        handles,
        [f"{label}  {format_locale_number(value, dataset.locale, decimals=0)}" for label, value in zip(labels, values, strict=True)],
        loc="center left", bbox_to_anchor=(1.03, 0.5), frameon=False, labelspacing=1.5,
    )
    for item, value in zip(legend.get_texts(), values, strict=True):
        item.set_fontweight("bold" if value > 0 else "normal")
        item.set_color(KUBEOPTIX_THEME["text_primary"])
    ax.set_title(dataset.title, loc="left", fontsize=13, fontweight="bold", color=KUBEOPTIX_THEME["text_primary"])
    fig.tight_layout()
    save_figure(fig, output_path)
    plt.close(fig)
