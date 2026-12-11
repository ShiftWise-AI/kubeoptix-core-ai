"""Configuração compartilhada do matplotlib (backend headless)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.png.export_config import REPORT_IMAGE_DPI, LayoutProfile

DEFAULT_FIGURE_DPI = REPORT_IMAGE_DPI
DEFAULT_PAD_INCHES = 0.02


def save_figure(
    fig,
    output_path: Path,
    *,
    dpi: int = DEFAULT_FIGURE_DPI,
    profile: LayoutProfile = "chart",
) -> None:
    """Exporta PNG branco de 1600 × 900 pixels."""
    fig.set_size_inches(8, 4.5, forward=True)
    fig.savefig(
        output_path,
        dpi=dpi,
        facecolor=KUBEOPTIX_THEME["bg"],
        edgecolor="none",
    )
