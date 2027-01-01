"""Shared SVG-to-PNG rendering for report visualizations."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from textwrap import wrap

import drawsvg
import resvg_py
from PIL import Image

# Every report PNG shares the same logical width and 1:1 export scale.
REPORT_WIDTH = 1400
REPORT_HEIGHT = 788
EMPTY_HEIGHT = 260
WHITE = "#FFFFFF"
OUTER_PADDING = 32


def ellipsize(text: str, max_chars: int) -> str:
    """Limit a dynamic label without letting it overflow its column."""
    value = str(text)
    if max_chars <= 0:
        return ""
    if len(value) <= max_chars:
        return value
    if max_chars == 1:
        return "…"
    return f"{value[: max_chars - 1]}…"


def wrap_text_lines(text: str, max_chars_per_line: int, max_lines: int = 4) -> list[str]:
    """Wrap dynamic card text and truncate excess lines deterministically."""
    if max_chars_per_line <= 0:
        return []
    lines = wrap(
        str(text).strip(),
        width=max_chars_per_line,
        break_long_words=True,
        break_on_hyphens=False,
    ) or [""]
    if len(lines) <= max_lines:
        return lines
    lines = lines[:max_lines]
    lines[-1] = ellipsize(lines[-1], max_chars_per_line)
    return lines


def centered_text_y(box_y: float, box_h: float, font_size: float) -> float:
    """Return the SVG baseline that visually centers text in a box."""
    return box_y + box_h / 2 + font_size * 0.35


def report_canvas(height: int = REPORT_HEIGHT) -> drawsvg.Drawing:
    drawing = drawsvg.Drawing(REPORT_WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, height, fill=WHITE))
    return drawing


def save_drawing(
    drawing: drawsvg.Drawing,
    output_path: Path,
    *,
    raster_width: int | None = None,
) -> None:
    """Save the inspection SVG and rasterize it at native or requested width."""
    svg_output = drawing.as_svg()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.with_suffix(".svg").write_text(
        svg_output,
        encoding="utf-8",
    )
    if raster_width is None:
        png = resvg_py.svg_to_bytes(
            svg_string=svg_output,
            background=WHITE,
            font_family="DejaVu Sans",
            monospace_family="DejaVu Sans Mono",
        )
    else:
        png = resvg_py.svg_to_bytes(
            svg_string=svg_output,
            width=raster_width,
            background=WHITE,
            font_family="DejaVu Sans",
            monospace_family="DejaVu Sans Mono",
        )
    with Image.open(BytesIO(png)) as rendered:
        rendered.convert("RGB").save(output_path)
