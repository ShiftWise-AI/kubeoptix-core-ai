from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from kubeoptix_core_ai.errors import ConfigurationError
from kubeoptix_core_ai.models.finding import Confidence, Finding, Severity
from kubeoptix_core_ai.report import i18n
from kubeoptix_core_ai.report.markdown import (
    _acceptance_criterion,
    _action_plan_table,
    _recommendations_list,
)
from kubeoptix_core_ai.visualization.builders import _localize_numeric
from kubeoptix_core_ai.visualization.models import ChartDataset, ChartPoint, ChartSeries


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


@pytest.mark.parametrize("locale", ["en-US", "es-ES", "it-IT"])
@pytest.mark.parametrize(
    "category", ["MEM", "PROBE", "CPU", "RES", "SCHED", "WNODE", "REPLICA", "EVENT", "OPER", "MLSTAT", "OTHER"]
)
def test_action_plan_acceptance_criteria_cover_all_categories(
    locale: str, category: str
) -> None:
    finding = Finding(
        id="TEST-1", category=category, severity=Severity.HIGH,
        confidence=Confidence.HIGH, namespace="test", analysis="test",
    )
    criterion = _acceptance_criterion(finding)
    translated = i18n.translate_report(criterion, locale)
    assert translated != criterion
    if category in ("SCHED", "WNODE", "REPLICA"):
        assert "`oc get pods -o wide`" in translated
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
    assert "HIGH" in result and "QUANTUM_VULNERABLE" in result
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
