"""Renderização unificada de diagramas para o relatório."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from kubeoptix_core_ai.visualization.manifest_sources.manifest_index import (
    ManifestIndex,
)
from kubeoptix_core_ai.visualization.models import FlowchartDataset
from kubeoptix_core_ai.visualization.png import PngRenderer
from kubeoptix_core_ai.visualization.png.export_config import (
    NAMESPACE_ARCHITECTURE_VIZ_ID,
)


@dataclass(frozen=True)
class DiagramRenderResult:
    image_relpath: str
    engine: str
    yaml_sources: tuple[str, ...] = ()


class DiagramRenderer:
    """Renderiza diagramas vetoriais e mantém as referências ao inventário."""

    def __init__(
        self,
        png: PngRenderer,
        *,
        manifest_index: ManifestIndex,
    ) -> None:
        self._png = png
        self._index = manifest_index

    def render_flowchart(
        self,
        viz_id: str,
        manifests: tuple[Path, ...],
        dataset: FlowchartDataset,
    ) -> DiagramRenderResult:
        yaml_sources = self._index.relative_sources(manifests) if manifests else ()
        return DiagramRenderResult(
            image_relpath=self._png.render_flowchart(viz_id, dataset),
            engine="drawsvg",
            yaml_sources=yaml_sources,
        )

    def render_report_architecture(
        self, manifests: tuple[Path, ...], dataset: FlowchartDataset, locale: str,
        *, viz_id: str = NAMESPACE_ARCHITECTURE_VIZ_ID,
    ) -> DiagramRenderResult:
        return DiagramRenderResult(
            image_relpath=self._png.render_report_architecture(dataset, locale, viz_id=viz_id),
            engine="drawsvg",
            yaml_sources=self._index.relative_sources(manifests) if manifests else (),
        )
