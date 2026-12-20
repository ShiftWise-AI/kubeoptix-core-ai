"""Testes de agrupamento de findings RES-* no relatório."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Finding, Severity
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.report.finding_groups import (
    finding_subtype,
    group_identical_res_findings,
    semantic_finding_template,
)
from kubeoptix_core_ai.report.markdown import (
    MarkdownReportGenerator,
    _SourceRegistry,
    _action_plan_table,
    _prioritized_findings_section,
)
from kubeoptix_core_ai.models.workload import Workload
from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from tests.conftest import EXAMPLE_NAMESPACE

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("locale", ["pt-BR", "en-US", "es-ES", "it-IT"])
def test_action_plan_resolves_log_workload_and_missing_recommendation(locale: str) -> None:
    source = DataSourceRef(
        file_path="/tmp/dashboard.yaml", resource_kind="StatefulSet",
        resource_name="dashboard", namespace="ns",
    )
    workload = Workload(
        namespace="ns", name="dashboard", app_group="dashboard", kind="StatefulSet",
        source=source,
    )
    finding = Finding(
        id="RES-LOG-001", category="LOG", severity=Severity.HIGH,
        confidence=Confidence.HIGH, namespace="ns", workload="dashboard",
        analysis="Sinal em logs.", evidence=(EvidenceItem(description="logs"),),
    )

    plan = translate_report(_action_plan_table((finding,), {}, locale, (workload,)), locale)

    assert "`StatefulSet/dashboard`" in plan
    assert "| — |" not in plan
    assert "Recursos: —" not in plan


def test_action_plan_extracts_and_deduplicates_resources_per_occurrence() -> None:
    findings = tuple(
        Finding(
            id=f"RES-LOG-{index:03d}", category="LOG", severity=Severity.HIGH,
            confidence=Confidence.HIGH, namespace="ns", analysis="Log signal",
            recommendation="Investigar logs.",
            evidence=(EvidenceItem(description="referências", value=value),),
        )
        for index, value in enumerate((
            "involved=StatefulSet/dashboard, StatefulSet/dashboard",
            "involved=Deployment/api",
        ), start=1)
    )

    plan = _action_plan_table(findings, {})

    assert plan.count("`StatefulSet/dashboard`") == 1
    assert plan.count("`Deployment/api`") == 1


def test_action_plan_does_not_extract_resources_from_sensitive_evidence() -> None:
    finding = Finding(
        id="RES-LOG-001", category="LOG", severity=Severity.HIGH,
        confidence=Confidence.HIGH, namespace="ns", analysis="Log signal",
        evidence=(EvidenceItem(description="password", value="Secret/private-value"),),
    )

    plan = _action_plan_table((finding,), {})

    assert "private-value" not in plan
    assert "Não identificado na coleta" in plan


@pytest.fixture
def plfat_like_tree(tmp_path: Path) -> tuple[Path, Path]:
    """Dois workloads idênticos para gerar findings RES-* duplicados."""
    base = tmp_path / "metadados"
    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")

    for workload_name in ("app-a", "app-b"):
        ns = base / EXAMPLE_NAMESPACE
        app = ns / "apps" / workload_name
        (app / "deployments").mkdir(parents=True)
        deployment = FIXTURES / "deployment_backend_acesso_app.yaml"
        content = deployment.read_text(encoding="utf-8")
        content = content.replace("backend-acesso-app", workload_name)
        (app / "deployments" / f"{workload_name}.yaml").write_text(
            content, encoding="utf-8"
        )

    return base, nodes


def test_group_identical_res_findings_merges_same_pattern(
    plfat_like_tree: tuple[Path, Path],
) -> None:
    base, nodes = plfat_like_tree
    config = AnalyzerConfig(workloads_base=base, worknodes_path=nodes)
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    res_findings = [f for f in bundle.analysis.findings if f.id.startswith("RES-")]

    groups = group_identical_res_findings(bundle.analysis.findings)
    grouped_res = [g for g in groups if len(g) > 1 and g[0].id.startswith("RES-")]

    assert res_findings
    assert grouped_res, "esperado ao menos um grupo RES-* com múltiplos workloads"

    for group in grouped_res:
        categories = {item.category for item in group}
        severities = {item.severity for item in group}
        assert len(categories) == 1
        assert len(severities) == 1


def test_markdown_prioritizes_each_res_finding(
    plfat_like_tree: tuple[Path, Path],
) -> None:
    base, nodes = plfat_like_tree
    config = AnalyzerConfig(workloads_base=base, worknodes_path=nodes)
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE)
    md = MarkdownReportGenerator().generate(bundle)

    assert "## 14. Findings priorizados" in md
    findings_section = md.split("## 14. Findings priorizados", 1)[1].split(
        "## 15. Plano de ação", 1
    )[0]
    assert all(finding.id in findings_section for finding in bundle.analysis.findings)
    assert findings_section.count("### RES-") < len(
        [finding for finding in bundle.analysis.findings if finding.id.startswith("RES-")]
    )
    assert "Containers sem `livenessProbe` configurada (2 ocorrências)" in findings_section
    assert "variantes agrupadas" not in findings_section
    assert str(base) not in findings_section


def test_grouped_format_lists_per_workload_evidence() -> None:
    template = dict(
        category="PROBE",
        severity=Severity.MEDIUM,
        confidence=Confidence.HIGH,
        namespace="ns",
        impact="Impacto.",
        recommendation="Adicionar livenessProbe.",
    )
    findings = tuple(
        Finding(
            id=f"RES-PROBE-{idx:03d}",
            workload=name,
            container="sidecar",
            analysis="O container `sidecar` não define livenessProbe.",
            evidence=(
                EvidenceItem(
                    description="livenessProbe ausente",
                    container="sidecar",
                    file_path=f"/app/data/assessment/apps/__no_app__/{name}.yaml",
                ),
                EvidenceItem(
                    description="Secret token observado",
                    value="do-not-include",
                ),
            ),
            sources=(DataSourceRef(
                resource_kind="Deployment",
                resource_name=name,
                file_path=f"/app/data/assessment/apps/{name}/{name}.yaml",
            ),),
            **template,
        )
        for idx, name in enumerate(("alpha", "beta"), start=1)
    )

    sources = _SourceRegistry()
    rendered = _prioritized_findings_section(findings, sources, "pt-BR", ())
    assert "2 ocorrências agrupadas:** `RES-PROBE-001`, `RES-PROBE-002`" in rendered
    assert "…" not in rendered
    assert "`Deployment/alpha` (container: `sidecar`), `Deployment/beta` (container: `sidecar`)" in rendered
    assert "**Análise**\n\nContainers sem `livenessProbe` configurada" in rendered
    assert "/app/data/assessment" not in rendered
    assert "__no_app__" in sources.table()
    assert "do-not-include" not in rendered
    assert "[redigido]" in rendered


def test_group_identical_ml_findings_renders_compact_table() -> None:
    template = dict(
        category="MLSIM",
        severity=Severity.INFO,
        confidence=Confidence.MEDIUM,
        namespace="ns",
        impact="Candidatos para comparação.",
        recommendation="Investigar diferenças de tráfego.",
    )
    findings = tuple(
        Finding(
            id=f"ML-MLSIM-{idx:03d}",
            evidence=(
                EvidenceItem(
                    description="Par de workloads",
                    value=f"{left} ↔ {right}",
                ),
                EvidenceItem(
                    description="Similaridade de cosseno",
                    value="0.990",
                ),
            ),
            analysis=(
                f"Os workloads `{left}` e `{right}` apresentam perfil de "
                "features estruturadas muito similar (cosseno 99.0%) no namespace."
            ),
            **template,
        )
        for idx, (left, right) in enumerate(
            (("app-a", "app-b"), ("app-c", "app-d"), ("app-e", "app-f")),
            start=1,
        )
    )

    groups = group_identical_res_findings(findings)
    assert len(groups) == 1
    assert len(groups[0]) == 3

    rendered = _prioritized_findings_section(findings, _SourceRegistry(), "pt-BR", ())
    assert "| ID | Recursos afetados | Evidência |" in rendered
    assert "`ML-MLSIM-001`" in rendered
    assert "`ML-MLSIM-003`" in rendered
    assert rendered.count("**Recomendação**") == 1
    assert "3 ocorrências agrupadas" in rendered
    assert "Investigar diferenças de tráfego." in rendered


def test_warning_cards_keep_reasons_and_severities_separate() -> None:
    findings = tuple(
        Finding(
            id=f"RES-EVENT-{index:03d}",
            category="EVENT",
            rule_id="EVENT-WARNING",
            severity=severity,
            confidence=Confidence.HIGH,
            namespace="ns",
            workload="api",
            analysis=f"1 Evento(s) Warning `{reason}` em `Pod/api-{index}` (contagem acumulada 1).",
            evidence=(
                EvidenceItem(description="Evento Warning agregado", value=f"reason={reason}, involved=Pod/api-{index}"),
            ),
        )
        for index, (reason, severity) in enumerate(
            (("BackOff", Severity.HIGH), ("BackOff", Severity.HIGH),
             ("FailedMount", Severity.HIGH), ("BackOff", Severity.LOW)), 1,
        )
    )
    rendered = _prioritized_findings_section(findings, _SourceRegistry(), "pt-BR", ())
    cards = rendered.split("### RES-EVENT-")[1:]
    assert len(cards) == 3
    assert all("| Categoria | Severidade | Confiança | Estado da evidência | Ocorrências |" in card for card in cards)
    assert "2 ocorrências agrupadas" in cards[0]
    assert "`Pod/api-1`, `Pod/api-2`" in cards[0]
    assert "FailedMount" not in cards[0]
    assert "BackOff" not in cards[1]


@pytest.mark.parametrize(
    ("rule_id", "category", "evidence_description", "evidence_value", "expected_subtype"),
    [
        ("PROBE-READINESS-CONFIGURATION", "PROBE", "Configuração da readinessProbe", "timeoutSeconds=15 | periodSeconds=10", "PROBE_INVALID_CONFIG"),
        ("PROBE-LIVENESS-EVENT", "PROBE", "Evento de falha de probe", "reason=Unhealthy, message=Liveness probe failed: connection refused", "PROBE_RUNTIME_FAILURE"),
        ("PROBE-STARTUP-MISSING", "PROBE", "startupProbe ausente", "", "STARTUP_MISSING"),
        ("NETPOL-INGRESS-BROAD-ALLOW-001", "NETPOL", "Peers permitidos", "peers=*", "NETPOL_INGRESS_PERMISSIVE"),
        ("NETPOL-EGRESS-BROAD-ALLOW-001", "NETPOL", "Destinos permitidos", "ipBlock=0.0.0.0/0", "NETPOL_EGRESS_PERMISSIVE"),
        ("NETPOL-INGRESS-UNCOVERED-001", "NETPOL", "Cobertura de Ingress", "Nenhuma NetworkPolicy cobre o workload", "NETPOL_INGRESS_MISSING"),
        ("RBAC-BINDING-UNRESOLVED-001", "RBAC", "Binding referenciado", "ClusterRole=system:image-puller não coletado", "RBAC_UNRESOLVED_REFERENCE"),
        ("RBAC-CHAIN-UNRESOLVED-001", "RBAC", "Cadeia referenciada", "Role ausente no snapshot", "RBAC_UNRESOLVED_REFERENCE"),
        ("SECRET-REFERENCE-UNRESOLVED", "SECRET", "Secret referenciado", "Secret=my-secret não foi encontrado no inventário", "SECRET_UNRESOLVED_REFERENCE"),
    ],
)
def test_finding_subtype_matches_rule_and_evidence(
    rule_id: str,
    category: str,
    evidence_description: str,
    evidence_value: str,
    expected_subtype: str,
) -> None:
    finding = Finding(
        id=f"RES-{category}-001",
        category=category,
        rule_id=rule_id,
        severity=Severity.MEDIUM,
        confidence=Confidence.HIGH,
        namespace="ns",
        workload="app",
        analysis="Texto base do finding.",
        evidence=(
            EvidenceItem(
                description=evidence_description,
                value=evidence_value,
            ),
        ),
    )

    assert finding_subtype(finding) == expected_subtype


def test_semantic_templates_do_not_claim_confirmed_risk_for_unresolved_objects() -> None:
    rbac = Finding(
        id="RES-RBAC-001",
        category="RBAC",
        rule_id="RBAC-BINDING-UNRESOLVED-001",
        severity=Severity.LOW,
        confidence=Confidence.LOW,
        namespace="ns",
        workload="app",
        analysis="Nenhum objeto RBAC foi resolvido.",
        evidence=(
            EvidenceItem(
                description="Objeto referenciado",
                value="ClusterRole/system:image-puller ausente no snapshot",
            ),
        ),
    )
    secret = Finding(
        id="RES-SECRET-008",
        category="SECRET",
        rule_id="SECRET-REFERENCE-UNRESOLVED",
        severity=Severity.INFO,
        confidence=Confidence.LOW,
        namespace="ns",
        workload="app",
        analysis="O Secret referenciado não foi encontrado no inventário coletado.",
        evidence=(
            EvidenceItem(
                description="Referência a Secret",
                value="Secret=registry-credentials não foi coletado",
            ),
        ),
    )

    rbac_text = semantic_finding_template(rbac, "pt-BR")
    secret_text = semantic_finding_template(secret, "pt-BR")

    assert "não pode ser resolvido" in rbac_text
    assert "concede acesso" not in rbac_text
    assert "não pode ser resolvida" in secret_text
    assert "exposição ou o uso inseguro" in secret_text
