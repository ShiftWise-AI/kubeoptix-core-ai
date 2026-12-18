"""Parsers de RBAC, SCC, ServiceAccount e NetworkPolicy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.security import (
    LabelSelectorSpec,
    NetworkPolicyPeerSpec,
    NetworkPolicyPortSpec,
    NetworkPolicyRuleSpec,
    NetworkPolicySpec,
    PolicyRuleSpec,
    RBACRoleSpec,
    RoleBindingSpec,
    SecurityContextConstraintsSpec,
    ServiceAccountSpec,
    SubjectSpec,
)
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item) for item in value if item is not None)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _expect_kind(file_path: Path, expected: set[str]) -> dict:
    document = load_yaml_file(file_path)
    kind = str(document.get("kind", ""))
    if kind not in expected:
        choices = ", ".join(sorted(expected))
        raise ParseError(
            f"kind esperado ({choices}), encontrado {kind!r}",
            file_path=file_path,
        )
    return document


def parse_rbac_role(file_path: Path) -> RBACRoleSpec:
    document = _expect_kind(file_path, {"Role", "ClusterRole"})
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    rules: list[PolicyRuleSpec] = []
    for item in document.get("rules") or []:
        if not isinstance(item, dict):
            continue
        rules.append(
            PolicyRuleSpec(
                api_groups=_strings(item.get("apiGroups")),
                resources=_strings(item.get("resources")),
                verbs=_strings(item.get("verbs")),
                resource_names=_strings(item.get("resourceNames")),
                non_resource_urls=_strings(item.get("nonResourceURLs")),
            )
        )
    return RBACRoleSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=(
            str(metadata["namespace"]) if metadata.get("namespace") is not None else None
        ),
        kind=str(document["kind"]),
        rules=tuple(rules),
        source=source,
    )


def parse_role_binding(file_path: Path) -> RoleBindingSpec:
    document = _expect_kind(file_path, {"RoleBinding", "ClusterRoleBinding"})
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    role_ref = document.get("roleRef") or {}
    subjects: list[SubjectSpec] = []
    for item in document.get("subjects") or []:
        if not isinstance(item, dict) or not item.get("kind") or not item.get("name"):
            continue
        subjects.append(
            SubjectSpec(
                kind=str(item["kind"]),
                name=str(item["name"]),
                api_group=(
                    str(item["apiGroup"])
                    if item.get("apiGroup") is not None
                    else None
                ),
                namespace=(
                    str(item["namespace"])
                    if item.get("namespace") is not None
                    else None
                ),
            )
        )
    if not role_ref.get("kind") or not role_ref.get("name"):
        raise ParseError("roleRef.kind e roleRef.name são obrigatórios", file_path=file_path)
    return RoleBindingSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=(
            str(metadata["namespace"]) if metadata.get("namespace") is not None else None
        ),
        kind=str(document["kind"]),
        role_ref_kind=str(role_ref["kind"]),
        role_ref_name=str(role_ref["name"]),
        role_ref_api_group=(
            str(role_ref["apiGroup"]) if role_ref.get("apiGroup") is not None else None
        ),
        subjects=tuple(subjects),
        source=source,
    )


def parse_service_account(file_path: Path) -> ServiceAccountSpec:
    document = _expect_kind(file_path, {"ServiceAccount"})
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    raw_automount = document.get("automountServiceAccountToken")
    return ServiceAccountSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        automount_service_account_token=(
            raw_automount if isinstance(raw_automount, bool) else None
        ),
        image_pull_secret_names=tuple(
            str(item["name"])
            for item in document.get("imagePullSecrets") or []
            if isinstance(item, dict) and item.get("name") is not None
        ),
        source=source,
    )


def _label_selector(value: object) -> LabelSelectorSpec:
    if not isinstance(value, dict):
        return LabelSelectorSpec()
    labels = value.get("matchLabels") or {}
    expressions = value.get("matchExpressions") or []
    return LabelSelectorSpec(
        match_labels=(
            {str(key): str(item) for key, item in labels.items()}
            if isinstance(labels, dict)
            else {}
        ),
        match_expressions=tuple(
            dict(item) for item in expressions if isinstance(item, dict)
        ),
    )


def _network_policy_peer(value: object) -> NetworkPolicyPeerSpec | None:
    if not isinstance(value, dict):
        return None
    ip_block = value.get("ipBlock") if isinstance(value.get("ipBlock"), dict) else None
    return NetworkPolicyPeerSpec(
        pod_selector=(
            _label_selector(value["podSelector"])
            if "podSelector" in value
            else None
        ),
        namespace_selector=(
            _label_selector(value["namespaceSelector"])
            if "namespaceSelector" in value
            else None
        ),
        ip_block=str(ip_block.get("cidr")) if ip_block and ip_block.get("cidr") else None,
        except_cidrs=_strings(ip_block.get("except")) if ip_block else (),
    )


def _network_policy_rule(value: object) -> NetworkPolicyRuleSpec | None:
    if not isinstance(value, dict):
        return None
    peers: list[NetworkPolicyPeerSpec] = []
    for raw in value.get("from") or value.get("to") or []:
        peer = _network_policy_peer(raw)
        if peer is not None:
            peers.append(peer)
    ports: list[NetworkPolicyPortSpec] = []
    for raw in value.get("ports") or []:
        if not isinstance(raw, dict):
            continue
        port = raw.get("port")
        if port is not None and not isinstance(port, (int, str)):
            port = str(port)
        ports.append(
            NetworkPolicyPortSpec(
                protocol=(
                    str(raw["protocol"]) if raw.get("protocol") is not None else None
                ),
                port=port,
                end_port=_optional_int(raw.get("endPort")),
            )
        )
    return NetworkPolicyRuleSpec(peers=tuple(peers), ports=tuple(ports))


def parse_network_policy(file_path: Path) -> NetworkPolicySpec:
    document = _expect_kind(file_path, {"NetworkPolicy"})
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    policy_types = tuple(str(item) for item in (spec.get("policyTypes") or []))
    if not policy_types:
        policy_types = ("Ingress",)
        if "egress" in spec:
            policy_types += ("Egress",)

    ingress = tuple(
        parsed
        for item in (spec.get("ingress") or [])
        if (parsed := _network_policy_rule(item)) is not None
    )
    egress = tuple(
        parsed
        for item in (spec.get("egress") or [])
        if (parsed := _network_policy_rule(item)) is not None
    )
    return NetworkPolicySpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        pod_selector=_label_selector(spec.get("podSelector") or {}),
        policy_types=policy_types,
        ingress=ingress,
        egress=egress,
        source=source,
    )


def _dict(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _optional_bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def parse_security_context_constraints(file_path: Path) -> SecurityContextConstraintsSpec:
    document = _expect_kind(file_path, {"SecurityContextConstraints"})
    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    return SecurityContextConstraintsSpec(
        name=str(metadata.get("name", file_path.stem)),
        priority=_optional_int(document.get("priority")),
        allow_privileged_container=_optional_bool(
            document.get("allowPrivilegedContainer")
        ),
        allow_privilege_escalation=_optional_bool(
            document.get("allowPrivilegeEscalation")
        ),
        allow_host_network=_optional_bool(document.get("allowHostNetwork")),
        allow_host_pid=_optional_bool(document.get("allowHostPID")),
        allow_host_ipc=_optional_bool(document.get("allowHostIPC")),
        allow_host_ports=_optional_bool(document.get("allowHostPorts")),
        allow_host_dir_volume_plugin=_optional_bool(
            document.get("allowHostDirVolumePlugin")
        ),
        read_only_root_filesystem=_optional_bool(
            document.get("readOnlyRootFilesystem")
        ),
        allowed_capabilities=_strings(document.get("allowedCapabilities")),
        default_add_capabilities=_strings(document.get("defaultAddCapabilities")),
        required_drop_capabilities=_strings(
            document.get("requiredDropCapabilities")
        ),
        run_as_user=_dict(document.get("runAsUser")),
        fs_group=_dict(document.get("fsGroup")),
        supplemental_groups=_dict(document.get("supplementalGroups")),
        se_linux_context=_dict(document.get("seLinuxContext")),
        seccomp_profiles=_strings(document.get("seccompProfiles")),
        volumes=_strings(document.get("volumes")),
        users=_strings(document.get("users")),
        groups=_strings(document.get("groups")),
        source=source,
    )
