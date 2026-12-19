"""Testes do contrato MetricSeries."""

from __future__ import annotations

import pytest

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.parsers.metric_series import parse_metric_series


def test_parse_storage_metric_series_normalizes_samples(tmp_path) -> None:
    path = tmp_path / "database-storage.json"
    path.write_text(
        """
{
  "kind": "MetricSeries",
  "metadata": {"name": "database-storage", "namespace": "data-prd"},
  "spec": {
    "resource": "storage",
    "target": {"kind": "PersistentVolumeClaim", "name": "database"},
    "samples": [
      {"timestamp": "2026-01-01T00:00:00Z", "value": "1Gi"},
      {"timestamp": "2026-01-01T00:05:00Z", "value": "2Gi"}
    ]
  }
}
""".strip(),
        encoding="utf-8",
    )

    series = parse_metric_series(path)

    assert series.target_kind == "pvc"
    assert series.target_name == "database"
    assert [sample.value for sample in series.samples] == [
        float(1024**3),
        float(2 * 1024**3),
    ]


def test_parse_metric_series_rejects_timestamp_without_timezone(tmp_path) -> None:
    path = tmp_path / "cpu-series.yaml"
    path.write_text(
        """
kind: MetricSeries
metadata:
  name: api-cpu
  namespace: app
spec:
  resource: cpu
  target:
    kind: Deployment
    name: api
  samples:
    - timestamp: "2026-01-01T00:00:00"
      value: 100m
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ParseError, match="timestamp ou valor inválido"):
        parse_metric_series(path)
