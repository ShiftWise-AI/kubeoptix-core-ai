"""Testes de Events e upgrade de Operators (OLM)."""

from __future__ import annotations

from pathlib import Path

import pytest

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.events import analyze_events
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.inventory import analyze_inventory
from kubeoptix_core_ai.models.inventory import EventSpec, OperatorCSVSpec
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle, PodPlacement, Workload
from kubeoptix_core_ai.parsers.csv import (
    catalog_keys_for_packagemanifest,
    operator_upgrade_status,
    packagemanifest_lookup_stems,
    parse_clusterserviceversion,
    parse_packagemanifest,
)
from kubeoptix_core_ai.parsers.event import parse_event
from kubeoptix_core_ai.report.i18n import translate_report

_SRC = DataSourceRef(file_path="/tmp/e.yaml", resource_kind="Event", resource_name="e")


def test_parse_event_warning(tmp_path: Path) -> None:
    path = tmp_path / "database.yaml"
    path.write_text(
        """apiVersion: v1
kind: Event
count: 12
involvedObject:
  kind: HorizontalPodAutoscaler
  name: database
  namespace: ns-test
message: 'failed to get cpu utilization: missing request for cpu'
metadata:
  name: database.abc
  namespace: ns-test
reason: FailedGetResourceMetric
type: Warning
""",
        encoding="utf-8",
    )
    event = parse_event(path)
    assert event.reason == "FailedGetResourceMetric"
    assert event.event_type == "Warning"
    assert event.count == 12
    assert event.involved_kind == "HorizontalPodAutoscaler"
    assert event.involved_name == "database"


def test_analyze_events_aggregates_warnings() -> None:
    events = (
        EventSpec(
            name="e1",
            namespace="ns-test",
            event_type="Warning",
            reason="Unhealthy",
            message="Readiness probe failed",
            count=25,
            involved_kind="Pod",
            involved_name="app-1",
            source=_SRC,
        ),
        EventSpec(
            name="e2",
            namespace="ns-test",
            event_type="Warning",
            reason="Unhealthy",
            message="Readiness probe failed",
            count=2,
            involved_kind="Pod",
            involved_name="app-1",
            source=_SRC,
        ),
        EventSpec(
            name="ok",
            namespace="ns-test",
            event_type="Normal",
            reason="Started",
            involved_kind="Pod",
            involved_name="app-1",
            source=_SRC,
        ),
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(namespace="ns-test", workloads=(), events=events),
        nodes=(),
    )
    builder = FindingBuilder()
    analyze_events(ctx, builder)
    findings = builder.findings
    assert len(findings) == 1
    assert findings[0].category == "EVENT"
    assert "Unhealthy" in findings[0].analysis
    assert "27" in findings[0].evidence[0].value


@pytest.mark.parametrize(
    ("locale", "singular", "plural"),
    [
        ("pt-BR", "1 Evento Warning", "2 Eventos Warning"),
        ("en-US", "1 Warning event for", "2 Warning events for"),
        ("es-ES", "1 evento Warning para", "2 eventos Warning para"),
        ("it-IT", "1 evento Warning per", "2 eventi Warning per"),
    ],
)
def test_analyze_events_uses_locale_appropriate_warning_plural(
    locale: str, singular: str, plural: str,
) -> None:
    source_events = tuple(
        EventSpec(
            name=f"e{index}",
            namespace="ns-test",
            event_type="Warning",
            reason="Unhealthy",
            message="Readiness probe failed",
            count=1,
            involved_kind="Pod",
            involved_name="app-1",
            source=_SRC,
        )
        for index in range(2)
    )

    for events, expected in ((source_events[:1], singular), (source_events, plural)):
        builder = FindingBuilder()
        analyze_events(
            AnalysisContext(
                bundle=NamespaceWorkloadBundle(
                    namespace="ns-test", workloads=(), events=events,
                ),
                nodes=(),
            ),
            builder,
        )
        assert expected in translate_report(builder.findings[0].analysis, locale)
        assert "event(s)" not in translate_report(builder.findings[0].analysis, locale)


@pytest.mark.parametrize(
    ("pod_name", "workload_name", "use_inventory"),
    [
        ("kubeoptix-configurations-0", "kubeoptix-configurations", False),
        ("kubeoptix-core-ai-10", "kubeoptix-core-ai", False),
        ("kubeoptix-core-ai-2-0", "kubeoptix-core-ai-2", False),
        ("kubeoptix-harvester-0", "kubeoptix-harvester", True),
        ("backend-acesso-app-7dd76c8686-g7z2n", "backend-acesso-app", False),
        ("standalone-pod-with-hyphens", "standalone-pod-with-hyphens", False),
        ("batch-reports-export-4-55r2h", "batch-reports-export", False),
    ],
)
def test_warning_resolves_pod_workload(
    pod_name: str, workload_name: str, use_inventory: bool,
) -> None:
    expected = "canonical-controller" if use_inventory else workload_name
    kind = "Job" if workload_name == "batch-reports-export" else "StatefulSet"
    workload = Workload(
        namespace="ns-test", name=expected, app_group=expected, kind=kind,
        source=_SRC,
        placements=(
            PodPlacement(pod_name=pod_name, namespace="ns-test", source=_SRC),
        ) if use_inventory else (),
    )
    event = EventSpec(
        name="e", namespace="ns-test", event_type="Warning", reason="Unhealthy",
        involved_kind="Pod", involved_name=pod_name, source=_SRC,
    )
    builder = FindingBuilder()
    analyze_events(AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="ns-test", workloads=(workload,) if use_inventory or kind == "Job" else (),
            events=(event,),
        ),
        nodes=(),
    ), builder)

    assert builder.findings[0].workload == expected


def test_parse_events_v1_series_and_temporal_window(tmp_path: Path) -> None:
    path = tmp_path / "events-v1.yaml"
    path.write_text(
        """apiVersion: events.k8s.io/v1
kind: Event
metadata:
  name: api.failed
  namespace: ns-test
eventTime: "2026-12-18T10:00:00Z"
type: Warning
reason: FailedScheduling
note: "0/3 nodes are available"
regarding:
  kind: Pod
  name: api-abc
series:
  count: 3
  firstObservedTime: "2026-12-18T10:00:00Z"
  lastObservedTime: "2026-12-18T10:02:00Z"
""",
        encoding="utf-8",
    )

    event = parse_event(path)

    assert event.involved_kind == "Pod"
    assert event.involved_name == "api-abc"
    assert event.count == 3
    assert event.temporal_window_valid is True
    assert "Snapshot" in event.limitation


def test_invalid_event_window_is_reported_without_high_confidence() -> None:
    event = EventSpec(
        name="e-invalid",
        namespace="ns-test",
        event_type="Warning",
        reason="FailedScheduling",
        message="no nodes available",
        involved_kind="Pod",
        involved_name="api-abc",
        first_timestamp="2026-12-18T11:00:00Z",
        last_timestamp="2026-12-18T10:00:00Z",
        temporal_window_valid=False,
        limitation="Snapshot de Events; lastTimestamp antecede firstTimestamp.",
        source=_SRC,
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(namespace="ns-test", workloads=(), events=(event,)),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_events(ctx, builder)

    assert builder.findings[0].confidence.value == "LOW"
    assert "lastTimestamp" in (builder.findings[0].limitation or "")


def test_kiali_packagemanifest_stems() -> None:
    stems = packagemanifest_lookup_stems({"kiali-operator", "cluster-logging"})
    assert "kiali-ossm" in stems
    assert "kiali-operator" in stems
    assert "cluster-logging" in stems
    keys = catalog_keys_for_packagemanifest("kiali-ossm", "kiali-operator.v2.27.2")
    assert "kiali-ossm" in keys
    assert "kiali-operator" in keys


def test_kiali_csv_maps_to_kiali_ossm_catalog(tmp_path: Path) -> None:
    csv_path = tmp_path / "kiali-operator.v2.22.2.yaml"
    csv_path.write_text(
        """apiVersion: operators.coreos.com/v1alpha1
kind: ClusterServiceVersion
metadata:
  name: kiali-operator.v2.22.2
spec:
  displayName: Kiali Operator
  version: 2.22.2
status:
  phase: Succeeded
  reason: Copied
""",
        encoding="utf-8",
    )
    pm_path = tmp_path / "kiali-ossm.yaml"
    pm_path.write_text(
        """apiVersion: packages.operators.coreos.com/v1
kind: PackageManifest
metadata:
  name: kiali-ossm
status:
  defaultChannel: stable
  channels:
  - name: stable
    currentCSV: kiali-operator.v2.27.2
""",
        encoding="utf-8",
    )
    op = parse_clusterserviceversion(csv_path)
    pkg, channel, current = parse_packagemanifest(pm_path)
    assert op.package_name == "kiali-operator"
    assert pkg == "kiali-ossm"
    assert current == "kiali-operator.v2.27.2"
    keys = catalog_keys_for_packagemanifest(pkg, current)
    assert op.package_name in keys
    assert current != op.name


def test_operator_upgrade_finding_per_csv() -> None:
    op = OperatorCSVSpec(
        name="devworkspace-operator.v0.37.0",
        display_name="DevWorkspace Operator",
        version="0.37.0",
        phase="Succeeded",
        reason="Copied",
        package_name="devworkspace-operator",
        default_channel="fast",
        channel_current_csv="devworkspace-operator.v0.42.0",
        upgrade_status="UpgradeAvailable",
        source=DataSourceRef(
            file_path="/tmp/csv.yaml",
            resource_kind="ClusterServiceVersion",
            resource_name="devworkspace-operator.v0.37.0",
        ),
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="ns-test",
            workloads=(),
            operators=(op,),
        ),
        nodes=(),
    )
    builder = FindingBuilder()
    analyze_inventory(ctx, builder)
    oper = [f for f in builder.findings if f.category == "OPER"]
    assert len(oper) == 1
    assert oper[0].severity.value == "MEDIUM"
    assert "Copied" in oper[0].analysis
    assert any("0.42.0" in item.value for item in oper[0].evidence)


@pytest.mark.parametrize(
    ("installed", "catalog", "expected"),
    [
        ("cert-manager.v0.12.2", "cert-manager.v0.12.0", "AtLatestKnown"),
        ("cert-manager.v0.12.0", "cert-manager.v0.12.2", "UpgradeAvailable"),
        ("operator.v1.2.0-rc.1", "operator.v1.2.0", "UpgradeAvailable"),
        ("operator.v1.2.0+build.2", "operator.v1.2.0+build.1", "AtLatestKnown"),
        ("operator.v1.2.0-rc.2", "operator.v1.2.0-rc.10", "UpgradeAvailable"),
    ],
)
def test_operator_upgrade_status_uses_semver_precedence(
    installed: str,
    catalog: str,
    expected: str,
) -> None:
    assert operator_upgrade_status(installed, None, catalog) == expected


def test_operator_upgrade_status_prefers_installed_csv_version() -> None:
    assert operator_upgrade_status(
        "cert-manager.v0.12.2",
        "0.12.2",
        "cert-manager.v0.12.0",
    ) == "AtLatestKnown"


def test_newer_installed_operator_does_not_emit_upgrade_finding() -> None:
    op = OperatorCSVSpec(
        name="cert-manager.v0.12.2",
        version="0.12.2",
        package_name="cert-manager",
        default_channel="stable",
        channel_current_csv="cert-manager.v0.12.0",
        upgrade_status=operator_upgrade_status(
            "cert-manager.v0.12.2",
            "0.12.2",
            "cert-manager.v0.12.0",
        ),
        source=DataSourceRef(
            file_path="/tmp/cert-manager.yaml",
            resource_kind="ClusterServiceVersion",
            resource_name="cert-manager.v0.12.2",
        ),
    )
    builder = FindingBuilder()

    analyze_inventory(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="cert-manager",
                workloads=(),
                operators=(op,),
            ),
            nodes=(),
        ),
        builder,
    )

    assert not any(finding.category == "OPER" for finding in builder.findings)
