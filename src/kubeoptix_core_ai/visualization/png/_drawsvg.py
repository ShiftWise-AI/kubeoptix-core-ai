"""Shared SVG-to-PNG rendering for report visualizations."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import drawsvg
import resvg_py
from PIL import Image

REPORT_WIDTH = 1600
REPORT_HEIGHT = 900
WHITE = "#FFFFFF"


def report_canvas(height: int = REPORT_HEIGHT) -> drawsvg.Drawing:
    drawing = drawsvg.Drawing(REPORT_WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, height, fill=WHITE))
    return drawing


def save_drawing(drawing: drawsvg.Drawing, output_path: Path) -> None:
    """Save the inspection SVG and rasterize it at its native dimensions."""
    svg_output = drawing.as_svg()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.with_suffix(".svg").write_text(
        svg_output,
        encoding="utf-8",
    )
    png = resvg_py.svg_to_bytes(
        svg_string=svg_output,
        background=WHITE,
        font_family="DejaVu Sans",
        monospace_family="DejaVu Sans Mono",
    )
    with Image.open(BytesIO(png)) as rendered:
        rendered.convert("RGB").save(output_path)
