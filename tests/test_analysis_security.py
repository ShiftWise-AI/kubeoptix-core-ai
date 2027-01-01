"""Testes da análise efetiva de RBAC, SCC e NetworkPolicy."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.security import analyze_security
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.models.security import (
    LabelSelectorSpec,
    NetworkPolicyRuleSpec,
    NetworkPolicySpec,
    PolicyRuleSpec,
    RBACRoleSpec,
    RoleBindingSpec,
    SecurityContextConstraintsSpec,
    SubjectSpec,
)
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import (
    NamespaceWorkloadBundle,
    PodPlacement,
    Workload,
)


def _source(kind: str, name: str, namespace: str | None = "payments") -> DataSourceRef:
    return DataSourceRef(
        file_path=f"/tmp/{kind.lower()}-{name}.yaml",
        resource_kind=kind,
        resource_name=name,
        namespace=namespace,
    )


def _workload(*, placements: tuple[PodPlacement, ...] = ()) -> Workload:
    return Workload(
        namespace="payments",
        name="api",
        app_group="payments",
        kind="Deployment",
        replicas_desired=1,
        service_account_name="api-sa",
        pod_template_labels={"app": "api"},
        placements=placements,
        source=_source("Deployment", "api"),
    )


def _findings(bundle: NamespaceWorkloadBundle) -> tuple:
    builder = FindingBuilder()
    analyze_security(AnalysisContext(bundle=bundle, nodes=()), builder)
    return builder.findings


def test_rbac_resolves_service_account_binding_and_dangerous_permissions() -> None:
    workload = _workload()
    role = RBACRoleSpec(
        name="api-cluster-admin",
        namespace=None,
        kind="ClusterRole",
        rules=(
            PolicyRuleSpec(
                api_groups=("*",),
                resources=("secrets", "pods/exec", "pods/portforward"),
                verbs=("*",),
            ),
        ),
        source=_source("ClusterRole", "api-cluster-admin", namespace=None),
    )
    binding = RoleBindingSpec(
        name="api-bound",
        namespace=None,
        kind="ClusterRoleBinding",
        role_ref_kind="ClusterRole",
        role_ref_name="api-cluster-admin",
        subjects=(
            SubjectSpec(
                kind="ServiceAccount",
                name="api-sa",
                namespace="payments",
            ),
        ),
        source=_source("ClusterRoleBinding", "api-bound", namespace=None),
    )

    findings = _findings(
        NamespaceWorkloadBundle(
            namespace="payments",
            workloads=(workload,),
            rbac_roles=(role,),
            role_bindings=(binding,),
        )
    )
    rbac = tuple(finding for finding in findings if finding.category == "RBAC")

    assert {finding.rule_id for finding in rbac} >= {
        "RBAC-WILDCARD-001",
        "RBAC-SECRET_ACCESS-001",
        "RBAC-POD_EXEC-001",
        "RBAC-POD_PORT_FORWARD-001",
    }
    assert all(finding.severity.value == "CRITICAL" for finding in rbac)
    assert all("ServiceAccount/payments/api-sa -> ClusterRoleBinding/api-bound" in
               finding.evidence[0].value for finding in rbac)
    assert all(finding.sources for finding in rbac)


def test_rbac_absence_is_reported_as_incomplete_not_safe() -> None:
    findings = _findings(
        NamespaceWorkloadBundle(
            namespace="payments",
            workloads=(_workload(),),
        )
    )
    rbac = tuple(finding for finding in findings if finding.category == "RBAC")

    assert len(rbac) == 1
    assert rbac[0].confidence.value == "LOW"
    assert "não permite concluir" in rbac[0].impact
    assert "RBAC não coletada" in rbac[0].evidence[0].value


def test_cluster_role_binding_is_identified_without_wildcards() -> None:
    role = RBACRoleSpec(
        name="namespace-reader",
        namespace=None,
        kind="ClusterRole",
        rules=(
            PolicyRuleSpec(
                api_groups=("apps",),
                resources=("deployments",),
                verbs=("get",),
            ),
        ),
        source=_source("ClusterRole", "namespace-reader", namespace=None),
    )
    binding = RoleBindingSpec(
        name="global-reader",
        namespace=None,
        kind="ClusterRoleBinding",
        role_ref_kind="ClusterRole",
        role_ref_name="namespace-reader",
        subjects=(
            SubjectSpec(kind="ServiceAccount", name="api-sa", namespace="payments"),
        ),
        source=_source("ClusterRoleBinding", "global-reader", namespace=None),
    )

    findings = _findings(
        NamespaceWorkloadBundle(
            namespace="payments",
            workloads=(_workload(),),
            rbac_roles=(role,),
            role_bindings=(binding,),
        )
    )
    cluster_wide = next(
        finding
        for finding in findings
        if finding.rule_id == "RBAC-CLUSTER-WIDE-001"
    )

    assert cluster_wide.evidence[1].value == "cluster-wide"
    assert cluster_wide.severity.value == "MEDIUM"


def test_scc_uses_observed_pod_assignment_and_reports_permissive_controls() -> None:
    placement = PodPlacement(
        pod_name="api-123",
        workload_name="api",
        namespace="payments",
        service_account_name="api-sa",
        effective_scc="legacy-elevated",
        source=_source("Pod", "api-123"),
    )
    workload = _workload(placements=(placement,))
    scc = SecurityContextConstraintsSpec(
        name="legacy-elevated",
        allow_privileged_container=True,
        allow_privilege_escalation=True,
        allow_host_network=True,
        allow_host_pid=True,
        allow_host_ipc=True,
        allowed_capabilities=("SYS_ADMIN",),
        run_as_user={"type": "RunAsAny"},
        fs_group={"type": "RunAsAny"},
        supplemental_groups={"type": "RunAsAny"},
        se_linux_context={"type": "RunAsAny"},
        source=_source("SecurityContextConstraints", "legacy-elevated", namespace=None),
    )

    findings = _findings(
        NamespaceWorkloadBundle(
            namespace="payments",
            workloads=(workload,),
            security_context_constraints=(scc,),
        )
    )
    scc_findings = tuple(
        finding for finding in findings if finding.category == "SCC"
    )

    assert len(scc_findings) == 1
    finding = scc_findings[0]
    assert finding.severity.value == "CRITICAL"
    assert "openshift.io/scc=legacy-elevated" in finding.evidence[0].value
    controls = finding.evidence[1].value
    assert "privileged=true" in controls
    assert "UID=RunAsAny" in controls
    assert "GID/fsGroup=RunAsAny" in controls
    assert "SELinux=RunAsAny" in controls
    assert "SYS_ADMIN" in controls


def test_network_policy_reports_effective_default_deny_and_broad_egress() -> None:
    workload = _workload()
    deny_ingress = NetworkPolicySpec(
        name="default-deny-ingress",
        namespace="payments",
        pod_selector=LabelSelectorSpec(),
        policy_types=("Ingress",),
        ingress=(),
        source=_source("NetworkPolicy", "default-deny-ingress"),
    )
    broad_egress = NetworkPolicySpec(
        name="allow-egress",
        namespace="payments",
        pod_selector=LabelSelectorSpec(match_labels={"app": "api"}),
        policy_types=("Egress",),
        egress=(NetworkPolicyRuleSpec(),),
        source=_source("NetworkPolicy", "allow-egress"),
    )

    findings = _findings(
        NamespaceWorkloadBundle(
            namespace="payments",
            workloads=(workload,),
            network_policies=(deny_ingress, broad_egress),
        )
    )
    netpol = tuple(finding for finding in findings if finding.category == "NETPOL")

    assert any(
        "default-deny Ingress" in finding.evidence[0].value
        for finding in netpol
    )
    broad = next(
        finding for finding in netpol if finding.rule_id == "NETPOL-EGRESS-BROAD-ALLOW-001"
    )
    assert "todos os peers" in broad.evidence[1].value
    assert "todas as portas/protocolos" in broad.evidence[1].value
    assert "NetworkPolicy/allow-egress" in broad.evidence[0].value


def test_network_policy_absence_is_not_interpreted_as_safe() -> None:
    findings = _findings(
        NamespaceWorkloadBundle(
            namespace="payments",
            workloads=(_workload(),),
        )
    )
    netpol = tuple(finding for finding in findings if finding.category == "NETPOL")

    assert len(netpol) == 1
    assert "não autoriza interpretar a ausência como política segura" in netpol[0].impact
    assert netpol[0].confidence.value == "LOW"


def test_loader_discovers_and_parses_effective_security_resources(
    tmp_path: Path,
) -> None:
    namespace = "payments"
    namespace_root = tmp_path / namespace
    resources = namespace_root / "resources"
    (resources / "deployments.apps").mkdir(parents=True)
    (resources / "pods").mkdir(parents=True)
    (resources / "roles.rbac.authorization.k8s.io").mkdir(parents=True)
    (resources / "rolebindings.rbac.authorization.k8s.io").mkdir(parents=True)
    (resources / "serviceaccounts").mkdir(parents=True)
    (resources / "securitycontextconstraints.security.openshift.io").mkdir(parents=True)
    (resources / "networkpolicies.networking.k8s.io").mkdir(parents=True)

    (resources / "deployments.apps" / "api.yaml").write_text(
        """apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  namespace: payments
spec:
  replicas: 1
  selector:
    matchLabels:
      app: api
  template:
    metadata:
      labels:
        app: api
    spec:
      serviceAccountName: api-sa
      automountServiceAccountToken: false
      hostNetwork: true
      securityContext:
        runAsUser: 1000
      containers:
      - name: api
        image: example.invalid/api:1
        securityContext:
          allowPrivilegeEscalation: false
      initContainers:
      - name: setup
        image: example.invalid/setup:1
        securityContext:
          privileged: true
""",
        encoding="utf-8",
    )
    (resources / "pods" / "api-123.yaml").write_text(
        """apiVersion: v1
kind: Pod
metadata:
  name: api-123
  namespace: payments
  labels:
    app: api
  annotations:
    openshift.io/scc: restricted-v2
  ownerReferences:
  - apiVersion: apps/v1
    kind: Deployment
    name: api
    controller: true
spec:
  serviceAccountName: api-sa
  containers:
  - name: api
    image: example.invalid/api:1
""",
        encoding="utf-8",
    )
    (resources / "serviceaccounts" / "api-sa.yaml").write_text(
        """apiVersion: v1
kind: ServiceAccount
metadata:
  name: api-sa
  namespace: payments
automountServiceAccountToken: false
secrets:
- name: token-name-that-must-not-be-retained
""",
        encoding="utf-8",
    )
    (resources / "roles.rbac.authorization.k8s.io" / "reader.yaml").write_text(
        """apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: reader
  namespace: payments
rules:
- apiGroups: [""]
  resources: ["configmaps"]
  verbs: ["get"]
""",
        encoding="utf-8",
    )
    (resources / "rolebindings.rbac.authorization.k8s.io" / "reader.yaml").write_text(
        """apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: reader
  namespace: payments
subjects:
- kind: ServiceAccount
  name: api-sa
  namespace: payments
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: reader
""",
        encoding="utf-8",
    )
    (resources / "securitycontextconstraints.security.openshift.io" / "restricted-v2.yaml").write_text(
        """apiVersion: security.openshift.io/v1
kind: SecurityContextConstraints
metadata:
  name: restricted-v2
allowPrivilegedContainer: false
allowHostNetwork: false
runAsUser:
  type: MustRunAsRange
seLinuxContext:
  type: MustRunAs
users:
- system:serviceaccount:payments:api-sa
""",
        encoding="utf-8",
    )
    (resources / "networkpolicies.networking.k8s.io" / "api-ingress.yaml").write_text(
        """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: api-ingress
  namespace: payments
spec:
  podSelector:
    matchLabels:
      app: api
  policyTypes: [Ingress]
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          access: trusted
    ports:
    - protocol: TCP
      port: 8080
""",
        encoding="utf-8",
    )

    bundle = WorkloadLoader(
        AnalyzerConfig(workloads_base=tmp_path)
    ).load_namespace(namespace)

    assert not bundle.parse_errors
    assert bundle.workloads[0].service_account_name == "api-sa"
    assert bundle.workloads[0].automount_service_account_token is False
    assert bundle.workloads[0].pod_security_context.host_network is True
    assert bundle.workloads[0].init_containers[0].security_context.privileged is True
    assert bundle.workloads[0].placements[0].effective_scc == "restricted-v2"
    assert bundle.rbac_roles[0].name == "reader"
    assert bundle.role_bindings[0].name == "reader"
    assert bundle.service_accounts[0].automount_service_account_token is False
    assert "token-name-that-must-not-be-retained" not in repr(bundle.service_accounts[0])
    assert bundle.security_context_constraints[0].name == "restricted-v2"
    assert bundle.network_policies[0].ingress[0].ports[0].port == 8080
