from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    CollectionState,
    Confidence,
    EvidenceProvenance,
    TemporalScope,
)


def test_collection_metadata_preserves_state_window_and_provenance() -> None:
    metadata = CollectionMetadata(
        domain="PodMetrics",
        state=CollectionState.PARTIAL,
        collected_at="2026-12-18T10:00:00-03:00",
        collection_start="2026-12-18T09:55:00-03:00",
        collection_end="2026-12-18T10:00:00-03:00",
        timezone="America/Sao_Paulo",
        temporal_scope=TemporalScope.WINDOW,
        provenance=(
            EvidenceProvenance(
                source_file="resources/pods.metrics.k8s.io/metrics.yaml",
                field_path="items[0].containers[0].usage.cpu",
                resource_kind="PodMetrics",
                resource_name="api-0",
                namespace="sample",
            ),
        ),
        freshness_seconds=30,
        completeness=0.75,
        rule_version="resource-analysis/v2",
        confidence=Confidence.MEDIUM,
        limitation="Amostra parcial.",
    )

    serialized = metadata.model_dump(mode="json")
    assert serialized["state"] == "partial"
    assert serialized["temporal_scope"] == "window"
    assert serialized["collected_at"] == "2026-12-18T10:00:00-03:00"
    assert serialized["provenance"][0]["field_path"].endswith("usage.cpu")
    assert "raw_value" not in serialized["provenance"][0]


@pytest.mark.parametrize(
    "state",
    [
        "collected",
        "configured",
        "not_configured",
        "absent_in_manifest",
        "not_collected",
        "not_authorized",
        "not_available",
        "not_found",
        "partial",
        "empty",
        "failed",
        "expired",
        "out_of_scope",
        "not_applicable",
    ],
)
def test_collection_metadata_accepts_explicit_absence_states(state: str) -> None:
    metadata = CollectionMetadata(domain="security", state=state)

    assert metadata.state.value == state


def test_collection_timestamps_require_timezone() -> None:
    with pytest.raises(ValidationError, match="must include a timezone"):
        CollectionMetadata(
            domain="PodMetrics",
            collected_at=datetime(2026, 12, 18, 10, 0),
        )


def test_collection_window_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="must not precede"):
        CollectionMetadata(
            domain="PodMetrics",
            collection_start="2026-12-18T10:00:00Z",
            collection_end="2026-12-18T09:00:00Z",
        )
