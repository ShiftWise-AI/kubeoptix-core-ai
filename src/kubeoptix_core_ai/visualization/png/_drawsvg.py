"""Shared SVG-to-PNG rendering for report visualizations."""

from __future__ import annotations

from pathlib import Path

import drawsvg
import resvg_py
from PIL import Image
from io import BytesIO


REPORT_WIDTH = 1600
REPORT_HEIGHT = 900
WHITE = "#FFFFFF"


def save_drawing(drawing: drawsvg.Drawing, output_path: Path) -> None:
    """Render a drawsvg drawing to a white, 16:9 PNG."""
    drawing.set_pixel_scale(1)
    svg_output = drawing.as_svg()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.with_suffix(".svg").write_text(
        svg_output,
        encoding="utf-8",
    )
    png = resvg_py.svg_to_bytes(
        svg_string=svg_output,
        background=WHITE,
        width=REPORT_WIDTH,
        height=REPORT_HEIGHT,
        font_family="DejaVu Sans",
        monospace_family="DejaVu Sans Mono",
    )
    with Image.open(BytesIO(png)) as rendered:
        rendered = rendered.convert("RGB")
        width, height = rendered.size
        corner = rendered.getpixel((0, 0))
        if corner != (255, 255, 255):
            pixels = rendered.load()
            for y in range(height):
                for x in range(width):
                    if pixels[x, y] == corner:
                        pixels[x, y] = (255, 255, 255)
        for x in (0, width - 1):
            for y in (0, height - 1):
                rendered.putpixel((x, y), (255, 255, 255))
        png = BytesIO()
        rendered.save(png, format="PNG")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(png.getvalue())
