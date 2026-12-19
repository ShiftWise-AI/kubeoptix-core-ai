"""Parâmetros da camada de ML local."""

from __future__ import annotations

import os
import math
from dataclasses import dataclass

ENV_ML_ENABLED = "KUBEOPTIX_ML_ENABLED"
ENV_ML_SEED = "KUBEOPTIX_ML_SEED"
ENV_ML_MIN_SERIES_POINTS = "KUBEOPTIX_ML_MIN_SERIES_POINTS"
ENV_ML_FORECAST_HORIZON_STEPS = "KUBEOPTIX_ML_FORECAST_HORIZON_STEPS"
ENV_ML_SEASONAL_PERIOD = "KUBEOPTIX_ML_SEASONAL_PERIOD"
ENV_ML_DRIFT_THRESHOLD = "KUBEOPTIX_ML_DRIFT_THRESHOLD"


@dataclass(frozen=True)
class MLConfig:
    """Configuração reproduzível da análise estatística / ML local.

    Algoritmos estocásticos (K-Means, Isolation Forest) usam ``random_seed``.
    """

    enabled: bool = True
    random_seed: int = 42
    # z-score robusto (mediana/MAD): limiar típico 3.5; valores menores = mais sensível
    zscore_threshold: float = 3.5
    # IQR: multiplicador clássico de Tukey para limites inferior/superior
    iqr_multiplier: float = 1.5
    # Fração esperada de outliers no Isolation Forest (auto quando None)
    isolation_contamination: float | str = "auto"
    # Similaridade de cosseno mínima para reportar par de workloads
    similarity_threshold: float = 0.90
    # Mínimos de workloads para cada técnica (abaixo disso, técnica é omitida)
    min_workloads_stat: int = 3
    min_workloads_anom: int = 5
    min_workloads_cluster: int = 3
    min_workloads_similarity: int = 2
    min_fleet_namespaces: int = 2
    min_fleet_workloads: int = 8
    # Previsões só usam séries reais com amostras e timestamps válidos.
    min_series_points: int = 6
    forecast_horizon_steps: int = 3
    seasonal_period: int | None = None
    drift_threshold: float = 0.25

    @classmethod
    def from_env(cls) -> MLConfig:
        enabled_raw = os.environ.get(ENV_ML_ENABLED, "true").lower()
        enabled = enabled_raw in ("1", "true", "yes", "on")
        seed_raw = os.environ.get(ENV_ML_SEED, "42")
        seasonal_raw = os.environ.get(ENV_ML_SEASONAL_PERIOD)
        return cls(
            enabled=enabled,
            random_seed=int(seed_raw),
            min_series_points=int(
                os.environ.get(ENV_ML_MIN_SERIES_POINTS, "6")
            ),
            forecast_horizon_steps=int(
                os.environ.get(ENV_ML_FORECAST_HORIZON_STEPS, "3")
            ),
            seasonal_period=(
                int(seasonal_raw)
                if seasonal_raw not in (None, "", "none")
                else None
            ),
            drift_threshold=float(os.environ.get(ENV_ML_DRIFT_THRESHOLD, "0.25")),
        )

    def __post_init__(self) -> None:
        if self.min_series_points < 4:
            raise ValueError("min_series_points deve ser >= 4")
        if self.forecast_horizon_steps < 1:
            raise ValueError("forecast_horizon_steps deve ser >= 1")
        if self.seasonal_period is not None and self.seasonal_period < 2:
            raise ValueError("seasonal_period deve ser >= 2 ou None")
        if not math.isfinite(self.drift_threshold) or self.drift_threshold <= 0:
            raise ValueError("drift_threshold deve ser um valor finito positivo")
