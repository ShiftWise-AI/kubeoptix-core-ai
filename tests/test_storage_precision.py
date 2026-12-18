from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.storage import analyze_storage
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec, VolumeSpec
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle, Workload
from kubeoptix_core_ai.parsers.pvc import (
    parse_persistent_volume,
    parse_pvc,
    parse_storage_backup,
    parse_storage_class,
    parse_volume_snapshot,
)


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

