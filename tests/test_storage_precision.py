from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.storage import analyze_storage
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.quota import ResourceQuotaSpec
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec, VolumeSpec
from kubeoptix_core_ai.models.workload import (
    NamespaceWorkloadBundle,
    PodPlacement,
    Workload,
)
from kubeoptix_core_ai.parsers.pvc import (
    parse_persistent_volume,
    parse_pvc,
    parse_storage_backup,
    parse_storage_class,
    parse_volume_snapshot,
)
from kubeoptix_core_ai.parsers.workload_controller import parse_workload_controller
from kubeoptix_core_ai.report.markdown import _storage_table


def _source(name: str, kind: str = "PersistentVolumeClaim") -> DataSourceRef:
    return DataSourceRef(file_path=f"/tmp/{name}.yaml", resource_kind=kind, resource_name=name)


def test_parses_bound_pvc_effective_capacity(tmp_path: Path) -> None:
    path = tmp_path / "data.yaml"
    path.write_text(
        """apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: data
  namespace: example
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: fast
  volumeMode: Filesystem
  volumeName: pv-data
  resources:
    requests:
      storage: 10Gi
status:
  phase: Bound
  capacity:
    storage: 20Gi
""",
        encoding="utf-8",
    )

    pvc = parse_pvc(path)

    assert pvc.phase == "Bound"
    assert pvc.volume_name == "pv-data"
    assert pvc.storage_request
    assert pvc.capacity
    assert pvc.storage_request.raw == "10Gi"
    assert pvc.capacity.raw == "20Gi"


def test_parses_pv_storageclass_snapshot_and_backup(tmp_path: Path) -> None:
    pv_path = tmp_path / "pv.yaml"
    pv_path.write_text(
        """apiVersion: v1
kind: PersistentVolume
metadata:
  name: pv-data
spec:
  capacity:
    storage: 20Gi
  accessModes: [ReadWriteOnce]
  storageClassName: fast
  persistentVolumeReclaimPolicy: Retain
  claimRef:
    namespace: example
    name: data
  csi:
    driver: csi.example.com
    volumeHandle: handle-1
  nodeAffinity:
    required:
      nodeSelectorTerms:
        - matchExpressions:
            - key: topology.kubernetes.io/zone
              operator: In
              values: [zone-a]
status:
  phase: Bound
""",
        encoding="utf-8",
    )
    sc_path = tmp_path / "fast.yaml"
    sc_path.write_text(
        """apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: fast
  annotations:
    storageclass.kubernetes.io/is-default-class: "true"
provisioner: csi.example.com
reclaimPolicy: Retain
volumeBindingMode: WaitForFirstConsumer
allowVolumeExpansion: true
allowedTopologies:
  - matchLabelExpressions:
      - key: topology.kubernetes.io/zone
        values: [zone-a, zone-b]
""",
        encoding="utf-8",
    )
    snapshot_path = tmp_path / "data-snapshot.yaml"
    snapshot_path.write_text(
        """apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshot
metadata:
  name: data-snapshot
  namespace: example
spec:
  source:
    persistentVolumeClaimName: data
  volumeSnapshotClassName: csi-snapclass
status:
  boundVolumeSnapshotContentName: snapcontent-1
  readyToUse: true
  creationTime: "2026-12-18T10:00:00Z"
""",
        encoding="utf-8",
    )
    backup_path = tmp_path / "nightly.yaml"
    backup_path.write_text(
        """apiVersion: velero.io/v1
kind: Backup
metadata:
  name: nightly
  namespace: velero
spec:
  includedNamespaces: [example]
status:
  phase: Completed
  completionTimestamp: "2026-12-18T11:00:00Z"
""",
        encoding="utf-8",
    )

    pv = parse_persistent_volume(pv_path)
    storage_class = parse_storage_class(sc_path)
    snapshot = parse_volume_snapshot(snapshot_path)
    backup = parse_storage_backup(backup_path)

    assert pv.csi_driver == "csi.example.com"
    assert pv.topology == ({"topology.kubernetes.io/zone": "zone-a"},)
    assert storage_class.is_default is True
    assert storage_class.allow_volume_expansion is True
    assert snapshot.source_pvc == "data"
    assert snapshot.ready_to_use is True
    assert backup.included_namespaces == ("example",)


def test_absent_pv_does_not_make_bound_pvc_nonexistent() -> None:
    pvc_source = _source("data")
    pvc = PersistentVolumeClaimSpec(
        name="data",
        namespace="example",
        phase="Bound",
        volume_name="pv-data",
        access_modes=("ReadWriteOnce",),
        source=pvc_source,
    )
    workload_source = DataSourceRef(
        file_path="/tmp/deployment.yaml",
        resource_kind="Deployment",
        resource_name="api",
    )
    volume = VolumeSpec(
        name="data",
        volume_type="persistentVolumeClaim",
        claim_name="data",
        source=FieldRef(
            file_path=workload_source.file_path,
            field_path="spec.template.spec.volumes[0]",
        ),
    )
    workload = Workload(
        kind="Deployment",
        name="api",
        app_group="api",
        namespace="example",
        volumes=(volume,),
        source=workload_source,
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="example",
            workloads=(workload,),
            pvcs=(pvc,),
        ),
        nodes=(),
    )
    builder = FindingBuilder()

    analyze_storage(ctx, builder)

    assert not any("PVC referenciado não encontrado" in item.analysis for item in builder.findings)
    assert any("não invalida o PVC" in (item.limitation or "") for item in builder.findings)


def test_storage_table_combines_pvcs_templates_quota_and_failed_mounts() -> None:
    workload_source = _source("api", "StatefulSet")
    workload = Workload(
        namespace="example",
        name="api",
        app_group="api",
        kind="StatefulSet",
        volumes=(
            VolumeSpec(
                name="data",
                volume_type="persistentVolumeClaim",
                claim_name="assessment-data",
                source=FieldRef(
                    file_path=workload_source.file_path,
                    field_path="spec.template.spec.volumes[0]",
                ),
            ),
        ),
        volume_claim_templates=("harvester-app-data",),
        placements=(
            PodPlacement(
                pod_name="api-0",
                workload_name="api",
                namespace="example",
                source=_source("api-0", "Pod"),
            ),
        ),
        source=workload_source,
    )
    event = EventSpec(
        name="api-mount-failed",
        namespace="example",
        event_type="Warning",
        reason="FailedMount",
        message='Mount failed: persistentvolumeclaim "pvc-558ec3c1-abc" is not bound',
        involved_kind="Pod",
        involved_name="api-0",
        source=_source("api-mount-failed", "Event"),
    )
    quota = ResourceQuotaSpec(
        name="storage-budget",
        namespace="example",
        hard={"persistentvolumeclaims": "10"},
        used={"persistentvolumeclaims": "4"},
        source=_source("storage-budget", "ResourceQuota"),
    )
    existing_pvc = PersistentVolumeClaimSpec(
        name="collected-data",
        namespace="example",
        phase="Bound",
        storage_class="fast",
        source=_source("collected-data"),
    )
    generated_pvc = PersistentVolumeClaimSpec(
        name="harvester-app-data-api-0",
        namespace="example",
        phase="Bound",
        source=_source("harvester-app-data-api-0"),
    )
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(
            namespace="example",
            workloads=(workload,),
            pvcs=(existing_pvc, generated_pvc),
            resource_quotas=(quota,),
            events=(event,),
        ),
        nodes=(),
    )

    table = _storage_table(ctx)

    for expected in (
        "collected-data",
        "assessment-data",
        "harvester-app-data",
        "harvester-app-data-api-0",
        "pvc-558ec3c1-abc",
        "ResourceQuota/storage-budget",
        "4 / 10",
        "Warning FailedMount",
        "`api`",
    ):
        assert expected in table
    generated_claim_row = next(
        line for line in table.splitlines() if "`harvester-app-data-api-0`" in line
    )
    assert "`api`" in generated_claim_row


def test_storage_table_reports_no_data_only_when_all_signals_are_absent() -> None:
    ctx = AnalysisContext(
        bundle=NamespaceWorkloadBundle(namespace="example", workloads=()),
        nodes=(),
    )
    assert _storage_table(ctx) == "_Nenhum dado disponível._"


def test_statefulset_parser_keeps_volume_claim_template_names(tmp_path: Path) -> None:
    path = tmp_path / "statefulset.yaml"
    path.write_text(
        """apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: database
  namespace: example
spec:
  selector:
    matchLabels:
      app: database
  serviceName: database
  template:
    metadata:
      labels:
        app: database
    spec:
      containers:
      - name: database
        image: database:1
  volumeClaimTemplates:
  - metadata:
      name: data
    spec:
      accessModes: [ReadWriteOnce]
""",
        encoding="utf-8",
    )

    workload = parse_workload_controller(path)

    assert workload.volume_claim_templates == ("data",)

