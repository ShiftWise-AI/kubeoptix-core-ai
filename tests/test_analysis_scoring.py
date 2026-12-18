"""Testes de scoring e estrutura de findings."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import (
    Confidence,
    EvidenceItem,
    Finding,
    Severity,
)


def test_finding_ids_sequential_per_category() -> None:
    builder = FindingBuilder()
    f1 = builder.add(
        category="CPU",
        severity=Severity.HIGH,
        confidence=Confidence.HIGH,
        namespace="test-ns",
        analysis="teste 1",
        evidence=(EvidenceItem(description="ev1"),),
    )
    f2 = builder.add(
        category="CPU",
        severity=Severity.LOW,
        confidence=Confidence.MEDIUM,
        namespace="test-ns",
        analysis="teste 2",
        evidence=(EvidenceItem(description="ev2"),),
    )
    f3 = builder.add(
        category="MEM",
        severity=Severity.MEDIUM,
        confidence=Confidence.HIGH,
        namespace="test-ns",
        analysis="teste 3",
        evidence=(EvidenceItem(description="ev3"),),
    )

    assert f1.id == "RES-CPU-001"
    assert f2.id == "RES-CPU-002"
    assert f3.id == "RES-MEM-001"
    assert len(builder.findings) == 3


def test_finding_requires_evidence_or_source() -> None:
    with pytest.raises(ValidationError, match="findings require at least one evidence"):
        Finding(
            id="RES-CPU-001",
            category="CPU",
            severity=Severity.INFO,
            confidence=Confidence.HIGH,
            namespace="test-ns",
            analysis="Sem evidência.",
        )


def test_evidence_description_cannot_be_empty() -> None:
    with pytest.raises(ValidationError, match="evidence description must not be empty"):
        EvidenceItem(description="  ")


def test_finding_evidence_status_uses_confidence_conservatively() -> None:
    finding = Finding(
        id="RES-CPU-001",
        category="CPU",
        severity=Severity.INFO,
        confidence=Confidence.MEDIUM,
        namespace="test-ns",
        analysis="Evidência parcial.",
        evidence=(EvidenceItem(description="observação"),),
    )

    assert finding.evidence_status.value == "probable"
