"""Testes do parser genérico de workloads e correlação."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from textwrap import dedent

import pytest

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.parsers.pdb import parse_pdb
from kubeoptix_core_ai.parsers.pod import parse_pod
from kubeoptix_core_ai.parsers.workload_controller import parse_workload_controller

from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"

CRONJOB_YAML = """apiVersion: batch/v1
kind: CronJob
metadata:
  name: nightly-backup
  namespace: example-ns-prd
spec:
  schedule: "0 2 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: backup
            image: backup:latest
            resources:
              requests:
                cpu: 50m
                memory: 64Mi
          restartPolicy: OnFailure
"""

PDB_YAML = """apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: backend-pdb
  namespace: example-ns-prd
spec:
  minAvailable: 1
  selector:
    matchLabels:
      app: backend-acesso-app
"""

STATEFULSET_YAML = """apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: redis-cluster
  namespace: example-ns-prd
spec:
  replicas: 3
  selector:
    matchLabels:
      app: redis-cluster
  serviceName: redis-cluster
  template:
    metadata:
      labels:
        app: redis-cluster
    spec:
      containers:
      - name: redis
        image: redis:7
        resources:
          requests:
            cpu: 100m
            memory: 128Mi
          limits:
            cpu: 200m
            memory: 256Mi
status:
  readyReplicas: 3
  replicas: 3
"""


@pytest.fixture
def multi_workload_tree(tmp_path: Path) -> Path:
    """Namespace com Deployment, StatefulSet e CronJob."""
    ns_root = tmp_path / EXAMPLE_NAMESPACE
    app = ns_root / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )

    stateful_app = ns_root / "apps" / "redis"
    (stateful_app / "statefulsets").mkdir(parents=True)
    (stateful_app / "statefulsets" / "redis-cluster.yaml").write_text(
        STATEFULSET_YAML, encoding="utf-8"
    )

    cron_app = ns_root / "apps" / "backup"
    (cron_app / "cronjobs").mkdir(parents=True)
    (cron_app / "cronjobs" / "nightly-backup.yaml").write_text(
        CRONJOB_YAML, encoding="utf-8"
    )

    pdb_dir = ns_root / "resources" / "poddisruptionbudgets.policy"
    pdb_dir.mkdir(parents=True)
    (pdb_dir / "backend-pdb.yaml").write_text(PDB_YAML, encoding="utf-8")

    pods_dir = ns_root / "resources" / "pods"
    pods_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods_dir / "pod.yaml")

    return tmp_path


def test_parse_statefulset() -> None:
    path = FIXTURES / "statefulset_redis.yaml"
    workload = parse_workload_controller(path, app_group="redis")
    assert workload.kind == "StatefulSet"
    assert workload.name == "redis-cluster"
    assert workload.replicas_desired == 3
    assert workload.replicas_ready == 3
    assert workload.containers[0].cpu_request is not None


def test_loader_correlates_statefulset_pod_without_owner_reference(tmp_path: Path) -> None:
    root = tmp_path / EXAMPLE_NAMESPACE / "resources"
    name = "kubeoptix-core-ai"
    (root / "statefulsets.apps").mkdir(parents=True)
    (root / "statefulsets.apps" / f"{name}.yaml").write_text(
        STATEFULSET_YAML.replace("redis-cluster", name), encoding="utf-8",
    )
    (root / "pods").mkdir()
    (root / "pods" / f"{name}-0.yaml").write_text(
        f"apiVersion: v1\nkind: Pod\nmetadata:\n  name: {name}-0\n"
        f"  namespace: {EXAMPLE_NAMESPACE}\n",
        encoding="utf-8",
    )

    bundle = WorkloadLoader(AnalyzerConfig(workloads_base=tmp_path)).load_namespace(
        EXAMPLE_NAMESPACE,
    )

    workload, = bundle.workloads
    assert workload.name == name
    assert [pod.pod_name for pod in workload.placements] == [f"{name}-0"]


def test_parser_preserves_probe_thresholds_and_pod_ready_state(
    tmp_path: Path,
) -> None:
    deployment_path = tmp_path / "deployment.yaml"
    deployment_path.write_text(
        dedent(
            """\
            apiVersion: apps/v1
            kind: Deployment
            metadata:
              name: api
            spec:
              replicas: 1
              template:
                spec:
                  containers:
                  - name: api
                    image: api:latest
                    readinessProbe:
                      httpGet:
                        path: /readyz
                        port: 8080
                      initialDelaySeconds: 5
                      periodSeconds: 10
                      timeoutSeconds: 2
                      failureThreshold: 4
                      successThreshold: 1
            """
        ),
        encoding="utf-8",
    )
    pod_path = tmp_path / "pod.yaml"
    pod_path.write_text(
        dedent(
            """\
            apiVersion: v1
            kind: Pod
            metadata:
              name: api-abc-xyz
              ownerReferences:
              - apiVersion: apps/v1
                kind: ReplicaSet
                name: api-abc
                controller: true
            spec:
              containers:
              - name: api
                image: api:latest
            status:
              phase: Running
              conditions:
              - type: Ready
                status: "False"
              containerStatuses:
              - name: api
                state:
                  waiting:
                    reason: CrashLoopBackOff
                restartCount: 3
            """
        ),
        encoding="utf-8",
    )

    workload = parse_workload_controller(deployment_path)
    probe = workload.containers[0].readiness_probe
    placement = parse_pod(pod_path)

    assert probe is not None
    assert probe.path == "/readyz"
    assert probe.port == 8080
    assert probe.initial_delay_seconds == 5
    assert probe.period_seconds == 10
    assert probe.timeout_seconds == 2
    assert probe.success_threshold == 1
    assert probe.failure_threshold == 4
    assert placement.phase == "Running"
    assert placement.ready is False
    assert placement.container_statuses[0].restart_count == 3


def test_parse_cronjob() -> None:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(CRONJOB_YAML)
        path = Path(f.name)

    workload = parse_workload_controller(path, app_group="backup")
    assert workload.kind == "CronJob"
    assert workload.schedule == "0 2 * * *"
    assert len(workload.containers) == 1


def test_loader_discovers_multiple_workload_kinds(multi_workload_tree: Path) -> None:
    config = AnalyzerConfig(workloads_base=multi_workload_tree)
    bundle = WorkloadLoader(config).load_namespace(EXAMPLE_NAMESPACE)

    kinds = {w.kind for w in bundle.workloads}
    assert "Deployment" in kinds
    assert "StatefulSet" in kinds
    assert "CronJob" in kinds
    assert "ReplicaSet" not in kinds
    assert bundle.workload_count == 3

    deployment = next(w for w in bundle.workloads if w.kind == "Deployment")
    assert deployment.pdb is not None
    assert deployment.pdb.name == "backend-pdb"
    assert len(deployment.placements) == 1

    statefulset = next(w for w in bundle.workloads if w.kind == "StatefulSet")
    assert statefulset.name == "redis-cluster"
    assert statefulset.replicas_desired == 3


def test_parse_pdb_status_preserves_disruption_margin(tmp_path: Path) -> None:
    path = tmp_path / "pdb.yaml"
    path.write_text(
        dedent(
            """\
            apiVersion: policy/v1
            kind: PodDisruptionBudget
            metadata:
              name: api
            spec:
              minAvailable: 2
              selector:
                matchLabels:
                  app: api
            status:
              disruptionsAllowed: 0
              currentHealthy: 2
              desiredHealthy: 2
              expectedPods: 2
              disruptedPods:
                api-abc-xyz: "2026-12-18T00:00:00Z"
            """
        ),
        encoding="utf-8",
    )

    pdb = parse_pdb(path)

    assert pdb.disruptions_allowed == 0
    assert pdb.current_healthy == 2
    assert pdb.desired_healthy == 2
    assert pdb.expected_pods == 2
    assert pdb.disrupted_pods == 1


@pytest.mark.parametrize(
    ("kind", "spec", "status", "expected"),
    [
        (
            "Deployment",
            "replicas: 4",
            "replicas: 3\n  readyReplicas: 2\n  availableReplicas: 1",
            (4, 3, 2, 1),
        ),
        (
            "StatefulSet",
            "replicas: 4",
            "currentReplicas: 3\n  readyReplicas: 2\n  availableReplicas: 1",
            (4, 3, 2, 1),
        ),
        (
            "DaemonSet",
            "",
            "desiredNumberScheduled: 4\n  currentNumberScheduled: 3\n  numberReady: 2\n  numberAvailable: 1",
            (4, 3, 2, 1),
        ),
        (
            "Job",
            "completions: 4",
            "active: 3\n  ready: 2\n  succeeded: 1",
            (4, 3, 2, 1),
        ),
        (
            "CronJob",
            'schedule: "0 1 * * *"',
            "active:\n  - name: active-1\n  - name: active-2",
            (None, 2, None, None),
        ),
    ],
)
def test_replica_status_fields_are_preserved_by_kind(
    tmp_path: Path,
    kind: str,
    spec: str,
    status: str,
    expected: tuple[int | None, int | None, int | None, int | None],
) -> None:
    if kind == "CronJob":
        template = """jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: worker
            image: worker:latest"""
    else:
        template = """template:
    spec:
      containers:
      - name: worker
        image: worker:latest"""
    spec_block = "\n".join(part for part in (spec, template) if part)
    document = (
        f"apiVersion: batch/v1\nkind: {kind}\nmetadata:\n  name: worker\n"
        f"spec:\n{_indent(spec_block, 2)}\nstatus:\n  {status}\n"
    )
    path = tmp_path / f"{kind}.yaml"
    path.write_text(document, encoding="utf-8")

    workload = parse_workload_controller(path)

    assert (
        workload.replicas_desired,
        workload.replicas_current,
        workload.replicas_ready,
        workload.replicas_available,
    ) == expected


def test_loader_prefers_resources_and_reports_conflicting_provenance(
    tmp_path: Path,
) -> None:
    ns_root = tmp_path / EXAMPLE_NAMESPACE
    apps_dir = ns_root / "apps" / "web" / "deployments"
    resources_dir = ns_root / "resources" / "deployments.apps"
    apps_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)
    apps_path = apps_dir / "web.yaml"
    resources_path = resources_dir / "web.yaml"
    apps_path.write_text(
        STATEFULSET_YAML.replace("StatefulSet", "Deployment").replace(
            "redis-cluster", "web"
        ),
        encoding="utf-8",
    )
    resources_path.write_text(
        apps_path.read_text(encoding="utf-8").replace("replicas: 3", "replicas: 2"),
        encoding="utf-8",
    )

    bundle = WorkloadLoader(
        AnalyzerConfig(workloads_base=tmp_path)
    ).load_namespace(EXAMPLE_NAMESPACE)

    assert bundle.workload_count == 1
    workload = bundle.workloads[0]
    assert workload.source.file_path == str(resources_path)
    assert workload.replicas_desired == 2
    assert {source.file_path for source in workload.provenance} == {
        str(apps_path),
        str(resources_path),
    }
    assert all(source.checksum for source in workload.provenance)
    assert any("conflitante" in error for error in bundle.parse_errors)
    assert str(apps_path) in bundle.skipped_files


def test_loader_resolves_replicaset_owner_chain_without_duplicate_pods(
    tmp_path: Path,
) -> None:
    ns_root = tmp_path / EXAMPLE_NAMESPACE
    deployment_dir = ns_root / "resources" / "deployments.apps"
    replicaset_dir = ns_root / "resources" / "replicasets.apps"
    pods_dir = ns_root / "resources" / "pods"
    deployment_dir.mkdir(parents=True)
    replicaset_dir.mkdir(parents=True)
    pods_dir.mkdir(parents=True)
    (deployment_dir / "web.yaml").write_text(
        dedent(
            """\
            apiVersion: apps/v1
            kind: Deployment
            metadata:
              name: web
              namespace: example-ns-prd
            spec:
              replicas: 1
              template:
                spec:
                  containers:
                  - name: web
                    image: web:latest
            """
        ),
        encoding="utf-8",
    )
    (replicaset_dir / "generated-rs.yaml").write_text(
        dedent(
            """\
            apiVersion: apps/v1
            kind: ReplicaSet
            metadata:
              name: generated-rs
              namespace: example-ns-prd
              ownerReferences:
              - apiVersion: apps/v1
                kind: Deployment
                name: web
                uid: deployment-uid
                controller: true
            spec:
              template:
                spec:
                  containers:
                  - name: web
                    image: web:latest
            """
        ),
        encoding="utf-8",
    )
    pod = dedent(
        """\
        apiVersion: v1
        kind: Pod
        metadata:
          name: web-abc
          namespace: example-ns-prd
          uid: pod-uid
          ownerReferences:
          - apiVersion: apps/v1
            kind: ReplicaSet
            name: generated-rs
            uid: replicaset-uid
            controller: true
        spec:
          nodeName: worker-1
          containers:
          - name: web
            image: web:latest
        """
    )
    (pods_dir / "first.yaml").write_text(pod, encoding="utf-8")
    (pods_dir / "duplicate.yaml").write_text(pod, encoding="utf-8")

    bundle = WorkloadLoader(
        AnalyzerConfig(workloads_base=tmp_path)
    ).load_namespace(EXAMPLE_NAMESPACE)

    assert [workload.name for workload in bundle.workloads] == ["web"]
    placement = bundle.workloads[0].placements[0]
    assert len(bundle.workloads[0].placements) == 1
    assert [(owner.kind, owner.name) for owner in placement.owner_chain] == [
        ("ReplicaSet", "generated-rs"),
        ("Deployment", "web"),
    ]
    assert placement.owner_chain[0].uid == "replicaset-uid"
    assert placement.owner_chain[1].uid == "deployment-uid"


def test_loader_collapses_replication_controller_child_into_deploymentconfig(
    tmp_path: Path,
) -> None:
    ns_root = tmp_path / EXAMPLE_NAMESPACE
    dc_dir = ns_root / "resources" / "deploymentconfigs.apps.openshift.io"
    rc_dir = ns_root / "resources" / "replicationcontrollers"
    pods_dir = ns_root / "resources" / "pods"
    dc_dir.mkdir(parents=True)
    rc_dir.mkdir(parents=True)
    pods_dir.mkdir(parents=True)
    template = dedent(
        """\
        spec:
          template:
            spec:
              containers:
              - name: web
                image: web:latest
        """
    )
    (dc_dir / "web.yaml").write_text(
        f"apiVersion: apps.openshift.io/v1\nkind: DeploymentConfig\n"
        f"metadata:\n  name: web\n  namespace: {EXAMPLE_NAMESPACE}\n"
        f"{template}",
        encoding="utf-8",
    )
    (rc_dir / "web-1.yaml").write_text(
        dedent(
            f"""\
            apiVersion: v1
            kind: ReplicationController
            metadata:
              name: web-1
              namespace: {EXAMPLE_NAMESPACE}
              ownerReferences:
              - apiVersion: apps.openshift.io/v1
                kind: DeploymentConfig
                name: web
                controller: true
            spec:
              replicas: 1
              template:
                spec:
                  containers:
                  - name: web
                    image: web:latest
            """
        ),
        encoding="utf-8",
    )
    (pods_dir / "web-pod.yaml").write_text(
        dedent(
            f"""\
            apiVersion: v1
            kind: Pod
            metadata:
              name: web-abc
              namespace: {EXAMPLE_NAMESPACE}
              ownerReferences:
              - apiVersion: v1
                kind: ReplicationController
                name: web-1
                controller: true
            spec:
              containers:
              - name: web
                image: web:latest
            """
        ),
        encoding="utf-8",
    )

    bundle = WorkloadLoader(
        AnalyzerConfig(workloads_base=tmp_path)
    ).load_namespace(EXAMPLE_NAMESPACE)

    assert [(workload.kind, workload.name) for workload in bundle.workloads] == [
        ("DeploymentConfig", "web")
    ]
    assert [(owner.kind, owner.name) for owner in bundle.workloads[0].placements[0].owner_chain] == [
        ("ReplicationController", "web-1"),
        ("DeploymentConfig", "web"),
    ]


def _indent(value: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(prefix + line for line in value.splitlines())
