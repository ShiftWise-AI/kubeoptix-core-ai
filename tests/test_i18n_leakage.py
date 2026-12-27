"""Bloqueios contra vazamento de idioma e desalinhamento de i18n."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from string import Formatter

import pytest

from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.i18n_messages import MESSAGES
from kubeoptix_core_ai.report.i18n import (
    CHARTS_AND_CAPTIONS,
    SUPPORTED_LOCALES,
    translate_report,
)
from kubeoptix_core_ai.report.markdown import MarkdownReportGenerator
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from tests.conftest import EXAMPLE_NAMESPACE


PT_FORBIDDEN_MARKERS = (
    "Porta",
    "exposição HTTP",
    "nenhuma evidenciada",
    "grupo(s)",
    "indício(s)",
    "nó(s)",
    "CRÍTICO",
    "MÉDIO",
    "BAIXO",
    "Indisponível",
    "Nenhum dado disponível",
    "Legenda de probes",
    "A condição representa o estado no momento da coleta.",
    "Não determinado com os dados disponíveis.",
    "Validar a evidência antes de definir uma ação.",
    "A conclusão está limitada aos artefatos disponíveis nesta coleta.",
    "Evidência observada",
    "Achados Informativos",
    "Nenhum finding registrado.",
    "Recursos afetados",
    "Fonte(s)",
    "Estado da evidência",
    "Ocorrências",
    "CPU request não configurado",
    "Memory request não configurada",
    "CPU limit não configurado",
    "Memory limit não configurada",
    "não define CPU request",
    "não define memory request",
    "não define CPU limit",
    "não define memory limit",
    "falhas de node",
    "pools de nodes",
    "grupos de aplicação",
    "sem NetworkPolicy",
    "regra 1",
    "todos os peers",
    "Definir CPU",
    "Definir memory",
    "Definir requests",
    "Revisar limit",
    "Alinhar nodeSelector",
    "Adicionar worker nodes",
    "Adicionar cobertura",
    "Restringir podSelector",
    "Investigar a causa",
    "saturação efetiva",
    "Cobertura de requests",
    "Previsão omitida",
    "Baseline de frota",
    "papel=",
    "valor=",
    "eviction em pressão",
    "Risco potencial de indisponibilidade",
    "Réplica única é uma exposição",
    "disrupções",
    "Sem topologia",
    "Uso/backup",
    "Status do router",
    "| Operador |",
    "agrupadas",
    "não configurado",
    "Não há",
    "No há",
    "Replicas desejadas",
    "nó=",
    "arquivos=",
    "unidades",
    "indícios",
    "Métodos estatísticos robustos",
    "CSV instalado",
    "Package (canal)",
    "Origem",
    "Destino",
    "1 nó",
    "Reasons Warning (contagem acumulada)",
    "CRDs não coletados ou vazios podem ocultar estado de operadores",
    "Nenhum container do namespace possui métricas válidas",
    "CPU e memória reais não podem ser usadas para dimensionamento",
    "Grupos com um único workload",
    "PVC referenciado não encontrado",
    "ausente dos PVCs coletados",
    "pode não montar o volume",
    "A existência do PVC fora do namespace",
    "já declara regras de distribuição",
    "mas o cluster possui apenas",
    "Workload com dependência interna e sem readiness/startup guard",
    "depende de serviços internos",
    "A app pode entrar em serviço antes que o backend",
    "Adicionar `readinessProbe` e, quando necessário, `startupProbe`",
    "Ingress regra 1",
    "Scope permitido:",
    "Condição ScalingActive:",
    "reporta a condição",
    "QoS class observada ou derivada",
    "é Guaranteed: request == limit para CPU e memória em todos os containers",
    "Relation estática de configuração",
    "Relation CPU limit/request baixa",
    "Relation memory limit/request baixa",
    "baixa:",
    "Pouca margem entre request e limit",
    "Avaliar se o limit oferece",
    "Picos próximos ao limit têm pouca margem",
    "Workloads com restrições de node scheduling",
    "Workloads sem restrições de node scheduling",
    "Há workloads com e sem restrições de node scheduling",
    "Réplicas sem restrições podem ser alocadas em nós de outros papéis",
    "Replicas sem restrições podem ser alocadas em nodes de outros papéis",
    "O workload define tolerations além das padrão do Kubernetes",
    "O PVC ReadWriteOnce",
    "Placements observados",
    "Worker nodes considerados",
    "possui ",
    "é fisicamente limitada pela existência",
    "As regras declaradas não criam um segundo domínio de falha",
    "A distribution across node failures é fisicamente limitada",
    "PVC RWO referenciado por múltiplos workloads",
    "Se os pods forem agendados em nós diferentes",
    "Referência declarada não prova concorrência simultânea",
    "memória unavailable",
    "não define readinessProbe",
    "Adicionar readinessProbe",
    "Réplicas desejadas do workload",
    "CPU request total por pod",
    "Memory request total por pod",
    "Replicas desejadas do workload",
    "Memória request total por pod",
    "Percentis calculados em",
    "Limitações gerais",
    "[drawsvg] e [resvg-py]",
)
LOCALE_VALID_MARKER_OVERLAPS = {
    "es-ES": {"| Operador |", "CSV instalado", "Destino", "unidades"},
    "it-IT": {"Porta"},
}

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def applications_lab_2(tmp_path: Path) -> Path:
    root = tmp_path / "assessment"
    namespace = "applications-lab-2"
    app = root / namespace / "apps" / "__no_app__"

    def manifest(directory: Path, version: str, kind: str, name: str, **fields: object) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        obj = {"apiVersion": version, "kind": kind, "metadata": {"name": name, "namespace": namespace}, **fields}
        (directory / f"{name}.yaml").write_text(json.dumps(obj), encoding="utf-8")

    for name in ("application-api", "application-worker", "application-guaranteed"):
        labels = {"component": name}
        container: dict[str, object] = {
            "name": name, "image": "example:1",
            "resources": {"requests": {"cpu": "100m", "memory": "64Mi"}},
        }
        pod_spec: dict[str, object] = {"containers": [container]}
        if name != "application-guaranteed":
            container["envFrom"] = [{"configMapRef": {"name": "assessment-config"}}]
        else:
            pod_spec["volumes"] = [{"name": "data", "persistentVolumeClaim": {"claimName": "missing-data"}}]
        template = {"metadata": {"labels": labels}, "spec": pod_spec}
        manifest(app / "deployments", "apps/v1", "Deployment", name, spec={
            "replicas": 2, "selector": {"matchLabels": labels}, "template": template,
        })
    manifest(app / "configmaps", "v1", "ConfigMap", "assessment-config", data={"API_URL": "http://application-api:8080"})
    manifest(app / "services", "v1", "Service", "application-api", spec={
        "selector": {"component": "application-api"}, "ports": [{"port": 8080}],
    })
    manifest(app / "cronjobs", "batch/v1", "CronJob", "application-cron", spec={
        "schedule": "0 * * * *", "jobTemplate": {"spec": {"template": {"spec": {
            "restartPolicy": "Never", "containers": [{"name": "batch", "image": "example:1"}],
        }}}},
    })
    manifest(app / "jobs", "batch/v1", "Job", "application-job", spec={
        "completions": 1, "template": {"spec": {"restartPolicy": "Never", "containers": [{
            "name": "batch", "image": "example:1", "resources": {"requests": {"cpu": "4", "memory": "2Gi"}},
        }]}},
    }, status={"succeeded": 1})
    manifest(app / "statefulsets", "apps/v1", "StatefulSet", "application-stateful", spec={
        "replicas": 1, "serviceName": "stateful", "selector": {"matchLabels": {"component": "db"}},
        "template": {"metadata": {"labels": {"component": "db"}}, "spec": {"containers": [{
            "name": "db", "image": "example:1", "resources": {"requests": {"cpu": "50m", "memory": "32Mi"}},
        }]}},
    })
    manifest(root / namespace / "resources" / "serviceaccounts", "v1", "ServiceAccount", "default",
             imagePullSecrets=[{"name": "default-dockercfg-example"}])
    (root / "worknodes").mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", root / "worknodes" / "worker.yaml")
    return root


@pytest.mark.parametrize("external", [None, *filter(None, [os.environ.get("KUBEOPTIX_TEST_ASSESSMENT")])])
def test_applications_lab_2_english_report_and_source_registry(applications_lab_2: Path, external: str | None) -> None:
    root = Path(external) if external else applications_lab_2
    config = AnalyzerConfig(workloads_base=root, worknodes_path=root / "worknodes")
    bundle = AssessmentPipeline(config).run("applications-lab-2", enable_ml=True)
    report_md, appendix_md = MarkdownReportGenerator("en-US").generate_parts(bundle)
    for marker in (
        "Grupos com um único workload", "PVC referenciado", "possui 2 pods", "dependência interna",
        "Adicionar ", "| ML local |", "Diagrama de arquitetura", "Prefixo dos IDs",
    ):
        assert marker not in report_md and marker not in appendix_md, marker
    assert "| Local ML |" in report_md
    assert "CPU unavailable: replicas unavailable" not in report_md
    assert "apps/unlabeled workloads/" not in appendix_md
    assert re.search(r"^\| `S-\d+` [^\n]+/apps/__no_app__/", appendix_md, re.MULTILINE)
    row = next(line for line in report_md.splitlines() if line.startswith("| `RES-SECRET-001`"))
    _, _, _, affected, _, sources, _ = row.split("|")
    assert "Secret/" in affected and "—" not in affected
    source_ids = re.findall(r"`S-\d+`", sources)
    assert source_ids and all(f"| {source_id} |" in appendix_md for source_id in source_ids)
    if external is None:
        assert "Volume `data` references PVC `missing-data`" in report_md
        assert "Referenced PVC not found in collection: `missing-data`" in appendix_md
        assert {f.workload for f in bundle.analysis.by_category("WORKLOAD")} == {"application-worker"}
        assert "Dependencies declared by `application-worker`: `Service/application-api`" in report_md
        assert "| CPU request (namespace total) | 650m |" in report_md
        assert "| Memory request (namespace total) | 416Mi |" in report_md
        assert "0 CRITICAL findings" in report_md


def test_shared_message_catalog_has_identical_fields_in_all_four_locales() -> None:
    formatter = Formatter()
    for key, texts in MESSAGES.items():
        translations = dict(zip(SUPPORTED_LOCALES, texts, strict=True))
        assert set(translations) == {"pt-BR", "en-US", "es-ES", "it-IT"}
        placeholders = [
            {name for _, name, _, _ in formatter.parse(text) if name is not None}
            for text in translations.values()
        ]
        assert all(texts) and all(fields == placeholders[0] for fields in placeholders), key


@pytest.fixture
def analysis_tree(tmp_path: Path) -> Path:
    base = tmp_path / "metadados"
    namespace = base / EXAMPLE_NAMESPACE
    app = namespace / "apps" / "backend-acesso-app"
    (app / "deployments").mkdir(parents=True)
    shutil.copy(
        FIXTURES / "deployment_backend_acesso_app.yaml",
        app / "deployments" / "backend-acesso-app.yaml",
    )
    pods = namespace / "resources" / "pods"
    pods.mkdir(parents=True)
    shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods / "pod.yaml")
    metrics = namespace / "resources" / "pods.metrics.k8s.io"
    metrics.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "pod_metrics_backend_acesso_app.yaml",
        metrics / "m.yaml",
    )
    nodes = tmp_path / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_generated_report_has_no_pt_br_markers(
    analysis_tree: Path,
    tmp_path: Path,
    locale: str,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=True)
    report = MarkdownReportGenerator(locale).generate(bundle)

    def marker_pattern(marker: str) -> str:
        pattern = re.escape(marker)
        if marker[0].isalnum():
            pattern = rf"(?<!\w){pattern}"
        if marker[-1].isalnum():
            pattern = rf"{pattern}(?!\w)"
        return pattern

    leaked_markers = [
        marker for marker in PT_FORBIDDEN_MARKERS
        if marker not in LOCALE_VALID_MARKER_OVERLAPS.get(locale, set())
        and re.search(marker_pattern(marker), report)
    ]
    assert not leaked_markers, (
        f"Portuguese markers in {locale}: {leaked_markers}; "
        f"lines: {[line for line in report.splitlines() if any(re.search(marker_pattern(marker), line) for marker in leaked_markers)]}"
    )
    if locale != "en-US":
        assert "### General limitations" not in report
        assert "| Domain | State | Reason | Effect on conclusion |" not in report
        assert "Runtime metrics" not in report
        assert "Suggested namespace redistribution" not in report


def test_generated_en_us_report_has_no_portuguese_keywords(
    analysis_tree: Path,
    tmp_path: Path,
) -> None:
    config = AnalyzerConfig(
        workloads_base=analysis_tree,
        worknodes_path=tmp_path / "worknodes",
    )
    bundle = AssessmentPipeline(config).run(EXAMPLE_NAMESPACE, enable_ml=True)
    report = MarkdownReportGenerator("en-US").generate(bundle)
    forbidden_substrings = (
        "Grupos com um único workload",
        "PVC referenciado não encontrado",
        "possui 2 pods no node",
        "Workload com dependência interna e sem readiness/startup guard",
        "Adicionar",
    )
    assert not [
        substring for substring in forbidden_substrings
        if substring in report
    ]
    keywords = (
        "não ",
        "com ",
        "para ",
        "apenas ",
        "possui ",
        "dependência",
        "referenciado",
        "ausente",
        "Adicionar",
        "único",
        "vínculos",
        "regras",
    )

    leaks = [
        (keyword, line)
        for line in report.splitlines()
        for keyword in keywords
        if keyword.casefold() in line.casefold()
    ]
    assert not leaks, f"Portuguese keywords in en-US report: {leaks}"


@pytest.mark.parametrize(
    ("locale", "tools", "methods"),
    (
        (
            "pt-BR",
            "[drawsvg](https://pypi.org/project/drawsvg/) e [resvg-py](https://pypi.org/project/resvg-py/).",
            "Métodos estatísticos robustos (z-score via mediana/MAD, IQR, distância ao centroide, similaridade por cosseno e regressão temporal)",
        ),
        (
            "en-US",
            "[drawsvg](https://pypi.org/project/drawsvg/) and [resvg-py](https://pypi.org/project/resvg-py/).",
            "Robust statistical methods (median/MAD z-score, IQR, centroid distance, cosine similarity and temporal regression)",
        ),
        (
            "es-ES",
            "[drawsvg](https://pypi.org/project/drawsvg/) y [resvg-py](https://pypi.org/project/resvg-py/).",
            "Métodos estadísticos robustos (z-score mediante mediana/MAD, IQR, distancia al centroide, similitud coseno y regresión temporal)",
        ),
        (
            "it-IT",
            "[drawsvg](https://pypi.org/project/drawsvg/) e [resvg-py](https://pypi.org/project/resvg-py/).",
            "Metodi statistici robusti (z-score tramite mediana/MAD, IQR, distanza dal centroide, similarità coseno e regressione temporale)",
        ),
    ),
)
def test_appendix_b_references_are_localized(
    locale: str,
    tools: str,
    methods: str,
) -> None:
    source_tools = (
        "[drawsvg](https://pypi.org/project/drawsvg/) e "
        "[resvg-py](https://pypi.org/project/resvg-py/)."
    )
    source_methods = (
        "Métodos estatísticos robustos (z-score via mediana/MAD, IQR, "
        "distância ao centroide, similaridade por cosseno e regressão temporal)"
    )

    assert translate_report(source_tools, locale) == tools
    assert translate_report(source_methods, locale) == methods


@pytest.mark.parametrize(
    ("locale", "grouped", "ml_summary", "reference"),
    (
        (
            "pt-BR",
            "2 ocorrências agrupadas",
            "2 indícios estatísticos complementares — interpretar como hipóteses para investigação, não como defeitos confirmados.",
            "(ver ML-MLFLEET-001)",
        ),
        (
            "en-US",
            "2 grouped occurrences",
            "2 complementary statistical indicators — interpret them as hypotheses for investigation, not confirmed defects.",
            "(see ML-MLFLEET-001)",
        ),
        (
            "es-ES",
            "2 ocurrencias agrupadas",
            "2 indicios estadísticos complementarios: interpretarlos como hipótesis de investigación, no como defectos confirmados.",
            "(ver ML-MLFLEET-001)",
        ),
        (
            "it-IT",
            "2 occorrenze raggruppate",
            "2 indicazioni statistiche complementari: interpretarle come ipotesi da approfondire, non come difetti confermati.",
            "(vedi ML-MLFLEET-001)",
        ),
    ),
)
def test_ml_group_and_reference_fragments_are_localized(
    locale: str,
    grouped: str,
    ml_summary: str,
    reference: str,
) -> None:
    assert translate_report(f"2 {translate_report('ocorrências agrupadas', locale)}", locale) == grouped
    source_ml_summary = (
        "2 indícios estatísticos complementares — interpretar como hipóteses "
        "para investigação, não como defeitos confirmados."
    )
    assert translate_report(source_ml_summary, locale) == ml_summary
    assert translate_report("(ver ML-MLFLEET-001)", locale) == reference


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_crd_and_runtime_metric_limitations_are_localized(locale: str) -> None:
    source = "\n".join((
        "CRDs não coletados ou vazios podem ocultar estado de operadores e recursos de plataforma.",
        "Nenhum container do namespace possui métricas válidas utilizáveis em PodMetrics.",
        "CPU e memória reais não podem ser usadas para dimensionamento; a análise fica limitada a requests e limits declarados.",
    ))

    translated = translate_report(source, locale)

    assert "CRDs não coletados" not in translated
    assert "Nenhum container do namespace" not in translated
    assert "CPU e memória reais" not in translated


@pytest.mark.parametrize(
    ("locale", "expected"),
    (
        (
            "pt-BR",
            (
                "Uso/backup", "Status do router", "Origem", "Destino", "Operador",
                "CSV instalado", "Versão", "Package (canal)", "unidades",
                "disrupções", "1 nó", "Sem topologia",
                "Reasons Warning (contagem acumulada)", "Motivo", "Qtd.",
            ),
        ),
        (
            "en-US",
            (
                "Usage/backup", "Router status", "Source", "Destination", "Operator",
                "Installed CSV", "Version", "Package (channel)", "units",
                "disruptions", "1 node", "No topology",
                "Warning Reasons (cumulative count)", "Reason", "Count",
            ),
        ),
        (
            "es-ES",
            (
                "Uso/copia de seguridad", "Estado del router", "Origen", "Destino",
                "Operador", "CSV instalado", "Versión", "Paquete (canal)",
                "unidades", "interrupciones", "1 nodo", "Sin topología",
                "Razones Warning (conteo acumulado)", "Razón", "Cantidad",
            ),
        ),
        (
            "it-IT",
            (
                "Utilizzo/backup", "Stato del router", "Origine", "Destinazione",
                "Operatore", "CSV installato", "Versione", "Pacchetto (canale)",
                "unità", "interruzioni", "1 nodo", "Senza topologia",
                "Motivi Warning (conteggio cumulativo)", "Motivo", "Quantità",
            ),
        ),
    ),
)
def test_section_headers_and_notes_are_localized(
    locale: str,
    expected: tuple[str, ...],
) -> None:
    source_labels = (
        "Uso/backup", "Status do router", "Origem", "Destino", "Operador",
        "CSV instalado", "Versão", "Package (canal)", "unidades",
        "disrupções", "1 nó", "Sem topologia",
        "Reasons Warning (contagem acumulada)", "Motivo", "Qtd.",
    )
    assert tuple(translate_report(label, locale) for label in source_labels) == expected

    source_notes = "\n".join((
        "2 CSV(s) com reason `Copied` são cópias cluster-wide no namespace — o upgrade é do administrador do cluster, não do dono deste namespace. A tabela abaixo não se repete como inventário de aplicação.",
        "Comparação com `currentCSV` do **canal padrão** do PackageManifest. Não há Subscription neste dump; o canal realmente instalado pode diferir do default.",
        "PackageManifest representa catálogo; CSV representa estado de instalação.",
    ))
    translated_notes = translate_report(source_notes, locale)
    if locale != "pt-BR":
        assert "CSV(s) com reason" not in translated_notes
        assert "Comparação com `currentCSV`" not in translated_notes
        assert "PackageManifest representa catálogo" not in translated_notes


def _leaf_paths(value: object, prefix: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    if isinstance(value, dict):
        paths: set[tuple[str, ...]] = set()
        for key, child in value.items():
            paths.update(_leaf_paths(child, prefix + (str(key),)))
        return paths
    return {prefix}


def test_chart_locale_key_parity_is_exact() -> None:
    paths_by_locale = {
        locale: _leaf_paths(CHARTS_AND_CAPTIONS[locale])
        for locale in SUPPORTED_LOCALES
    }
    expected = paths_by_locale["pt-BR"]
    for locale in SUPPORTED_LOCALES:
        assert paths_by_locale[locale] == expected


def test_translate_report_does_not_fallback_to_another_language() -> None:
    source = "X-KubeOptix-Untranslated-Key"
    for locale in SUPPORTED_LOCALES:
        assert translate_report(source, locale) == source


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_pending_finding_and_limitation_phrases_are_localized(locale: str) -> None:
    source = "\n".join((
        "O namespace `ns` concentra **2 workloads** em **2 grupos de aplicação**.",
        "Grupos com um único workload sem vínculos adicionais aparecem apenas na tabela.",
        "1 Evento(s) Warning `FailedGetResourceMetric` em `HorizontalPodAutoscaler/app` (contagem acumulada 1). ocorrências=1, arquivos=1",
        "A regra 1 da NetworkPolicy `allow` permite uma faixa ampla de ingress.",
        "todos os peers",
        "Definir CPU request alinhado ao perfil esperado da aplicação.",
        "Adicionar cobertura ingress por NetworkPolicy com default-deny e regras mínimas.",
        "Quota `compute` usa `90` de `100` para `requests.cpu`; saturação efetiva de 90.0%.",
        "Previsão omitida: nenhuma série temporal atingiu o mínimo configurável de 6 amostras válidas. CPU/memória/storage continuam avaliados pelas regras determinísticas e por snapshots quando disponíveis.",
        "Baseline de frota omitida: namespaces/workloads insuficientes fora do namespace analisado.",
        "Baseline de frota: 3 workloads em 2 namespaces do dump (percentis e Isolation Forest excluem `ns`).",
        "Feature: cpu_request; valor=250m, P10=100m, P50=200m, P90=500m",
        "Baseline: 3 workloads / 2 namespaces, papel=app, ambiente=production",
    ))

    translated = translate_report(source, locale)
    assert not [
        marker for marker in PT_FORBIDDEN_MARKERS
        if marker in translated
    ]


@pytest.mark.parametrize("locale", ("en-US", "es-ES", "it-IT"))
def test_remaining_finding_fragments_are_localized(locale: str) -> None:
    source = "\n".join((
        "Ingress regra 1",
        "Escopo permitido:",
        "Scope permitido:",
        "Condição ScalingActive:",
        "O HPA `api` reporta a condição `ScalingActive=False`.",
        "QoS class observada ou derivada",
        "O workload `api` é Guaranteed: request == limit para CPU e memória em todos os containers.",
        "Relação CPU limit/request baixa:",
        "Relação memória limit/request baixa:",
        "Relation CPU limit/request baixa:",
        "Relation memory limit/request baixa:",
        "Pouca margem entre request e limit para picos de CPU.",
        "Avaliar se o limit oferece folga suficiente para bursts.",
        "Picos próximos ao limit têm pouca margem antes de atingir o teto de memória declarado.",
        "Relação estática de configuração; não comprova falha em runtime nem ocorrência de picos.",
        "Relation estática de configuração; não comprova falha em runtime nem ocorrência de picos.",
        "Workloads com restrições de node scheduling",
        "Workloads sem restrições de node scheduling",
        "Há workloads com e sem restrições de node scheduling no mesmo namespace, o que pode levar a agendamento em pools de nós diferentes.",
        "Réplicas sem restrições podem ser alocadas em nós de outros papéis (ex.: infra/router), conforme evidência de placement.",
        "Replicas sem restrições podem ser alocadas em nodes de outros papéis (ex.: infra/router), conforme evidência de placement.",
        "O workload define tolerations além das padrão do Kubernetes.",
        "Concentração de pods no mesmo nó",
        "Placements observados",
        "Worker nodes considerados",
        "`api` possui 2 pods no nó `worker-1`.",
        "`api` possui 2 pods no node `worker-1`.",
        "A distribuição entre falhas de nó é fisicamente limitada pela existência de um único worker.",
        "A distribution across node failures é fisicamente limitada pela existência de um único worker.",
        "As regras declaradas não criam um segundo domínio de falha; seriam necessários mais worker nodes.",
        "O Service pode encaminhar tráfego a pods ainda não prontos.",
        "readinessProbe ausente",
        "O container `api` não define readinessProbe.",
        "Adicionar readinessProbe HTTP/TCP adequada ao endpoint de saúde.",
        "PVC RWO referenciado por múltiplos workloads",
        "O PVC ReadWriteOnce `data` é referenciado por múltiplos workloads: api, worker.",
        "Se os pods forem agendados em nós diferentes, anexação e escrita podem ser bloqueadas pelo driver ou pelo tipo de volume.",
        "Referência declarada não prova concorrência simultânea.",
        "memória unavailable",
        "Réplicas desejadas do workload",
        "CPU request total por pod (millicores)",
        "CPU request total por pod",
        "Memória request total por pod (MiB)",
        "Memory request total por pod",
        "Replicas desejadas do workload",
        "Percentis calculados em 3 workloads de outros namespaces do mesmo dump. Outlier estatístico ≠ defeito.",
        "PVC referenciado não encontrado na coleta",
        "O volume `volume-data` referencia PVC `claim-data`, ausente dos PVCs coletados.",
        "O workload pode não montar o volume ou a referência pode apontar para outro namespace.",
        "Confirmar o PVC referenciado no namespace e corrigir a referência ou restaurar o PVC necessário.",
        "A existência do PVC fora do namespace ou em uma fonte não coletada não pode ser determinada.",
        "Workload com dependência interna e sem readiness/startup guard",
        "O workload `backend` depende de serviços internos `database` mas alguns containers não possuem `readinessProbe`/`startupProbe`, o que aumenta risco de ordem de startup e falha de dependência.",
        "A app pode entrar em serviço antes que o backend esteja pronto, resultando em DNS, timeout ou 5xx em transições de deploy.",
        "Adicionar `readinessProbe` e, quando necessário, `startupProbe` para garantir que o container só receba tráfego após a dependência interna estar pronta.",
        "`api` possui 2 pods no nó `worker-1`, já declara regras de distribuição, mas o cluster possui apenas 1 worker node.",
    ))

    translated = translate_report(source, locale)
    assert not [
        marker for marker in PT_FORBIDDEN_MARKERS
        if marker in translated
    ]
