"""Agrupamento de workloads por perfil de recursos (K-Means).

Problema resolvido: descobrir grupos naturais de workloads com perfis
semelhantes (ex.: frontends leves vs backends pesados) para orientar
comparações de right-sizing dentro do mesmo grupo.

K-Means (scikit-learn):
- inicialização determinística para manter resposta estável entre execuções;
- k escolhido automaticamente entre 2 e min(4, amostras, perfis distintos);
- sem depender de RNG aleatório para definir centroides iniciais.

Não substitui labels ou nomes de aplicação — apenas agrupa por números.
"""

from __future__ import annotations

import numpy as np
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

from kubeoptix_core_ai.ml.config import MLConfig
from kubeoptix_core_ai.ml.features import FeatureMatrix, impute_nan_with_column_median
from kubeoptix_core_ai.ml.findings_builder import MLFindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity


def _choose_k(workload_count: int, distinct_profile_count: int) -> int | None:
    if workload_count < 3 or distinct_profile_count < 2:
        return None
    return min(
        4,
        max(2, workload_count // 2),
        workload_count,
        distinct_profile_count,
    )


def _deterministic_kmeans_init(data: np.ndarray, n_clusters: int) -> np.ndarray:
    """Seleciona centroides iniciais fixos por ordenação determinística.

    O ``KMeans`` padrão usa ``k-means++`` e pode convergir para diferentes
    partições equivalentes para o mesmo conjunto de dados, dependendo do estado
    aleatório do processo. Para manter a análise estável, partimos de centroides
    distintos extraídos em posições espaçadas da ordenação canônica dos perfis.
    """
    distinct_profiles = np.unique(data, axis=0)
    if len(distinct_profiles) < n_clusters:
        raise ValueError("Dados insuficientes para inicializar KMeans determinístico")

    indices = np.linspace(0, len(distinct_profiles) - 1, n_clusters, dtype=int)
    return distinct_profiles[indices]


def analyze_clustering(
    features: FeatureMatrix,
    namespace: str,
    config: MLConfig,
    builder: MLFindingBuilder,
    *,
    total_workloads: int | None = None,
    excluded_batch: int = 0,
    excluded_without_profile: int = 0,
) -> None:
    n = features.workload_count
    namespace_total = total_workloads if total_workloads is not None else n
    if n < config.min_workloads_cluster:
        return

    imputed = impute_nan_with_column_median(features.matrix)
    scaler = StandardScaler()
    scaled = scaler.fit_transform(imputed)

    distinct_profile_count = len(np.unique(scaled, axis=0))
    k = _choose_k(n, distinct_profile_count)
    if k is None or k >= n:
        return

    model = KMeans(
        n_clusters=k,
        init=_deterministic_kmeans_init(scaled, k),
        n_init=1,
        random_state=config.random_seed,
        algorithm="lloyd",
    )
    labels = model.fit_predict(scaled)

    if len(np.unique(labels)) != k:
        return

    clusters: dict[int, list[str]] = {}
    for workload, label in zip(features.workload_names, labels, strict=True):
        clusters.setdefault(int(label), []).append(workload)

    # Rótulos do K-Means são arbitrários; ordenação canônica para reprodutibilidade.
    canonical_groups = [
        ", ".join(sorted(names))
        for _, names in sorted(clusters.items(), key=lambda item: min(item[1]))
    ]
    cluster_summary = "; ".join(f"[{group}]" for group in canonical_groups)
    role = features.role_at(0)
    filtered_types = []
    if excluded_batch:
        filtered_types.append(f"{excluded_batch} Job/CronJob")
    if excluded_without_profile:
        filtered_types.append(
            f"{excluded_without_profile} workload(s) sem requests/limits numéricos "
            "(inclui BestEffort)"
        )
    filtered_summary = (
        f" Excluídos: {', '.join(filtered_types)}."
        if filtered_types
        else ""
    )
    builder.add(
        category="MLCLUST",
        severity=Severity.INFO,
        confidence=Confidence.MEDIUM,
        namespace=namespace,
        evidence=(
            EvidenceItem(
                description="K-Means",
                value=f"k={k}, seed={config.random_seed}",
            ),
            EvidenceItem(
                description="Composição dos grupos",
                value=cluster_summary,
            ),
        ),
        analysis=(
            f"K-Means (k={k}) agrupou {n} workload(s) com perfil numérico "
            f"elegível de {namespace_total} workloads do namespace, no papel `{role}`: "
            f"{cluster_summary}.{filtered_summary}"
        ),
        impact=(
            "Facilita comparar right-sizing entre workloads do mesmo grupo "
            "em vez de tratar o namespace como homogêneo."
        ),
        recommendation=(
            "Revisar discrepâncias de recursos entre workloads dentro do "
            "mesmo grupo identificado."
        ),
    )

    # Workload isolado em cluster singleton (possível outlier de papel)
    for cid, names in clusters.items():
        if len(names) != 1:
            continue
        workload = names[0]
        builder.add(
            category="MLCLUST",
            severity=Severity.INFO,
            confidence=Confidence.LOW,
            namespace=namespace,
            workload=workload,
            evidence=(
                EvidenceItem(
                    description="Cluster singleton",
                    value=f"membros: {', '.join(sorted(names))}",
                ),
            ),
            analysis=(
                f"O workload `{workload}` forma um grupo isolado (singleton) "
                f"no clustering k={k} — perfil numérico distinto dos demais."
            ),
            recommendation=(
                "Confirmar se o workload exerce função única no namespace "
                "ou se há oportunidade de alinhar recursos a um grupo existente."
            ),
        )
