"""Orquestração da camada estatística / ML local."""

from __future__ import annotations

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.ml.anomalies import analyze_anomalies
from kubeoptix_core_ai.ml.clustering import analyze_clustering
from kubeoptix_core_ai.ml.comparison import analyze_comparison
from kubeoptix_core_ai.ml.config import MLConfig
from kubeoptix_core_ai.ml.features import (
    FeatureMatrix,
    build_feature_matrix,
    has_numeric_resource_profile,
    is_clustering_eligible,
    split_by_role,
)
from kubeoptix_core_ai.ml.findings_builder import MLFindingBuilder
from kubeoptix_core_ai.ml.fleet import (
    FleetBaseline,
    analyze_fleet,
    fleet_is_usable,
    fleet_role_is_usable,
)
from kubeoptix_core_ai.ml.forecast import analyze_forecasts
from kubeoptix_core_ai.ml.similarity import analyze_similarity
from kubeoptix_core_ai.ml.statistics import analyze_statistics
from kubeoptix_core_ai.models.finding import Finding


class MLEngine:
    """Executa análise estatística e ML local após a camada determinística.

    Ordem de execução (prioridade da metodologia):
    1. Estatística (z-score, IQR)
    2. Comparação multivariada
    3. Anomalias (Isolation Forest)
    4. Clustering (K-Means)
    5. Similaridade (cosseno)

    Embeddings textuais não são utilizados: features estruturadas são
    suficientes para os objetivos de right-sizing e comparação operacional.
    """

    def __init__(self, config: MLConfig | None = None) -> None:
        self._config = config or MLConfig.from_env()

    @property
    def config(self) -> MLConfig:
        return self._config

    def analyze(
        self,
        ctx: AnalysisContext,
        fleet: FleetBaseline | None = None,
    ) -> tuple[tuple[Finding, ...], tuple[str, ...]]:
        """Retorna (findings, limitações adicionais da camada ML)."""
        limitations: list[str] = []
        builder = MLFindingBuilder()

        workloads = ctx.workloads
        features = build_feature_matrix(workloads) if workloads else None
        limitations.extend(analyze_forecasts(ctx, self._config, builder))

        if not ctx.has_runtime_metrics:
            limitations.append(
                "Features de usage/request derivadas de PodMetrics ausentes; "
                "imputação por mediana da coluna ou exclusão implícita."
            )

        current_roles = (
            {features.role_at(index) for index in range(features.workload_count)}
            if features is not None
            else set()
        )
        use_fleet = fleet_is_usable(
            fleet, ctx.namespace, self._config
        ) and any(
            fleet_role_is_usable(
                fleet,
                ctx.namespace,
                role,
                self._config,
            )
            for role in current_roles
        )
        if use_fleet and fleet is not None and features is not None:
            analyze_fleet(features, ctx.namespace, fleet, self._config, builder)
            limitations.append(
                f"Baseline de frota: {fleet.workload_count} "
                f"{'workload' if fleet.workload_count == 1 else 'workloads'} em "
                f"{fleet.namespace_count} {'namespace' if fleet.namespace_count == 1 else 'namespaces'} do dump "
                f"(percentis e Isolation Forest excluem `{ctx.namespace}`)."
            )
        elif fleet is not None and not use_fleet:
            limitations.append(
                "Baseline de frota omitida: namespaces/workloads insuficientes "
                "fora do namespace analisado."
            )

        if len(workloads) < 2:
            limitations.append(
                "Menos de 2 workloads no namespace: similaridade e clustering "
                "intra-namespace omitidos."
            )
            if not builder.findings:
                return builder.findings, tuple(limitations)
        elif features is not None:
            role_groups = split_by_role(features)
            eligible_names = {
                workload.name
                for workload in workloads
                if is_clustering_eligible(workload)
            }
            excluded_batch = sum(
                workload.kind in {"Job", "CronJob"} for workload in workloads
            )
            excluded_without_profile = sum(
                workload.kind not in {"Job", "CronJob"}
                and not has_numeric_resource_profile(workload)
                for workload in workloads
            )
            for role_features in role_groups:
                role = role_features.role_at(0)
                analyze_statistics(
                    role_features, ctx.namespace, self._config, builder
                )
                analyze_comparison(
                    role_features, ctx.namespace, self._config, builder
                )
                if not fleet_role_is_usable(
                    fleet, ctx.namespace, role, self._config
                ):
                    analyze_anomalies(
                        role_features, ctx.namespace, self._config, builder
                    )
                cluster_indices = [
                    index
                    for index, name in enumerate(role_features.workload_names)
                    if name in eligible_names
                ]
                if cluster_indices:
                    cluster_features = FeatureMatrix(
                        workload_names=tuple(
                            role_features.workload_names[index]
                            for index in cluster_indices
                        ),
                        matrix=role_features.matrix[cluster_indices],
                        feature_names=role_features.feature_names,
                        workload_roles=tuple(
                            role_features.role_at(index) for index in cluster_indices
                        ),
                    )
                    analyze_clustering(
                        cluster_features,
                        ctx.namespace,
                        self._config,
                        builder,
                        total_workloads=len(workloads),
                        excluded_batch=excluded_batch,
                        excluded_without_profile=excluded_without_profile,
                    )
                analyze_similarity(
                    role_features, ctx.namespace, self._config, builder
                )

        if not builder.findings:
            limitations.append(
                "Nenhum sinal estatístico / ML acima dos limiares configurados."
            )

        return builder.findings, tuple(limitations)
