"""Renderização de datasets em imagens PNG via drawsvg."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from kubeoptix_core_ai.visualization.models import (
    ChartDataset,
    CompositionDataset,
    FlowchartDataset,
)
from kubeoptix_core_ai.visualization.png.assets import safe_asset_filename
from kubeoptix_core_ai.visualization.png.composition import render_composition_png, render_qos_png
from kubeoptix_core_ai.visualization.png.export_config import (
    NAMESPACE_ARCHITECTURE_VIZ_ID,
)
from kubeoptix_core_ai.visualization.png.flowchart import render_flowchart_png
from kubeoptix_core_ai.visualization.png.numeric import render_capacity_png, render_numeric_png

if TYPE_CHECKING:
    from kubeoptix_core_ai.report.pipeline import AssessmentBundle


class PngRenderer:
    """Grava visualizações como PNG e retorna caminhos relativos para o Markdown."""

    def __init__(self, assets_dir: Path, *, path_prefix: str = "") -> None:
        self._assets_dir = assets_dir
        self._path_prefix = path_prefix.strip("/")
        self._assets_dir.mkdir(parents=True, exist_ok=True)

    def _relative_path(self, viz_id: str) -> str:
        filename = safe_asset_filename(viz_id)
        if self._path_prefix:
            return f"{self._path_prefix}/{filename}"
        return filename

    def _output_path(self, viz_id: str) -> Path:
        return self._assets_dir / safe_asset_filename(viz_id)

    def render_numeric(self, viz_id: str, dataset: ChartDataset) -> str:
        render = render_capacity_png if viz_id == "ns_requests_allocatable" else render_numeric_png
        render(dataset, self._output_path(viz_id))
        return self._relative_path(viz_id)

    def render_composition(self, viz_id: str, dataset: CompositionDataset) -> str:
        render = render_qos_png if viz_id.startswith("qos_distribution") else render_composition_png
        render(dataset, self._output_path(viz_id))
        return self._relative_path(viz_id)

    def render_flowchart(self, viz_id: str, dataset: FlowchartDataset) -> str:
        render_flowchart_png(dataset, self._output_path(viz_id))
        return self._relative_path(viz_id)

    def render_report_architecture(
        self, dataset: FlowchartDataset, locale: str, *, viz_id: str = NAMESPACE_ARCHITECTURE_VIZ_ID,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.architecture import (
            render_architecture_png,
        )

        render_architecture_png(dataset, self._output_path(viz_id), locale)
        return self._relative_path(viz_id)

    def render_findings_pareto(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_findings_pareto_png

        viz_id = "findings_pareto"
        render_findings_pareto_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)

    def render_workload_scorecard(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_workload_scorecard_png

        viz_id = "workload_scorecard"
        render_workload_scorecard_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)

    def render_workload_sizing(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_workload_sizing_png

        viz_id = "workload_sizing"
        render_workload_sizing_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)

    def render_quota_saturation(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_quota_saturation_png

        viz_id = "quota_saturation"
        render_quota_saturation_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)

    def render_network_exposure(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_network_exposure_png

        viz_id = "network_exposure"
        render_network_exposure_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)

    def render_event_chain(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_event_chain_png

        viz_id = "event_chain"
        render_event_chain_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)

    def render_ml_insights(
        self, locale: str = "pt-BR", *, bundle: AssessmentBundle | None = None,
    ) -> str:
        from kubeoptix_core_ai.visualization.png.report_charts import render_ml_insights_png

        viz_id = "ml_insights"
        render_ml_insights_png(bundle, self._output_path(viz_id), locale=locale)
        return self._relative_path(viz_id)
