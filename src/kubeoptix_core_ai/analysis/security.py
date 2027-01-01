"""Análise estática efetiva de RBAC, SCC e NetworkPolicy."""

from __future__ import annotations

from collections.abc import Iterable

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.security import (
    LabelSelectorSpec,
    NetworkPolicyRuleSpec,
    NetworkPolicySpec,
    PolicyRuleSpec,
    RBACRoleSpec,
    RoleBindingSpec,
    SecurityContextConstraintsSpec,
)
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import Workload

SECURITY_RULE_VERSION = "security-effective/v1"


def _workload_service_account(workload: Workload) -> str:
    return workload.service_account_name or "default"


def _subject_matches(
    subject,
    namespace: str,
    service_account: str,
    binding: RoleBindingSpec,
) -> bool:
    if subject.kind == "ServiceAccount":
        subject_namespace = subject.namespace or binding.namespace or namespace
        return subject.name == service_account and subject_namespace == namespace
    principal = f"system:serviceaccount:{namespace}:{service_account}"
    if subject.kind == "User":
        return subject.name == principal
    if subject.kind == "Group":
        return subject.name in {
            "system:authenticated",
            "system:serviceaccounts",
            f"system:serviceaccounts:{namespace}",
        }
    return False


def _resolve_role(
    binding: RoleBindingSpec,
    roles: tuple[RBACRoleSpec, ...],
) -> RBACRoleSpec | None:
    candidates = [
        role
        for role in roles
        if role.kind == binding.role_ref_kind and role.name == binding.role_ref_name
    ]
    if binding.role_ref_kind == "Role":
        return next(
            (
                role
                for role in candidates
                if role.namespace == binding.namespace
            ),
            None,
        )
    return candidates[0] if len(candidates) == 1 else None


def _rule_grants(rule: PolicyRuleSpec, resource: str) -> bool:
    if "*" in rule.resources:
        return True
    if resource in rule.resources:
        return True
    if "/" in resource:
        parent, subresource = resource.split("/", maxsplit=1)
        return (
            f"{parent}/*" in rule.resources
            or f"*/{subresource}" in rule.resources
        )
    return False


def _rbac_risks(rule: PolicyRuleSpec) -> tuple[str, ...]:
    risks: list[str] = []
    if (
        "*" in rule.verbs
        or "*" in rule.resources
        or "*" in rule.api_groups
        or "*" in rule.non_resource_urls
    ):
        risks.append("wildcard")
    if _rule_grants(rule, "secrets") and any(
        verb in rule.verbs or "*" in rule.verbs
        for verb in ("get", "list", "watch", "create", "update", "patch", "delete")
    ):
        risks.append("secret-access")
    if _rule_grants(rule, "pods/exec") and (
        "create" in rule.verbs or "*" in rule.verbs
    ):
        risks.append("pod-exec")
    if _rule_grants(rule, "pods/portforward") and (
        "create" in rule.verbs or "*" in rule.verbs
    ):
        risks.append("pod-port-forward")
    return tuple(risks)


def _rule_summary(rule: PolicyRuleSpec) -> str:
    resources = ",".join(rule.resources) or "nonResourceURLs"
    verbs = ",".join(rule.verbs) or "sem verbos coletados"
    return f"resources={resources}; verbs={verbs}"


def _unique_sources(*sources: DataSourceRef | Iterable[DataSourceRef]) -> tuple[DataSourceRef, ...]:
    ordered: list[DataSourceRef] = []
    seen: set[tuple[str, str, str]] = set()
    for item in sources:
        values = item if not isinstance(item, DataSourceRef) else (item,)
        for source in values:
            key = (source.file_path, source.resource_kind, source.resource_name)
            if key not in seen:
                seen.add(key)
                ordered.append(source)
    return tuple(ordered)


def _analyze_rbac(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    if not ctx.rbac_roles and not ctx.role_bindings:
        if ctx.workloads:
            sources = tuple(workload.source for workload in ctx.workloads)
            builder.add(
                category="RBAC",
                severity=Severity.MEDIUM,
                confidence=Confidence.LOW,
                rule_id="RBAC-COLLECTION-001",
                rule_version=SECURITY_RULE_VERSION,
                namespace=ctx.namespace,
                analysis=(
                    "Não há Roles, ClusterRoles, RoleBindings ou ClusterRoleBindings "
                    "no snapshot para resolver a cadeia de autorização efetiva."
                ),
                impact=(
                    "A ausência de objetos não permite concluir que as ServiceAccounts "
                    "dos workloads estão sem privilégios."
                ),
                recommendation=(
                    "Coletar todos os objetos RBAC e as identidades efetivas antes "
                    "de considerar permissões autorizadas ou ausentes."
                ),
                limitation=(
                    "Permissões herdadas, agregadas ou cluster-wide não são avaliáveis."
                ),
                evidence=(
                    EvidenceItem(
                        description="Cadeia de autorização",
                        value=f"Workloads do namespace {ctx.namespace} -> identidade -> RBAC não coletada",
                    ),
                ),
                sources=sources,
            )
        return

    service_account_sources = {
        (item.namespace, item.name): item.source for item in ctx.service_accounts
    }
    emitted: set[tuple[str, str, str, str]] = set()

    for workload in ctx.workloads:
        service_account = _workload_service_account(workload)
        sa_source = service_account_sources.get((ctx.namespace, service_account))
        matched_binding = False
        for binding in ctx.role_bindings:
            if not any(
                _subject_matches(subject, ctx.namespace, service_account, binding)
                for subject in binding.subjects
            ):
                continue
            matched_binding = True

            role = _resolve_role(binding, ctx.rbac_roles)
            chain = (
                f"ServiceAccount/{ctx.namespace}/{service_account} -> "
                f"{binding.kind}/{binding.name} -> "
                f"{binding.role_ref_kind}/{binding.role_ref_name}"
            )
            if role is None:
                key = (workload.name, binding.kind, binding.name, "unresolved")
                if key in emitted:
                    continue
                emitted.add(key)
                builder.add(
                    category="RBAC",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    rule_id="RBAC-CHAIN-UNRESOLVED-001",
                    rule_version=SECURITY_RULE_VERSION,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    analysis=(
                        f"A identidade de `{workload.name}` possui um binding, mas a "
                        f"regra referenciada `{binding.role_ref_kind}/{binding.role_ref_name}` "
                        "não está disponível."
                    ),
                    impact="Os privilégios efetivos da identidade não podem ser determinados.",
                    recommendation="Coletar o Role ou ClusterRole referenciado pelo binding.",
                    limitation="O binding foi resolvido, mas a autorização não está completa.",
                    evidence=(
                        EvidenceItem(description="Cadeia de autorização", value=chain),
                    ),
                    sources=_unique_sources(
                        workload.source,
                        workload.provenance,
                        sa_source or (),
                        binding.source,
                    ),
                )
                continue

            if (
                binding.kind == "ClusterRoleBinding"
                and role.rules
                and not any(_rbac_risks(rule) for rule in role.rules)
            ):
                key = (workload.name, binding.kind, binding.name, "cluster-wide")
                if key not in emitted:
                    emitted.add(key)
                    builder.add(
                        category="RBAC",
                        severity=Severity.MEDIUM,
                        confidence=Confidence.HIGH,
                        rule_id="RBAC-CLUSTER-WIDE-001",
                        rule_version=SECURITY_RULE_VERSION,
                        namespace=ctx.namespace,
                        workload=workload.name,
                        analysis=(
                            f"`{workload.name}` recebe autorização por um "
                            f"ClusterRoleBinding na cadeia `{chain}`."
                        ),
                        impact=(
                            "A autorização vale fora dos limites do namespace, mesmo "
                            "quando cada regra individual é estreita."
                        ),
                        recommendation=(
                            "Confirmar que o acesso cluster-wide é necessário e "
                            "preferir RoleBinding namespaced."
                        ),
                        evidence=(
                            EvidenceItem(
                                description="Cadeia de autorização",
                                value=chain,
                            ),
                            EvidenceItem(
                                description="Escopo do binding",
                                value="cluster-wide",
                                field_path="kind",
                                file_path=binding.source.file_path,
                            ),
                        ),
                        sources=_unique_sources(
                            workload.source,
                            workload.provenance,
                            sa_source or (),
                            binding.source,
                            role.source,
                        ),
                    )
            for rule in role.rules:
                risks = _rbac_risks(rule)
                for risk in risks:
                    key = (
                        workload.name,
                        binding.kind,
                        binding.name,
                        f"{role.name}:{risk}:{_rule_summary(rule)}",
                    )
                    if key in emitted:
                        continue
                    emitted.add(key)
                    if risk == "wildcard":
                        severity = Severity.CRITICAL
                        analysis = (
                            f"`{workload.name}` recebe autorização com wildcard por `{chain}`."
                        )
                        recommendation = (
                            "Substituir wildcards por apiGroups, recursos, verbos e URLs explícitos."
                        )
                    elif risk == "secret-access":
                        severity = Severity.HIGH
                        analysis = (
                            f"`{workload.name}` recebe acesso a recursos Secret por `{chain}`."
                        )
                        recommendation = (
                            "Restringir acesso a Secrets pelo menor conjunto necessário "
                            "e revisar resourceNames."
                        )
                    elif risk == "pod-exec":
                        severity = Severity.HIGH
                        analysis = (
                            f"`{workload.name}` recebe capacidade de exec em Pods por `{chain}`."
                        )
                        recommendation = (
                            "Remover pods/exec salvo se houver necessidade operacional auditada."
                        )
                    else:
                        severity = Severity.HIGH
                        analysis = (
                            f"`{workload.name}` recebe capacidade de port-forward em Pods por `{chain}`."
                        )
                        recommendation = (
                            "Remover pods/portforward ou limitar a identidades administrativas."
                        )

                    if binding.kind == "ClusterRoleBinding":
                        severity = Severity.CRITICAL
                        analysis += " O binding tem escopo cluster-wide."
                        recommendation += (
                            " Preferir RoleBinding namespaced quando a aplicação não "
                            "precisar de acesso cluster-wide."
                        )
                    builder.add(
                        category="RBAC",
                        severity=severity,
                        confidence=Confidence.HIGH,
                        rule_id=f"RBAC-{risk.upper().replace('-', '_')}-001",
                        rule_version=SECURITY_RULE_VERSION,
                        namespace=ctx.namespace,
                        workload=workload.name,
                        analysis=analysis,
                        impact="A identidade pode executar ações sensíveis além do mínimo necessário.",
                        recommendation=recommendation,
                        limitation=(
                            "A avaliação é estática; grupos externos, impersonation e "
                            "decisões dinâmicas de admission não são simulados."
                        ),
                        evidence=(
                            EvidenceItem(
                                description="Cadeia de autorização",
                                value=chain,
                            ),
                            EvidenceItem(
                                description="Regra efetiva",
                                value=_rule_summary(rule),
                                field_path="rules",
                                file_path=role.source.file_path,
                            ),
                        ),
                        sources=_unique_sources(
                            workload.source,
                            workload.provenance,
                            sa_source or (),
                            binding.source,
                            role.source,
                        ),
                    )
        if not matched_binding:
            builder.add(
                category="RBAC",
                severity=Severity.LOW,
                confidence=Confidence.LOW,
                rule_id="RBAC-BINDING-UNRESOLVED-001",
                rule_version=SECURITY_RULE_VERSION,
                namespace=ctx.namespace,
                workload=workload.name,
                analysis=(
                    f"Nenhum binding direto para a identidade de `{workload.name}` "
                    "foi resolvido entre os objetos RBAC coletados."
                ),
                impact=(
                    "O resultado não prova ausência de privilégios por grupos externos, "
                    "agregação ou coleta incompleta."
                ),
                recommendation=(
                    "Confirmar a identidade efetiva, a completude dos bindings e as "
                    "permissões herdadas antes de concluir o menor privilégio."
                ),
                limitation=(
                    "Somente bindings coletados e grupos Kubernetes conhecidos são correlacionados."
                ),
                evidence=(
                    EvidenceItem(
                        description="Cadeia de autorização",
                        value=(
                            f"ServiceAccount/{ctx.namespace}/{service_account} -> "
                            "nenhum binding correspondente no snapshot"
                        ),
                    ),
                ),
                sources=_unique_sources(
                    workload.source,
                    workload.provenance,
                    sa_source or (),
                    tuple(binding.source for binding in ctx.role_bindings),
                ),
            )


def _scc_subject_matches(scc: SecurityContextConstraintsSpec, namespace: str, sa: str) -> bool:
    principal = f"system:serviceaccount:{namespace}:{sa}"
    return principal in scc.users or any(
        group in scc.groups
        for group in (
            "system:authenticated",
            "system:serviceaccounts",
            f"system:serviceaccounts:{namespace}",
        )
    )


def _scc_risks(scc: SecurityContextConstraintsSpec) -> tuple[str, ...]:
    risks: list[str] = []
    if scc.allow_privileged_container:
        risks.append("privileged=true")
    if scc.allow_privilege_escalation is True:
        risks.append("allowPrivilegeEscalation=true")
    elif scc.allow_privilege_escalation is None:
        risks.append("allowPrivilegeEscalation não especificado")
    if scc.allow_host_network:
        risks.append("hostNetwork=true")
    if scc.allow_host_pid:
        risks.append("hostPID=true")
    if scc.allow_host_ipc:
        risks.append("hostIPC=true")
    if scc.allow_host_dir_volume_plugin:
        risks.append("hostDirVolumePlugin=true")
    if "*" in scc.allowed_capabilities:
        risks.append("capabilities=*")
    elif scc.allowed_capabilities:
        risks.append(f"capabilities={','.join(scc.allowed_capabilities)}")
    if scc.default_add_capabilities:
        risks.append(f"defaultAddCapabilities={','.join(scc.default_add_capabilities)}")
    if not scc.required_drop_capabilities:
        risks.append("requiredDropCapabilities ausente")
    elif "ALL" not in scc.required_drop_capabilities:
        risks.append("requiredDropCapabilities não inclui ALL")
    for label, policy in (
        ("UID", scc.run_as_user),
        ("GID/fsGroup", scc.fs_group),
        ("GID/supplementalGroups", scc.supplemental_groups),
        ("SELinux", scc.se_linux_context),
    ):
        if policy.get("type") == "RunAsAny":
            risks.append(f"{label}=RunAsAny")
    if scc.read_only_root_filesystem is False:
        risks.append("readOnlyRootFilesystem=false")
    if "*" in scc.volumes or "hostPath" in scc.volumes:
        risks.append(f"volumes={','.join(scc.volumes)}")
    return tuple(risks)


def _workload_scc_risks(workload: Workload) -> tuple[str, ...]:
    risks: list[str] = []
    context = workload.pod_security_context
    if context:
        if context.host_network:
            risks.append("workload hostNetwork=true")
        if context.host_pid:
            risks.append("workload hostPID=true")
        if context.host_ipc:
            risks.append("workload hostIPC=true")
        if context.run_as_user == 0:
            risks.append("workload UID=0")
        if context.run_as_group == 0:
            risks.append("workload GID=0")
        if context.fs_group == 0:
            risks.append("workload fsGroup=0")
        if 0 in context.supplemental_groups:
            risks.append("workload supplementalGID=0")
        if context.run_as_non_root is False:
            risks.append("workload runAsNonRoot=false")
    for container in workload.containers + workload.init_containers:
        security = container.security_context
        if not security:
            continue
        prefix = f"container {container.name}"
        if security.privileged:
            risks.append(f"{prefix} privileged=true")
        if security.allow_privilege_escalation is True:
            risks.append(f"{prefix} allowPrivilegeEscalation=true")
        if security.run_as_user == 0:
            risks.append(f"{prefix} UID=0")
        if security.run_as_group == 0:
            risks.append(f"{prefix} GID=0")
        if security.run_as_non_root is False:
            risks.append(f"{prefix} runAsNonRoot=false")
        if security.read_only_root_filesystem is False:
            risks.append(f"{prefix} readOnlyRootFilesystem=false")
        if security.capabilities_add:
            risks.append(
                f"{prefix} capabilities={','.join(security.capabilities_add)}"
            )
    return tuple(risks)


def _analyze_scc(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    if not ctx.workloads:
        return
    scc_by_name = {scc.name: scc for scc in ctx.security_context_constraints}
    for workload in ctx.workloads:
        service_account = _workload_service_account(workload)
        effective_names = tuple(sorted({
            placement.effective_scc
            for placement in workload.placements
            if placement.effective_scc
        }))
        if not effective_names:
            candidate_sccs: tuple[SecurityContextConstraintsSpec, ...] = ()
            if not ctx.security_context_constraints:
                detail = "SCC efetiva não registrada e objetos SCC ausentes no snapshot"
                evidence = (
                    EvidenceItem(
                        description="Cadeia de SCC",
                        value=(
                            f"{workload.kind}/{workload.name} -> "
                            f"ServiceAccount/{ctx.namespace}/{service_account} -> SCC não coletada"
                        ),
                    ),
                )
            else:
                candidate_sccs = tuple(
                    scc
                    for scc in ctx.security_context_constraints
                    if _scc_subject_matches(scc, ctx.namespace, service_account)
                )
                detail = (
                    "SCC efetiva não registrada nos Pods; "
                    + (
                        "SCC(s) autorizada(s) candidata(s): "
                        + ", ".join(scc.name for scc in candidate_sccs)
                        if candidate_sccs
                        else "nenhuma SCC candidata pode ser resolvida"
                    )
                )
                evidence = (
                    EvidenceItem(
                        description="Cadeia de SCC",
                        value=(
                            f"{workload.kind}/{workload.name} -> "
                            f"ServiceAccount/{ctx.namespace}/{service_account} -> "
                            "SCC efetiva não observada"
                        ),
                    ),
                )
            builder.add(
                category="SCC",
                severity=Severity.MEDIUM,
                confidence=Confidence.LOW,
                rule_id="SCC-EFFECTIVE-UNRESOLVED-001",
                rule_version=SECURITY_RULE_VERSION,
                namespace=ctx.namespace,
                workload=workload.name,
                analysis=f"Não foi possível determinar a SCC efetiva: {detail}.",
                impact="UID/GID, capabilities e acesso ao host não podem ser confirmados.",
                recommendation=(
                    "Coletar Pods com a anotação openshift.io/scc e os SCCs completos."
                ),
                limitation=(
                    "Autorização de uso de SCC não prova qual SCC o admission selecionou."
                ),
                evidence=evidence,
                sources=_unique_sources(
                    workload.source,
                    workload.provenance,
                    tuple(placement.source for placement in workload.placements),
                    tuple(scc.source for scc in candidate_sccs),
                ),
            )
            continue

        for name in effective_names:
            scc = scc_by_name.get(name)
            pod_sources = tuple(
                placement.source
                for placement in workload.placements
                if placement.effective_scc == name
            )
            chain = (
                f"{workload.kind}/{workload.name} -> "
                f"ServiceAccount/{ctx.namespace}/{service_account} -> "
                f"Pod annotation openshift.io/scc={name} -> SecurityContextConstraints/{name}"
            )
            if scc is None:
                builder.add(
                    category="SCC",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    rule_id="SCC-DEFINITION-UNRESOLVED-001",
                    rule_version=SECURITY_RULE_VERSION,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    analysis=(
                        f"A SCC efetiva `{name}` foi observada no Pod, mas sua definição "
                        "não está disponível."
                    ),
                    impact="As restrições efetivas de UID, GID, capabilities e host não são conhecidas.",
                    recommendation="Coletar a definição do SecurityContextConstraints observado.",
                    evidence=(
                        EvidenceItem(description="Cadeia de SCC", value=chain),
                    ),
                    sources=_unique_sources(
                        workload.source, workload.provenance, pod_sources
                    ),
                )
                continue

            risks = _scc_risks(scc) + _workload_scc_risks(workload)
            if not risks:
                continue
            severity = (
                Severity.CRITICAL
                if any(
                    token in risks
                    for token in (
                        "privileged=true",
                        "hostNetwork=true",
                        "hostPID=true",
                        "hostIPC=true",
                    )
                )
                or any("privileged=true" in risk for risk in risks)
                else Severity.HIGH
            )
            builder.add(
                category="SCC",
                severity=severity,
                confidence=Confidence.HIGH,
                rule_id="SCC-PRIVILEGE-001",
                rule_version=SECURITY_RULE_VERSION,
                namespace=ctx.namespace,
                workload=workload.name,
                analysis=(
                    f"A SCC efetiva `{name}` permite ou recebe configurações de "
                    f"segurança elevadas para `{workload.name}`."
                ),
                impact=(
                    "UID/GID, capabilities ou acesso ao host podem exceder o "
                    "princípio do menor privilégio."
                ),
                recommendation=(
                    "Restringir a SCC e o securityContext do workload; proibir UID 0, "
                    "host namespaces, privileged, capabilities desnecessárias e políticas RunAsAny."
                ),
                limitation=(
                    "A definição da SCC é combinada com a configuração declarada "
                    "do workload e a anotação do Pod do snapshot."
                ),
                evidence=(
                    EvidenceItem(description="Cadeia de SCC", value=chain),
                    EvidenceItem(
                        description="Controles permissivos ou declarados",
                        value="; ".join(risks),
                        field_path="spec.template.spec.securityContext / container.securityContext / SCC",
                        file_path=scc.source.file_path,
                    ),
                ),
                sources=_unique_sources(
                    workload.source,
                    workload.provenance,
                    pod_sources,
                    scc.source,
                ),
            )


def _matches_selector(selector: LabelSelectorSpec, labels: dict[str, str]) -> bool:
    if any(labels.get(key) != value for key, value in selector.match_labels.items()):
        return False
    for expression in selector.match_expressions:
        key = str(expression.get("key", ""))
        operator = str(expression.get("operator", ""))
        values = tuple(str(item) for item in expression.get("values") or [])
        if operator == "In" and labels.get(key) not in values:
            return False
        if operator == "NotIn" and (
            key in labels and labels[key] in values
        ):
            return False
        if operator == "Exists" and key not in labels:
            return False
        if operator == "DoesNotExist" and key in labels:
            return False
        if operator not in {"In", "NotIn", "Exists", "DoesNotExist"}:
            return False
    return True


def _workload_labels(workload: Workload) -> dict[str, str]:
    labels = dict(workload.pod_template_labels)
    for placement in workload.placements:
        if placement.pod_labels:
            labels = {**labels, **placement.pod_labels}
            break
    return labels


def _broad_rule_reason(rule: NetworkPolicyRuleSpec) -> tuple[str, ...]:
    reasons: list[str] = []
    if not rule.peers:
        reasons.append("todos os peers")
    for peer in rule.peers:
        if peer.ip_block in {"0.0.0.0/0", "::/0"}:
            reasons.append(f"ipBlock={peer.ip_block}")
        if (
            peer.namespace_selector is not None
            and not peer.namespace_selector.match_labels
            and not peer.namespace_selector.match_expressions
        ):
            reasons.append("todos os namespaces")
    return tuple(reasons)


def _selector_summary(selector: LabelSelectorSpec) -> str:
    parts = [
        f"{key}={value}" for key, value in sorted(selector.match_labels.items())
    ]
    parts.extend(
        f"{expression.get('key')} {expression.get('operator')} "
        f"{','.join(str(item) for item in expression.get('values') or [])}".strip()
        for expression in selector.match_expressions
    )
    return ", ".join(parts) if parts else "*"


def _policy_rule_summary(rule: NetworkPolicyRuleSpec) -> str:
    if not rule.peers:
        peers = "peers=*"
    else:
        peers_parts: list[str] = []
        for peer in rule.peers:
            peer_parts: list[str] = []
            if peer.namespace_selector is not None:
                peer_parts.append(
                    f"namespaceSelector={_selector_summary(peer.namespace_selector)}"
                )
            if peer.pod_selector is not None:
                peer_parts.append(
                    f"podSelector={_selector_summary(peer.pod_selector)}"
                )
            if peer.ip_block:
                exceptions = (
                    f" except={','.join(peer.except_cidrs)}"
                    if peer.except_cidrs
                    else ""
                )
                peer_parts.append(f"ipBlock={peer.ip_block}{exceptions}")
            peers_parts.append("&".join(peer_parts) or "peer=*")
        peers = "; ".join(peers_parts)
    return f"{peers}; {_port_summary(rule)}"


def _port_summary(rule: NetworkPolicyRuleSpec) -> str:
    if not rule.ports:
        return "todas as portas/protocolos"
    values: list[str] = []
    for port in rule.ports:
        protocol = port.protocol or "TCP"
        value = str(port.port) if port.port is not None else "*"
        if port.end_port is not None:
            value = f"{value}-{port.end_port}"
        values.append(f"{protocol}/{value}")
    return ", ".join(values)


def _direction_policies(
    workload: Workload,
    policies: tuple[NetworkPolicySpec, ...],
    direction: str,
) -> tuple[NetworkPolicySpec, ...]:
    labels = _workload_labels(workload)
    return tuple(
        policy
        for policy in policies
        if policy.namespace == workload.namespace
        and direction in policy.policy_types
        and _matches_selector(policy.pod_selector, labels)
    )


def _analyze_network_policies(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    if not ctx.workloads:
        return
    if not ctx.network_policies:
        builder.add(
            category="NETPOL",
            severity=Severity.HIGH,
            confidence=Confidence.LOW,
            rule_id="NETPOL-COLLECTION-001",
            rule_version=SECURITY_RULE_VERSION,
            namespace=ctx.namespace,
            analysis=(
                "Nenhuma NetworkPolicy foi coletada para os workloads do namespace."
            ),
            impact=(
                "Ingress e egress isolados não podem ser confirmados; o snapshot não "
                "autoriza interpretar a ausência como política segura."
            ),
            recommendation=(
                "Confirmar a completude da coleta e definir políticas ingress/egress "
                "com default-deny e exceções explícitas."
            ),
            limitation=(
                "Sem artefatos e status de implementação do CNI, a análise não "
                "afirma que todo tráfego é permitido."
            ),
            evidence=(
                EvidenceItem(
                    description="Cadeia de política",
                    value=(
                        f"Namespace/{ctx.namespace} -> Pods dos workloads -> "
                        "NetworkPolicy não coletada"
                    ),
                ),
            ),
            sources=tuple(workload.source for workload in ctx.workloads),
        )
        return

    for workload in ctx.workloads:
        matched: dict[str, tuple[NetworkPolicySpec, ...]] = {
            direction: _direction_policies(
                workload, ctx.network_policies, direction
            )
            for direction in ("Ingress", "Egress")
        }
        for direction in ("Ingress", "Egress"):
            policies = matched[direction]
            if not policies:
                builder.add(
                    category="NETPOL",
                    severity=Severity.HIGH if direction == "Ingress" else Severity.MEDIUM,
                    confidence=Confidence.HIGH,
                    rule_id=f"NETPOL-{direction.upper()}-UNCOVERED-001",
                    rule_version=SECURITY_RULE_VERSION,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    analysis=(
                        f"Os Pods de `{workload.name}` não são selecionados por "
                        f"NetworkPolicy de {direction.lower()} no snapshot."
                    ),
                    impact=(
                        "Não há isolamento declarado dessa direção para o Pod; o "
                        "comportamento final depende do CNI."
                    ),
                    recommendation=(
                        f"Adicionar cobertura {direction.lower()} por NetworkPolicy "
                        "com default-deny e regras mínimas."
                    ),
                    limitation=(
                        "A cobertura foi avaliada somente para políticas do namespace "
                        "e labels dos Pods disponíveis."
                    ),
                    evidence=(
                        EvidenceItem(
                            description="Cadeia de política",
                            value=(
                                f"{workload.kind}/{workload.name} -> "
                                f"Pods namespace={ctx.namespace}, "
                                f"labels={_workload_labels(workload)} -> "
                                f"sem NetworkPolicy {direction}"
                            ),
                        ),
                    ),
                    sources=_unique_sources(
                        workload.source,
                        workload.provenance,
                        tuple(placement.source for placement in workload.placements),
                        tuple(policy.source for policy in ctx.network_policies),
                    ),
                )
                continue

            rules = tuple(
                rule
                for policy in policies
                for rule in (
                    policy.ingress if direction == "Ingress" else policy.egress
                )
            )
            chain_names = ", ".join(policy.name for policy in policies)
            if not rules:
                builder.add(
                    category="NETPOL",
                    severity=Severity.INFO,
                    confidence=Confidence.HIGH,
                    rule_id=f"NETPOL-{direction.upper()}-DEFAULT-DENY-001",
                    rule_version=SECURITY_RULE_VERSION,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    analysis=(
                        f"`{workload.name}` possui default-deny de {direction.lower()} "
                        "declarado pelas políticas selecionadas."
                    ),
                    evidence=(
                        EvidenceItem(
                            description="Cadeia de política",
                            value=(
                                f"{workload.kind}/{workload.name} -> "
                                f"NetworkPolicy[{chain_names}] -> default-deny {direction}"
                            ),
                        ),
                    ),
                    sources=_unique_sources(
                        workload.source,
                        tuple(policy.source for policy in policies),
                    ),
                )
            else:
                builder.add(
                    category="NETPOL",
                    severity=Severity.INFO,
                    confidence=Confidence.HIGH,
                    rule_id=f"NETPOL-{direction.upper()}-COVERED-001",
                    rule_version=SECURITY_RULE_VERSION,
                    namespace=ctx.namespace,
                    workload=workload.name,
                    analysis=(
                        f"`{workload.name}` é coberto por NetworkPolicy de "
                        f"{direction.lower()} com regras explícitas."
                    ),
                    evidence=(
                        EvidenceItem(
                            description="Cadeia de política",
                            value=(
                                f"{workload.kind}/{workload.name} -> "
                                f"NetworkPolicy[{chain_names}] -> "
                                f"{len(rules)} regra(s) {direction.lower()}"
                            ),
                        ),
                        EvidenceItem(
                            description="Seletores, peers, portas e protocolos",
                            value=" | ".join(
                                _policy_rule_summary(rule) for rule in rules
                            ),
                            field_path=f"spec.{direction.lower()}",
                        ),
                    ),
                    sources=_unique_sources(
                        workload.source,
                        tuple(policy.source for policy in policies),
                    ),
                )

                for policy in policies:
                    policy_rules = (
                        policy.ingress if direction == "Ingress" else policy.egress
                    )
                    for index, rule in enumerate(policy_rules, start=1):
                        reasons = _broad_rule_reason(rule)
                        if not reasons:
                            continue
                        builder.add(
                            category="NETPOL",
                            severity=Severity.HIGH,
                            confidence=Confidence.HIGH,
                            rule_id=f"NETPOL-{direction.upper()}-BROAD-ALLOW-001",
                            rule_version=SECURITY_RULE_VERSION,
                            namespace=ctx.namespace,
                            workload=workload.name,
                            analysis=(
                                f"A regra {index} da NetworkPolicy `{policy.name}` "
                                f"permite uma faixa ampla de {direction.lower()}."
                            ),
                            impact=(
                                "A regra pode reduzir significativamente o efeito "
                                "do isolamento declarado."
                            ),
                            recommendation=(
                                "Restringir podSelector, namespaceSelector, ipBlock, "
                                "portas e protocolos às origens/destinos necessários."
                            ),
                            evidence=(
                                EvidenceItem(
                                    description="Cadeia de política",
                                    value=(
                                        f"{workload.kind}/{workload.name} -> "
                                        f"NetworkPolicy/{policy.name} -> "
                                        f"{direction} regra {index}"
                                    ),
                                ),
                                EvidenceItem(
                                    description="Escopo permitido",
                                    value=f"{'; '.join(reasons)}; {_port_summary(rule)}",
                                    field_path=(
                                        f"spec.{direction.lower()}[{index - 1}]"
                                    ),
                                    file_path=policy.source.file_path,
                                ),
                            ),
                            sources=_unique_sources(
                                workload.source, policy.source
                            ),
                        )


def analyze_security(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    """Executa RBAC, SCC e NetworkPolicy sobre o snapshot normalizado."""
    _analyze_rbac(ctx, builder)
    _analyze_scc(ctx, builder)
    _analyze_network_policies(ctx, builder)
