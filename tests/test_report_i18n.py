from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from kubeoptix_core_ai.errors import ConfigurationError
from kubeoptix_core_ai.i18n_messages import MESSAGES
from kubeoptix_core_ai.models.finding import (
    Confidence,
    EvidenceItem,
    Finding,
    Severity,
)
from kubeoptix_core_ai.report import i18n
from kubeoptix_core_ai.report.markdown import (
    _acceptance_criterion,
    _action_plan_table,
    _ml_insights_section,
    _ml_scope_labels,
    _recommendations_list,
    generate_markdown_slug,
)
from kubeoptix_core_ai.visualization.builders import _localize_numeric
from kubeoptix_core_ai.visualization.models import ChartDataset, ChartPoint, ChartSeries


def test_chart_catalog_has_all_keys_in_every_locale() -> None:
    catalog = i18n.CHARTS_AND_CAPTIONS
    assert set(catalog) == set(i18n.SUPPORTED_LOCALES)
    expected_keys = {
        "common": {
            "caption_prefix", "not_applicable_no_workloads", "not_applicable_no_quota",
        },
        "severity_legend": {"critical", "high", "medium", "low", "info"},
        "event_chain_svg": {
            "subtitle", "critical_badge", "warning_badge", "info_badge",
        },
        "section5_svg": {
            "sizing_title", "sizing_subtitle", "cpu_panel_title", "mem_panel_title",
            "legend_request", "legend_limit", "no_req_lim_badge", "quota_title",
            "quota_subtitle", "quota_leg_normal", "quota_leg_warn", "quota_leg_crit",
            "quota_leg_threshold",
        },
        "section14": {
            "s14_title", "sub_ml_title", "sub_ml_intro", "sub_findings_title", "ml_svg_title",
            "ml_svg_subtitle", "kmeans_title", "kmeans_leg_group",
            "kmeans_leg_singleton", "kmeans_leg_outside", "kmeans_features_note", "fleet_title",
            "fleet_leg_band", "fleet_leg_median", "fleet_leg_outlier",
            "fleet_leg_deviation",
        },
        "figures": {
            "fig_findings_pareto", "fig_workload_scorecard", "fig_capacity",
            "fig_qos", "fig_workload_sizing", "fig_quota_saturation",
            "fig_network_exposure", "fig_certificate_dashboard", "fig_event_chain",
            "fig_arch", "fig_proposed_ns", "fig_ml_insights",
            "fig_ml_insights_local_only",
        },
    }
    for messages in catalog.values():
        assert set(messages) == set(expected_keys)
        assert set(messages["common"]) == expected_keys["common"]
        assert set(messages["severity_legend"]) == expected_keys["severity_legend"]
        assert set(messages["event_chain_svg"]) == expected_keys["event_chain_svg"]
        assert set(messages["section5_svg"]) == expected_keys["section5_svg"]
        assert set(messages["section14"]) == expected_keys["section14"]
        assert set(messages["figures"]) == expected_keys["figures"]
        for section in (
            messages["common"], messages["severity_legend"], messages["event_chain_svg"],
            messages["section5_svg"], messages["section14"],
        ):
            assert all(section.values())
        for figure in messages["figures"].values():
            assert set(figure) == {"alt", "caption"}
            assert all(figure.values())


def test_report_message_catalog_has_strict_locale_parity() -> None:
    for key, translations in MESSAGES.items():
        assert isinstance(key, str) and key
        assert len(translations) == len(i18n.SUPPORTED_LOCALES)
        assert all(isinstance(target, str) and target for target in translations)

    for source, translations in i18n.REPORT_MESSAGES.items():
        assert isinstance(source, str) and source
        assert isinstance(translations, tuple)
        assert len(translations) == 3
        assert all(isinstance(target, str) and target for target in translations)

    for source, translations in i18n.REPORT_PATTERNS:
        assert isinstance(source, str) and source
        assert len(translations) == 3
        assert all(isinstance(target, str) and target for target in translations)

    for locale_catalog in i18n._REPORT_CATALOGS.values():
        assert set(locale_catalog) == set(i18n.REPORT_MESSAGES)


@pytest.mark.parametrize(
    ("locale", "number", "percent", "severity", "ready"),
    [
        ("en-US", "23,571.95", "1.15%", "🟠 HIGH", "🟢 Ready"),
        ("pt-BR", "23.571,95", "1,15%", "🟠 ALTO", "🟢 Pronto"),
        ("es-ES", "23.571,95", "1,15%", "🟠 ALTO", "🟢 Listo"),
        ("it-IT", "23.571,95", "1,15%", "🟠 ALTO", "🟢 Pronto"),
    ],
)
def test_locale_formatting_and_semantic_labels(
    locale: str, number: str, percent: str, severity: str, ready: str,
) -> None:
    assert i18n.format_locale_number(Decimal("23571.95"), locale) == number
    assert i18n.format_locale_percent(Decimal("1.15"), locale) == percent
    assert i18n.format_locale_datetime(
        datetime(2026, 12, 11, 11, 35, tzinfo=timezone(timedelta(hours=-3))), locale
    ) == "2026-12-11 14:35 UTC"
    assert i18n.semantic_label("HIGH", locale) == severity
    assert i18n.semantic_label("ready", locale) == ready
    assert i18n.semantic_label("INFO", locale).startswith("🔵 ")
    assert i18n.semantic_label("missing", locale).startswith("⚪ ")


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en-US", "environment=unspecified"),
        ("es-ES", "ambiente=no especificado"),
        ("it-IT", "ambiente=non specificato"),
    ],
)
def test_unspecified_fleet_environment_is_localized(locale: str, expected: str) -> None:
    assert i18n.translate_report("ambiente=unspecified", locale) == expected


def test_locale_formatting_rejects_ambiguous_time_and_unknown_locale() -> None:
    with pytest.raises(ValueError):
        i18n.format_locale_datetime(datetime(2026, 1, 1), "en-US")
    with pytest.raises(ConfigurationError):
        i18n.format_locale_number(1, "fr-FR")


@pytest.mark.parametrize(
    ("locale", "labels"),
    [
        ("en-US", ("🔴 CRITICAL", "🟠 HIGH", "🟡 MEDIUM", "🔵 LOW", "🟢 Enabled", "🟢 Ready", "⚪ Unavailable")),
        ("pt-BR", ("🔴 CRÍTICO", "🟠 ALTO", "🟡 MÉDIO", "🔵 BAIXO", "🟢 Ativo", "🟢 Pronto", "⚪ Indisponível")),
        ("es-ES", ("🔴 CRITICO", "🟠 ALTO", "🟡 MEDIO", "🔵 BAJO", "🟢 Activo", "🟢 Listo", "⚪ No disponible")),
        ("it-IT", ("🔴 CRITICO", "🟠 ALTO", "🟡 MEDIO", "🔵 BASSO", "🟢 Attivo", "🟢 Pronto", "⚪ Non disponibile")),
    ],
)
def test_all_semantic_tokens_match_the_report_spec(locale: str, labels: tuple[str, ...]) -> None:
    keys = ("critical", "high", "medium", "low", "enabled", "ready", "unavailable")
    assert tuple(i18n.semantic_label(key, locale) for key in keys) == labels


def test_markdown_slug_matches_pandoc_for_report_headings() -> None:
    assert generate_markdown_slug("3. CPU & Memória: ação / QoS!") == "3-cpu--memória-ação--qos"
    assert generate_markdown_slug("  9.  Detalles técnicos  ") == "9-detalles-técnicos"
    assert generate_markdown_slug("Café — già / Niño (CPU_1)") == "café--già--niño-cpu_1"


@pytest.mark.parametrize(
    ("locale", "title", "scope", "prioritized"),
    [
        ("pt-BR", "Panorama estatístico e insights de ML", "Escopo estatístico", "Lista priorizada de findings"),
        ("en-US", "Statistical overview and ML insights", "Statistical scope", "Prioritized findings"),
        ("es-ES", "Panorama estadístico e insights de ML", "Alcance estadístico", "Lista priorizada de hallazgos"),
        ("it-IT", "Panoramica statistica e insight ML", "Ambito statistico", "Elenco prioritizzato dei risultati"),
    ],
)
def test_ml_insights_section_is_dynamic_pure_markdown_and_localized(
    locale: str,
    title: str,
    scope: str,
    prioritized: str,
) -> None:
    findings = (
        Finding(
            id="ML-MLANOM-001",
            category="MLANOM",
            severity=Severity.LOW,
            confidence=Confidence.MEDIUM,
            namespace="ns-a",
            workload="StatefulSet/dashboard",
            evidence=(
                EvidenceItem(description="Isolation Forest", value="decision_function=-0.047, contamination=0.1"),
                EvidenceItem(description="Features analisadas", value="cpu_request_m, replicas"),
            ),
            analysis="Anomaly",
        ),
        Finding(
            id="ML-MLCLUST-001",
            category="MLCLUST",
            severity=Severity.INFO,
            confidence=Confidence.MEDIUM,
            namespace="ns-a",
            evidence=(
                EvidenceItem(description="K-Means", value="k=3, seed=42"),
                EvidenceItem(description="Composição dos grupos", value="[api, web]; [worker]"),
            ),
            analysis="Clusters",
        ),
        Finding(
            id="ML-MLSIM-001",
            category="MLSIM",
            severity=Severity.INFO,
            confidence=Confidence.MEDIUM,
            namespace="ns-a",
            evidence=(
                EvidenceItem(description="Par de workloads", value="core ↔ reporter"),
                EvidenceItem(description="Similaridade de cosseno", value="1.000 (limiar 0.90)"),
            ),
            analysis="Similar",
        ),
    )
    workloads = (
        SimpleNamespace(metrics=()),
        SimpleNamespace(metrics=()),
        SimpleNamespace(metrics=()),
    )
    rendered = _ml_insights_section(findings, workloads, locale)

    chart_text = i18n.CHARTS_AND_CAPTIONS[locale]
    figure = chart_text["figures"]["fig_ml_insights_local_only"]
    assert rendered.startswith(f"### {chart_text['section14']['sub_ml_title']}\n")
    assert chart_text["section14"]["sub_ml_intro"] in rendered
    assert f"![{figure['alt']}][fig-ml-insights]" in rendered
    assert f"_*{chart_text['common']['caption_prefix']}:* {figure['caption']}_" in rendered
    assert scope in rendered
    assert "PodMetrics" in rendered
    assert "[`ML-MLANOM-001`](#ml-mlanom-001)" in rendered
    assert "[`ML-MLCLUST-001`](#ml-mlclust-001)" in rendered
    assert "[`ML-MLSIM-001`](#ml-mlsim-001)" in rendered
    assert "-0,047" in rendered if locale in ("pt-BR", "es-ES", "it-IT") else "-0.047" in rendered
    assert _ml_scope_labels(locale)["prioritized"] == prioritized
    assert "<div" not in rendered

@pytest.mark.parametrize(
    ("locale", "event", "port", "role", "no_edges", "analysis"),
    [
        ("en-US", "Warning events", "Port", "HTTP exposure", "none evidenced", "distinct application groups"),
        ("es-ES", "Eventos Warning", "Puerto", "exposición HTTP", "ninguna evidenciada", "grupos de aplicaciones distintos"),
        ("it-IT", "Eventi Warning", "Porta", "esposizione HTTP", "nessuna rilevata", "gruppi applicativi distinti"),
    ],
)
def test_architecture_and_warning_catalog_entries(
    locale: str, event: str, port: str, role: str, no_edges: str, analysis: str,
) -> None:
    text = (
        "8. **Events Warning**: 2 grupo(s) de eventos de alta severidade (HPA, volume, crash/OOM).\n"
        "| Porta | Papel | Comunicação com outros grupos |\n"
        "| 80 | exposição HTTP | nenhuma evidenciada |\n"
        "O namespace `ns` concentra 2 workloads em grupos de aplicação distintos. "
        "Sem comunicação comprovável entre os grupos (Service selector, env, PVC ou Secret/ConfigMap dedicado), "
        "cada grupo é candidato a um namespace próprio: `ns-web`.\n"
        "Namespaces superpovoados dificultam RBAC, cotas, NetworkPolicy e o ciclo de vida independente das aplicações.\n"
        "A proposta usa evidência estática (selector, env, volumes). Tráfego real, service mesh e NetworkPolicies "
        "não estão no dump; a quebra deve ser validada com o time dono da aplicação."
    )
    result = i18n.translate_report(text, locale)
    assert event in result and f"| {port} |" in result
    assert role in result and no_edges in result and analysis in result
    assert "grupo(s)" not in result
    assert "Sem comunicação comprovável" not in result
    assert "Namespaces superpovoados" not in result
    assert "A proposta usa evidência estática" not in result
    assert "`ns`" in result and "`ns-web`" in result


@pytest.mark.parametrize("locale", ["en-US", "es-ES", "it-IT"])
def test_redistribution_prose_and_finding_recommendation_are_translated(locale: str) -> None:
    text = (
        "O namespace `ns` concentra **6 workloads** em **2 grupo(s) de aplicação**. "
        "A tabela sugere um namespace por grupo: aplicações só são unidas quando há comunicação comprovável "
        "(Service selector, `env`) ou dependência dedicada (PVC, Secret/ConfigMap de uso restrito).\n"
        "| Grupo de aplicação | Namespace sugerido | Qtd. | Workloads | Papel | Comunicação com outros grupos |\n"
        "> A comunicação residual passaria a ser entre namespaces e exige NetworkPolicy, DNS (`svc.namespace.svc`) "
        "e RBAC explícitos. Tráfego real (service mesh) não está no dump — validar antes de migrar.\n"
        "**Recomendação:** Avaliar a criação dos namespaces da tabela **Redistribuição sugerida do namespace**, "
        "mantendo juntos apenas workloads que se comunicam ou compartilham dependências dedicadas.\n"
        "2 workload(s) com papel de processamento em lote."
    )
    result = i18n.translate_report(text, locale)
    for source in (
        "grupo(s)", "A tabela sugere", "comunicação residual", "Tráfego real",
        "Avaliar a criação", "mantendo juntos", "workload(s)", "processamento em lote",
    ):
        assert source not in result
    assert "`ns`" in result and "`env`" in result and "`svc.namespace.svc`" in result


def test_portuguese_redistribution_and_warning_do_not_use_parenthesized_plurals() -> None:
    text = (
        "O namespace `ns` concentra **6 workloads** em **2 grupo(s) de aplicação**.\n"
        "**Events Warning**: 1 grupo(s) de eventos de alta severidade (HPA, volume, crash/OOM).\n"
        "2 workload(s) com papel de processamento em lote."
    )
    result = i18n.translate_report(text, "pt-BR")
    assert "grupo(s)" not in result and "workload(s)" not in result
    assert "Grupos de aplicação: **2**" in result


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("pt-BR", "Relatório de Assessment"),
        ("en-US", "Assessment Report"),
        ("es-ES", "Informe de evaluación"),
        ("it-IT", "Rapporto di valutazione"),
    ],
)
def test_report_catalogs_use_supported_bcp47_locales(
    locale: str, expected: str
) -> None:
    assert i18n.translate_report("Relatório de Assessment", locale) == expected


@pytest.mark.parametrize(
    ("locale", "no_events", "pod"),
    [
        ("en-US", "_No Events were collected", "Analyzed pod"),
        ("es-ES", "_No se recopilaron Events", "Pod analizado"),
        ("it-IT", "_Nessun Event raccolto", "Pod analizzato"),
    ],
)
def test_appendix_evidence_and_empty_state_are_localized(
    locale: str, no_events: str, pod: str,
) -> None:
    translated = i18n.translate_report(
        "_Nenhum Event coletado no dump deste namespace._\nPod analisado: `pod-a`",
        locale,
    )
    assert no_events in translated
    assert pod in translated
    assert "`pod-a`" in translated


def test_translation_does_not_replace_singular_terms_inside_plurals() -> None:
    translated = i18n.translate_report(
        "**Evidências:** Valores agregados. Referências utilizadas.",
        "it-IT",
    )

    assert translated == "**Evidenze:** Valori aggregati. Riferimenti utilizzati."
    assert "Evidenzas" not in translated
    assert "Valorees" not in translated
    assert "Riferimentos" not in translated


@pytest.mark.parametrize(
    ("locale", "label"),
    [
        ("pt-BR", "workloads sem label de aplicação"),
        ("en-US", "unlabeled workloads"),
        ("es-ES", "cargas sin etiqueta de aplicación"),
        ("it-IT", "workload senza etichetta applicazione"),
    ],
)
def test_only_logical_group_labels_translate_the_no_app_token(locale: str, label: str) -> None:
    path = "assessment/apps/__no_app__/deployments/api.yaml"
    assert i18n.app_group_label("__no_app__", locale) == label
    assert i18n.translate_report(f"`{path}`", locale) == f"`{path}`"


@pytest.mark.parametrize(
    ("locale", "localized"),
    [
        ("pt-BR", "CRÍTICO"),
        ("es-ES", "CRITICO"),
        ("it-IT", "CRITICO"),
        ("en-US", "CRITICAL"),
    ],
)
def test_severity_labels_have_no_duplicated_constants(locale: str, localized: str) -> None:
    text = "0 CRITICAL, 15 HIGH, 45 MEDIUM"
    result = i18n.translate_report(text, locale)
    assert "CRITICAL" not in result if locale != "en-US" else "CRITICAL" in result
    assert localized in result


@pytest.mark.parametrize(
    ("locale", "suffix"),
    [
        ("pt-BR", "ocorrências"),
        ("en-US", "occurrences"),
        ("es-ES", "ocurrencias"),
        ("it-IT", "occorrenze"),
    ],
)
def test_grouped_occurrence_suffix_is_idempotent(locale: str, suffix: str) -> None:
    text = f"Containers sem livenessProbe ({8} {suffix}) ({8} {suffix})"
    result = i18n.translate_report(text, locale)
    assert f"(8 {suffix}) (8 {suffix})" not in result
    assert f"(8 {suffix})" in result


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("pt-BR", "O certificado digital `tls-mldsa44` foi classificado com risco CRÍTICO"),
        ("es-ES", "El certificado digital `tls-mldsa44` se clasificó con riesgo CRITICO"),
        ("it-IT", "Il certificato digitale `tls-mldsa44` è stato classificato con rischio CRITICO"),
        ("en-US", "Digital certificate"),
    ],
)
def test_certificate_summary_is_localized(locale: str, expected: str) -> None:
    text = (
        "Digital certificate `tls-mldsa44` was classified as CRITICAL risk, "
        "with quantum resistance WEAK."
    )
    result = i18n.translate_report(text, locale)
    if locale == "en-US":
        assert "Digital certificate" in result
    else:
        assert expected in result


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("pt-BR", "K-Means (k=3) agrupou 1 workload do namespace"),
        ("en-US", "K-Means (k=3) grouped 1 namespace workload"),
        ("es-ES", "K-Means (k=3) agrupó 1 workload del namespace"),
        ("it-IT", "K-Means (k=3) ha raggruppato 1 workload del namespace"),
    ],
)
def test_single_workload_kmeans_summary_uses_singular_form(locale: str, expected: str) -> None:
    text = "K-Means (k=3) agrupou os 1 workloads do namespace em perfis numéricos: cluster 0: 1."
    translated = i18n.translate_report(text, locale)
    assert translated.startswith(expected)
    assert "1 workloads" not in translated


@pytest.mark.parametrize("locale", i18n.SUPPORTED_LOCALES)
def test_informational_certificate_summary_does_not_mix_languages(locale: str) -> None:
    text = (
        "Digital certificate `secret-a` was classified as LOW risk, "
        "with quantum resistance QUANTUM_SAFE."
    )
    translated = i18n.translate_report(text, locale)

    if locale != "en-US":
        assert "risk, with" not in translated
        assert "BAIXO risk" not in translated
        assert "BAJO risk" not in translated
        assert "BASSO risk" not in translated


@pytest.mark.parametrize(
    ("locale", "scope"),
    [
        ("pt-BR", "53 workloads em 15 namespaces"),
        ("en-US", "53 workloads in 15 namespaces"),
        ("es-ES", "53 workloads en 15 namespaces"),
        ("it-IT", "53 workload in 15 namespace"),
    ],
)
def test_fleet_scope_uses_localized_count_connector(locale: str, scope: str) -> None:
    finding = Finding(
        id="ML-MLFLEET-001",
        category="MLFLEET",
        severity=Severity.INFO,
        confidence=Confidence.MEDIUM,
        namespace="ns",
        workload="api",
        evidence=(
            EvidenceItem(description="Baseline", value="53 workloads / 15 namespaces, papel=service"),
            EvidenceItem(
                description="Feature: cpu_request_m",
                value="valor=900m, P10=100m, P50=300m, P90=700m",
            ),
        ),
        analysis="Fleet comparison",
    )

    rendered = _ml_insights_section((finding,), (SimpleNamespace(metrics=()),), locale)

    assert scope in rendered


def test_fleet_deviations_keep_their_own_baselines_and_replica_counts() -> None:
    findings = tuple(
        Finding(
            id=f"ML-MLFLEET-00{i}", category="MLFLEET", severity=Severity.INFO,
            confidence=Confidence.MEDIUM, namespace="lab", workload=name,
            evidence=(
                EvidenceItem(description="Baseline", value=f"{n} workloads / 2 namespaces, papel={role}"),
                EvidenceItem(description="Feature: replicas", value="valor=2, P10=1, P50=1, P90=1"),
            ), analysis="Fleet comparison",
        )
        for i, (name, role, n) in enumerate((("api", "service", 8), ("db", "stateful", 3)), start=1)
    )
    rendered = _ml_insights_section(findings, (), "en-US")
    lines = [line for line in rendered.splitlines() if "**Fleet percentiles" in line]
    assert len(lines) == 2
    assert "8 workloads in 2 namespaces, role=`service`" in lines[0]
    assert "api: replicas=2; P90=1;" in lines[0] and "db:" not in lines[0]
    assert "3 workloads in 2 namespaces, role=`stateful`" in lines[1]
    assert "db: replicas=2; P90=1;" in lines[1] and "api:" not in lines[1]


def test_pluralized_report_fragments_and_probe_legend_are_correct() -> None:
    assert "1 indício estatístico" in i18n.translate_report("1 indício(s) estatístico(s)", "pt-BR")
    assert "2 pods no nó" in i18n.translate_report("2 pod(s) no nó", "pt-BR")
    assert "1 unidade" in i18n.translate_report("1 unidade(s)", "pt-BR")
    assert "1 coletada" in i18n.translate_report("1 coletadas", "pt-BR")
    assert "1 indisponível" in i18n.translate_report("1 indisponíveis", "pt-BR")
    assert "_Legenda de probes" in i18n.translate_report(
        "_Legenda de probes: R = readiness, L = liveness, S = startup; 🟢 configurada, 🟠 ausente._",
        "pt-BR",
    )


def test_visualization_dataset_is_localized_before_rendering() -> None:
    dataset = ChartDataset(
        title="Distribuição de QoS",
        question="Como os workloads se distribuem entre classes QoS?",
        x_labels=("Memória",),
        x_axis_label="Recurso",
        y_axis_label="Quantidade",
        series=(
            ChartSeries(
                name="Valores",
                points=(ChartPoint(label="Memória", value=1, unit="MiB"),),
            ),
        ),
    )

    localized = _localize_numeric(dataset, "it-IT")

    assert localized.title == "Distribuzione QoS"
    assert localized.question == "Come sono distribuiti i workload tra le classi QoS?"
    assert localized.x_labels == ("Memoria",)
    assert localized.x_axis_label == "Risorsa"
    assert localized.y_axis_label == "Quantità"
    assert localized.series[0].name == "Valori"


@pytest.mark.parametrize(
    ("locale", "recommendation", "probe_criterion", "fallback_criterion"),
    [
        ("en-US", "Add a livenessProbe", "Probes respond OK", "Validate in a non-production environment"),
        ("es-ES", "Añadir una livenessProbe", "Las probes responden correctamente", "Validar en un entorno no productivo"),
        ("it-IT", "Aggiungere una livenessProbe", "Le probe rispondono correttamente", "Verificare in un ambiente non di produzione"),
    ],
)
def test_action_plan_and_recommendations_are_translated(
    locale: str, recommendation: str, probe_criterion: str, fallback_criterion: str
) -> None:
    probe = Finding(
        id="PROBE-1", category="PROBE", severity=Severity.HIGH,
        confidence=Confidence.HIGH, namespace="test", analysis="test",
        recommendation="Adicionar livenessProbe para detectar deadlocks.",
        evidence=(EvidenceItem(description="probe ausente no workload"),),
    )
    other = probe.model_copy(update={
        "id": "OTHER-1", "category": "OTHER",
        "recommendation": "Avaliar aumento de réplicas ou HPA para cargas que exigem HA.",
    })
    findings = (probe, other)
    plan = i18n.translate_report(_action_plan_table(findings, {}), locale)
    recommendations = i18n.translate_report(_recommendations_list(findings, {}), locale)

    assert recommendation in plan and recommendation in recommendations
    assert probe_criterion in plan
    assert fallback_criterion in plan
    assert "Adicionar livenessProbe" not in plan
    assert "Validar em ambiente não produtivo" not in plan


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("pt-BR", "Confirmar a referência ao Secret"),
        ("en-US", "Confirm the Secret reference"),
        ("es-ES", "Confirmar la referencia al Secret"),
        ("it-IT", "Verificare il riferimento al Secret"),
    ],
)
def test_missing_secret_action_is_localized(locale: str, expected: str) -> None:
    finding = Finding(
        id="RES-SECRET-001", category="SECRET", severity=Severity.MEDIUM,
        confidence=Confidence.HIGH, namespace="test", analysis="test",
        recommendation="Validar a evidência antes de definir uma ação.",
        evidence=(EvidenceItem(description="referência não resolvida"),),
    )

    plan = i18n.translate_report(_action_plan_table((finding,), {}, locale), locale)

    assert expected in plan
    assert "| — |" not in plan
    assert "Validar a evidência antes de definir uma ação." not in plan


@pytest.mark.parametrize("locale", ["en-US", "es-ES", "it-IT"])
@pytest.mark.parametrize(
    ("category", "rule_id"),
    [
        (category, None)
        for category in ("MEM", "PROBE", "CPU", "RES", "SCHED", "WNODE", "REPLICA", "EVENT", "OPER", "MLSTAT", "OTHER")
    ] + [("REPLICA", "REPLICA-PDB-BLOCKED"), ("REPLICA", "REPLICA-NODE-CONCENTRATION")],
)
def test_action_plan_acceptance_criteria_cover_all_categories(
    locale: str, category: str, rule_id: str | None,
) -> None:
    finding = Finding(
        id="TEST-1", category=category, rule_id=rule_id, severity=Severity.HIGH,
        confidence=Confidence.HIGH, namespace="test", analysis="test",
        evidence=(EvidenceItem(description="evidência de teste"),),
    )
    criterion = _acceptance_criterion(finding)
    translated = i18n.translate_report(criterion, locale)
    assert translated != criterion
    if category in ("SCHED", "WNODE") or rule_id == "REPLICA-NODE-CONCENTRATION":
        assert "`oc get pods -o wide`" in translated
    if rule_id == "REPLICA-PDB-BLOCKED":
        assert "`disruptionsAllowed >= 1`" in translated
        assert "`oc get pods -o wide`" not in translated
    if category == "EVENT":
        assert "`oc get events`" in translated


@pytest.mark.parametrize("locale", ["en-US", "es-ES", "it-IT"])
def test_dynamic_findings_preserve_technical_values(locale: str) -> None:
    text = (
        "O container `Memória` não define livenessProbe.\n"
        "Container `Memória` monta volume `Recurso` em `/config/Memória`.\n"
        "K-Means (k=3) agrupou os 9 workloads do namespace em perfis numéricos: cluster 0: 9.\n"
        "Adicionar livenessProbe para detectar deadlocks.\n"
        "https://example.test/Memória/Recurso\n"
        "```yaml\nname: Memória\npath: /Recurso\n"
        "O container `Memória` não define livenessProbe.\n```\n"
        "`oc get pods -o wide`"
    )
    result = i18n.translate_report(text, locale)
    assert result.count("não define") == 1
    assert "monta volume" not in result
    assert "agrupou os" not in result
    assert "`Memória`" in result
    assert "`Recurso`" in result
    assert "`/config/Memória`" in result
    assert "https://example.test/Memória/Recurso" in result
    assert (
        "```yaml\nname: Memória\npath: /Recurso\n"
        "O container `Memória` não define livenessProbe.\n```"
    ) in result
    assert "`oc get pods -o wide`" in result


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en-US", "`selector=all collected nodes, nodes=12`"),
        ("es-ES", "`selector=todos los nodos recopilados, nodos=12`"),
        ("it-IT", "`selector=tutti i nodi raccolti, nodi=12`"),
    ],
)
def test_generated_scheduling_pool_description_is_localized(locale: str, expected: str) -> None:
    assert i18n.translate_report("`selector=todos os nós coletados, nós=12`", locale) == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en-US", "`selector=env=prd, type=app, nodes=1`"),
        ("es-ES", "`selector=env=prd, type=app, nodos=1`"),
        ("it-IT", "`selector=env=prd, type=app, nodi=1`"),
    ],
)
def test_specific_scheduling_pool_is_localized(locale: str, expected: str) -> None:
    assert i18n.translate_report("`selector=env=prd, type=app, nós=1`", locale) == expected


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("pt-BR", "O certificado digital"),
        ("es-ES", "El certificado digital"),
        ("it-IT", "Il certificato digitale"),
    ],
)
def test_certificate_findings_are_localized_without_changing_classifications(
    locale: str, expected: str
) -> None:
    text = (
        "Digital certificate `secret-a` was classified as HIGH risk, "
        "with quantum resistance QUANTUM_VULNERABLE. "
        "The certificate expires within 42 days. "
        "The certificate includes a signature or public-key mechanism vulnerable to Shor's algorithm."
    )
    result = i18n.translate_report(text, locale)
    assert expected in result
    assert "`secret-a`" in result
    assert "QUANTUM_VULNERABLE" in result
    assert "HIGH" not in result
    assert "42" in result
    assert "The certificate" not in result


@pytest.mark.parametrize("language", [None, "", "pt-br", "fr-FR", 123])
def test_validate_locale_rejects_missing_empty_and_unsupported_values(
    language: object,
) -> None:
    with pytest.raises(
        ConfigurationError,
        match=rf"Locale não suportado recebido de /system-settings: {language!r}",
    ):
        i18n.validate_locale(language)


@pytest.fixture
def settings_http(monkeypatch: pytest.MonkeyPatch):
    real_client = httpx.Client

    def configure(handler: Callable[[httpx.Request], httpx.Response]) -> None:
        monkeypatch.setattr(
            i18n.httpx,
            "Client",
            lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
        )

    return configure


def test_resolve_system_locale_reads_language(settings_http) -> None:
    requested_urls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        assert request.headers["Accept"] == "application/json"
        assert request.extensions["timeout"]["read"] == 5.0
        return httpx.Response(200, json={"language": "it-IT"})

    settings_http(respond)

    assert i18n.resolve_system_locale(url="http://configurations-api:8000") == "it-IT"
    assert requested_urls == ["http://configurations-api:8000/system-settings"]


def test_resolve_system_locale_accepts_full_endpoint(
    settings_http,
) -> None:
    requested_urls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(200, json={"language": "en-US"})

    settings_http(respond)

    assert (
        i18n.resolve_system_locale(
            url="http://configurations-api:8000/system-settings"
        )
        == "en-US"
    )
    assert requested_urls == ["http://configurations-api:8000/system-settings"]


def test_resolve_system_locale_rejects_missing_language(
    settings_http,
) -> None:
    settings_http(lambda request: httpx.Response(200, json={}))

    with pytest.raises(ConfigurationError, match="Locale não suportado"):
        i18n.resolve_system_locale()


def test_resolve_system_locale_surfaces_api_unavailability(
    settings_http,
) -> None:
    def unavailable(request: httpx.Request) -> httpx.Response:
        raise OSError("connection refused")

    settings_http(unavailable)

    with pytest.raises(ConfigurationError, match="Não foi possível consultar"):
        i18n.resolve_system_locale()


def test_resolve_system_locale_surfaces_http_status_and_body(
    settings_http,
) -> None:
    settings_http(
        lambda request: httpx.Response(503, json={"message": "database unavailable"})
    )

    with pytest.raises(
        ConfigurationError,
        match=r"HTTP 503.*database unavailable",
    ):
        i18n.resolve_system_locale()


def test_resolve_system_locale_explains_missing_settings_or_endpoint(
    settings_http,
) -> None:
    settings_http(lambda request: httpx.Response(404))

    with pytest.raises(ConfigurationError) as exc_info:
        i18n.resolve_system_locale(url="http://configurations-api:8000/system-settings")

    message = str(exc_info.value)
    assert "HTTP 404" in message
    assert "SYSTEM_SETTINGS_URL" in message
    assert "pt-BR" in message
    assert "en-US" in message
    assert "configura" in message.lower()


def test_resolve_system_locale_follows_http_redirects(settings_http) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/system-settings":
            return httpx.Response(302, headers={"Location": "/settings"})
        return httpx.Response(200, json={"language": "es-ES"})

    settings_http(respond)
    assert i18n.resolve_system_locale() == "es-ES"


@pytest.mark.parametrize("payload", [b"not-json", b"[]"])
def test_resolve_system_locale_rejects_invalid_response(settings_http, payload: bytes) -> None:
    settings_http(lambda request: httpx.Response(200, content=payload))
    with pytest.raises(ConfigurationError):
        i18n.resolve_system_locale()


@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ReadTimeout])
def test_resolve_system_locale_wraps_transport_errors(settings_http, error_type) -> None:
    def unavailable(request: httpx.Request) -> httpx.Response:
        raise error_type("service unavailable", request=request)

    settings_http(unavailable)
    with pytest.raises(ConfigurationError, match="Não foi possível acessar"):
        i18n.resolve_system_locale()


def test_resolve_system_locale_rejects_file_urls() -> None:
    with pytest.raises(ConfigurationError):
        i18n.resolve_system_locale(url="file:///etc/passwd")
