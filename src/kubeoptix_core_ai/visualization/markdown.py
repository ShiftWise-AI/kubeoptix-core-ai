"""Renderização de visualizações no relatório Markdown."""

from __future__ import annotations

import base64
import re
from pathlib import Path

from kubeoptix_core_ai.visualization.models import VisualizationSpec, VisualizationStatus
from kubeoptix_core_ai.visualization.png.export_config import (
    PROPOSED_NAMESPACE_VIZ_PREFIX,
    WIDE_DIAGRAM_VIZ_IDS,
)

_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)(?:\{[^}]*\})?")
_HTML_IMG_RE = re.compile(
    r'(<img\s[^>]*src=")([^"]+)("[^>]*>)',
    re.IGNORECASE,
)


class ImageReferenceCollector:
    """Collect PNG data URIs for Markdown reference definitions at EOF."""

    def __init__(self) -> None:
        self._images: dict[str, str] = {}

    def add(self, figure_id: str, alt: str, png: bytes) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", figure_id):
            raise ValueError(f"Invalid image reference identifier: {figure_id!r}")
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Image must be PNG data")
        if "\n" in alt or "\r" in alt:
            raise ValueError("Image alt text must be a single line")
        key = figure_id.lower()
        uri = "data:image/png;base64," + base64.standard_b64encode(png).decode("ascii")
        if key in self._images and self._images[key] != uri:
            raise ValueError(f"Image reference already used: {figure_id!r}")
        self._images[key] = uri
        escaped_alt = alt.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
        return f"![{escaped_alt}][{key}]"

    def append_to(self, content: str) -> str:
        if not self._images:
            return content
        for key in self._images:
            if re.search(rf"(?im)^ {{0,3}}\[{re.escape(key)}\]:", content):
                raise ValueError(f"Markdown reference already defined: {key!r}")
        definitions = "\n".join(f"[{key}]: {uri}" for key, uri in self._images.items())
        return f"{content.rstrip()}\n\n{definitions}\n"


def _normalize_image_path(image_relpath: str) -> str:
    path = image_relpath
    if not path.startswith(("./", "../", "http://", "https://", "data:")):
        path = f"./{path}"
    return path


def _markdown_image(title: str, image_relpath: str) -> str:
    alt = title.replace("[", "").replace("]", "")
    return f"![{alt}]({_normalize_image_path(image_relpath)})"


def _markdown_architecture_image(title: str, image_relpath: str) -> str:
    """Imagem em largura de página para diagramas paisagem sem inserir HTML bruto."""
    alt = title.replace("[", "").replace("]", "").replace('"', "")
    path = _normalize_image_path(image_relpath)
    return f"![{alt}]({path}){{ width=100% }}"


def embed_markdown_images(content: str, *, markdown_dir: Path | None) -> str:
    """Collect inline and local PNG images as reference definitions at EOF."""
    collector = ImageReferenceCollector()
    existing = {
        match.lower() for match in re.findall(r"(?m)^ {0,3}\[([^\]]+)\]:", content)
    }
    references: dict[str, str] = {}
    aliases = {
        "namespace_architecture": "fig-arch",
        "ns_requests_allocatable": "fig-capacity",
        "qos_distribution": "fig-qos",
        "findings_pareto": "fig-findings-pareto",
        "workload_scorecard": "fig-workload-scorecard",
        "workload_sizing": "fig-workload-sizing",
        "quota_saturation": "fig-quota-saturation",
        "network_exposure": "fig-network-exposure",
        "event_chain": "fig-event-chain",
        "ml_insights": "fig-ml-insights",
    }

    def replace(ref: str, alt: str) -> str | None:
        if ref.startswith("data:image/png;base64,"):
            png = base64.b64decode(ref.removeprefix("data:image/png;base64,"), validate=True)
            candidate = "fig-image"
        elif ref.startswith(("http://", "https://", "data:")) or markdown_dir is None:
            return None
        else:
            image_path = (markdown_dir / ref.removeprefix("./")).resolve()
            if not image_path.is_file():
                return None
            png = image_path.read_bytes()
            candidate = aliases.get(image_path.stem, "fig-" + re.sub(r"[^a-z0-9.-]+", "-", image_path.stem.lower()).strip("-"))
        if ref not in references:
            figure_id = candidate
            suffix = 2
            while figure_id in existing:
                figure_id = f"{candidate}-{suffix}"
                suffix += 1
            references[ref] = figure_id
            existing.add(figure_id)
        return collector.add(references[ref], alt, png)

    def replace_md(match: re.Match[str]) -> str:
        return replace(match.group(2).strip(), match.group(1)) or match.group(0)

    def replace_html(match: re.Match[str]) -> str:
        alt_match = re.search(r'\balt="([^"]*)"', match.group(0), re.IGNORECASE)
        alt = alt_match.group(1) if alt_match else ""
        return replace(match.group(2).strip(), alt) or match.group(0)

    def replace_reference(match: re.Match[str]) -> str:
        alt, figure_id = match.group(1), match.group(2)
        if markdown_dir is None:
            return match.group(0)
        stem = figure_id.removeprefix("fig-").replace("-", "_")
        candidates = list(markdown_dir.rglob(f"{stem}.png"))
        if not candidates:
            candidates = list(markdown_dir.rglob(f"{stem.replace('_', '-')}.png"))
        if not candidates:
            return match.group(0)
        return replace(candidates[0].resolve().as_uri(), alt) if candidates[0].resolve().as_uri().startswith("http") else replace(
            "./" + str(candidates[0].relative_to(markdown_dir)),
            alt,
        )

    parts = re.split(r"(```[^\n]*\n[\s\S]*?```|`[^`\n]*`)", content)
    for index in range(0, len(parts), 2):
        parts[index] = re.sub(
            r"!\[([^\]]*)\]\[([A-Za-z0-9][A-Za-z0-9._-]*)\]",
            replace_reference,
            parts[index],
        )
        parts[index] = _HTML_IMG_RE.sub(replace_html, _MD_IMAGE_RE.sub(replace_md, parts[index]))
    return collector.append_to("".join(parts))


def render_visualization_block(viz: VisualizationSpec) -> str:
    """Formata uma visualização como seção Markdown com imagem PNG."""
    lines = [f"### {viz.title}", "", f"*{viz.question}*", ""]

    if viz.interpretation:
        lines.append(viz.interpretation)
        lines.append("")

    if viz.status == VisualizationStatus.UNAVAILABLE:
        reason = viz.unavailable_reason or "Dados insuficientes."
        lines.append(f"_Visualização indisponível: {reason}_")
        lines.append("")
        return "\n".join(lines)

    if viz.image_relpath:
        if viz.yaml_sources:
            lines.append("**Manifests YAML utilizados:**")
            for source in viz.yaml_sources[:10]:
                lines.append(f"- `{source}`")
            if len(viz.yaml_sources) > 10:
                lines.append(f"- _… e mais {len(viz.yaml_sources) - 10} arquivo(s)_")
            lines.append("")
        if viz.id in WIDE_DIAGRAM_VIZ_IDS or viz.id.startswith(PROPOSED_NAMESPACE_VIZ_PREFIX):
            lines.extend([_markdown_architecture_image(viz.title, viz.image_relpath), ""])
        else:
            lines.extend([_markdown_image(viz.title, viz.image_relpath), ""])

    return "\n".join(lines)


def render_section_visualizations(visualizations: tuple[VisualizationSpec, ...]) -> str:
    if not visualizations:
        return ""
    blocks = [render_visualization_block(v) for v in visualizations]
    return "\n".join(blocks)
