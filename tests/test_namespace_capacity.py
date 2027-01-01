from __future__ import annotations

from pathlib import Path
from textwrap import dedent

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.quota import analyze_quota
from kubeoptix_core_ai.analysis.secrets import analyze_secrets
from kubeoptix_core_ai.analysis.storage import analyze_storage
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.inventory import DependencyEdge, DependencyStatus
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.storage import (
    PersistentVolumeClaimSpec,
    PersistentVolumeSpec,
    VolumeAttachmentSpec,
    VolumeSpec,
)
from kubeoptix_core_ai.models.workload import (
    NamespaceWorkloadBundle,
    PodPlacement,
    Workload,
)
from kubeoptix_core_ai.parsers.pvc import parse_volume_attachment
from kubeoptix_core_ai.parsers.quota import parse_limit_range, parse_resource_quota
from kubeoptix_core_ai.parsers.secret import parse_external_secret


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(content), encoding="utf-8")
    return path


def test_resource_quota_uses_status_effective_hard_for_saturation(
    tmp_path: Path,
) -> None:
    quota = parse_resource_quota(
        _write(
            tmp_path / "quota.yaml",
            """
            apiVersion: v1
            kind: ResourceQuota
            metadata:
              name: namespace-budget
              namespace: demo
            spec:
              hard:
                requests.storage: 10Gi
                pods: "20"
            status:
              hard:
                requests.storage: 12Gi
                pods: "20"
              used:
                requests.storage: 11400Mi
                pods: "8"
            """,
        )
    )
    builder = FindingBuilder()

    analyze_quota(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(),
                resource_quotas=(quota,),
            ),
            nodes=(),
        ),
        builder,
    )

    storage = next(
        finding
        for finding in builder.findings
        if any("requests.storage" in evidence.value for evidence in finding.evidence)
    )
    assert quota.hard["requests.storage"] == "12Gi"
    assert quota.declared_hard["requests.storage"] == "10Gi"
    assert storage.severity is Severity.MEDIUM
    assert "used=11400Mi, hard=12Gi" in storage.evidence[0].value
    assert "92.8%" in storage.evidence[0].value


def test_limit_range_preserves_admission_defaults_separately_from_usage(
    tmp_path: Path,
) -> None:
    limit_range = parse_limit_range(
        _write(
            tmp_path / "limits.yaml",
            """
            apiVersion: v1
            kind: LimitRange
            metadata:
              name: defaults
              namespace: demo
            spec:
              limits:
              - type: Container
                default:
                  cpu: 500m
                  memory: 512Mi
                defaultRequest:
                  cpu: 100m
                  memory: 128Mi
              """,
        )
    )
    builder = FindingBuilder()

    analyze_quota(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(),
                limit_ranges=(limit_range,),
            ),
            nodes=(),
        ),
        builder,
    )

    finding = builder.findings[0]
    assert limit_range.limits[0].default["cpu"] == "500m"
    assert "default=" in finding.evidence[0].value
    assert "não equivalem a uso" in (finding.limitation or "")


def test_unmatched_secret_dependency_converts_field_refs_to_evidence(tmp_path: Path) -> None:
    source = DataSourceRef(
        file_path=str(tmp_path / "deployment.yaml"),
        resource_kind="Deployment",
        resource_name="api",
        namespace="demo",
    )
    edge = DependencyEdge(
        source_kind="Deployment",
        source_name="api",
        target_kind="Secret",
        target_name="missing-token",
        relation="envFrom",
        status=DependencyStatus.UNMATCHED,
        namespace="demo",
        evidence=(
            FieldRef(
                file_path=str(tmp_path / "deployment.yaml"),
                field_path="spec.template.spec.containers[0].envFrom",
                raw_value="Secret/missing-token",
            ),
        ),
        sources=(source,),
    )
    builder = FindingBuilder()

    analyze_secrets(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(),
                dependencies=(edge,),
            ),
            nodes=(),
        ),
        builder,
    )

    finding = next(
        finding for finding in builder.findings if finding.category == "SECRET"
    )
    assert len(finding.evidence) == 1
    assert finding.evidence[0].field_path == (
        "spec.template.spec.containers[0].envFrom"
    )
    assert finding.evidence[0].value == "Secret/missing-token"
    assert finding.evidence[0].file_path == str(tmp_path / "deployment.yaml")
    assert finding.affected_resources == ("Deployment/api", "Secret/missing-token")
    assert finding.sources == (source,)


def test_external_secret_never_persists_status_message_and_reports_sync_state(
    tmp_path: Path,
) -> None:
    external = parse_external_secret(
        _write(
            tmp_path / "external.yaml",
            """
            apiVersion: external-secrets.io/v1beta1
            kind: ExternalSecret
            metadata:
              name: database
              namespace: demo
            spec:
              refreshInterval: 1h
              secretStoreRef:
                kind: ClusterSecretStore
                name: vault
              target:
                name: database-secret
            status:
              conditions:
              - type: Ready
                status: "False"
                reason: SecretSyncedError
                message: provider returned super-secret-value
            """,
        )
    )
    builder = FindingBuilder()

    analyze_secrets(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(),
                external_secrets=(external,),
            ),
            nodes=(),
        ),
        builder,
    )

    assert external.ready is False
    assert "super-secret-value" not in external.model_dump_json()
    assert builder.findings[0].severity is Severity.HIGH
    assert "SecretSyncedError" in builder.findings[0].analysis


def test_loader_discovers_namespace_resources_without_secret_values(
    tmp_path: Path,
) -> None:
    namespace = tmp_path / "demo"
    resources = namespace / "resources"
    _write(
        resources / "resourcequotas" / "budget.yaml",
        """
        apiVersion: v1
        kind: ResourceQuota
        metadata:
          name: budget
          namespace: demo
        status:
          hard:
            secrets: "10"
          used:
            secrets: "2"
        """,
    )
    _write(
        resources / "limitranges" / "defaults.yaml",
        """
        apiVersion: v1
        kind: LimitRange
        metadata:
          name: defaults
          namespace: demo
        spec:
          limits:
          - type: Container
            default:
              cpu: 500m
        """,
    )
    _write(
        resources / "externalsecrets.external-secrets.io" / "database.yaml",
        """
        apiVersion: external-secrets.io/v1beta1
        kind: ExternalSecret
        metadata:
          name: database
          namespace: demo
        spec:
          target:
            name: database-secret
        """,
    )
    _write(
        resources / "secrets" / "database-secret.yaml",
        """
        apiVersion: v1
        kind: Secret
        metadata:
          name: database-secret
          namespace: demo
        data:
          password: c3VwZXItc2VjcmV0LXZhbHVl
        """,
    )
    _write(
        resources / "volumeattachments.storage.k8s.io" / "attach.yaml",
        """
        apiVersion: storage.k8s.io/v1
        kind: VolumeAttachment
        metadata:
          name: attach
        spec:
          attacher: csi.example.com
          nodeName: worker-1
          source:
            persistentVolumeName: pv-data
        status:
          attached: true
        """,
    )

    bundle = WorkloadLoader(AnalyzerConfig(workloads_base=tmp_path)).load_namespace(
        "demo"
    )

    assert bundle.resource_quotas[0].name == "budget"
    assert bundle.limit_ranges[0].name == "defaults"
    assert bundle.external_secrets[0].target_secret == "database-secret"
    assert bundle.volume_attachments[0].node_name == "worker-1"
    serialized = bundle.model_dump_json()
    assert "c3VwZXItc2VjcmV0LXZhbHVl" not in serialized
    assert "super-secret-value" not in serialized


def test_volume_attachment_parser_preserves_csi_attachment_state(
    tmp_path: Path,
) -> None:
    attachment = parse_volume_attachment(
        _write(
            tmp_path / "attachment.yaml",
            """
            apiVersion: storage.k8s.io/v1
            kind: VolumeAttachment
            metadata:
              name: csi-abc
            spec:
              attacher: csi.example.com
              nodeName: worker-1
              source:
                persistentVolumeName: pv-data
            status:
              attached: false
              attachError:
                message: failed to attach
            """,
        )
    )

    assert attachment.attacher == "csi.example.com"
    assert attachment.persistent_volume_name == "pv-data"
    assert attachment.attached is False
    assert attachment.attach_error == "failed to attach"


def test_storage_detects_rwo_topology_and_attachment_mismatch() -> None:
    pvc_source = DataSourceRef(
        file_path="/tmp/pvc.yaml",
        resource_kind="PersistentVolumeClaim",
        resource_name="data",
        namespace="demo",
    )
    pv_source = DataSourceRef(
        file_path="/tmp/pv.yaml",
        resource_kind="PersistentVolume",
        resource_name="pv-data",
    )
    attachment_source = DataSourceRef(
        file_path="/tmp/attachment.yaml",
        resource_kind="VolumeAttachment",
        resource_name="attach-data",
    )
    workload_source = DataSourceRef(
        file_path="/tmp/deployment.yaml",
        resource_kind="Deployment",
        resource_name="api",
        namespace="demo",
    )
    pvc = PersistentVolumeClaimSpec(
        name="data",
        namespace="demo",
        phase="Bound",
        volume_name="pv-data",
        access_modes=("ReadWriteOnce",),
        source=pvc_source,
    )
    pv = PersistentVolumeSpec(
        name="pv-data",
        phase="Bound",
        access_modes=("ReadWriteOnce",),
        claim_name="data",
        claim_namespace="demo",
        csi_driver="csi.example.com",
        topology=({"topology.kubernetes.io/zone": "zone-a"},),
        source=pv_source,
    )
    attachment = VolumeAttachmentSpec(
        name="attach-data",
        attacher="csi.example.com",
        node_name="worker-a",
        persistent_volume_name="pv-data",
        attached=True,
        source=attachment_source,
    )
    workload = Workload(
        namespace="demo",
        name="api",
        app_group="api",
        kind="Deployment",
        volumes=(
            VolumeSpec(
                name="data",
                volume_type="persistentVolumeClaim",
                claim_name="data",
                source=FieldRef(
                    file_path=workload_source.file_path,
                    field_path="spec.template.spec.volumes[0]",
                ),
            ),
        ),
        placements=(
            PodPlacement(
                pod_name="api-1",
                workload_name="api",
                namespace="demo",
                node_name="worker-b",
                source=DataSourceRef(
                    file_path="/tmp/pod.yaml",
                    resource_kind="Pod",
                    resource_name="api-1",
                    namespace="demo",
                ),
            ),
        ),
        source=workload_source,
    )
    nodes = (
        WorkNode(
            name="worker-a",
            labels={"topology.kubernetes.io/zone": "zone-a"},
            source=DataSourceRef(
                file_path="/tmp/worker-a.yaml",
                resource_kind="Node",
                resource_name="worker-a",
            ),
        ),
        WorkNode(
            name="worker-b",
            labels={"topology.kubernetes.io/zone": "zone-b"},
            source=DataSourceRef(
                file_path="/tmp/worker-b.yaml",
                resource_kind="Node",
                resource_name="worker-b",
            ),
        ),
    )
    builder = FindingBuilder()

    analyze_storage(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(workload,),
                pvcs=(pvc,),
                persistent_volumes=(pv,),
                volume_attachments=(attachment,),
            ),
            nodes=nodes,
        ),
        builder,
    )

    assert any(
        "RWO" in finding.analysis and finding.severity is Severity.HIGH
        for finding in builder.findings
    )
    assert any(
        "não corresponde" in finding.analysis and "worker-b" in finding.evidence[0].value
        for finding in builder.findings
    )
    assert any("PVC `data` está correlacionado" in finding.analysis for finding in builder.findings)
