from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline


FIXTURES = Path(__file__).parent / "fixtures"
NAMESPACE = "example-ns-prd"

CONSUMED_NAMESPACE_PATHS = (
    "apps/<app>/deployments/*.yaml",
    "resources/{deployments.apps,statefulsets.apps,daemonsets.apps,*.batch}/",
    "resources/pods/*.yaml",
    "resources/pods.metrics.k8s.io/*.yaml",
    "resources/{workloads,services,routes,configmaps,quotas,policies}/",
    "resources/certificates/**/*.txt",
    "resources/quantum-metadata/run-*/evidence.json",
    "worknodes/*.yaml",
    "_collection-metadata/run-*/manifest.json",
)

REDUNDANT_PATHS = (
    "_cluster/{rbac,security-context,network-isolation}/run-*",
    "resources/{log-sampling,capacity,storage,autoscaling,network-isolation,"
    "security-context}/run-*",
    "resources/events.events.k8s.io/",
    "apps/*/{workloads,services,configmaps,routes}/ duplicatas de resources/",
    "resources/packagemanifests.packages.operators.coreos.com/",
    "resources/{controllerrevisions,ingresses,buildconfigs,builds,imagestreams,"
    "imagestreamtags,imagetags,roles,rolebindings}/",
)


def _write_manifest(root: Path, run_id: str, *, latest: bool = False) -> Path:
    manifest = {
        "schema_version": 1,
        "collected_at": "2026-12-18T11:59:00Z",
        "collection_start": "2026-12-18T11:00:00Z",
        "collection_end": "2026-12-18T11:59:00Z",
        "timezone": "UTC",
        "freshness": {
            "observed_at": "2026-12-18T11:59:00Z",
            "expires_at": "2026-12-21T11:59:00Z",
        },
        "collection_status": "incomplete",
        "scope": {
            "namespaces": [NAMESPACE],
            "expected_artifacts": [],
        },
        "sources": [
            {"namespace": NAMESPACE, "resource": "pods", "status": "collected"},
            {
                "namespace": NAMESPACE,
                "resource": "pods.metrics.k8s.io",
                "status": "not_available",
            },
        ],
    }
    path = root / "_collection-metadata" / f"run-{run_id}" / "manifest.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    timestamp = 2_000_000_000 if latest else 1_000_000_000
    os.utime(path, ns=(timestamp, timestamp))
    return path


def _build_reference(root: Path) -> Path:
    assessment = root / "assessment"
    namespace = assessment / NAMESPACE

    deployment = namespace / "resources" / "deployments.apps"
    deployment.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        deployment / "backend-acesso-app.yaml",
    )

    app_deployment = namespace / "apps" / "backend-acesso-app" / "deployments"
    app_deployment.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app_deployment / "backend-acesso-app.yaml",
    )

    pods = namespace / "resources" / "pods"
    pods.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods / "pod.yaml")

    metrics = namespace / "resources" / "pods.metrics.k8s.io"
    metrics.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "pod_metrics_backend_acesso_app.yaml",
        metrics / "m.yaml",
    )

    nodes = assessment / "worknodes"
    nodes.mkdir(parents=True)
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")

    unconsumed = namespace / "resources" / "ingresses.networking.k8s.io"
    unconsumed.mkdir(parents=True)
    (unconsumed / "ignored.yaml").write_text(
        "apiVersion: networking.k8s.io/v1\nkind: Ingress\n",
        encoding="utf-8",
    )

    for subdir in ("log-sampling", "capacity", "storage"):
        target = namespace / "resources" / subdir / "run-1"
        target.mkdir(parents=True)
        (target / "ignored.json").write_text("{}", encoding="utf-8")

    events = namespace / "resources" / "events.events.k8s.io"
    events.mkdir(parents=True)
    (events / "ignored.yaml").write_text(
        "apiVersion: events.k8s.io/v1\nkind: Event\n",
        encoding="utf-8",
    )

    cluster_rbac = assessment / "_cluster" / "rbac" / "run-1"
    cluster_rbac.mkdir(parents=True)
    (cluster_rbac / "inventory.json").write_text("{}", encoding="utf-8")

    package_manifests = (
        namespace / "resources" / "packagemanifests.packages.operators.coreos.com"
    )
    package_manifests.mkdir(parents=True)
    (package_manifests / "unused.yaml").write_text(
        "apiVersion: packages.operators.coreos.com/v1\n"
        "kind: PackageManifest\n",
        encoding="utf-8",
    )

    _write_manifest(assessment, "older")
    _write_manifest(assessment, "latest", latest=True)
    return assessment


def _copy_reduced(reference: Path, destination: Path) -> Path:
    shutil.copytree(reference, destination)
    root = destination
    namespace = root / NAMESPACE

    shutil.rmtree(root / "_cluster")

    for subdir in (
        "log-sampling",
        "capacity",
        "storage",
        "autoscaling",
        "network-isolation",
        "security-context",
    ):
        shutil.rmtree(namespace / "resources" / subdir, ignore_errors=True)

    shutil.rmtree(
        namespace / "resources" / "events.events.k8s.io",
        ignore_errors=True,
    )
    shutil.rmtree(
        namespace / "apps" / "backend-acesso-app" / "deployments",
        ignore_errors=True,
    )
    shutil.rmtree(
        namespace / "resources" / "packagemanifests.packages.operators.coreos.com",
        ignore_errors=True,
    )

    for subdir in (
        "controllerrevisions.apps",
        "ingresses.networking.k8s.io",
        "buildconfigs.build.openshift.io",
        "builds.build.openshift.io",
        "imagestreams.image.openshift.io",
        "imagestreamtags.image.openshift.io",
        "imagetags.image.openshift.io",
        "roles.authorization.openshift.io",
        "rolebindings.authorization.openshift.io",
    ):
        shutil.rmtree(namespace / "resources" / subdir, ignore_errors=True)

    shutil.rmtree(root / "_collection-metadata" / "run-older")
    return root


def _relative_source(value: str, roots: tuple[Path, ...]) -> str:
    path = Path(value)
    for root in roots:
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return value


def _canonical_sources(sources, root: Path) -> list[dict]:
    preferred: dict[tuple[str, str, str | None], dict] = {}
    for item in sources:
        file_path = (
            _relative_source(item.file_path, (root,))
            if item.file_path
            else None
        )
        key = (item.resource_kind, item.resource_name, item.namespace)
        row = {
            "file_path": file_path,
            "resource_kind": item.resource_kind,
            "resource_name": item.resource_name,
            "namespace": item.namespace,
        }
        current = preferred.get(key)
        if current is None:
            preferred[key] = row
        elif file_path and "/resources/" in file_path:
            preferred[key] = row

    return sorted(
        preferred.values(),
        key=lambda row: (
            row["resource_kind"],
            row["resource_name"],
            row["namespace"] or "",
        ),
    )


def _canonical_bundle(root: Path) -> dict:
    bundle = AssessmentPipeline(AnalyzerConfig.from_metadata_dir(root)).run(
        NAMESPACE,
        enable_ml=False,
    )
    finding_rows = []
    for finding in sorted(
        bundle.analysis.findings,
        key=lambda item: (
            item.id,
            item.category,
            item.workload or "",
            item.analysis,
        ),
    ):
        finding_rows.append(
            {
                "id": finding.id,
                "category": finding.category,
                "severity": finding.severity.value,
                "confidence": finding.confidence.value,
                "namespace": finding.namespace,
                "workload": finding.workload,
                "container": finding.container,
                "analysis": finding.analysis,
                "limitation": finding.limitation,
                "evidence": [
                    {
                        "description": item.description,
                        "field_path": item.field_path,
                        "value": item.value,
                        "file_path": (
                            _relative_source(item.file_path, (root,))
                            if item.file_path
                            else None
                        ),
                        "container": item.container,
                    }
                    for item in finding.evidence
                ],
                "sources": _canonical_sources(finding.sources, root),
            }
        )

    metadata_rows = []
    for item in bundle.context.bundle.collection_metadata:
        metadata_rows.append(
            {
                "domain": item.domain,
                "state": item.state.value,
                "temporal_scope": item.temporal_scope.value,
                "completeness": item.completeness,
                "limitation": item.limitation,
                "provenance": [
                    {
                        "source_file": _relative_source(
                            str(root / provenance.source_file),
                            (root,),
                        )
                        if provenance.source_file
                        else None,
                        "field_path": provenance.field_path,
                        "resource_kind": provenance.resource_kind,
                        "resource_name": provenance.resource_name,
                        "namespace": provenance.namespace,
                    }
                    for provenance in item.provenance
                ],
            }
        )

    return {
        "workloads_analyzed": bundle.analysis.workloads_analyzed,
        "worknodes_considered": bundle.analysis.worknodes_considered,
        "findings": finding_rows,
        "limitations": bundle.analysis.limitations,
        "collection_metadata": metadata_rows,
    }


def test_reduced_havaster_collection_preserves_reference(tmp_path: Path) -> None:
    reference = _build_reference(tmp_path / "reference")
    reduced = _copy_reduced(
        reference,
        tmp_path / "reduced" / "assessment",
    )

    reference_snapshot = _canonical_bundle(reference)
    reduced_snapshot = _canonical_bundle(reduced)

    assert reference_snapshot == reduced_snapshot
    assert CONSUMED_NAMESPACE_PATHS
    assert REDUNDANT_PATHS


def test_reduced_collection_keeps_pod_metrics_unavailable_explicit(
    tmp_path: Path,
) -> None:
    reference = _build_reference(tmp_path / "reference")
    reduced = _copy_reduced(
        reference,
        tmp_path / "reduced" / "assessment",
    )

    snapshot = _canonical_bundle(reduced)
    metrics = next(
        item
        for item in snapshot["collection_metadata"]
        if item["domain"] == "pods.metrics.k8s.io"
    )

    assert metrics["state"] == "not_available"
    assert any(
        provenance["source_file"].endswith(
            "_collection-metadata/run-latest/manifest.json"
        )
        for provenance in metrics["provenance"]
    )


def test_removing_consumed_deployment_changes_reference(tmp_path: Path) -> None:
    reference = _build_reference(tmp_path / "reference")
    reduced = _copy_reduced(
        reference,
        tmp_path / "reduced" / "assessment",
    )
    shutil.rmtree(reduced / NAMESPACE / "resources" / "deployments.apps")

    before = _canonical_bundle(reference)
    after = _canonical_bundle(reduced)

    assert after["workloads_analyzed"] == 0
    assert after != before
