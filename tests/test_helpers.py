"""Testes de utilitários da camada de análise."""

from __future__ import annotations

from kubeoptix_core_ai.analysis.helpers import (
    aggregate_runtime_usage,
    compatible_nodes_for_workload,
    derive_scheduling_pool_selector,
    node_role_label,
)
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import Workload


def _workload(name: str, selector: dict[str, str]) -> Workload:
    return Workload(
        namespace="ns",
        name=name,
        app_group=name,
        kind="Deployment",
        replicas_desired=2,
        node_selector=selector,
        source=DataSourceRef(
            file_path="/tmp/d.yaml",
            resource_kind="Deployment",
            resource_name=name,
            namespace="ns",
        ),
    )


def test_derive_scheduling_pool_selector_majority() -> None:
    workloads = (
        _workload("backend-a", {"env": "prd", "type": "app"}),
        _workload("backend-b", {"env": "prd", "type": "app"}),
        _workload("frontend", {}),
    )
    selector = derive_scheduling_pool_selector(workloads)
    assert selector == {"env": "prd", "type": "app"}


def test_node_role_label() -> None:
    node = WorkNode(
        name="n1",
        labels={"type": "app", "env": "prd"},
        role="app",
        env="prd",
        source=DataSourceRef(
            file_path="/tmp/n.yaml",
            resource_kind="Node",
            resource_name="n1",
        ),
    )
    assert node_role_label(node) == "app/prd"


def test_aggregate_runtime_usage_empty() -> None:
    cpu, mem = aggregate_runtime_usage(())
    assert cpu is None
    assert mem is None


def test_missing_selector_label_does_not_make_node_incompatible() -> None:
    node = WorkNode(
        name="worker",
        labels={"env": "prd"},
        source=DataSourceRef(
            file_path="/tmp/node.yaml",
            resource_kind="Node",
            resource_name="worker",
        ),
    )
    workload = _workload("api", {"env": "prd", "pool": "apps"})

    assert compatible_nodes_for_workload((node,), workload) == (node,)


def test_explicit_selector_mismatch_excludes_node() -> None:
    node = WorkNode(
        name="worker",
        labels={"pool": "infra"},
        source=DataSourceRef(
            file_path="/tmp/node.yaml",
            resource_kind="Node",
            resource_name="worker",
        ),
    )
    workload = _workload("api", {"pool": "apps"})

    assert compatible_nodes_for_workload((node,), workload) == ()


def test_required_node_affinity_uses_explicit_label_evidence() -> None:
    app = WorkNode(
        name="app",
        labels={"topology.kubernetes.io/zone": "az-1"},
        source=DataSourceRef(
            file_path="/tmp/app.yaml",
            resource_kind="Node",
            resource_name="app",
        ),
    )
    infra = WorkNode(
        name="infra",
        labels={"topology.kubernetes.io/zone": "az-3"},
        source=DataSourceRef(
            file_path="/tmp/infra.yaml",
            resource_kind="Node",
            resource_name="infra",
        ),
    )
    unknown = WorkNode(
        name="unknown",
        labels={},
        source=DataSourceRef(
            file_path="/tmp/unknown.yaml",
            resource_kind="Node",
            resource_name="unknown",
        ),
    )
    workload = _workload("api", {}).model_copy(
        update={
            "affinity": {
                "nodeAffinity": {
                    "requiredDuringSchedulingIgnoredDuringExecution": {
                        "nodeSelectorTerms": [
                            {
                                "matchExpressions": [
                                    {
                                        "key": "topology.kubernetes.io/zone",
                                        "operator": "In",
                                        "values": ["az-1", "az-2"],
                                    }
                                ]
                            }
                        ]
                    }
                }
            }
        }
    )

    assert compatible_nodes_for_workload((app, infra, unknown), workload) == (
        app,
        unknown,
    )


def test_taint_without_toleration_is_not_inferred_as_incompatibility() -> None:
    node = WorkNode(
        name="tainted",
        labels={"pool": "apps"},
        taints=({"key": "dedicated", "value": "batch", "effect": "NoSchedule"},),
        source=DataSourceRef(
            file_path="/tmp/node.yaml",
            resource_kind="Node",
            resource_name="tainted",
        ),
    )
    workload = _workload("api", {"pool": "apps"})

    assert compatible_nodes_for_workload((node,), workload) == (node,)


def test_empty_required_node_affinity_has_no_candidates() -> None:
    node = WorkNode(
        name="worker",
        labels={},
        source=DataSourceRef(
            file_path="/tmp/node.yaml",
            resource_kind="Node",
            resource_name="worker",
        ),
    )
    workload = _workload("api", {}).model_copy(
        update={
            "affinity": {
                "nodeAffinity": {
                    "requiredDuringSchedulingIgnoredDuringExecution": {
                        "nodeSelectorTerms": []
                    }
                }
            }
        }
    )

    assert compatible_nodes_for_workload((node,), workload) == ()
