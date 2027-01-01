"""Modelos normalizados de autorização, SCC e NetworkPolicy."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.source import DataSourceRef


class PodSecurityContextSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    host_network: bool | None = None
    host_pid: bool | None = None
    host_ipc: bool | None = None
    run_as_non_root: bool | None = None
    run_as_user: int | None = None
    run_as_group: int | None = None
    fs_group: int | None = None
    supplemental_groups: tuple[int, ...] = ()
    se_linux_options: dict[str, Any] = Field(default_factory=dict)
    seccomp_profile: dict[str, Any] = Field(default_factory=dict)


class ContainerSecurityContextSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    privileged: bool | None = None
    allow_privilege_escalation: bool | None = None
    read_only_root_filesystem: bool | None = None
    run_as_non_root: bool | None = None
    run_as_user: int | None = None
    run_as_group: int | None = None
    capabilities_add: tuple[str, ...] = ()
    capabilities_drop: tuple[str, ...] = ()
    se_linux_options: dict[str, Any] = Field(default_factory=dict)
    seccomp_profile: dict[str, Any] = Field(default_factory=dict)


class SubjectSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str
    name: str
    api_group: str | None = None
    namespace: str | None = None


class PolicyRuleSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    api_groups: tuple[str, ...] = ()
    resources: tuple[str, ...] = ()
    verbs: tuple[str, ...] = ()
    resource_names: tuple[str, ...] = ()
    non_resource_urls: tuple[str, ...] = ()


class RBACRoleSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str | None
    kind: str
    rules: tuple[PolicyRuleSpec, ...] = ()
    source: DataSourceRef


class RoleBindingSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str | None
    kind: str
    role_ref_kind: str
    role_ref_name: str
    role_ref_api_group: str | None = None
    subjects: tuple[SubjectSpec, ...] = ()
    source: DataSourceRef


class ServiceAccountSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    automount_service_account_token: bool | None = None
    image_pull_secret_names: tuple[str, ...] = ()
    source: DataSourceRef


class LabelSelectorSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    match_labels: dict[str, str] = Field(default_factory=dict)
    match_expressions: tuple[dict[str, Any], ...] = ()


class NetworkPolicyPortSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    protocol: str | None = None
    port: int | str | None = None
    end_port: int | None = None


class NetworkPolicyPeerSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    pod_selector: LabelSelectorSpec | None = None
    namespace_selector: LabelSelectorSpec | None = None
    ip_block: str | None = None
    except_cidrs: tuple[str, ...] = ()


class NetworkPolicyRuleSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    peers: tuple[NetworkPolicyPeerSpec, ...] = ()
    ports: tuple[NetworkPolicyPortSpec, ...] = ()


class NetworkPolicySpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    pod_selector: LabelSelectorSpec
    policy_types: tuple[str, ...] = ()
    ingress: tuple[NetworkPolicyRuleSpec, ...] = ()
    egress: tuple[NetworkPolicyRuleSpec, ...] = ()
    source: DataSourceRef


class SecurityContextConstraintsSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    priority: int | None = None
    allow_privileged_container: bool | None = None
    allow_privilege_escalation: bool | None = None
    allow_host_network: bool | None = None
    allow_host_pid: bool | None = None
    allow_host_ipc: bool | None = None
    allow_host_ports: bool | None = None
    allow_host_dir_volume_plugin: bool | None = None
    read_only_root_filesystem: bool | None = None
    allowed_capabilities: tuple[str, ...] = ()
    default_add_capabilities: tuple[str, ...] = ()
    required_drop_capabilities: tuple[str, ...] = ()
    run_as_user: dict[str, Any] = Field(default_factory=dict)
    fs_group: dict[str, Any] = Field(default_factory=dict)
    supplemental_groups: dict[str, Any] = Field(default_factory=dict)
    se_linux_context: dict[str, Any] = Field(default_factory=dict)
    seccomp_profiles: tuple[str, ...] = ()
    volumes: tuple[str, ...] = ()
    users: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    source: DataSourceRef
