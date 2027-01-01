"""Gerador de relatório de assessment em Markdown.

Produz documento estruturado a partir exclusivamente dos dados ingeridos e
dos findings gerados — sem inventar métricas, rotas, logs ou eventos ausentes.
"""

from __future__ import annotations

import json
import re
import unicodedata
import zipfile
from base64 import b64encode
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from kubeoptix_core_ai.analysis.certificates import (
    assess_certificate,
)
from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.helpers import (
    aggregate_runtime_usage,
    derive_scheduling_pool_selector,
    format_cpu_millicores,
    format_memory_bytes,
    has_pod_anti_affinity,
    matching_nodes,
    node_role_label,
    pool_cpu_allocatable_millicores,
    pool_memory_allocatable_bytes,
)
from kubeoptix_core_ai.analysis.namespace_partition import (
    propose_namespace_partition_from_context,
)
from kubeoptix_core_ai.analysis.report import evidence_status_label
from kubeoptix_core_ai.analysis.security import _direction_policies
from kubeoptix_core_ai.i18n_messages import message
from kubeoptix_core_ai.models.evidence import (
    CollectionMetadata,
    CollectionState,
    TemporalScope,
)
from kubeoptix_core_ai.models.finding import AnalysisReport, Finding, Severity
from kubeoptix_core_ai.models.inventory import (
    ConfigMapSpec,
    DependencyEdge,
    EventSpec,
    OperatorCSVSpec,
    PodLogSummary,
    RouteSpec,
    SecretReference,
    ServiceEndpointsSpec,
    ServiceSpec,
)
from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.models.workload import ContainerSpec, Workload
from kubeoptix_core_ai.report.certificate_dashboard import (
    QUANTUM_COLORS,
    build_certificate_dashboard,
    render_certificate_dashboard,
)
from kubeoptix_core_ai.report.finding_groups import (
    finding_resources,
    finding_section_ids,
    group_identical_res_findings,
    grouped_finding_analysis,
    grouped_finding_analysis_locale,
    report_rule_group,
    severity_sort_key,
)
from kubeoptix_core_ai.report.i18n import (
    CHARTS_AND_CAPTIONS,
    app_group_label,
    babel_language,
    certificate_message,
    format_locale_datetime,
    format_locale_number,
    report_intro_message,
    resolve_system_locale,
    semantic_label,
    translate_report,
    validate_locale,
)
from kubeoptix_core_ai.report.package import (
    ComponentInput,
    DocumentPackage,
    VersionedPackageStore,
    build_document_package,
)
from kubeoptix_core_ai.report.pipeline import AssessmentBundle
from kubeoptix_core_ai.visualization.builders import has_network_exposure
from kubeoptix_core_ai.visualization.datasets.architecture import (
    architecture_entry_points,
    build_proposed_namespace_architecture_diagram,
    build_report_architecture_diagram,
)
from kubeoptix_core_ai.visualization.datasets.quotas import parse_quota_quantity
from kubeoptix_core_ai.visualization.datasets.workload_maturity import (
    workload_maturity_scores,
)
from kubeoptix_core_ai.visualization.diagram_renderer import DiagramRenderer
from kubeoptix_core_ai.visualization.markdown import (
    embed_markdown_images,
    render_section_visualizations,
)
from kubeoptix_core_ai.visualization.models import FlowchartDataset
from kubeoptix_core_ai.visualization.pipeline import (
    VisualizationPipeline,
    create_renderers,
    report_assets_prefix,
)
from kubeoptix_core_ai.visualization.png.export_config import (
    PROPOSED_NAMESPACE_VIZ_PREFIX,
)

REPORT_FILE_ENCODING = "utf-8"
REPORT_FILE_LANGUAGE = "pt-BR"

_ML_CATEGORIES = frozenset(
    {
        "MLSTAT",
        "MLCOMP",
        "MLANOM",
        "MLCLUST",
        "MLSIM",
        "MLFLEET",
        "MLFORECAST",
        "MLDRIFT",
        "MLRISK",
    }
)
_SECTION_CATEGORIES: dict[str, tuple[str, ...]] = {
    "cpu": ("CPU", "RES"),
    "memory": ("MEM",),
    "qos": ("QOS",),
    "replicas": ("REPLICA",),
    "probes": ("PROBE",),
    "scheduling": ("SCHED",),
    "storage": ("STORAGE",),
    "events": ("EVENT",),
    "operators": ("OPER",),
    "workload_node": ("WNODE",),
    "inventory": ("ROUTE", "CONFIG", "LOG"),
    "architecture": ("ARCH",),
    "anomalies": tuple(_ML_CATEGORIES),
}

_FINDING_CATEGORY_LEGEND: tuple[tuple[str, str], ...] = (
    ("CPU", "Dimensionamento e uso de CPU"),
    ("MEM", "Dimensionamento e uso de memória"),
    ("RES", "Recursos declarados (request/limit gerais)"),
    ("QOS", "Quality of Service — classes Guaranteed, Burstable e BestEffort"),
    ("REPLICA", "Réplicas, HPA e disponibilidade"),
    ("PROBE", "Liveness, readiness e startup probes"),
    ("SCHED", "Scheduling, affinity e distribuição de pods"),
    ("STORAGE", "Volumes persistentes e PVCs"),
    ("WNODE", "Correlação workload × worknode"),
    ("ROUTE", "Routes e exposição HTTP/TLS"),
    ("CONFIG", "ConfigMaps e configuração"),
    ("LOG", "Logs coletados dos pods"),
    ("OPER", "Operadores (OLM/CSV) e atualização de canal"),
    ("EVENT", "Events Kubernetes/OpenShift (Warning)"),
    ("ARCH", "Arquitetura e proposta de quebra de namespaces"),
    ("MLSTAT", "Sinais estatísticos locais (namespace)"),
    ("MLCOMP", "Comparação estatística entre workloads"),
    ("MLANOM", "Detecção de anomalias estatísticas"),
    ("MLCLUST", "Agrupamento (clustering) de workloads"),
    ("MLSIM", "Similaridade entre workloads"),
    ("MLFLEET", "Comparação com percentis da frota corporativa"),
    ("MLFORECAST", "Previsão temporal com intervalo de confiança"),
    ("MLDRIFT", "Mudança temporal ou drift de baseline"),
    ("MLRISK", "Risco preditivo de capacidade ou disponibilidade"),
)

_SEVERITY_LEGEND: tuple[tuple[str, str], ...] = (
    ("CRITICAL", "Risco imediato ou impacto operacional grave"),
    ("HIGH", "Problema significativo que requer atenção prioritária"),
    ("MEDIUM", "Desvio relevante; planejar correção"),
    ("LOW", "Oportunidade de melhoria ou risco residual baixo"),
    ("INFO", "Informativo; sem ação obrigatória"),
)

_CONFIDENCE_LEGEND: tuple[tuple[str, str], ...] = (
    ("HIGH", "Evidência direta nos artefatos coletados"),
    ("MEDIUM", "Inferência com suporte parcial nos dados"),
    ("LOW", "Hipótese com evidência limitada"),
)

_TECHNICAL_ACRONYMS: tuple[tuple[str, str], ...] = (
    ("HPA", "Horizontal Pod Autoscaler"),
    ("QoS", "Quality of Service — classe de garantia de recursos do pod"),
    ("PVC", "PersistentVolumeClaim"),
    ("TLS", "Transport Layer Security"),
    ("RES-*", "Prefixo dos IDs de findings determinísticos (ex.: `RES-CPU-001`)"),
    ("ML-*", "Prefixo dos IDs de findings da camada estatística (ex.: `ML-MLANOM-001`)"),
    ("PodMetrics", "Métricas de runtime coletadas via API `metrics.k8s.io`"),
)

_REDHAT_TECHNICAL_DOCUMENTATION: tuple[tuple[str, str, str], ...] = (
    (
        "Visão geral de workloads",
        "Red Hat OpenShift — Gerenciamento de workloads",
        "https://docs.openshift.com/container-platform/latest/nodes/pods/nodes-pods-resource-limits.html",
    ),
    (
        "CPU e memória (requests/limits)",
        "Red Hat OpenShift — Recursos de computação para scheduling",
        "https://docs.openshift.com/container-platform/latest/nodes/scheduling/nodes-scheduler-compute-resources.html",
    ),
    (
        "QoS e overcommit",
        "Red Hat OpenShift — Overcommit de recursos no cluster",
        "https://docs.openshift.com/container-platform/latest/nodes/clusters/nodes-cluster-overcommit.html",
    ),
    (
        "Probes (liveness, readiness, startup)",
        "Red Hat OpenShift — Monitoramento de saúde de aplicações",
        "https://docs.openshift.com/container-platform/latest/applications/application-health.html",
    ),
    (
        "Scheduling e placement",
        "Red Hat OpenShift — Sobre o scheduler de Pods",
        "https://docs.openshift.com/container-platform/latest/nodes/scheduling/nodes-scheduler-about.html",
    ),
    (
        "HPA e réplicas",
        "Red Hat OpenShift — Autoscaling de Pods",
        "https://docs.openshift.com/container-platform/latest/nodes/pods/nodes-pods-autoscaling.html",
    ),
    (
        "Monitoramento e métricas",
        "Red Hat OpenShift — Visão geral de monitoramento",
        "https://docs.openshift.com/container-platform/latest/monitoring/monitoring-overview.html",
    ),
    (
        "Storage e PVCs",
        "Red Hat OpenShift — Armazenamento persistente",
        "https://docs.openshift.com/container-platform/latest/storage/understanding-persistent-storage.html",
    ),
    (
        "Routes e TLS",
        "Red Hat OpenShift — Configuração de Routes",
        "https://docs.openshift.com/container-platform/latest/networking/routes/route-configuration.html",
    ),
    (
        "Operadores (OLM)",
        "Red Hat OpenShift — Operator Lifecycle Manager (OLM)",
        "https://docs.openshift.com/container-platform/latest/operators/understanding/olm-understanding-olm.html",
    ),
    (
        "Atualização de Operators",
        "Red Hat OpenShift — Upgrading installed Operators",
        "https://docs.openshift.com/container-platform/latest/operators/admin/olm-upgrading-operators.html",
    ),
    (
        "ConfigMaps",
        "Red Hat OpenShift — ConfigMaps em aplicações",
        "https://docs.openshift.com/container-platform/latest/builds/building-applications.html#builds-buildconfig-maps_building-applications",
    ),
)

_SUPPLEMENTARY_TECHNICAL_DOCUMENTATION: tuple[tuple[str, str, str], ...] = (
    (
        "Métricas de runtime (PodMetrics)",
        "Kubernetes — Pipeline de métricas de recursos",
        "https://kubernetes.io/docs/tasks/debug/debug-cluster/resource-metrics-pipeline/",
    ),
    (
        "Referência upstream de recursos",
        "Kubernetes — Gerenciamento de recursos de Pods e containers",
        "https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/",
    ),
)

_REDHAT_BIBLIOGRAPHIC_REFERENCES: tuple[tuple[str, str], ...] = (
    (
        "Red Hat, Inc. *Red Hat OpenShift Container Platform — "
        "Documentação oficial.* docs.openshift.com.",
        "Referência primária para operação, networking, operadores e workloads.",
    ),
    (
        "Duncan, C.; Mier, T.; Brindley, A. *OpenShift for Developers.* "
        "O'Reilly Media, 2ª ed., 2021.",
        "Desenvolvimento e operação de aplicações em OpenShift.",
    ),
    (
        "Ibsen, R.; Schimanski, M. *Kubernetes Patterns.* "
        "O'Reilly Media, 2ª ed., 2020.",
        "Padrões de design para workloads em plataformas Kubernetes/OpenShift.",
    ),
    (
        "Red Hat, Inc. *OpenShift Container Platform — "
        "Scalability and Performance Guide.* docs.openshift.com.",
        "Dimensionamento de recursos, réplicas e capacidade de cluster.",
    ),
)

_SUPPLEMENTARY_BIBLIOGRAPHIC_REFERENCES: tuple[tuple[str, str], ...] = (
    (
        "Beyer, B. et al. *Site Reliability Engineering: How Google Runs "
        "Production Systems.* O'Reilly Media, 2016.",
        "Práticas complementares de confiabilidade e observabilidade.",
    ),
    (
        "Burns, B.; Grant, B.; Oppenheimer, D.; Brewer, E.; Wilkes, J. "
        "*Borg, Omega, and Kubernetes.* ACM Queue, 14(1), 2016.",
        "Contexto histórico de orquestração em larga escala.",
    ),
)

_TOOLS_AND_ANALYTICS_REFERENCES: tuple[tuple[str, str], ...] = (
    (
        "[drawsvg](https://pypi.org/project/drawsvg/) e "
        "[resvg-py](https://pypi.org/project/resvg-py/).",
        "Desenho vetorial em SVG e conversão em PNG dos diagramas do relatório.",
    ),
    (
        "Pedregosa, F. et al. *Scikit-learn: Machine Learning in Python.* "
        "Journal of Machine Learning Research, 12, 2825–2830, 2011.",
        "Biblioteca utilizada na camada local de análise estatística e ML "
        "(Isolation Forest, K-Means, padronização de features).",
    ),
    (
        "Liu, F. T.; Ting, K. M.; Zhou, Z.-H. *Isolation Forest.* "
        "IEEE International Conference on Data Mining (ICDM), 2008.",
        "Detecção multivariada de anomalias em perfis de recursos "
        "(findings `MLANOM`).",
    ),
    (
        "MacQueen, J. *Some Methods for Classification and Analysis of "
        "Multivariate Observations.* Proceedings of the Fifth Berkeley "
        "Symposium on Mathematical Statistics and Probability, 1967.",
        "Agrupamento K-Means de workloads por vetor de recursos "
        "(findings `MLCLUST`).",
    ),
    (
        "Métodos estatísticos robustos (z-score via mediana/MAD, IQR, "
        "distância ao centroide, similaridade por cosseno e regressão temporal)",
        "Análise offline sobre features numéricas estruturadas dos workloads; "
        "findings estatísticos e preditivos. Executada localmente, sem LLM "
        "externo nem APIs de IA generativa.",
    ),
)


@dataclass
class _SourceEntry:
    source_id: str
    domain: str
    file_path: str
    field_path: str = "—"
    resource: str = "—"
    collected_at: str = "—"
    freshness: str = "—"
    findings: set[str] = field(default_factory=set)


class _SourceRegistry:
    def __init__(self, roots: tuple[Path, ...] = ()) -> None:
        self._roots = roots
        self._entries: dict[tuple[str, str, str, str], _SourceEntry] = {}

    def _display_path(self, file_path: str) -> str:
        path = Path(file_path)
        for root in self._roots:
            try:
                return str(Path(root.name) / path.relative_to(root))
            except ValueError:
                continue
        return file_path

    def register(
        self,
        *,
        domain: str,
        file_path: str,
        field_path: str = "—",
        resource: str = "—",
        collected_at: str = "—",
        freshness: str = "—",
        finding_id: str | None = None,
    ) -> str:
        file_path = self._display_path(file_path)
        key = (domain, file_path, field_path, resource)
        entry = self._entries.get(key)
        if entry is None:
            entry = _SourceEntry(
                source_id=f"S-{len(self._entries) + 1:03d}",
                domain=domain,
                file_path=file_path,
                field_path=field_path,
                resource=resource,
                collected_at=collected_at,
                freshness=freshness,
            )
            self._entries[key] = entry
        if finding_id:
            entry.findings.add(finding_id)
        return f"`{entry.source_id}`"

    def register_data_source(
        self,
        source: DataSourceRef,
        *,
        finding_id: str | None = None,
        field_path: str = "—",
        domain: str | None = None,
    ) -> str:
        return self.register(
            domain=domain or source.resource_kind,
            file_path=source.file_path,
            field_path=field_path,
            resource=f"{source.resource_kind}/{source.resource_name}",
            finding_id=finding_id,
        )

    def register_collection_metadata(self, metadata: tuple[CollectionMetadata, ...]) -> None:
        for item in metadata:
            collected_at = item.collected_at.isoformat() if item.collected_at else "—"
            freshness = (
                f"{item.freshness_seconds:g} s"
                if item.freshness_seconds is not None
                else "—"
            )
            if item.provenance:
                for source in item.provenance:
                    resource = " / ".join(
                        value
                        for value in (
                            source.resource_kind,
                            source.resource_name,
                            source.namespace,
                        )
                        if value
                    ) or "—"
                    self.register(
                        domain=item.domain,
                        file_path=source.source_file,
                        field_path=source.field_path or "—",
                        resource=resource,
                        collected_at=collected_at,
                        freshness=freshness,
                    )

    def finding_ids(self, finding: Finding) -> tuple[str, ...]:
        source_ids: list[str] = []
        for source in finding.sources:
            source_ids.append(
                self.register_data_source(
                    source,
                    finding_id=finding.id,
                    domain=finding.category,
                )
            )
        for evidence in finding.evidence:
            if not evidence.file_path:
                continue
            source_ids.append(
                self.register(
                    domain=finding.category,
                    file_path=evidence.file_path,
                    field_path=evidence.field_path or "—",
                    resource=finding.workload or "—",
                    finding_id=finding.id,
                )
            )
        return tuple(dict.fromkeys(source_ids))

    def table(self, locale: str = "pt-BR") -> str:
        rows = [
            (
                f"`{entry.source_id}`",
                entry.domain,
                entry.resource,
                f"`{entry.file_path}`",
                f"`{entry.field_path}`" if entry.field_path != "—" else "—",
                f"{entry.collected_at} / {entry.freshness}",
                ", ".join(f"`{finding}`" for finding in sorted(entry.findings)) or "—",
            )
            for entry in self._entries.values()
        ]
        headers = (
            "Source ID", "Domínio/objeto", "Recurso", "Arquivo ou endpoint",
            "Campo/path", "Coletado/frescor", "Findings",
        )
        if not rows:
            return translate_report("_Nenhum dado disponível._", locale)
        return _md_table(tuple(translate_report(label, locale) for label in headers), rows)


def _relative_path(path: str, base: Path) -> str:
    try:
        return str(Path(path).relative_to(base))
    except ValueError:
        return path


def _format_usage_cpu(qty: object) -> str:
    from kubeoptix_core_ai.models.quantities import ResourceQuantity

    if isinstance(qty, ResourceQuantity):
        return format_cpu_millicores(qty.normalized_value)
    return "—"


def _format_usage_memory(qty: object) -> str:
    from kubeoptix_core_ai.models.quantities import ResourceQuantity

    if isinstance(qty, ResourceQuantity):
        return format_memory_bytes(qty.normalized_value)
    return "—"


def _pool_summary(
    nodes: tuple[WorkNode, ...],
    workloads: tuple[Workload, ...],
) -> tuple[dict[str, str], tuple[WorkNode, ...], str]:
    selector = derive_scheduling_pool_selector(workloads)
    pool_nodes = matching_nodes(nodes, selector)
    if selector:
        desc = ", ".join(f"{k}={v}" for k, v in sorted(selector.items()))
    else:
        desc = "todos os nós coletados"
    return selector, pool_nodes, desc


def _node_by_name(nodes: tuple[WorkNode, ...]) -> dict[str, WorkNode]:
    return {n.name: n for n in nodes}


def _md_table(
    headers: tuple[str, ...],
    rows: list[tuple[str, ...]],
    alignments: tuple[str, ...] | None = None,
) -> str:
    if not rows:
        return translate_report("_Nenhum dado disponível._", "pt-BR") + "\n"
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(alignments or (":---",) * len(headers)) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |")
    return "\n" + "\n".join(lines) + "\n"


def _collection_metadata_section(
    metadata: tuple[CollectionMetadata, ...],
    locale: str,
) -> str:
    state_labels = {
        CollectionState.COLLECTED: "Coletado",
        CollectionState.CONFIGURED: "Configurado",
        CollectionState.NOT_CONFIGURED: "Não configurado",
        CollectionState.ABSENT_IN_MANIFEST: "Ausente no manifest",
        CollectionState.NOT_COLLECTED: "Não coletado",
        CollectionState.NOT_AUTHORIZED: "Não autorizado",
        CollectionState.NOT_AVAILABLE: "Não disponível",
        CollectionState.NOT_FOUND: "Não encontrado",
        CollectionState.PARTIAL: "Parcial",
        CollectionState.EMPTY: "Vazio",
        CollectionState.FAILED: "Falhou",
        CollectionState.EXPIRED: "Expirado",
        CollectionState.OUT_OF_SCOPE: "Fora do escopo",
        CollectionState.NOT_APPLICABLE: "Não aplicável",
        CollectionState.UNKNOWN: "Desconhecido",
    }
    temporal_labels = {
        TemporalScope.SNAPSHOT: "Snapshot pontual",
        TemporalScope.WINDOW: "Janela temporal",
        TemporalScope.SERIES: "Série temporal",
    }
    collection_rows: list[tuple[str, ...]] = []
    provenance_rows: list[tuple[str, ...]] = []
    for item in metadata:
        window = " — ".join(
            value.isoformat()
            for value in (item.collection_start, item.collection_end)
            if value is not None
        ) or "—"
        if item.timezone:
            window = f"{window} ({item.timezone})"
        provenance = "; ".join(
            " · ".join(
                value for value in (source.source_file, source.field_path) if value
            )
            for source in item.provenance
        ) or "—"
        versions = "; ".join(
            value
            for value in (
                f"regra {item.rule_version}" if item.rule_version else None,
                f"modelo {item.model_version}" if item.model_version else None,
            )
            if value
        ) or "—"
        confidence = (
            semantic_label(item.confidence.value, locale)
            if item.confidence is not None
            else "—"
        )
        collection_rows.append(
            (
                item.domain,
                state_labels[item.state],
                item.collected_at.isoformat() if item.collected_at else "—",
                window,
                temporal_labels[item.temporal_scope],
                f"{item.freshness_seconds:g} s" if item.freshness_seconds is not None else "—",
                f"{item.completeness * 100:.0f}%" if item.completeness is not None else "—",
            )
        )
        provenance_rows.append(
            (
                item.domain,
                provenance,
                versions,
                confidence,
                item.limitation or "—",
            )
        )

    return "\n".join(
        [
            "### Estado da coleta e qualidade da evidência",
            "",
            "**Coleta e temporalidade**",
            "",
            _md_table(
                (
                    "Domínio", "Estado", "Coletado em", "Janela de coleta",
                    "Escopo temporal", "Frescor", "Completude",
                ),
                collection_rows,
            ),
            "",
            "**Proveniência e método**",
            "",
            _md_table(
                ("Domínio", "Proveniência", "Regra/modelo", "Confiança", "Limitação"),
                provenance_rows,
            ),
        ]
    )


_COLLECTION_STATE_LABELS = {
    CollectionState.COLLECTED: "Coletado",
    CollectionState.CONFIGURED: "Configurado",
    CollectionState.NOT_CONFIGURED: "Não configurado",
    CollectionState.ABSENT_IN_MANIFEST: "Ausente no manifest",
    CollectionState.NOT_COLLECTED: "Não coletado",
    CollectionState.NOT_AUTHORIZED: "Não autorizado",
    CollectionState.NOT_AVAILABLE: "Não disponível",
    CollectionState.NOT_FOUND: "Não encontrado",
    CollectionState.PARTIAL: "Parcial",
    CollectionState.EMPTY: "Vazio",
    CollectionState.FAILED: "Falhou",
    CollectionState.EXPIRED: "Expirado",
    CollectionState.OUT_OF_SCOPE: "Fora do escopo",
    CollectionState.NOT_APPLICABLE: "Não aplicável",
    CollectionState.UNKNOWN: "Desconhecido",
}


def _collection_quality_section(metadata: tuple[CollectionMetadata, ...]) -> str:
    temporal_labels = {
        TemporalScope.SNAPSHOT: "Snapshot pontual",
        TemporalScope.WINDOW: "Janela temporal",
        TemporalScope.SERIES: "Série temporal",
    }
    rows: list[tuple[str, ...]] = []
    for item in metadata:
        window = " — ".join(
            value.isoformat()
            for value in (item.collection_start, item.collection_end)
            if value is not None
        ) or "—"
        rows.append(
            (
                item.domain,
                _COLLECTION_STATE_LABELS[item.state],
                temporal_labels[item.temporal_scope],
                window,
                f"{item.freshness_seconds:g} s"
                if item.freshness_seconds is not None
                else "—",
                f"{item.completeness * 100:.0f}%"
                if item.completeness is not None
                else "—",
                item.limitation or "—",
            )
        )
    return "\n".join(
        [
            "Estados explícitos: **Coletado**, **Parcial**, **Vazio**, "
            "**Não coletado**, **Não autorizado**, **Não encontrado**, "
            "**Expirado**, **Não aplicável** ou **Desconhecido**.",
            "",
            _md_table(
                (
                    "Domínio",
                    "Estado",
                    "Escopo temporal",
                    "Janela/frescor",
                    "Frescor",
                    "Completude",
                    "Limitação",
                ),
                rows,
            ),
        ]
    )


_OPERATOR_CRDS = "CRDs de operadores e monitoramento"


def _limitation_domain(domain: str) -> str:
    lowered = domain.lower()
    parts = re.split(r"[/:]", lowered)
    if parts[0] == "pod-logs":
        return "Logs de pods"
    if "packagemanifest" in lowered:
        return "Catálogo OLM (PackageManifest)"
    if (
        any(part in {"crd", "crds"} or part.startswith("customresourcedefinition") for part in parts)
        or any(
            part.endswith((
                ".3scale.net", ".monitoring.coreos.com", ".monitoring.openshift.io",
                ".operators.coreos.com", ".operator.openshift.io",
                ".rook.io", ".ceph.io", ".velero.io", ".metal3.io", ".noobaa.io",
                ".stackrox.io", ".kiali.io", ".dynatrace.com", ".keycloak.org",
                ".devfile.io", ".cncf.io", ".ovn.org",
            ))
            for part in parts
        )
        or any(
            suffix in lowered
            for suffix in (
                ".openshift.io", ".coreos.com", ".ansible.com", ".noobaa.io",
                ".velero.io", ".metal3.io", ".3scale.net",
            )
        )
        or ("." in lowered and any(
            marker in lowered
            for marker in ("crd", "customresource", "operator", "platform")
        ))
        or any(
            name in lowered
            for name in (
                "appliedclusterresourcequotas", "awxbackups", "backingstores",
                "backups", "baremetalhosts", "buckets", "catalogsources",
                "subscriptions", "clusterserviceversions",
            )
        )
    ):
        return _OPERATOR_CRDS
    if "pods.metrics" in lowered or "metric" in lowered:
        return "Métricas de runtime"
    if "event" in lowered:
        return "Eventos Kubernetes coletados"
    if "controllerrevision" in lowered:
        return "ControllerRevisions"
    if "pod/" in lowered or lowered.startswith("pods"):
        return "Inventário de Pods"
    if "/" in domain:
        return domain.split("/", 1)[0]
    return domain


def _limitation_summary_rows(
    metadata: tuple[CollectionMetadata, ...],
    has_runtime_metrics: bool | None = None,
) -> list[tuple[str, ...]]:
    grouped: dict[str, list[CollectionMetadata]] = {}
    for item in metadata:
        domain = _limitation_domain(item.domain)
        if item.state == CollectionState.PARTIAL and item.domain not in {"collection_run", "namespace"} and (
            "previous_logs_not_available" in (item.limitation or "")
        ):
            domain = "Logs de pods"
        grouped.setdefault(domain, []).append(item)
    counted_rows: list[tuple[tuple[str, ...], int]] = []
    for domain, items in sorted(grouped.items(), key=lambda row: (row[0] != _OPERATOR_CRDS, row[0])):
        if all(
            item.state in {CollectionState.COLLECTED, CollectionState.CONFIGURED}
            and (item.completeness is None or item.completeness == 1)
            for item in items
        ) and not (domain == "Métricas de runtime" and has_runtime_metrics is False):
            continue
        states = Counter(
            CollectionState.PARTIAL
            if item.state in {CollectionState.COLLECTED, CollectionState.CONFIGURED}
            and item.completeness is not None and item.completeness < 1
            else item.state
            for item in items
        )
        state = "Parcial" if len(states) > 1 else _COLLECTION_STATE_LABELS[next(iter(states))]
        counts = ", ".join(
            f"{_COLLECTION_STATE_LABELS[key]}: {value}" for key, value in sorted(states.items())
        )
        reason = counts
        if domain != _OPERATOR_CRDS and len(items) == 1 and items[0].limitation:
            reason = items[0].limitation
        if domain == "Logs de pods" and any("previous_logs_not_available" in (item.limitation or "") for item in items):
            reason = f"{counts}; `previous_logs_not_available`"
        effect = "Consultar a qualidade e completude da coleta."
        if domain == _OPERATOR_CRDS:
            effect = "CRDs não coletados ou vazios podem ocultar estado de operadores e recursos de plataforma."
        if domain == "Métricas de runtime" and has_runtime_metrics is False:
            state = "Indisponível"
            reason = "Nenhum container do namespace possui métricas válidas utilizáveis em PodMetrics."
            effect = "CPU e memória reais não podem ser usadas para dimensionamento; a análise fica limitada a requests e limits declarados."
        unit = "item" if len(items) == 1 else "itens"
        counted_rows.append((
            (
                f"{domain} ({len(items)} {unit})",
                state,
                reason,
                effect,
            ),
            len(items),
        ))
    if len(counted_rows) <= 15:
        return [row for row, _ in counted_rows]
    tail = counted_rows[14:]
    rows = [row for row, _ in counted_rows[:14]]
    rows.append((
        f"Outros domínios ({len(tail)})",
        "Agrupado",
        f"{sum(count for _, count in tail)} itens adicionais consolidados",
        "Detalhes granulares permanecem no apêndice.",
    ))
    return rows


def _overall_completeness(report: AnalysisReport) -> str:
    values = [
        item.completeness
        for item in report.collection_metadata
        if item.completeness is not None
    ]
    if not values:
        return "Desconhecida"
    if all(item >= 1 for item in values):
        return "Completa"
    if any(item > 0 for item in values):
        return "Parcial"
    return "Desconhecida"


_SENSITIVE_EVIDENCE = re.compile(
    r"secret|token|credential|password|private.?key|chave privada",
    re.IGNORECASE,
)


def _finding_evidence_fragments(finding: Finding, locale: str) -> list[str]:
    lines: list[str] = []
    for item in finding.evidence:
        line = translate_report(item.description, locale)
        if item.value:
            value = (
                translate_report("[redigido]", locale)
                if _SENSITIVE_EVIDENCE.search(f"{item.description} {item.field_path or ''}")
                else translate_report(item.value, locale)
            )
            if finding.category == "ARCH" and item.description == "Composição proposta":
                def localize_count(match: re.Match[str]) -> str:
                    count = int(match[1])
                    template = "({count} workload:" if count == 1 else "({count} workloads:"
                    return translate_report(template, locale).format(count=_format_report_count(count, locale))

                line += ": " + re.sub(r"\((\d+) workloads?:", localize_count, value)
            else:
                line += f": `{value}`"
        if item.container:
            line += f" (container `{item.container}`)"
        lines.append(line)
    return lines


def _finding_observed_facts(finding: Finding, locale: str) -> str:
    fragments = _finding_evidence_fragments(finding, locale)
    return "\n".join(f"- {fragment}" for fragment in fragments) or (
        "- " + translate_report(
            "Evidência estruturada registrada na fonte referenciada.",
            locale,
        )
    )


def _probe_summary(workload: Workload) -> str:
    if not workload.containers:
        return "Nenhuma"
    parts: list[str] = []
    for c in workload.containers:
        probes = (
            ("R", c.readiness_probe),
            ("L", c.liveness_probe),
            ("S", c.startup_probe),
        )
        tokens = "·".join(
            "⚪ R: N/A" if label == "R" and workload.kind in {"Job", "CronJob"}
            else f"{'🟢' if probe is not None else '🟠'} {label}"
            for label, probe in probes
        )
        parts.append(f"`{c.name}`: {tokens}")
    return "; ".join(parts)


def _probe_legend(locale: str) -> str:
    source = (
        "_Legenda de probes: R = readiness, L = liveness, S = startup; "
        "🟢 configurada, 🟠 ausente._"
    )
    return translate_report(source, locale) + "\n"


def _selector_summary(workload: Workload) -> str:
    if not workload.node_selector:
        return "—"
    return ", ".join(f"{k}={v}" for k, v in sorted(workload.node_selector.items()))


def _affinity_summary(workload: Workload) -> str:
    if has_pod_anti_affinity(workload):
        return "podAntiAffinity"
    if workload.affinity:
        return "affinity configurada"
    return "Nenhuma"


def _hpa_summary(workload: Workload) -> str:
    parts: list[str] = []
    if workload.hpa is not None:
        hpa_parts: list[str] = []
        if workload.hpa.min_replicas is not None:
            hpa_parts.append(f"min={workload.hpa.min_replicas}")
        if workload.hpa.max_replicas is not None:
            hpa_parts.append(f"max={workload.hpa.max_replicas}")
        if workload.hpa.current_replicas is not None:
            hpa_parts.append(f"current={workload.hpa.current_replicas}")
        if workload.hpa.desired_replicas is not None:
            hpa_parts.append(f"desired={workload.hpa.desired_replicas}")
        if workload.hpa.conditions:
            short_conditions = []
            for condition in workload.hpa.conditions[:2]:
                short_conditions.append(
                    f"{condition.condition_type}={condition.status}"
                    .replace("True", "True")
                    .replace("False", "False")
                )
            hpa_parts.append(" · ".join(short_conditions))
        elif (
            workload.hpa.current_replicas is None
            and workload.hpa.desired_replicas is None
            and not workload.hpa.current_metrics
            and workload.hpa.last_scale_time is None
            and workload.hpa.observed_generation is None
        ):
            hpa_parts.append("status indisponível")
        if workload.hpa.behavior is not None:
            hpa_parts.append("behavior configurado")
        parts.append("HPA: " + (", ".join(hpa_parts) if hpa_parts else workload.hpa.name))
    if workload.vpa is not None:
        mode = workload.vpa.update_mode or "—"
        parts.append(f"VPA: {workload.vpa.name} (mode={mode})")
    return "; ".join(parts) if parts else "—"


def _pdb_summary(workload: Workload) -> str:
    if workload.pdb is None:
        return "—"
    parts: list[str] = []
    if workload.pdb.min_available is not None:
        parts.append(f"minAvailable={workload.pdb.min_available}")
    if workload.pdb.max_unavailable is not None:
        parts.append(f"maxUnavailable={workload.pdb.max_unavailable}")
    if workload.pdb.disruptions_allowed is not None:
        count = workload.pdb.disruptions_allowed
        parts.append(f"({count} {message('disruption_one' if count == 1 else 'disruption_many')})")
    summary = " · ".join(parts)
    return f"PDB: {summary}" if summary else f"PDB: {workload.pdb.name}"


def _update_strategy_summary(workload: Workload) -> str:
    if workload.update_strategy:
        return workload.update_strategy
    if workload.kind == "CronJob" and workload.schedule:
        return f"schedule={workload.schedule}"
    return "—"


def _container_cpu_limit_m(workload: Workload) -> str:
    total = 0.0
    has_any = False
    for c in workload.containers:
        if c.cpu_limit is not None:
            total += c.cpu_limit.normalized_value
            has_any = True
    return format_cpu_millicores(total) if has_any else "—"


def _container_mem_limit(workload: Workload) -> str:
    total = 0.0
    has_any = False
    for c in workload.containers:
        if c.memory_limit is not None:
            total += c.memory_limit.normalized_value
            has_any = True
    return format_memory_bytes(total) if has_any else "—"


def _container_cpu_request_m(workload: Workload) -> str:
    if workload.total_cpu_request_per_pod_millicores is None:
        return "—"
    return format_cpu_millicores(workload.total_cpu_request_per_pod_millicores)


def _container_mem_request(workload: Workload) -> str:
    if workload.total_memory_request_per_pod_bytes is None:
        return "—"
    return format_memory_bytes(workload.total_memory_request_per_pod_bytes)


def _replicas_display(workload: Workload) -> str:
    if workload.is_job_completed:
        return "🟢 Concluído"
    desired = workload.replicas_desired
    ready = workload.replicas_ready
    if desired is None and ready is None:
        return "—"
    if ready is None:
        return str(desired)
    return f"{desired}/{ready}"


def _workloads_tables(workloads: tuple[Workload, ...]) -> tuple[str, str]:
    compute: list[tuple[str, ...]] = []
    placement: list[tuple[str, ...]] = []
    for wl in workloads:
        batch = wl.kind in {"Job", "CronJob"}
        replicas = _replicas_display(wl)
        if batch:
            replicas = f"{replicas} · ⚪ N/A" if wl.is_job_completed else "⚪ N/A"
        hpa = "⚪ N/A" if batch and not (wl.hpa or wl.vpa) else _hpa_summary(wl)
        pdb = "⚪ N/A" if batch and not wl.pdb else _pdb_summary(wl)
        config_refs = ", ".join(wl.referenced_configmaps) or "—"
        secret_refs = ", ".join(wl.referenced_secrets) or "—"
        nodes = ", ".join(sorted({p.node_name for p in wl.placements if p.node_name})) or "—"
        compute.append(
            (
                f"`{wl.name}`",
                wl.kind,
                replicas,
                wl.qos_class or "—",
                f"{_container_cpu_request_m(wl)} / {_container_cpu_limit_m(wl)}",
                f"{_container_mem_request(wl)} / {_container_mem_limit(wl)}",
                _probe_summary(wl),
            )
        )
        placement.append(
            (
                f"`{wl.name}`",
                _update_strategy_summary(wl),
                f"{hpa} / {pdb}",
                config_refs,
                secret_refs,
                f"{nodes}; selector: {_selector_summary(wl)} / {_affinity_summary(wl)}",
            )
        )
    return (
        _md_table(
            ("Workload", "Kind", "Réplicas (desej./prontas)", "QoS",
             "CPU (Req / Lim)", "Mem (Req / Lim)", "Probes"),
            compute, (":---", ":---:", ":---:", ":---:", "---:", "---:", ":---"),
        ),
        _md_table(
            ("Workload", "Estratégia/Schedule", "HPA / PDB", "ConfigMaps",
             "Secrets", "Node selector / Afinidade"),
            placement, (":---", ":---:", ":---:", ":---", ":---", ":---:"),
        ),
    )


def _placement_table(
    workloads: tuple[Workload, ...],
    nodes: tuple[WorkNode, ...],
    locale: str = "pt-BR",
) -> str:
    node_map = _node_by_name(nodes)
    rows: list[tuple[str, ...]] = []
    for wl in workloads:
        for placement in wl.placements:
            node = node_map.get(placement.node_name or "")
            role = node_role_label(node) if node else "—"
            rows.append(
                (
                    f"`{placement.pod_name}`",
                    f"`{wl.name}`",
                    placement.node_name or "—",
                    role,
                    placement.qos_class or "—",
                )
            )
    if not rows:
        return (
            "Informação de placement não disponível nos dados coletados "
            "(arquivos de Pod ausentes ou sem `status.hostIP`/`spec.nodeName`).\n"
        )
    return _md_table(
        (
            "Pod",
            "Workload",
            translate_report("Nó", locale),
            translate_report("Papel do nó", locale),
            translate_report("QoS (pod)", locale),
        ),
        rows,
    )


def _runtime_metrics_table(workloads: tuple[Workload, ...], locale: str) -> str:
    """Tabela de *usage* (PodMetrics) — nunca confundir com request/limit."""
    rows: list[tuple[str, ...]] = []
    for wl in workloads:
        for snapshot in wl.metrics:
            for cm in snapshot.containers:
                ts = snapshot.timestamp or "—"
                rows.append(
                    (
                        f"`{snapshot.pod_name}`",
                        f"`{wl.name}`",
                        f"`{cm.container_name}`",
                        _format_usage_cpu(cm.cpu_usage),
                        _format_usage_memory(cm.memory_usage),
                        ts,
                    )
                )
    if not rows:
        return translate_report(
            "Métricas de runtime (CPU/memory **usage**) não disponíveis nos dados coletados.\n",
            locale,
        )
    intro = (
        "> "
        + translate_report(
            "Valores abaixo são **uso real medido** (fonte: `pods.metrics.k8s.io`), snapshot pontual — **não** são requests nem limits configurados.\n",
            locale,
        )
        + "\n"
    )
    return intro + _md_table(
        (
            "Pod",
            "Workload",
            translate_report("Container", locale),
            translate_report("CPU usage", locale),
            translate_report("Mem usage", locale),
            translate_report("Timestamp", locale),
        ),
        rows,
        (":---", ":---", ":---", "---:", "---:", ":---"),
    )


def _architecture_legend() -> str:
    return (
        "**Diagrama gerado a partir dos manifests YAML do namespace.**\n\n"
        "As setas representam vínculos declarados nos manifests, não tráfego observado.\n"
    )


def _architecture_inventory(
    diagram: FlowchartDataset,
    bundle: AssessmentBundle | None = None,
    proposal=None,
) -> tuple[tuple[Path, ...], str]:
    sources = {
        (ref.resource_kind, ref.resource_name): Path(ref.file_path)
        for node in diagram.nodes for ref in node.provenance if ref.file_path
    }

    def count(*kinds: str) -> int:
        return sum(kind in kinds for kind, _ in sources)

    workload_count = sum(node.node_type == "workload" and bool(node.provenance) for node in diagram.nodes)
    if bundle is not None and proposal is not None:
        selected = {name for name in proposal.workload_names}
        selected_workloads = tuple(wl for wl in bundle.context.workloads if wl.name in selected)
        workload_count = len(selected_workloads)
        pod_count = sum(len(wl.placements) for wl in selected_workloads)
        pvc_names = {pvc.name for pvc in bundle.context.pvcs}
        storage_count = len({
            volume.claim_name
            for wl in selected_workloads
            for volume in wl.volumes
            if volume.claim_name and volume.claim_name in pvc_names
        })
        config_count = count("ConfigMap", "Secret")
        networking_count = len({
            node.label
            for node in diagram.nodes
            if node.node_type in {"route", "service", "external_service"}
        })
        autoscaler_count = sum(
            1
            for wl in selected_workloads
            for resource in (wl.hpa, wl.vpa, wl.pdb)
            if resource is not None
        )
    else:
        pod_count = count("Pod")
        networking_count = count("Route", "Ingress", "Service")
        storage_count = count("PersistentVolumeClaim")
        config_count = count("ConfigMap", "Secret")
        autoscaler_count = count("HorizontalPodAutoscaler", "VerticalPodAutoscaler", "PodDisruptionBudget")
    inventory = translate_report(
        "Workloads: {workloads} | Pods: {pods} | Rede: {network} | Armazenamento: {storage} | "
        "Configuração: {config} | Autoscalers/PDB: {autoscalers}", diagram.locale,
    ).format(
        workloads=workload_count, pods=pod_count, network=networking_count,
        storage=storage_count, config=config_count, autoscalers=autoscaler_count,
    )
    return tuple(sorted(set(sources.values()))), inventory


def _append_architecture_image_block(
    lines: list[str],
    *,
    figure_id: str,
    locale: str,
    image_path: str | None,
    inventory: str,
    yaml_sources: tuple[str, ...],
    include_sources: bool = True,
) -> None:
    lines.append(f"**Inventário YAML:** {inventory}")
    lines.append("")
    if image_path is None:
        lines.append(
            "> Diagrama de arquitetura indisponível: não foi possível gerar a "
            "visualização a partir dos manifests YAML do inventário.\n"
        )
        return
    if include_sources and yaml_sources:
        lines.append("**Manifests YAML utilizados:**")
        for source in yaml_sources[:12]:
            lines.append(f"- `{source}`")
        if len(yaml_sources) > 12:
            count = len(yaml_sources) - 12
            key = "… e mais um arquivo" if count == 1 else "… e mais {count} arquivos"
            lines.append(f"- _{translate_report(key, locale).format(count=_format_report_count(count, locale))}_")
        lines.append("")
    lines.append(_localized_figure_markdown(figure_id, locale))


def _proposed_namespaces_section(
    bundle: AssessmentBundle,
    diagram_renderer: DiagramRenderer | None,
    *,
    locale: str,
    include_sources: bool = True,
) -> str:
    partition = propose_namespace_partition_from_context(bundle.context)
    if not partition.groups:
        return ""

    diagrams = {
        group.slug: build_proposed_namespace_architecture_diagram(
            bundle, group, locale, groups=partition.groups,
        )
        for group in partition.groups
        if partition.should_split
    }
    outbound = {
        slug: tuple(sorted({
            node.subgraph for node in diagram.nodes
            if node.node_type == "external_service" and node.subgraph is not None
        }))
        for slug, diagram in diagrams.items() if diagram is not None
    }
    incoming = {namespace for names in outbound.values() for namespace in names}
    rows: list[tuple[str, ...]] = []
    for group in partition.groups:
        apps = ", ".join(f"`{app_group_label(name, locale)}`" for name in group.app_groups) or "—"
        workloads = ", ".join(f"`{name}`" for name in group.workload_names)
        residual = (
            ", ".join(f"`{name}`" for name in outbound.get(group.slug, ()))
            or translate_report("nenhuma evidenciada", locale)
        )
        rows.append(
            (
                apps,
                f"`{group.suggested_name}`",
                str(len(group.workload_names)),
                workloads,
                group.role,
                residual,
            )
        )

    if partition.should_split:
        intro = (
            f"O namespace `{partition.current_namespace}` concentra "
            f"**{partition.workload_count} workloads** em "
            f"**{len(partition.groups)} grupos de aplicação**. "
            "Workloads sem rótulo de aplicação começam separados. Seletores de Service, "
            "referências de ambiente ou ConfigMap a Services e objetos compartilhados "
            "(PVC, Secret, ConfigMap) conectam os grupos. CAs de plataforma não criam vínculos."
        )
    else:
        intro = (
            f"O namespace `{partition.current_namespace}` concentra "
            f"**{partition.workload_count} workloads**. "
            f"{partition.skip_reason or ''} "
            "A tabela abaixo mostra o agrupamento de aplicações observado."
        )

    lines = [
        intro,
        "",
        _md_table(
            (
                "Grupo de aplicação",
                "Namespace sugerido",
                "Qtd.",
                "Workloads",
                "Papel",
                "Comunicação com outros grupos",
            ),
            rows,
        ),
        "",
        "> A comunicação residual passaria a ser entre namespaces e exige "
        "NetworkPolicy, DNS (`svc.namespace.svc`) e RBAC explícitos. "
        "Tráfego real (service mesh) não está no dump — validar antes de migrar.\n",
    ]

    if any(len(group.workload_names) == 1 for group in partition.groups):
        lines.append(translate_report(
            "> Um workload isolado no grafo não justifica por si só criar um namespace. "
            "Confirme os limites da aplicação e as dependências em runtime com os responsáveis.",
            locale,
        ))
        lines.append("")

    if not partition.should_split:
        return "\n".join(lines)

    isolated = False
    for group in partition.groups:
        diagram = diagrams.get(group.slug)
        if diagram is None:
            continue
        if (
            len(group.workload_names) == 1
            and group.suggested_name not in incoming
            and not any(node.node_type in {"route", "config", "external_service"} for node in diagram.nodes)
            and not any(edge.edge_type == "calls" for edge in diagram.edges)
            and not any(
                ref.resource_kind in {"HorizontalPodAutoscaler", "VerticalPodAutoscaler", "PodDisruptionBudget"}
                for node in diagram.nodes for ref in node.provenance
            )
        ):
            isolated = True
            continue
        lines.append(f"#### Arquitetura proposta — `{group.suggested_name}`")
        lines.append("")
        lines.append(group.rationale)
        if outbound.get(group.slug):
            nodes = {node.id: node for node in diagram.nodes}
            calls = sorted({
                f"`{nodes[edge.source_id].label}` → `{nodes[edge.target_id].subgraph}/{nodes[edge.target_id].label}`"
                for edge in diagram.edges if edge.communication_scope == "cross_namespace"
            })
            lines.append("")
            lines.append("**Chamadas que passariam a ser entre namespaces:**")
            lines.extend(f"- {call}" for call in calls)
        lines.append("")
        manifests, inventory = _architecture_inventory(diagram, bundle, group)
        result = (
            diagram_renderer.render_report_architecture(
                manifests, diagram, locale, viz_id=f"{PROPOSED_NAMESPACE_VIZ_PREFIX}{group.slug}",
            )
            if diagram_renderer is not None
            else None
        )
        _append_architecture_image_block(
            lines,
            figure_id=f"fig-proposed-ns-{group.slug}",
            locale=locale,
            image_path=result.image_relpath if result else None,
            inventory=inventory,
            yaml_sources=result.yaml_sources if result else (),
            include_sources=include_sources,
        )
    if isolated:
        caption = message("singleton_table_note", locale)
        lines.append(f"_{caption}_")
    return "\n".join(lines)


def _render_architecture_text_fallback(bundle: AssessmentBundle, locale: str = "pt-BR") -> str:
    """Representação textual das relações de entrada evidenciadas."""
    svc_by_name = {svc.name: svc for svc in bundle.context.services}
    workloads = sorted(bundle.context.workloads, key=lambda wl: wl.name)
    workload_by_service: dict[str, list[str]] = {}
    for workload in workloads:
        labels = workload.pod_template_labels or workload.match_labels
        for service in bundle.context.services:
            selector = service.selector
            if not selector:
                continue
            if all(labels.get(key) == value for key, value in selector.items()):
                workload_by_service.setdefault(service.name, []).append(workload.name)

    route_lines: list[str] = []
    if bundle.context.routes:
        for route in sorted(bundle.context.routes, key=lambda r: r.name):
            target = route.target_service or "service-indefinido"
            client = translate_report("Cliente externo", locale)
            route_lines.append(f"[{client}] --> Route/{route.name} ({route.host or 'host-indefinido'})")
            route_lines.append("    |")
            route_lines.append("    v")
            route_lines.append(f"Service/{target}")
            if target in workload_by_service:
                for workload_name in workload_by_service[target]:
                    route_lines.append(f"          --> Workload/{workload_name}")
    if not route_lines:
        route_lines.append(f"[{translate_report('Cliente externo', locale)}] --> [Namespace]")
        for service in sorted(svc_by_name):
            target_names = workload_by_service.get(service, [])
            route_lines.append("    |")
            route_lines.append("    v")
            route_lines.append(f"Service/{service}")
            for workload_name in target_names:
                route_lines.append(f"          --> Workload/{workload_name}")

    lines = [
        "```text",
        translate_report("Fluxo de entrada, Service e dependências internas", locale),
        "",
        *route_lines,
        "```",
    ]
    return "\n".join(lines)


def _namespace_architecture_section(
    bundle: AssessmentBundle,
    diagram_renderer: DiagramRenderer | None,
    *,
    locale: str = "pt-BR",
    include_legend: bool = True,
) -> str:
    """Diagrama de arquitetura do namespace e alternativa textual local."""
    diagram = build_report_architecture_diagram(bundle, locale)

    if diagram is None:
        return (
            "> Não foram identificadas relações de comunicação suficientes no "
            "inventário YAML para representar a arquitetura deste namespace.\n"
        )

    if diagram_renderer is not None:
        manifests, _ = _architecture_inventory(diagram)
        result = diagram_renderer.render_report_architecture(manifests, diagram, locale)
        image_path = result.image_relpath
    else:
        image_path = None

    lines = [_architecture_legend(), ""] if include_legend else []
    if image_path is None:
        unavailable = translate_report("Diagrama de arquitetura indisponível no diretório de saída atual.", locale)
        lines.append(f"_{unavailable}_")
        return "\n".join(lines)

    lines.append(
        render_figure_block(
            translate_report(
                "Como os fluxos de entrada, serviços internos, workloads e dependências "
                "de configuração/armazenamento se conectam no namespace?",
                locale,
            ),
            _localized_figure_markdown("fig-arch", locale),
            _architecture_figure_summary(diagram, locale),
        )
    )
    return "\n".join(lines)


def _namespace_totals_table(bundle: AssessmentBundle, locale: str = "pt-BR") -> str:
    wl_diag = bundle.diagnostic.workloads
    wn_diag = bundle.diagnostic.worknodes
    workloads = bundle.context.workloads
    nodes = bundle.context.nodes

    _, pool_nodes, pool_desc = _pool_summary(
        nodes, tuple(w for w in workloads if w.in_active_reservation_scope),
    )
    pool_cpu = pool_cpu_allocatable_millicores(pool_nodes)
    pool_mem = pool_memory_allocatable_bytes(pool_nodes)

    pool_cpu_display = (
        format_cpu_millicores(pool_cpu) if pool_cpu is not None else "indisponível"
    )
    pool_mem_display = (
        format_memory_bytes(pool_mem) if pool_mem is not None else "indisponível"
    )

    rows = [
        (
            "CPU request (soma namespace)",
            wl_diag.cpu_requests.display,
            wl_diag.cpu_requests.note or "—",
        ),
        (
            "CPU limit (soma namespace)",
            wl_diag.cpu_limits.display,
            wl_diag.cpu_limits.note or "—",
        ),
        (
            "Memória request (soma namespace)",
            wl_diag.memory_requests.display,
            wl_diag.memory_requests.note or "—",
        ),
        (
            "Memória limit (soma namespace)",
            wl_diag.memory_limits.display,
            wl_diag.memory_limits.note or "—",
        ),
        (
            "Nós worker (coletados)",
            str(wn_diag.worknode_count),
            "Total no dump de worknodes",
        ),
        (
            "Pool de scheduling relevante",
            f"{len(pool_nodes)} {translate_report('nó' if len(pool_nodes) == 1 else 'nós', locale)}",
            f"`{pool_desc}`",
        ),
        (
            "CPU allocatable (pool relevante)",
            pool_cpu_display,
            "—",
        ),
        (
            "Memória allocatable (pool relevante)",
            pool_mem_display,
            "—",
        ),
    ]
    return _md_table(("Métrica", "Valor", "Observação"), list(rows), (":---", "---:", ":---"))


def _resource_balance_table(bundle: AssessmentBundle) -> str:
    """Comparativo request/limit/usage agregado do namespace (snapshot)."""
    wl_diag = bundle.diagnostic.workloads
    workloads = bundle.context.workloads

    cpu_usage, mem_usage = aggregate_runtime_usage(workloads)

    def _pct(usage: float | None, total_norm: float | None) -> str:
        if usage is None or total_norm is None or total_norm <= 0:
            return "—"
        return f"{usage / total_norm * 100:.1f}%"

    cpu_req = wl_diag.cpu_requests.total_normalized
    cpu_lim = wl_diag.cpu_limits.total_normalized
    mem_req = wl_diag.memory_requests.total_normalized
    mem_lim = wl_diag.memory_limits.total_normalized

    rows = [
        (
            "CPU",
            wl_diag.cpu_requests.display,
            wl_diag.cpu_limits.display,
            format_cpu_millicores(cpu_usage) if cpu_usage is not None else "indisponível",
            _pct(cpu_usage, cpu_req),
            _pct(cpu_usage, cpu_lim),
        ),
        (
            "Memória",
            wl_diag.memory_requests.display,
            wl_diag.memory_limits.display,
            format_memory_bytes(mem_usage) if mem_usage is not None else "indisponível",
            _pct(mem_usage, mem_req),
            _pct(mem_usage, mem_lim),
        ),
    ]
    intro = (
        "> Uso real é **snapshot pontual** (PodMetrics); requests/limits são "
        "configuração declarada nos controllers de workload.\n\n"
    )
    return intro + _md_table(
        (
            "Recurso",
            "Total request",
            "Total limit",
            "Uso real (snapshot)",
            "Uso vs request",
            "Uso vs limit",
        ),
        rows,
        (":---", "---:", "---:", "---:", "---:", "---:"),
    )


def _resource_configuration_suggestions(bundle: AssessmentBundle, locale: str) -> str:
    """Render declared resource values without inferring new sizing targets."""
    lines = [
        "### Perfis declarados de containers",
        "",
        "> Os valores sugeridos reproduzem apenas requests e limits declarados nos "
        "manifests do assessment. Métricas de uso são snapshots pontuais e não "
        "permitem calcular novos valores de sizing; campos não declarados são "
        "indicados como indisponíveis e omitidos do YAML.",
        "",
    ]
    workloads = bundle.context.workloads
    if not any(workload.containers for workload in workloads):
        lines.append("Nenhum workload/container com dados de recursos foi encontrado no assessment.")
        return "\n".join(lines)

    profiles: dict[tuple[float | None, ...], tuple[ContainerSpec, set[tuple[str, str]]]] = {}
    for workload in workloads:
        for container in workload.containers:
            quantities = (container.cpu_request, container.cpu_limit, container.memory_request, container.memory_limit)
            key = tuple(quantity.normalized_value if quantity is not None else None for quantity in quantities)
            if key not in profiles:
                profiles[key] = (container, set())
            profiles[key][1].add((workload.name, container.name))

    for index, (container, assignments) in enumerate(profiles.values(), 1):
        rows: list[tuple[str, ...]] = []
        signature: list[str] = []
        for label, request, limit in (
            ("CPU", container.cpu_request, container.cpu_limit),
            ("Memória", container.memory_request, container.memory_limit),
        ):
            request_text = f"`{request.raw}`" if request is not None else "—"
            limit_text = f"`{limit.raw}`" if limit is not None else "—"
            ratio = "—"
            if request is not None and limit is not None and request.normalized_value > 0:
                ratio = f"{format_locale_number(limit.normalized_value / request.normalized_value, locale, decimals=1)}x"
            rows.append((f"**{label}**", request_text, limit_text, ratio))
            signature.append(f"{label} {request.raw if request else '—'} / {limit.raw if limit else '—'}")
        heading = " · ".join(signature) if any(value is not None for value in (
            container.cpu_request, container.cpu_limit, container.memory_request, container.memory_limit,
        )) else "Sem requests/limits"
        lines.extend([
            f"#### Perfil P-{index:02d} — {heading}",
            "",
            "**Aplicado a:** " + ", ".join(f"`{name}` (`{container_name}`)" for name, container_name in sorted(assignments)),
            "",
            _md_table(("Métrica", "Request", "Limit", "Razão"), rows, (":---", "---:", "---:", "---:")),
        ])
    return "\n".join(lines)


def _hpa_configuration_suggestions(bundle: AssessmentBundle) -> str:
    lines = [
        "### HPA (Horizontal Pod Autoscaler)",
        "",
        "> A configuração abaixo só reproduz valores explicitamente declarados no assessment. "
        "Snapshots pontuais não justificam novos limites de réplicas nem targets de utilização.",
        "",
    ]
    workloads_with_hpa = [workload for workload in bundle.context.workloads if workload.hpa]
    if not workloads_with_hpa:
        lines.append(
            "Nenhum HPA foi identificado. Os dados disponíveis não são suficientes para "
            "justificar `minReplicas`, `maxReplicas` ou targets de métricas."
        )
        return "\n".join(lines)

    api_versions = {
        "Deployment": "apps/v1",
        "StatefulSet": "apps/v1",
        "ReplicationController": "v1",
        "DeploymentConfig": "apps.openshift.io/v1",
    }
    for workload in workloads_with_hpa:
        hpa = workload.hpa
        assert hpa is not None
        lines.extend([f"#### Workload: `{workload.name}`", ""])

        api_version = api_versions.get(hpa.target_workload_kind or "")
        complete_target = bool(hpa.target_workload_name and api_version)
        valid_max = hpa.max_replicas is not None and hpa.max_replicas >= 1
        metrics: list[tuple[str, int]] = []
        for description in hpa.metrics:
            match = re.fullmatch(r"(cpu|memory):(\d+)%", description)
            if not match:
                continue
            resource, target = match.groups()
            if workload.containers and all(
                getattr(container, f"{resource}_request") is not None
                for container in workload.containers
            ):
                metrics.append((resource, int(target)))

        if not (complete_target and valid_max and metrics):
            lines.append(
                "O HPA existente não contém dados suficientes para gerar um exemplo "
                "configurável: são necessários `maxReplicas`, um alvo suportado e pelo "
                "menos um target percentual de CPU/memória com requests declarados. "
                "Os campos ausentes ou não verificáveis foram omitidos."
            )
            lines.append("")
            continue

        lines.append(
            "Justificativa: `maxReplicas`, o alvo, os targets percentuais e os requests "
            "foram encontrados no assessment; nenhum valor foi inferido. `minReplicas` "
            "só é incluído quando foi declarado."
        )
        lines.extend(["", "```yaml", "apiVersion: autoscaling/v2", "kind: HorizontalPodAutoscaler", "metadata:"])
        lines.append(f"  name: {json.dumps(hpa.name)}")
        lines.append(f"  namespace: {json.dumps(workload.namespace)}")
        lines.extend(
            [
                "spec:",
                "  scaleTargetRef:",
                f"    apiVersion: {api_version}",
                f"    kind: {hpa.target_workload_kind}",
                f"    name: {json.dumps(hpa.target_workload_name)}",
            ]
        )
        if hpa.min_replicas is not None and hpa.min_replicas >= 1:
            lines.append(f"  minReplicas: {hpa.min_replicas}")
        lines.append(f"  maxReplicas: {hpa.max_replicas}")
        lines.append("  metrics:")
        for resource, target in metrics:
            lines.extend(
                [
                    "    - type: Resource",
                    f"      resource:\n        name: {resource}",
                    "        target:",
                    "          type: Utilization",
                    f"          averageUtilization: {target}",
                ]
            )
        lines.extend(["```", ""])
    return "\n".join(lines)


def _workload_kinds_summary(workloads: tuple[Workload, ...]) -> str:
    counts: dict[str, int] = {}
    for wl in workloads:
        counts[wl.kind] = counts.get(wl.kind, 0) + 1
    if not counts:
        return "_Nenhum workload identificado._\n"
    rows = [(kind, str(count)) for kind, count in sorted(counts.items())]
    return _md_table(("Controller", "Quantidade"), rows)


def _workloads_summary_table(workloads: tuple[Workload, ...]) -> str:
    rows: list[tuple[str, ...]] = []
    for wl in workloads:
        replicas = _replicas_display(wl)
        rows.append((f"`{wl.name}`", wl.kind, replicas, wl.qos_class or "—"))
    return _md_table(
        ("Workload", "Kind", "Réplicas (desej./prontas)", "QoS"),
        rows,
    )


def _findings_index_table(
    findings: tuple[Finding, ...],
    section_ids: dict[str, str],
) -> str:
    rows: list[tuple[str, ...]] = []
    for group in group_identical_res_findings(findings):
        primary = group[0]
        summary = primary.analysis
        if len(summary) > 120:
            summary = summary[:117] + "..."
        if len(group) == 1:
            finding_id = _finding_link(primary.id, section_ids)
            workload_col = primary.workload or "—"
        else:
            first_id = group[0].id
            last_id = group[-1].id
            finding_id = (
                f"{_finding_link(first_id, section_ids)} … "
                f"{_finding_link(last_id, section_ids)} "
                f"({len(group)})"
            )
            unit = "itens" if primary.id.startswith("ML-") else "workloads"
            workload_col = f"{len(group)} {unit}"
        rows.append(
            (
                finding_id,
                primary.severity.value,
                primary.category,
                workload_col,
                summary.replace("|", "\\|"),
            )
        )
    return _md_table(
        ("ID", "Severidade", "Categoria", "Workload", "Resumo"),
        rows,
    )


def _severity_priority(severity: Severity) -> str:
    if severity in (Severity.CRITICAL, Severity.HIGH):
        return "Alta"
    if severity == Severity.MEDIUM:
        return "Média"
    return "Baixa"


def _acceptance_criterion(finding: Finding) -> str:
    category = finding.category
    rule = finding.rule_id or ""
    if category == "ARCH":
        return "Validar os grupos com os responsáveis e testar DNS, RBAC e NetworkPolicy entre namespaces"
    if category == "WORKLOAD":
        return message("dependency_acceptance")
    if category in ("MEM",):
        return "Uso de memória confortavelmente abaixo do novo request em métricas de 7 dias"
    if category == "PROBE":
        if rule.startswith("PROBE-READINESS-"):
            return "Pods prontos recebem tráfego; falha simulada de readiness retira o Pod dos endpoints prontos"
        if rule.startswith("PROBE-STARTUP-"):
            return "A aplicação inicializa dentro da janela da startupProbe antes de executar as demais probes"
        if rule.startswith("PROBE-LIVENESS-"):
            return "Container saudável não reinicia; falha persistente de liveness reinicia o container"
        return "Probes respondem OK em ambiente saudável; validar o comportamento esperado em falha simulada"
    if category in ("CPU", "RES"):
        return "Validar com métricas históricas de 7–30 dias antes de promover a produção"
    if rule == "REPLICA-PDB-BLOCKED":
        return "Validar `disruptionsAllowed >= 1` ou a adequação de `minAvailable`/`maxUnavailable` à contagem de réplicas"
    if rule == "REPLICA-PDB-MISSING":
        return "Confirmar que o seletor do PDB cobre os Pods e preserva a disponibilidade planejada durante evictions"
    if rule == "WNODE-SINGLE-WORKER-CONCENTRATION":
        return message("wnode_single_criterion")
    if category in {"REPLICA", "SCHED", "WNODE"} and any(
        source.resource_kind == "Job" and source.resource_name == finding.workload
        for source in finding.sources
    ):
        return "Confirmar que o Job atinge as conclusões esperadas e registra `Complete=True`"
    if rule == "REPLICA-SINGLE":
        return "Validar o mínimo de réplicas prontas definido para alta disponibilidade durante rollout ou manutenção"
    if rule in {"REPLICA-READY-MISMATCH", "REPLICA-POD-NOT-READY", "REPLICA-DAEMONSET-READY"}:
        return "Confirmar que os Pods esperados estão prontos (`Ready=True`)"
    if rule == "REPLICA-CURRENT-MISMATCH":
        return "Confirmar que a contagem de réplicas atuais converge para a desejada após o rollout"
    if rule == "REPLICA-CONTAINER-WAITING":
        return "Confirmar que o container inicia sem permanecer em `waiting` ou acumular reinícios"
    if category in ("SCHED", "WNODE") or rule == "REPLICA-NODE-CONCENTRATION":
        return "Réplicas distribuídas em nós distintos (`oc get pods -o wide`)"
    if rule == "EVENT-HPA-METRICS-API":
        return "Confirmar que `metrics.k8s.io` retorna métricas dos Pods e o HPA calcula a escala"
    if category == "EVENT":
        return "Warning deixou de se repetir em `oc get events` após a correção"
    if category == "OPER":
        return "CSV no currentCSV do canal aprovado; Subscription sem UpgradePending"
    if category in _ML_CATEGORIES:
        return "Investigação documentada; sem ação obrigatória sem evidência adicional"
    return "Validar em ambiente não produtivo antes de promover"


def _action_plan_table(
    findings: tuple[Finding, ...],
    section_ids: dict[str, str],
    locale: str = "pt-BR",
    workloads: tuple[Workload, ...] = (),
) -> str:
    actionable = [
        f for f in findings
        if f.severity in (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM)
    ]
    if not actionable:
        return "_Nenhuma ação recomendada com os dados atuais._\n"

    # Ordenar por prioridade
    order = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3, Severity.INFO: 4}
    actionable.sort(key=lambda f: (order.get(f.severity, 5), f.id))

    def effort(finding: Finding) -> str:
        rule = finding.rule_id or ""
        category = finding.category
        if rule.startswith(("CERT-", "RBAC-", "SCC-", "NETPOL-", "REPLICA-PDB-", "PROBE-", "EVENT-HPA")):
            return "Médio"
        if category in {"SECRET", "STORAGE", "OPER", "QOS", "MEM", "CPU", "RES"}:
            return "Alto" if category in {"OPER", "STORAGE"} else "Médio"
        return "Baixo"

    def action(finding: Finding) -> str:
        recommendation = (finding.recommendation or "").strip()
        if recommendation and recommendation not in {
            "—", "Validar a evidência antes de definir uma ação.",
        }:
            return recommendation
        return {
            "STORAGE": "Verificar o PVC e a configuração de armazenamento dos recursos afetados.",
            "WNODE": "Verificar requests e capacidade dos nós antes de ajustar o agendamento.",
            "SECRET": "Confirmar a referência ao Secret e sua disponibilidade sem expor seu conteúdo.",
            "LOG": "Investigar os sinais nos logs e correlacioná-los com os recursos afetados.",
        }.get(finding.category, "Investigar a evidência e verificar a configuração dos recursos afetados.")

    workload_kinds = {workload.name: workload.kind for workload in workloads}
    grouped_actions: dict[tuple[object, str], list[Finding]] = {}
    for finding in actionable:
        criterion = _acceptance_criterion(finding)
        key = (report_rule_group(finding) or action(finding), criterion)
        grouped_actions.setdefault(key, []).append(finding)

    rows: list[tuple[str, ...]] = []
    for (_, criterion), members in grouped_actions.items():
        primary = min(members, key=lambda f: (order.get(f.severity, 5), f.id))
        recommendation = " ".join(dict.fromkeys(action(item) for item in members))
        finding_ids = ", ".join(_finding_link(item.id, section_ids) for item in sorted(members, key=lambda f: f.id))
        resources: set[str] = set()
        for item in members:
            item_resources = set(finding_resources(item, workload_kinds))
            if not item_resources:
                for evidence in item.evidence:
                    if evidence.value and not _SENSITIVE_EVIDENCE.search(
                        f"{evidence.description} {evidence.field_path or ''}"
                    ):
                        item_resources.update(
                            f"`{match}`" for match in re.findall(
                                r"(?<![\w./-])([A-Z][A-Za-z0-9]*/[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(?![\w./-])",
                                evidence.value,
                            )
                        )
                if item.category == "LOG" and item.workload:
                    item_resources.update(
                        f"`{workload.kind}/{workload.name}`"
                        for workload in workloads
                        if workload.app_group == item.workload
                    )
                if not item_resources and item.category in {"ARCH", "SCHED"} and item.namespace:
                    item_resources.add(f"`Namespace/{item.namespace}`")
            resources.update(item_resources)
        resources_cell = ", ".join(sorted(resources)) if resources else "Não identificado na coleta"
        finding_cell = (
            f"{finding_ids}; {translate_report('Recursos', locale)}: {resources_cell}"
        )
        if report_rule_group(primary):
            finding_cell += ". " + grouped_finding_analysis_locale(members, locale)
        effort_values = {effort(item) for item in members}
        effort_cell = "Alto" if "Alto" in effort_values else "Médio" if "Médio" in effort_values else "Baixo"
        effort_labels = {
            "pt-BR": {"Baixo": "Baixo", "Médio": "Médio", "Alto": "Alto"},
            "en-US": {"Baixo": "Low", "Médio": "Medium", "Alto": "High"},
            "es-ES": {"Baixo": "Bajo", "Médio": "Medio", "Alto": "Alto"},
            "it-IT": {"Baixo": "Basso", "Médio": "Medio", "Alto": "Alto"},
        }
        effort_cell = effort_labels.get(locale, effort_labels["pt-BR"])[effort_cell]
        rows.append(
            (
                _severity_priority(primary.severity),
                recommendation,
                finding_cell,
                effort_cell,
                criterion,
            )
        )
    return _md_table(
        ("Prioridade", "Ação", "Finding", "Esforço", "Critério de aceite"),
        rows,
        (":---:", ":---", ":---", ":---:", ":---"),
    )


def _findings_by_categories(
    findings: tuple[Finding, ...],
    categories: tuple[str, ...],
) -> tuple[Finding, ...]:
    cat_set = set(categories)
    return tuple(f for f in findings if f.category in cat_set)


def _finding_anchor_id(finding_id: str) -> str:
    return generate_markdown_slug(finding_id)


def _finding_link(finding_id: str, section_ids: dict[str, str]) -> str:
    section_id = section_ids.get(finding_id, finding_id)
    anchor = _finding_anchor_id(section_id)
    return f"[`{finding_id}`](#{anchor})"


def _ml_scope_labels(locale: str) -> dict[str, str]:
    labels = {
        "pt-BR": {
            "title": "Panorama estatístico e insights de ML",
            "fleet_question": "Como os workloads deste namespace se comparam com a frota corporativa e quais desvios merecem investigação?",
            "local_question": "Como os workloads deste namespace se agrupam, se assemelham ou desviam estatisticamente entre si?",
            "reading": "Leitura dos modelos executados",
            "scope": "escopo",
            "workloads_local": "workloads locais",
            "fleet": "Percentis de frota",
            "fleet_scope": "escopo da comparação",
            "in_namespace": "em",
            "workloads": "workloads",
            "namespaces": "namespaces",
            "workload_singular": "workload",
            "workload_plural": "workloads",
            "namespace_singular": "namespace",
            "namespace_plural": "namespaces",
            "role": "papel",
            "excluding": "excluindo o próprio namespace",
            "anomaly": "Detecção de anomalia",
            "fleet_anomaly": "Isolation Forest de frota",
            "local_anomaly": "Isolation Forest local",
            "cluster": "Agrupamento de perfis",
            "similarity": "Similaridade estrutural",
            "cosine": "Cosseno",
            "score": "score",
            "features": "features estáticas",
            "convergence": "maior convergência observada",
            "singleton": "cluster singleton",
            "scope_note": "Escopo estatístico",
            "runtime_present": "métricas de runtime (`PodMetrics`) disponíveis neste snapshot; os modelos combinaram esses sinais, quando utilizáveis, com configuração estática declarada.",
            "runtime_absent": "métricas de runtime (`PodMetrics`) indisponíveis neste snapshot; os modelos avaliaram exclusivamente configuração estática declarada (`requests`, `limits`, razões, réplicas e probes).",
            "hypothesis": "Sinais estatísticos indicam atipicidade para investigação, não defeito confirmado.",
            "prioritized": "Lista priorizada de findings",
            "alt": "Insights estatísticos e ML",
        },
        "en-US": {
            "title": "Statistical overview and ML insights",
            "fleet_question": "How do this namespace's workloads compare with the corporate fleet, and which deviations require investigation?",
            "local_question": "How do this namespace's workloads group, resemble one another, or deviate statistically?",
            "reading": "Executed models overview",
            "scope": "scope",
            "workloads_local": "local workloads",
            "fleet": "Fleet percentiles",
            "fleet_scope": "comparison scope",
            "in_namespace": "in",
            "workloads": "workloads",
            "namespaces": "namespaces",
            "workload_singular": "workload",
            "workload_plural": "workloads",
            "namespace_singular": "namespace",
            "namespace_plural": "namespaces",
            "role": "role",
            "excluding": "excluding the namespace itself",
            "anomaly": "Anomaly detection",
            "fleet_anomaly": "fleet Isolation Forest",
            "local_anomaly": "local Isolation Forest",
            "cluster": "Profile clustering",
            "similarity": "Structural similarity",
            "cosine": "Cosine",
            "score": "score",
            "features": "static features",
            "convergence": "highest convergence observed",
            "singleton": "singleton cluster",
            "scope_note": "Statistical scope",
            "runtime_present": "runtime metrics (`PodMetrics`) are available in this snapshot; the models combined these signals, where usable, with declared static configuration.",
            "runtime_absent": "runtime metrics (`PodMetrics`) are unavailable in this snapshot; the models evaluated declared static configuration only (`requests`, `limits`, ratios, replicas, and probes).",
            "hypothesis": "Statistical signals indicate atypicality for investigation, not confirmed defects.",
            "prioritized": "Prioritized findings",
            "alt": "Statistical and ML insights",
        },
        "es-ES": {
            "title": "Panorama estadístico e insights de ML",
            "fleet_question": "¿Cómo se comparan los workloads de este namespace con la flota corporativa y qué desviaciones requieren investigación?",
            "local_question": "¿Cómo se agrupan, se asemejan o se desvían estadísticamente los workloads de este namespace?",
            "reading": "Lectura de los modelos ejecutados",
            "scope": "alcance",
            "workloads_local": "workloads locales",
            "fleet": "Percentiles de flota",
            "fleet_scope": "alcance de la comparación",
            "in_namespace": "en",
            "workloads": "workloads",
            "namespaces": "namespaces",
            "workload_singular": "workload",
            "workload_plural": "workloads",
            "namespace_singular": "namespace",
            "namespace_plural": "namespaces",
            "role": "rol",
            "excluding": "excluyendo el propio namespace",
            "anomaly": "Detección de anomalías",
            "fleet_anomaly": "Isolation Forest de flota",
            "local_anomaly": "Isolation Forest local",
            "cluster": "Agrupamiento de perfiles",
            "similarity": "Similaridad estructural",
            "cosine": "Coseno",
            "score": "puntuación",
            "features": "features estáticas",
            "convergence": "mayor convergencia observada",
            "singleton": "cluster singleton",
            "scope_note": "Alcance estadístico",
            "runtime_present": "las métricas de ejecución (`PodMetrics`) están disponibles en esta instantánea; los modelos combinaron estas señales, cuando fueron utilizables, con la configuración estática declarada.",
            "runtime_absent": "las métricas de ejecución (`PodMetrics`) no están disponibles en esta instantánea; los modelos evaluaron exclusivamente la configuración estática declarada (`requests`, `limits`, razones, réplicas y probes).",
            "hypothesis": "Las señales estadísticas indican atipicidad para investigación, no un defecto confirmado.",
            "prioritized": "Lista priorizada de hallazgos",
            "alt": "Insights estadísticos y ML",
        },
        "it-IT": {
            "title": "Panoramica statistica e insight ML",
            "fleet_question": "Come si confrontano i workload di questo namespace con la fleet aziendale e quali deviazioni richiedono un'indagine?",
            "local_question": "Come si raggruppano, si somigliano o deviano statisticamente i workload di questo namespace?",
            "reading": "Lettura dei modelli eseguiti",
            "scope": "ambito",
            "workloads_local": "workload locali",
            "fleet": "Percentili della fleet",
            "fleet_scope": "ambito del confronto",
            "in_namespace": "in",
            "workloads": "workload",
            "namespaces": "namespace",
            "workload_singular": "workload",
            "workload_plural": "workload",
            "namespace_singular": "namespace",
            "namespace_plural": "namespace",
            "role": "ruolo",
            "excluding": "escludendo il namespace stesso",
            "anomaly": "Rilevamento anomalie",
            "fleet_anomaly": "Isolation Forest della fleet",
            "local_anomaly": "Isolation Forest locale",
            "cluster": "Clustering dei profili",
            "similarity": "Similarità strutturale",
            "cosine": "Coseno",
            "score": "score",
            "features": "feature statiche",
            "convergence": "maggiore convergenza osservata",
            "singleton": "cluster singleton",
            "scope_note": "Ambito statistico",
            "runtime_present": "le metriche runtime (`PodMetrics`) sono disponibili nello snapshot; i modelli hanno combinato questi segnali, quando utilizzabili, con la configurazione statica dichiarata.",
            "runtime_absent": "le metriche runtime (`PodMetrics`) non sono disponibili nello snapshot; i modelli hanno valutato esclusivamente la configurazione statica dichiarata (`requests`, `limits`, rapporti, repliche e probe).",
            "hypothesis": "I segnali statistici indicano atipicità da investigare, non un difetto confermato.",
            "prioritized": "Elenco prioritizzato dei risultati",
            "alt": "Insight statistici e ML",
        },
    }
    return labels.get(locale, labels["pt-BR"])


def _first_evidence_value(finding: Finding, description: str) -> str:
    for item in finding.evidence:
        if item.description == description:
            return item.value or ""
    return ""


def _ml_formatted_number(value: str, locale: str, decimals: int = 3) -> str:
    try:
        return format_locale_number(float(value), locale, decimals=decimals)
    except (TypeError, ValueError):
        return value


def _ml_finding_links(findings: tuple[Finding, ...], category: str) -> str:
    ids = list(dict.fromkeys(
        finding.id for finding in findings if finding.category == category
    ))
    return ", ".join(
        f"[`{finding_id}`](#{generate_markdown_slug(finding_id)})"
        for finding_id in ids
    )


def _fleet_scope(finding: Finding, labels: dict[str, str]) -> str:
    baseline = _first_evidence_value(finding, "Baseline")
    counts = re.search(r"(\d+) workloads(?:\s*/\s*(\d+) namespaces)?", baseline)
    role = re.search(r"\bpapel=([^,\s]+)", baseline)
    parts = []
    if counts:
        workloads, namespaces = counts.groups()
        scope = f"{workloads} {labels['workload_singular' if workloads == '1' else 'workload_plural']}"
        if namespaces:
            unit = labels["namespace_singular" if namespaces == "1" else "namespace_plural"]
            scope += f" {labels['in_namespace']} {namespaces} {unit}"
        parts.append(scope)
    if role:
        parts.append(f"{labels['role']}=`{role[1]}`")
    return ", ".join([*parts, labels["excluding"]]) if parts else ""


def _ml_insights_section(
    findings: tuple[Finding, ...],
    workloads: tuple[Workload, ...],
    locale: str,
) -> str:
    ml_findings = tuple(finding for finding in findings if finding.id.startswith("ML-"))
    if not ml_findings:
        return ""

    labels = _ml_scope_labels(locale)
    chart_text = CHARTS_AND_CAPTIONS[locale]
    from kubeoptix_core_ai.visualization.png.report_charts import _fleet_markers

    has_fleet_panel = bool(_fleet_markers(ml_findings, warn_invalid=False))
    has_fleet = any(
        finding.category == "MLFLEET"
        or (
            finding.category == "MLANOM"
            and any(
                "frota" in item.description.lower() or "fleet" in item.description.lower()
                for item in finding.evidence
            )
        )
        for finding in ml_findings
    )
    figure_key = "fig_ml_insights" if has_fleet_panel else "fig_ml_insights_local_only"
    figure = chart_text["figures"][figure_key]
    blocks = [
        f"### {chart_text['section14']['sub_ml_title']}",
        "",
        chart_text["section14"]["sub_ml_intro"],
        "",
        emit_markdown_figure(
            figure["alt"],
            "fig-ml-insights",
            chart_text["common"]["caption_prefix"],
            figure["caption"],
        ) if workloads else "",
        "",
        f"*{labels['fleet_question'] if has_fleet else labels['local_question']}*",
        "",
        f"**{labels['reading']} ({labels['scope']}: {len(workloads)} {labels['workloads_local']}):**",
    ]

    fleet_findings = tuple(finding for finding in ml_findings if finding.category == "MLFLEET")
    if fleet_findings:
        scoped_deviations: dict[str, list[tuple[Finding, str]]] = {}
        for finding in fleet_findings:
            workload = finding.workload or finding.namespace
            feature_item = next(
                (item for item in finding.evidence if item.description.startswith("Feature:")),
                None,
            )
            if feature_item is None:
                continue
            feature = feature_item.description.removeprefix("Feature: ").strip()
            value_match = re.search(r"valor=([^,]+)", feature_item.value or "")
            p10_match = re.search(r"P10=([^,]+)", feature_item.value or "")
            p50_match = re.search(r"P50=([^,]+)", feature_item.value or "")
            p90_match = re.search(r"P90=([^,]+)", feature_item.value or "")
            if not value_match:
                continue
            thresholds = [("P10", p10_match), ("P90", p90_match)]
            markers = _fleet_markers((finding,), warn_invalid=False)
            if markers:
                values = markers[0][2]
                if values["valor"] > values["P90"]:
                    thresholds = [("P90", p90_match)]
                elif values["valor"] < values["P10"]:
                    thresholds = [("P10", p10_match)]
            decimals = 0 if feature == "replicas" else 3
            observed = _ml_formatted_number(value_match[1], locale, decimals)
            detail = "; ".join([
                f"{workload}: {feature}={observed}",
                *(f"{key}={_ml_formatted_number(match[1], locale, decimals)}"
                  for key, match in [*thresholds, ("P50", p50_match)] if match),
            ])
            scoped_deviations.setdefault(_fleet_scope(finding, labels), []).append((finding, detail))
        for scope, deviations in scoped_deviations.items():
            links = _ml_finding_links(tuple(finding for finding, _ in deviations), "MLFLEET")
            qualifier = f" ({labels['fleet_scope']}: {scope})" if scope else ""
            details = "; ".join(detail for _, detail in deviations)
            blocks.append(f"- **{labels['fleet']}{qualifier}:** {details} ({translate_report('ver', locale)} {links})")

    anomaly_findings = tuple(finding for finding in ml_findings if finding.category == "MLANOM")
    if anomaly_findings:
        fleet_anomalies = tuple(
            finding for finding in anomaly_findings
            if any(
                "frota" in item.description.lower() or "fleet" in item.description.lower()
                for item in finding.evidence
            )
        )
        local_anomalies = tuple(
            finding for finding in anomaly_findings if finding not in fleet_anomalies
        )
        for scoped, label in (
            (fleet_anomalies, labels["fleet_anomaly"]),
            (local_anomalies, labels["local_anomaly"]),
        ):
            if not scoped:
                continue
            summaries: list[str] = []
            for finding in scoped:
                score = ""
                for item in finding.evidence:
                    match = re.search(r"decision_function=(-?[\d.]+)", item.value or "")
                    if match:
                        score = _ml_formatted_number(match.group(1), locale)
                        break
                features_value = _first_evidence_value(finding, "Features analisadas")
                summary = f"`{finding.workload or finding.namespace}`"
                if score:
                    summary += f" ({labels['score']} = {score})"
                if features_value:
                    summary += f"; {labels['features']}: {features_value}"
                summaries.append(summary)
            links = _ml_finding_links(scoped, "MLANOM")
            reference = f" ({translate_report('ver', locale)} {links})" if links else ""
            blocks.append(
                f"- **{labels['anomaly']} ({label}):** "
                f"{'; '.join(summaries)}"
                f"{reference}"
            )

    cluster_findings = tuple(finding for finding in ml_findings if finding.category == "MLCLUST")
    if cluster_findings:
        k_value = "?"
        compositions: list[str] = []
        singletons: list[str] = []
        for finding in cluster_findings:
            k_match = re.search(r"k=(\d+)", _first_evidence_value(finding, "K-Means"))
            if k_match:
                k_value = k_match.group(1)
            composition = _first_evidence_value(finding, "Composição dos grupos")
            if composition:
                compositions.append(composition)
            singleton = _first_evidence_value(finding, "Cluster singleton")
            if singleton and finding.workload:
                singletons.append(finding.workload)
        detail = (
            f"{len(compositions)} {labels['similarity'].lower()} "
            if False
            else ""
        )
        if compositions:
            detail = compositions[0]
        elif singletons:
            detail = f"{labels['singleton']}: {', '.join(sorted(set(singletons)))}"
        links = _ml_finding_links(cluster_findings, "MLCLUST")
        reference = f" ({translate_report('ver', locale)} {links})" if links else ""
        blocks.append(
            f"- **{labels['cluster']} (K-Means, `k={k_value}`):** "
            f"{detail}"
            f"{f'; {labels['singleton']}: ' + ', '.join(sorted(set(singletons))) if singletons and compositions else ''}"
            f"{reference}"
        )

    similarity_findings = tuple(finding for finding in ml_findings if finding.category == "MLSIM")
    if similarity_findings:
        pairs: list[str] = []
        for finding in similarity_findings:
            pair = _first_evidence_value(finding, "Par de workloads")
            score_item = _first_evidence_value(finding, "Similaridade de cosseno")
            score_match = re.search(r"([\d.]+)", score_item)
            pair_text = pair or (finding.workload or finding.namespace)
            if score_match:
                pair_text += (
                    f" ({labels['score']} = "
                    f"{_ml_formatted_number(score_match.group(1), locale)})"
                )
            pairs.append(pair_text)
        links = _ml_finding_links(similarity_findings, "MLSIM")
        reference = f" ({translate_report('ver', locale)} {links})" if links else ""
        blocks.append(
            f"- **{labels['similarity']} ({labels['cosine']}):** "
            f"{labels['convergence']} entre {', '.join(pairs)}"
            f"{reference}"
        )

    runtime_present = any(workload.metrics for workload in workloads)
    scope_text = labels["runtime_present"] if runtime_present else labels["runtime_absent"]
    blocks.extend([
        "",
        f"> **{labels['scope_note']}:** {scope_text} {labels['hypothesis']}",
        "",
    ])
    return "\n".join(blocks)


def _prioritized_findings_section(
    findings: tuple[Finding, ...],
    source_registry: _SourceRegistry,
    locale: str,
    workloads: tuple[Workload, ...],
) -> str:
    workload_kinds = {workload.name: workload.kind for workload in workloads}
    groups = sorted(group_identical_res_findings(findings), key=severity_sort_key)
    blocks = [
        "> " + translate_report(
            "**Validação sugerida:** reexecutar a coleta e confirmar o estado após aplicar cada recomendação.",
            locale,
        ),
        "",
    ]
    informative: list[tuple[str, ...]] = []
    for group in groups:
        primary = group[0]
        resources_by_finding = {item.id: finding_resources(item, workload_kinds) for item in group}
        resources = ", ".join(sorted({name for names in resources_by_finding.values() for name in names})) or "—"
        source_ids = ", ".join(dict.fromkeys(
            source_id for item in group for source_id in source_registry.finding_ids(item)
        )) or "—"
        count = len(group)
        analysis = translate_report(
            grouped_finding_analysis_locale(group, locale),
            locale,
        )
        if primary.severity == Severity.INFO and not primary.id.startswith("ML-"):
            summary = " ".join(analysis.splitlines())
            if count > 1 and not report_rule_group(primary):
                duplicate_suffix = re.search(
                    r"\(\d+\s+(?:ocorrências|occurrences|ocurrencias|occorrenze)\)\s*$",
                    summary,
                )
                if not duplicate_suffix:
                    suffix = (
                        "occurrences" if locale.startswith("en")
                        else "ocurrencias" if locale.startswith("es")
                        else "occorrenze" if locale.startswith("it")
                        else "ocorrências"
                    )
                    summary = f"{summary.rstrip('.')} ({count} {suffix})"
            informative.append((
                ", ".join(f"`{item.id}`" for item in group),
                f"`{primary.category}`",
                resources,
                summary,
                source_ids,
            ))
            continue
        blocks.extend([f"#### {primary.id}", ""])
        if count > 1:
            ids_line = ", ".join(f"`{item.id}`" for item in group)
            occurrence_label = translate_report("ocorrências agrupadas", locale)
            blocks.extend([f"> **{count} {occurrence_label}:** {ids_line}", ""])
        blocks.extend([
            _md_table(
                ("Categoria", "Severidade", "Confiança", "Estado da evidência", "Ocorrências"),
                [(
                    f"`{primary.category}`",
                    "⚪ INFO" if primary.severity == Severity.INFO else semantic_label(primary.severity.value, locale),
                    semantic_label(primary.confidence.value, locale).split(" ", 1)[1],
                    evidence_status_label(primary.evidence_status),
                    str(count),
                )],
                (":---:", ":---:", ":---:", ":---:", "---:"),
            ),
            f"**Recursos afetados:** {resources}",
            f"**Fonte(s):** {source_ids}",
            "",
            "**Evidência observada**",
            "",
        ])
        evidence = (
            _finding_observed_facts(primary, locale)
            if count == 1
            else _md_table(
                ("ID", "Recursos afetados", "Evidência"),
                [
                    (
                        f"`{item.id}`",
                        ", ".join(dict.fromkeys(resources_by_finding[item.id])) or "—",
                        " ".join("; ".join(_finding_evidence_fragments(item, locale)).splitlines()) or "—",
                    )
                    for item in group
                ],
            )
        )
        summary_members = group if report_rule_group(primary) else (primary,)
        blocks.extend([
            evidence,
            "",
            "**Análise**",
            "",
            analysis,
            "",
            "**Impacto potencial**",
            "",
            translate_report(
                " ".join(dict.fromkeys(item.impact for item in summary_members if item.impact))
                or "Não determinado com os dados disponíveis.",
                locale,
            ),
            "",
            "**Recomendação**",
            "",
            translate_report(
                " ".join(dict.fromkeys(item.recommendation for item in summary_members if item.recommendation))
                or "Validar a evidência antes de definir uma ação.",
                locale,
            ),
            "",
            "**Limitação**",
            "",
            translate_report(
                " ".join(dict.fromkeys(item.limitation for item in summary_members if item.limitation))
                or "A conclusão está limitada aos artefatos disponíveis nesta coleta.",
                locale,
            ),
            "",
        ])
    if informative:
        blocks.extend([
            "#### Achados Informativos",
            "",
            _md_table(("Regra / IDs", "Categoria", "Recursos afetados", "Resumo", "Fontes"), informative),
        ])
    if not findings:
        blocks.append("_Nenhum finding registrado._")
    return "\n".join(blocks)


def generate_markdown_slug(translated_heading: str) -> str:
    """Match Pandoc's GFM identifiers for plain report section headings."""
    return "".join(
        "-" if char.isspace() else char
        for char in " ".join(translated_heading.lower().split())
        if char.isspace() or char in "-_" or unicodedata.category(char)[0] in "LN"
    )


def _section_link(label: str, title: str) -> str:
    return f"[{label}](#{quote(generate_markdown_slug(title))})"


def emit_markdown_figure(
    alt_text: str, ref_id: str, caption_prefix: str, caption_body: str,
) -> str:
    return f"![{alt_text}][{ref_id}]\n\n_*{caption_prefix}:* {caption_body}_\n"


def _localized_figure_markdown(figure_id: str, locale: str) -> str:
    figure_key = (
        "fig_proposed_ns"
        if figure_id.startswith("fig-proposed-ns-")
        else figure_id.replace("-", "_")
    )
    labels = CHARTS_AND_CAPTIONS[validate_locale(locale)]
    figure = labels["figures"][figure_key]
    return emit_markdown_figure(
        figure["alt"],
        figure_id,
        labels["common"]["caption_prefix"],
        figure["caption"],
    )


def render_figure_block(question_i18n: str, figure_markdown: str, summary_i18n: str) -> str:
    """Render a pure-Markdown guide, figure and observed-data summary."""
    return f"*{question_i18n}*\n\n{figure_markdown.rstrip()}\n\n_{summary_i18n}_"


def _format_report_count(value: int | Decimal, locale: str) -> str:
    return format_locale_number(value, locale, decimals=0)


def _format_figure_block(
    question: str,
    figure_id: str,
    summary: str,
    locale: str,
) -> str:
    question_i18n = translate_report(question, locale)
    return render_figure_block(
        question_i18n,
        _localized_figure_markdown(figure_id, locale),
        summary,
    )


def _findings_figure_summary(report: AnalysisReport, locale: str) -> str:
    severities = Counter(finding.severity for finding in report.findings)
    categories = Counter(finding.category for finding in report.findings)
    top_categories = ", ".join(
        f"`{category}` ({_format_report_count(count, locale)})"
        for category, count in sorted(categories.items(), key=lambda item: (-item[1], item[0]))[:3]
    )
    if not top_categories:
        top_categories = translate_report("nenhuma categoria", locale)
    return translate_report(
        "Contagem de findings: {total}; criticidade crítica: {critical}, alta: {high}, "
        "média: {medium}. Top categorias por contagem: {categories}.",
        locale,
    ).format(
        total=_format_report_count(len(report.findings), locale),
        critical=_format_report_count(severities[Severity.CRITICAL], locale),
        high=_format_report_count(severities[Severity.HIGH], locale),
        medium=_format_report_count(severities[Severity.MEDIUM], locale),
        categories=top_categories,
    )


def _architecture_figure_summary(diagram: FlowchartDataset, locale: str) -> str:
    route_count = sum(node.node_type == "route" for node in diagram.nodes)
    service_links = sum(edge.edge_type == "selects" for edge in diagram.edges)
    config_nodes = tuple(node for node in diagram.nodes if node.node_type == "config")
    config_counts = Counter(
        node.label.split("/", 1)[0]
        for node in config_nodes
        if "/" in node.label
    )
    return translate_report(
        "Inventário — Route/Ingress: {entries}; vínculos Service-workload: {links}; "
        "objetos de configuração/persistência associados: {configs} "
        "(ConfigMaps: {configmaps}, Secrets: {secrets}, PVCs: {pvcs}).",
        locale,
    ).format(
        entries=_format_report_count(route_count, locale),
        links=_format_report_count(service_links, locale),
        configs=_format_report_count(len(config_nodes), locale),
        configmaps=_format_report_count(config_counts["ConfigMap"], locale),
        secrets=_format_report_count(config_counts["Secret"], locale),
        pvcs=_format_report_count(config_counts["PVC"], locale),
    )


def _workload_scorecard_summary(bundle: AssessmentBundle, locale: str) -> str:
    scores = workload_maturity_scores(bundle)
    if not scores:
        if bundle.context.workloads:
            return message("no_applicable_controls", locale)
        source = "Não há workloads disponíveis para o scorecard de controles declarados."
        return translate_report(source, locale)

    best = max(score for _, score in scores)
    lowest = min(score for _, score in scores)
    if best == lowest:
        if len(scores) != len(bundle.context.workloads):
            return message("eligible_workload_score", locale, score=_format_report_count(best, locale))
        return translate_report(
            "Todos os workloads compartilham o mesmo patamar de maturidade ({score}%). "
            "A pontuação reflete os controles declarados nos manifests.",
            locale,
        ).format(score=_format_report_count(best, locale))

    strongest = ", ".join(f"`{name}`" for name, score in scores if score == best)
    gaps = ", ".join(f"`{name}`" for name, score in scores if score == lowest)
    return translate_report(
        "Maior cobertura dos controles declarados: {strongest} ({best}%). Maiores lacunas: "
        "{gaps} ({lowest}%). A pontuação reflete os controles declarados nos manifests.",
        locale,
    ).format(
        strongest=strongest,
        best=_format_report_count(best, locale),
        gaps=gaps,
        lowest=_format_report_count(lowest, locale),
    )


def _workload_sizing_summary(ctx: AnalysisContext, locale: str) -> str:
    sizing: list[tuple[Workload, dict[str, float]]] = []
    unreserved = 0
    for workload in ctx.workloads:
        containers = workload.containers
        totals: dict[str, float] = {}
        for resource in ("cpu", "memory"):
            requests = [
                getattr(container, f"{resource}_request")
                for container in containers
                if getattr(container, f"{resource}_request") is not None
            ]
            if requests:
                totals[resource] = sum(quantity.normalized_value for quantity in requests)
        if not containers or any(
            getattr(container, f"{resource}_request") is None
            for container in containers
            for resource in ("cpu", "memory")
        ):
            unreserved += 1
        sizing.append((workload, totals))

    largest: dict[str, str] = {}
    for resource, formatter in (
        ("cpu", format_cpu_millicores),
        ("memory", format_memory_bytes),
    ):
        candidates = [
            (workload, values[resource])
            for workload, values in sizing
            if resource in values
        ]
        if candidates:
            workload, value = max(candidates, key=lambda item: (item[1], item[0].name))
            largest[resource] = f"`{workload.name}` ({formatter(value)})"
        else:
            largest[resource] = translate_report("não declarado", locale)

    metrics = (
        "PodMetrics/usage indisponíveis neste snapshot."
        if not ctx.has_runtime_metrics
        else "PodMetrics/usage presentes neste snapshot; usage é uma medida pontual."
    )
    return translate_report(
        "Maior reserva declarada de CPU: {cpu}; maior reserva declarada de memória: {memory}. "
        "Workloads sem requests completos de CPU e memória (BestEffort ou parcial): "
        "{unreserved}. {metrics}",
        locale,
    ).format(
        cpu=largest["cpu"],
        memory=largest["memory"],
        unreserved=_format_report_count(unreserved, locale),
        metrics=translate_report(metrics, locale),
    )


def _quota_figure_summary(ctx: AnalysisContext, locale: str) -> str:
    rows: list[tuple[Decimal, str, str, str, str]] = []
    for quota in ctx.resource_quotas:
        for resource, hard_raw in quota.hard.items():
            used_raw = quota.used.get(resource, "0")
            hard = parse_quota_quantity(hard_raw)
            used = parse_quota_quantity(used_raw)
            if hard is None or used is None or hard <= 0:
                continue
            rows.append((used / hard * 100, quota.name, resource, used_raw, hard_raw))

    quota_names = ", ".join(f"`{quota.name}`" for quota in ctx.resource_quotas)
    if not rows:
        return translate_report(
            "ResourceQuota(s): {names}; não foi possível calcular frações de uso dos recursos.",
            locale,
        ).format(names=quota_names)

    top_rows = sorted(rows, key=lambda row: (-row[0], row[1], row[2]))[:3]
    resources = ", ".join(
        f"`{quota}/{resource}`: {format_locale_number(pct, locale, decimals=1)}% "
        f"({used}/{hard})"
        for pct, quota, resource, used, hard in top_rows
    )
    return translate_report(
        "ResourceQuota(s): {names}. Maiores saturações: {resources}.",
        locale,
    ).format(names=quota_names, resources=resources)


def _network_exposure_summary(bundle: AssessmentBundle, locale: str) -> str:
    ctx = bundle.context
    entry_points = architecture_entry_points(bundle)
    tls_count = sum(
        any(
            detail.lower().startswith("tls:")
            and detail.split(":", 1)[1].strip().lower() not in {"", "none"}
            for detail in entry.details
        )
        for entry in entry_points
    )
    workload_count = len(ctx.workloads)
    ingress_count = sum(
        bool(_direction_policies(workload, ctx.network_policies, "Ingress"))
        for workload in ctx.workloads
    )
    egress_count = sum(
        bool(_direction_policies(workload, ctx.network_policies, "Egress"))
        for workload in ctx.workloads
    )
    return translate_report(
        "Route/Ingress declarados: {entries}; com TLS: {tls}; sem TLS: {plain}. "
        "Cobertura declarada de NetworkPolicy (workloads): Ingress {ingress}/{workloads}; "
        "Egress {egress}/{workloads}.",
        locale,
    ).format(
        entries=_format_report_count(len(entry_points), locale),
        tls=_format_report_count(tls_count, locale),
        plain=_format_report_count(len(entry_points) - tls_count, locale),
        ingress=_format_report_count(ingress_count, locale),
        egress=_format_report_count(egress_count, locale),
        workloads=_format_report_count(workload_count, locale),
    )


def _event_chain_summary(bundle: AssessmentBundle, locale: str) -> str:
    groups: dict[tuple[str, str, str], int] = {}
    for event in bundle.context.events:
        if (event.event_type or "").lower() != "warning" or not event.reason:
            continue
        kind = event.involved_kind or "?"
        name = event.involved_name or "recurso não identificado"
        key = (event.reason, kind, name)
        groups[key] = groups.get(key, 0) + (event.count or 1)
    if not groups:
        return translate_report(
            "Nenhuma cadeia Warning com reason foi observada neste snapshot.",
            locale,
        )

    (reason, kind, name), count = min(
        groups.items(),
        key=lambda item: (-item[1], item[0]),
    )
    effect = "Warning sem efeito operacional confirmado neste snapshot."
    if reason in {"FailedGetResourceMetric", "FailedComputeMetricsReplicas", "FailedRescale"}:
        hpa = next(
            (
                workload.hpa
                for workload in bundle.context.workloads
                if workload.hpa is not None and workload.hpa.name == name
            ),
            None,
        )
        condition = next(
            (
                condition
                for condition in hpa.conditions
                if condition.condition_type == "ScalingActive"
            ),
            None,
        ) if hpa is not None else None
        if condition is not None and condition.status.lower() == "false":
            effect = "ScalingActive=False"
        else:
            effect = "Warning de métrica/escalado de HPA registrado."
    elif reason in {"Unhealthy", "ProbeWarning"}:
        effect = "Warning de probe de saúde registrado."
    elif reason in {"FailedMount", "FailedAttachVolume"}:
        effect = "Warning de montagem/anexação de volume registrado."
    elif reason in {"FailedScheduling", "PodSchedulingGated"}:
        effect = "Warning de agendamento registrado."
    elif reason in {"OOMKilling", "OOMKilled"}:
        effect = "Warning de OOM de container registrado."

    return translate_report(
        "Cadeia observada: {count}x `{reason}` em `{target}`; efeito operacional: {effect}. "
        "É um snapshot, não uma série temporal.",
        locale,
    ).format(
        count=_format_report_count(count, locale),
        reason=reason,
        target=f"{kind}/{name}",
        effect=translate_report(effect, locale),
    )


def _executive_summary(report: AnalysisReport, locale: str, section_ids: dict[str, str]) -> str:
    counts = Counter(finding.severity for finding in report.findings)
    headers = (
        "Total", semantic_label("critical", locale), semantic_label("high", locale),
        semantic_label("medium", locale), "🔵 Info / ML",
    )
    row = (
        f"**{report.finding_count}**", f"**{counts[Severity.CRITICAL]}**",
        f"**{counts[Severity.HIGH]}**", f"**{counts[Severity.MEDIUM]}**",
        f"**{counts[Severity.LOW] + counts[Severity.INFO]}**",
    )
    lines = [
        _md_table(headers, [row], ("---:",) * 5),
        _format_figure_block(
            "Qual é a concentração de volume e severidade dos riscos por domínio técnico no namespace?",
            "fig-findings-pareto",
            _findings_figure_summary(report, locale),
            locale,
        ),
        "",
        "**Principais achados:**",
    ]
    order = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3, Severity.INFO: 4}
    findings = sorted(report.findings, key=lambda finding: (order[finding.severity], finding.id))
    seen_findings: set[tuple[object, ...]] = set()
    for group in group_identical_res_findings(findings):
        finding = group[0]
        token = semantic_label(finding.severity.value, locale).split(" ", 1)[0]
        rule_group = report_rule_group(finding)
        finding_key = rule_group or (finding.analysis, finding.severity)
        if finding_key in seen_findings:
            continue
        seen_findings.add(finding_key)
        summary = finding.analysis
        if rule_group and (len(group) > 1 or finding.rule_id == "NETPOL-COLLECTION-001"):
            summary = grouped_finding_analysis_locale(group, locale)
        lines.append(f"1. {token} **{_finding_link(finding.id, section_ids)}:** {summary}")
        if len(seen_findings) >= 5:
            break
    if not findings:
        lines.append("_Nenhum finding nesta categoria._")
    return "\n".join(lines)


def _architecture_finding(finding: Finding, locale: str) -> str:
    title = "Redistribuição sugerida do namespace"
    values = {item.description: item.value or "—" for item in finding.evidence}
    severity = semantic_label(finding.severity.value, locale)
    confidence = semantic_label(finding.confidence.value, locale).split(" ", 1)[1]
    evidence_status = evidence_status_label(finding.evidence_status)
    lines = [
        f"### {finding.id} — {title}",
        "",
        _md_table(
            ("Categoria", "Severidade", "Confiança", "Estado da evidência", "Workloads no namespace atual",
             "Namespaces sugeridos", "Arestas de comunicação residual entre grupos"),
            [(f"`{finding.category}`", f"{severity}", f"`{confidence}`", evidence_status,
              values.get("Workloads no namespace atual", "—"),
              values.get("Namespaces sugeridos", "—"),
              values.get("Arestas de comunicação residual entre grupos", "—"))],
            (":---:", ":---:", ":---:", ":---:", "---:", "---:", "---:"),
        ),
    ]
    if finding.impact:
        lines.append(f"> **⚠️ Impacto potencial:** {finding.impact}\n")
    analysis = finding.analysis
    if "próprio: " in analysis:
        analysis = analysis.split("próprio: ", 1)[0] + "próprio."
    lines.append(f"* **Análise:** {analysis}")
    if finding.recommendation:
        lines.append(f"* **Recomendação:** {finding.recommendation}")
    if finding.limitation:
        lines.append(f"* **Limitação:** {finding.limitation}")
    return "\n".join(lines)


def _executive_narrative(
    report: AnalysisReport,
    bundle: AssessmentBundle,
    locale: str,
) -> list[str]:
    """Sumário executivo narrativo — temas transversais, não lista de IDs."""
    lines: list[str] = []
    workloads = bundle.context.workloads
    by_sev = {s: report.by_severity(s) for s in Severity}

    def counted(count: int, singular: str, plural: str) -> str:
        return f"{count} {translate_report(singular if count == 1 else plural, locale)}"

    lines.append(translate_report(
        "O namespace `{namespace}` foi analisado com **{workloads}** e **{nodes}** no dump coletado. "
        "Total de findings: **{findings}** ({critical}, {high}, {medium}).",
        locale,
    ).format(
        namespace=report.namespace,
        workloads=counted(report.workloads_analyzed, "workload", "workloads"),
        nodes=counted(report.worknodes_considered, "nó worker", "nós worker"),
        findings=report.finding_count,
        critical=f"{len(by_sev[Severity.CRITICAL])} {semantic_label('critical', locale).split(' ', 1)[-1]}",
        high=f"{len(by_sev[Severity.HIGH])} {semantic_label('high', locale).split(' ', 1)[-1]}",
        medium=f"{len(by_sev[Severity.MEDIUM])} {semantic_label('medium', locale).split(' ', 1)[-1]}",
    ))

    themes: list[str] = []

    cpu_usage, mem_usage = aggregate_runtime_usage(workloads)
    wl_diag = bundle.diagnostic.workloads
    cpu_req = wl_diag.cpu_requests.total_normalized
    mem_req = wl_diag.memory_requests.total_normalized

    if cpu_usage is not None and cpu_req and cpu_req > 0:
        pct = cpu_usage / cpu_req * 100
        if pct < 10:
            themes.append(
                "1. **"
                + translate_report("Superprovisionamento de CPU", locale)
                + "**: "
                + translate_report("uso real agregado", locale)
                + f" (~{format_cpu_millicores(cpu_usage)}) "
                + translate_report("representa ~", locale)
                + f"{pct:.1f}% "
                + translate_report("do request total", locale)
                + f" ({wl_diag.cpu_requests.display}) — "
                + translate_report(
                    "folga significativa para redução de CPU request após validação histórica.",
                    locale,
                )
            )

    mem_high = [
        f for f in report.findings
        if f.category == "MEM" and f.severity in (Severity.HIGH, Severity.CRITICAL)
    ]
    if mem_high:
        themes.append(
            f"1. **{translate_report('Subprovisionamento de memória', locale)}**: "
            f"{len(mem_high)} "
            + translate_report(
                "pod(s) com uso de memória acima do request configurado no snapshot — risco elevado de eviction em pressão de memória (classe Burstable).",
                locale,
            )
        )
    elif mem_usage is not None and mem_req and mem_usage > mem_req:
        themes.append(
            f"1. **Memória**: uso agregado ({format_memory_bytes(mem_usage)}) excede "
            f"request total ({wl_diag.memory_requests.display}) no snapshot coletado."
        )

    readiness_missing = [
        f for f in report.findings
        if f.category == "PROBE"
        and (f.rule_id or "").startswith("PROBE-READINESS-MISSING")
    ]
    if readiness_missing:
        count = len(readiness_missing)
        themes.append(
            f"1. **{translate_report('Probes ausentes', locale)}**: "
            + message("readiness_one" if count == 1 else "readiness_many", locale, count=count)
            + " — " + message("readiness_traffic", locale)
        )

    sched_medium = [
        f for f in report.findings
        if f.category in ("SCHED", "REPLICA", "WNODE")
        and f.severity in (Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
    ]
    if sched_medium:
        themes.append(
            "1. **"
            + translate_report("Scheduling e resiliência", locale)
            + "**: "
            + translate_report(
                "concentração de réplicas ou placement fora do pool esperado — avaliar nodeSelector, podAntiAffinity e topologySpreadConstraints.",
                locale,
            )
        )

    route_findings = [f for f in report.findings if f.category == "ROUTE"]
    if route_findings:
        themes.append(
            f"1. **Exposição HTTP/TLS**: {len(route_findings)} Routes com "
            "`insecureEdgeTerminationPolicy: Allow` — tráfego HTTP não é "
            "redirecionado automaticamente para HTTPS."
        )

    log_findings = [f for f in report.findings if f.category == "LOG"]
    if log_findings:
        finding_words = {
            "pt-BR": ("achado", "achados"),
            "en-US": ("finding", "findings"),
            "es-ES": ("hallazgo", "hallazgos"),
            "it-IT": ("rilievo", "rilievi"),
        }[locale]
        themes.append(
            translate_report(
                "1. **Observabilidade (logs)**: {findings} {finding_label} em logs "
                "coletados — nível DEBUG dominante ou arquivos vazios.",
                locale,
            ).format(
                findings=len(log_findings),
                finding_label=finding_words[0 if len(log_findings) == 1 else 1],
            )
        )

    oper_findings = [
        f for f in report.findings
        if f.category == "OPER" and f.severity in (Severity.MEDIUM, Severity.HIGH)
    ]
    if oper_findings:
        themes.append(translate_report(
            "1. **Operators (OLM)**: {operators} com "
            "versão atrás do canal padrão do catálogo — upgrade é ação de "
            "cluster admin quando o CSV está `Copied`.",
            locale,
        ).format(operators=counted(len(oper_findings), "operador", "operadores")))

    warning_reasons = sorted({
        event.reason for event in bundle.context.events
        if event.namespace == report.namespace and (event.event_type or "").lower() == "warning" and event.reason
    })
    if warning_reasons:
        reasons = ", ".join(f"`{reason}`" for reason in warning_reasons)
        themes.append(f"1. **Eventos Warning:** {reasons}.")

    if report.ml_enabled:
        ml_count = sum(1 for f in report.findings if f.category in _ML_CATEGORIES)
        if ml_count:
            ml_label = (
                "indício estatístico complementar — interpretar como hipótese para investigação, não como defeito confirmado."
                if ml_count == 1
                else "indícios estatísticos complementares — interpretar como hipóteses para investigação, não como defeitos confirmados."
            )
            themes.append(
                f"1. **{translate_report('Sinais ML locais', locale)}**: "
                f"{ml_count} {translate_report(ml_label, locale)}"
            )

    if not themes:
        themes.append(
            "1. Nenhum tema crítico consolidado — revisar findings nas seções "
            "analíticas para detalhes."
        )

    lines.extend(themes)
    return lines


def _derive_conclusion_priorities(findings: tuple[Finding, ...], locale: str) -> str:
    """Monta prioridades a partir dos findings do namespace — sem texto fixo."""
    topics: list[str] = []

    if any(
        f.category == "MEM" and f.severity in (Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(translate_report("ajuste de memory request", locale))
    if any(
        f.category == "PROBE" and f.severity in (Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(translate_report("probes de saúde", locale))
    if any(
        f.category in ("SCHED", "REPLICA", "WNODE")
        and f.severity in (Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(translate_report("distribuição de réplicas e scheduling", locale))
    if any(
        f.category == "ROUTE"
        and f.severity in (Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(translate_report("hardening de Routes/TLS", locale))
    if any(
        f.category == "OPER"
        and f.severity in (Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(translate_report("atualização de Operators (OLM)", locale))
    if any(
        f.category == "EVENT"
        and f.severity in (Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(translate_report("tratamento dos Events Warning correlacionados", locale))
    if any(f.category == "CPU" for f in findings) and not any(
        f.category == "MEM" and f.severity in (Severity.HIGH, Severity.CRITICAL)
        for f in findings
    ):
        topics.append(
            translate_report(
                "revisão de CPU request ou definição inicial de requests/limits",
                locale,
            )
        )

    if topics:
        return translate_report("Priorizar", locale) + " " + ", ".join(topics) + ". "
    return translate_report(
        "Revisar findings detalhados nas seções analíticas para próximos passos.",
        locale,
    ) + " "


def _conclusion_text(report: AnalysisReport, bundle: AssessmentBundle, locale: str) -> str:
    high = len(report.by_severity(Severity.HIGH))
    critical = len(report.by_severity(Severity.CRITICAL))
    mem_high = sum(
        1 for f in report.findings
        if f.category == "MEM" and f.severity in (Severity.HIGH, Severity.CRITICAL)
    )
    cpu_findings = [f for f in report.findings if f.category == "CPU"]
    has_runtime_metrics = bundle.context.has_runtime_metrics
    has_declared_cpu = any(
        container.cpu_request is not None
        for workload in bundle.context.workloads
        for container in workload.containers
    )

    parts = [
        translate_report(
            f"O namespace `{report.namespace}` apresenta "
            f"**{report.workloads_analyzed} workloads** analisados.",
            locale,
        ) + " ",
    ]

    if cpu_findings and mem_high and has_runtime_metrics:
        parts.append(
            translate_report(
                "O snapshot indica CPU com reserva provavelmente acima do necessário em um ou mais workloads, enquanto memória pode estar abaixo do uso real observado.",
                locale,
            ) + " "
        )
    elif mem_high and has_runtime_metrics:
        parts.append(
            translate_report(
                "Há indícios de memória subdimensionada em relação ao uso medido.",
                locale,
            ) + " "
        )
    elif cpu_findings and has_runtime_metrics and has_declared_cpu:
        parts.append(
            translate_report(
                "Há oportunidades de revisão de CPU request com base no uso medido.",
                locale,
            ) + " "
        )
    elif cpu_findings and not has_declared_cpu:
        parts.append(
            translate_report(
                "Os workloads não declaram CPU request; a prioridade é estabelecer requests e limits iniciais de CPU e memória com base em uso observado.",
                locale,
            ) + " "
        )
    else:
        parts.append(
            translate_report(
                "Revisar findings de recursos para ajustes pontuais.",
                locale,
            ) + " "
        )

    def severity_count(count: int, severity: str) -> str:
        return message("severity_one" if count == 1 else "severity_many", locale,
                       count=count, severity=semantic_label(severity, locale).split(" ", 1)[1])

    parts.append(message("severity_summary", locale, critical=severity_count(critical, "critical"),
                         high=severity_count(high, "high")) + " ")
    parts.append(_derive_conclusion_priorities(report.findings, locale))
    parts.append(
        "Validação com séries históricas de 7–30 dias é recomendada antes de "
        "alterações em produção."
    )
    return "".join(parts)


def _recommendations_list(
    findings: tuple[Finding, ...],
    section_ids: dict[str, str],
) -> str:
    recs: list[str] = []
    seen: set[str] = set()
    for finding in findings:
        if not finding.recommendation:
            continue
        key = finding.recommendation.strip()
        if key in seen:
            continue
        seen.add(key)
        recs.append(f"- {key} ({_finding_link(finding.id, section_ids)})")
    if not recs:
        return "_Nenhuma recomendação específica gerada._\n"
    return "\n".join(recs) + "\n"


def _risks_list(
    findings: tuple[Finding, ...],
    section_ids: dict[str, str],
) -> str:
    risky = [
        f
        for f in findings
        if f.severity in (Severity.CRITICAL, Severity.HIGH)
    ]
    if not risky:
        return "_Nenhum risco classificado como HIGH ou CRITICAL._\n"
    lines: list[str] = []
    for finding in risky:
        impact = finding.impact or "Impacto não detalhado no finding."
        lines.append(
            f"- {_finding_link(finding.id, section_ids)} [{finding.severity.value}] — "
            f"{finding.analysis} *Impacto:* {impact}"
        )
    return "\n".join(lines) + "\n"


def _opportunities_list(
    findings: tuple[Finding, ...],
    section_ids: dict[str, str],
) -> str:
    opps = [
        f
        for f in findings
        if f.severity in (Severity.MEDIUM, Severity.LOW, Severity.INFO)
        and f.recommendation
        and f.category not in _ML_CATEGORIES
    ]
    if not opps:
        return "_Nenhuma oportunidade de otimização identificada com os dados atuais._\n"
    lines: list[str] = []
    seen: set[str] = set()
    for finding in opps[:15]:
        key = finding.recommendation or ""
        if key in seen:
            continue
        seen.add(key)
        lines.append(
            f"- {finding.recommendation} ({_finding_link(finding.id, section_ids)})"
        )
    return "\n".join(lines) + "\n"


def _services_table(services: tuple[ServiceSpec, ...]) -> str:
    rows: list[tuple[str, ...]] = []
    for svc in services:
        port_parts: list[str] = []
        for p in svc.ports:
            tgt = p.target_port if p.target_port is not None else "—"
            port_parts.append(f"{p.port}→{tgt}")
        selector = ", ".join(f"{k}={v}" for k, v in sorted(svc.selector.items())) or "—"
        rows.append(
            (
                f"`{svc.name}`",
                svc.service_type or "—",
                svc.cluster_ip or "—",
                ", ".join(port_parts) if port_parts else "—",
                selector,
                svc.backend_kind,
            )
        )
    return _md_table(
        ("Service", "Tipo", "ClusterIP", "Porta → TargetPort", "Seletor", "Backend"),
        rows,
    )


def _dependency_rows(
    edges: tuple[DependencyEdge, ...],
    endpoints: tuple[ServiceEndpointsSpec, ...],
) -> list[tuple[str, ...]]:
    endpoint_slice_sources = {
        (edge.namespace, edge.source_name, edge.relation)
        for edge in edges
        if edge.source_kind == "Service" and edge.target_kind == "EndpointSlice"
    }
    slice_services = {
        (endpoint.namespace, endpoint.name): endpoint.service_name
        for endpoint in endpoints if endpoint.resource_kind == "EndpointSlice"
    }
    slice_pod_targets = {
        (edge.namespace, service, edge.target_name, edge.relation)
        for edge in edges
        if edge.source_kind == "EndpointSlice" and edge.target_kind == "Pod"
        and (service := slice_services.get((edge.namespace or "", edge.source_name)))
    }
    rows: list[tuple[str, ...]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for edge in edges:
        if (
            edge.source_kind == "Service" and edge.target_kind == "Endpoints"
            and (edge.namespace, edge.source_name, edge.relation) in endpoint_slice_sources
        ) or (
            edge.source_kind == "Endpoints" and edge.target_kind == "Pod"
            and (edge.namespace, edge.source_name, edge.target_name, edge.relation) in slice_pod_targets
        ):
            continue
        key = (
            f"{edge.source_kind}/{edge.source_name}",
            f"{edge.target_kind}/{edge.target_name}",
            edge.relation,
            edge.status.value,
        )
        if key in seen:
            continue
        seen.add(key)
        rows.append(tuple(f"`{key[index]}`" if index < 2 else key[index] for index in range(4)))
    return rows


def _routes_table(routes: tuple[RouteSpec, ...]) -> str:
    rows: list[tuple[str, ...]] = []
    for route in routes:
        rows.append(
            (
                f"`{route.name}`",
                route.host or "—",
                route.target_service or "—",
                str(route.target_port or "—"),
                route.tls_termination or "—",
                route.tls_insecure_policy or "—",
                (
                    "Admitted"
                    if route.admitted is True
                    else f"Rejected ({route.admission_reason or 'sem motivo'})"
                    if route.admitted is False
                    else "Não verificado"
                ),
            )
        )
    return _md_table(
        (
            "Route",
            "Host",
            "Serviço destino",
            "Porta",
            "Termination",
            "Política insegura",
            "Status do router",
        ),
        rows,
    )


def _storage_table(ctx: AnalysisContext) -> str:
    pvc_by_name = {pvc.name: pvc for pvc in ctx.pvcs}
    workloads_by_pvc: dict[str, set[str]] = {}
    events_by_pvc: dict[str, list[EventSpec]] = {}
    template_claim_prefixes: list[tuple[str, str]] = []
    for workload in ctx.workloads:
        for volume in workload.volumes:
            if volume.volume_type == "persistentVolumeClaim" and volume.claim_name:
                workloads_by_pvc.setdefault(volume.claim_name, set()).add(workload.name)
        for template_name in workload.volume_claim_templates:
            template_claim_prefixes.append(
                (f"{template_name}-{workload.name}", workload.name)
            )
            workloads_by_pvc.setdefault(
                f"{template_name} (volumeClaimTemplate: {workload.name})", set()
            ).add(workload.name)

    for event in ctx.events:
        if event.event_type != "Warning" or event.reason != "FailedMount":
            continue
        message = event.message or ""
        names = set(re.findall(
            r"persistentvolumeclaim\s+[\"']?([a-z0-9][a-z0-9.-]*)",
            message,
            flags=re.IGNORECASE,
        ))
        names.update(
            re.findall(
                r"\bpvc-[a-z0-9][a-z0-9-]*\b",
                message,
                flags=re.IGNORECASE,
            )
        )
        if not names:
            names.add(f"FailedMount event: {event.name}")
        for name in names:
            events_by_pvc.setdefault(name, []).append(event)

    names = set(pvc_by_name) | set(workloads_by_pvc) | set(events_by_pvc)
    rows: list[tuple[str, ...]] = []
    for pvc_name in sorted(names):
        pvc = pvc_by_name.get(pvc_name)
        request = (
            pvc.storage_request.raw
            if pvc is not None and pvc.storage_request is not None
            else "—"
        )
        status = (
            f"{pvc.volume_name or '—'} / {pvc.phase or '—'}"
            if pvc is not None
            else "Declarado; PVC não coletado"
            if "(volumeClaimTemplate:" not in pvc_name
            else "volumeClaimTemplate"
        )
        events = events_by_pvc.get(pvc_name, [])
        if events:
            status += f"; Warning FailedMount ({len(events)})"
        workload_names = set(workloads_by_pvc.get(pvc_name, ()))
        workload_names.update(
            workload_name
            for prefix, workload_name in template_claim_prefixes
            if pvc_name.startswith(f"{prefix}-")
        )
        workload_names.update(
            name
            for event in events
            if (name := ctx.event_workload_name(event))
        )
        if events:
            workload_names.update(f"Event/{event.name}" for event in events)
        request = f"`{request}`" if request != "—" else request
        storage_class = pvc.storage_class if pvc is not None else None
        access_modes = pvc.access_modes if pvc is not None else ()
        rows.append(
            (
                f"`{pvc_name}`",
                storage_class or "—",
                ", ".join(access_modes) or "—",
                request,
                status,
                ", ".join(f"`{name}`" for name in sorted(workload_names)) or "—",
                "Não coletado",
            )
        )

    for quota in ctx.resource_quotas:
        quota_key = next(
            (
                key
                for source in (quota.hard, quota.declared_hard, quota.used)
                for key in source
                if key == "persistentvolumeclaims"
                or key.endswith("/persistentvolumeclaims")
            ),
            None,
        )
        if quota_key is None:
            continue
        hard = quota.hard.get(quota_key, quota.declared_hard.get(quota_key, "—"))
        used = quota.used.get(quota_key, "—")
        rows.append(
            (
                f"`ResourceQuota/{quota.name}`",
                "—",
                "—",
                f"`{used} / {hard}`",
                "persistentvolumeclaims",
                "—",
                "Não coletado",
            )
        )

    if not rows:
        return "_Nenhum dado disponível._"
    return _md_table(
        (
            "PVC",
            "StorageClass",
            "Access mode",
            "Request / quota",
            "PV/status",
            "Workloads",
            "Uso/backup",
        ),
        rows,
    )


def _security_summary_table(ctx: AnalysisContext) -> str:
    rows = [
        (
            "RBAC e identidades",
            str(len(ctx.rbac_roles) + len(ctx.role_bindings)),
            "Coletado" if ctx.rbac_roles or ctx.role_bindings else "Não coletado",
            "Permissões efetivas dependem da completude de Roles e Bindings coletados.",
        ),
        (
            "ServiceAccounts",
            str(len(ctx.service_accounts)),
            "Coletado" if ctx.service_accounts else "Não coletado",
            "Somente metadados; nenhum token é emitido.",
        ),
        (
            "SCC",
            str(len(ctx.security_context_constraints)),
            "Coletado" if ctx.security_context_constraints else "Não coletado",
            "A SCC efetiva por workload não é inferida sem contexto de admissão.",
        ),
        (
            "NetworkPolicy",
            str(len(ctx.network_policies)),
            "Coletado" if ctx.network_policies else "Não encontrado",
            "Ausência de NetworkPolicy não comprova tráfego efetivo.",
        ),
        (
            "Secret references/metadata",
            str(len(ctx.secret_references) + len(ctx.secrets)),
            "Coletado"
            if ctx.secret_references or ctx.secrets
            else "Não encontrado",
            "Somente nomes, chaves e relações; valores são excluídos.",
        ),
    ]
    return _md_table(
        ("Domínio", "Quantidade", "Estado", "Interpretação segura"),
        rows,
    )


def _security_context_table(ctx: AnalysisContext) -> str:
    rows: list[tuple[str, ...]] = []
    for workload in ctx.workloads:
        pod = workload.pod_security_context
        for container in workload.containers:
            security = container.security_context
            rows.append(
                (
                    f"`{workload.name}`",
                    f"`{container.name}`",
                    workload.service_account_name or "—",
                    "Sim" if pod and pod.run_as_non_root else "Não" if pod and pod.run_as_non_root is False else "—",
                    "Sim" if security and security.privileged else "Não" if security and security.privileged is False else "—",
                    "Sim" if security and security.allow_privilege_escalation else "Não" if security and security.allow_privilege_escalation is False else "—",
                    ", ".join(security.capabilities_drop) if security and security.capabilities_drop else "—",
                )
            )
    return _md_table(
        (
            "Workload",
            "Container",
            "ServiceAccount",
            "runAsNonRoot",
            "Privileged",
            "Escalation",
            "Capabilities drop",
        ),
        rows,
    )


def _scheduling_table(workloads: tuple[Workload, ...]) -> str:
    rows = []
    for workload in workloads:
        placement = ", ".join(
            sorted({item.node_name for item in workload.placements if item.node_name})
        ) or "—"
        tolerations: list[str] = []
        for item in workload.tolerations or []:
            if isinstance(item, dict):
                key = item.get("key") or "—"
                value = item.get("value")
                effect = item.get("effect") or "Existem"
                toleration = f"`{key}" + (f"={value}" if value else "") + f"` (`{effect}`)"
                tolerations.append(toleration)
            else:
                tolerations.append(str(item))
        rows.append(
            (
                f"`{workload.name}`",
                ", ".join(tolerations) or "—",
                "Configurado" if workload.topology_spread_constraints else "Ausente",
                placement,
            )
        )
    return _md_table(
        (
            "Workload",
            "Taints/tolerations",
            "Topology spread",
            "Nós observados",
        ),
        rows,
    )


def _availability_table(workloads: tuple[Workload, ...]) -> str:
    rows = [
        (
            f"`{workload.name}`",
            _hpa_summary(workload),
            _pdb_summary(workload),
            _update_strategy_summary(workload),
        )
        for workload in workloads
    ]
    return _md_table(
        (
            "Workload",
            "HPA",
            "PDB",
            "Estratégia/rollout",
        ),
        rows,
    )


def _configmaps_table(
    configmaps: tuple[ConfigMapSpec, ...],
    referenced: set[str],
    locale: str = "pt-BR",
) -> str:
    rows: list[tuple[str, ...]] = []
    for cm in configmaps:
        consumed = "Sim" if cm.name in referenced else "Não"
        keys = ", ".join(cm.keys) if cm.keys else "—"
        rows.append((f"`{cm.name}`", keys, consumed, app_group_label(cm.app_group or "—", locale)))
    return _md_table(
        ("ConfigMap", "Chaves", "Consumido por workload?", "App group"),
        rows,
    )


def _secrets_table(refs: tuple[SecretReference, ...]) -> str:
    if not refs:
        return "_Nenhuma referência a Secret encontrada nos workloads analisados._\n"
    rows: list[tuple[str, ...]] = []
    groups: dict[tuple[str, str, str, str, str | None], list[SecretReference]] = {}
    for ref in refs:
        key = (ref.name, ref.usage, ref.workload, ref.source.resource_kind, ref.source.namespace)
        groups.setdefault(key, []).append(ref)
    for (name, usage, workload, _, _), occurrences in groups.items():
        if len(occurrences) > 1:
            if usage == "envKeyRef" and all(ref.key for ref in occurrences):
                count = len({ref.key for ref in occurrences})
                usage += f" ({count} {'chave' if count == 1 else 'chaves'})"
            else:
                usage += f" ({len(occurrences)} referências)"
        rows.append((f"`{name}`", usage, f"`{workload}`"))
    intro = (
        "> Nenhum conteúdo de Secret foi lido ou reproduzido — apenas nomes e forma de uso.\n\n"
    )
    return intro + _md_table(("Secret (nome)", "Forma de uso", "Workload"), rows)


def _quantum_status_token(status: str) -> str:
    return "🟢" if status in {"QUANTUM_SAFE", "VALID"} else "🟠"


def _certificate_assessment_section(
    ctx: AnalysisContext, locale: str, now: datetime, *,
    assets_dir: Path | None = None,
) -> str:
    def t(message: str) -> str:
        return certificate_message(message, locale)

    unknown = t("Unknown")
    statuses = {
        "EXPIRED": t("Expired"), "EXPIRING_SOON": t("Expiring soon"),
        "NOT_YET_VALID": t("Not yet valid"), "VALID": t("Valid"), "UNKNOWN": unknown,
        "QUANTUM_SAFE": t("Quantum safe"), "QUANTUM_HYBRID": t("Hybrid"),
        "QUANTUM_VULNERABLE": t("Quantum vulnerable"), "QUANTUM_LEGACY": t("Legacy"),
        "QUANTUM_UNKNOWN": unknown,
    }
    assessments = tuple(assess_certificate(c, now=now) for c in ctx.assessment_certificates)
    sections = [f"### 10.4. {t('Digital Certificate Security & Quantum Readiness')}", ""]
    evidence = ctx.quantum_evidence
    collection = (
        t("Collected") if evidence and evidence.certificate_status == "collected" else
        t("Not collected") if evidence and evidence.certificate_status == "not_collected" else
        t("Quantum evidence unavailable or ambiguous")
    )
    sections.extend([f"**{t('Collection status')}:** {collection}", ""])
    if len(ctx.assessment_certificates) < len(ctx.certificates):
        sections.extend([
            t("Certificates from the platform ConfigMaps `openshift-service-ca.crt` and `kube-root-ca.crt` are excluded from this assessment."),
            "",
        ])
    if ctx.bundle.quantum_evidence_error:
        sections.extend([f"> {ctx.bundle.quantum_evidence_error}", ""])
    if not assessments:
        message = (
            "No certificates remain in scope after excluding platform certificates."
            if ctx.certificates else
            "No digital certificate metadata was found under resources/certificates/ or in collected Secrets."
        )
        sections.append(t(message))
        sections.extend(["", f"> {t('Certificate classifications do not establish end-to-end quantum readiness, TLS compatibility or trust; independent validation is required.')}"])
        return "\n".join(sections)

    dashboard = build_certificate_dashboard(assessments, now)
    if assets_dir is not None:
        filename = "certificate-dashboard.png"
        render_certificate_dashboard(dashboard, assets_dir / filename, locale)
        sections.extend([
            _localized_figure_markdown("fig-certificate-dashboard", locale),
            "",
        ])
    sections.extend([
        f"**{t('Certificates identified')}:** {dashboard.total} · "
        f"**{t('Quantum vulnerable')}:** {dashboard.quantum['QUANTUM_VULNERABLE']} · "
        f"**{t('Expired')}:** {dashboard.expiration['Expired']}",
        "",
        f"**{t('Quantum readiness distribution')}:** " + " · ".join(
            f"{statuses[key]}: {count}" for key, count in dashboard.quantum.items()
        ),
        "",
        f"**{t('Certificate expiration')}:** " + " · ".join(
            f"{t(key)}: {count}" for key, count in dashboard.expiration.items()
        ),
        "",
        f"**{t('Namespace risk')}:** " + " · ".join(
            f"{name}: {t(risk.title())}" for name, _, _, risk in dashboard.namespaces
        ),
        "",
        f"_{t('Risk is the highest certificate risk in this namespace.')}_",
        "",
        f"#### {t('Certificate Inventory')}",
        "",
    ])
    inventory_rows = []
    for assessment in assessments:
        c = assessment.certificate
        resource = f"{c.source.resource_kind}/{c.source.resource_name}"
        workloads = c.workloads
        if not workloads and c.source.resource_kind == "Secret":
            workloads = tuple(sorted({
                ref.workload for ref in ctx.secret_references
                if ref.name == c.source.resource_name
            }))
        not_after = c.not_after
        reference_time = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        days = (
            str(((not_after if not_after.tzinfo else not_after.replace(tzinfo=timezone.utc)) - reference_time).days)
            if not_after else unknown
        )
        quantum_status = assessment.quantum_resistance.value
        if quantum_status not in QUANTUM_COLORS:
            quantum_status = "QUANTUM_UNKNOWN"
        quantum_label = statuses[quantum_status]
        inventory_rows.append((
            f"{c.common_name or c.subject} ({c.name})" if c.common_name or c.subject else c.name,
            c.namespace,
            resource,
            ", ".join(workloads) or unknown,
            f"{t('Public key')}: {c.public_key_algorithm or unknown}; "
            f"{t('Signature')}: {c.signature_algorithm or unknown}",
            not_after.isoformat() if not_after else unknown,
            days,
            statuses.get(assessment.lifecycle_status.value, unknown),
            f"{_quantum_status_token(quantum_status)} {quantum_label}",
        ))
    sections.extend([
        _md_table(
            (t("Certificate"), "Namespace", t("Resource"), t("Workloads"),
             t("Algorithm"), t("Not After")),
            [row[:6] for row in inventory_rows],
        ),
        _md_table(
            (t("Certificate"), t("Days remaining"), t("Lifecycle status"), t("Quantum status")),
            [(row[0], row[6], row[7], row[8]) for row in inventory_rows],
            (":---", "---:", ":---:", ":---:"),
        ),
        f"#### {t('Assessment limitations')}", "",
        f"- {t('Certificate records are counted per resource; the same certificate may appear more than once.')}",
        f"- {t('Certificate classifications do not establish end-to-end quantum readiness, TLS compatibility or trust; independent validation is required.')}",
    ])
    return "\n".join(sections)


def _unique_operators(operators: tuple[OperatorCSVSpec, ...]) -> tuple[OperatorCSVSpec, ...]:
    seen: dict[str, OperatorCSVSpec] = {}
    for op in operators:
        seen.setdefault(op.name, op)
    return tuple(seen.values())


def _operators_table(operators: tuple[OperatorCSVSpec, ...], locale: str = "pt-BR") -> str:
    unique = _unique_operators(operators)
    if not unique:
        return "_Nenhum ClusterServiceVersion encontrado no dump._\n"
    rows: list[tuple[str, ...]] = []
    copied = 0
    for op in unique:
        if op.is_cluster_copied:
            copied += 1
        status = op.upgrade_status or "Unknown"
        rows.append(
            (
                op.display_name or op.name,
                op.name,
                op.version or "—",
                f"{op.package_name or '—'} ({op.default_channel or '—'})",
                status,
                op.phase or "—",
                op.reason or "—",
            )
        )
    notes: list[str] = []
    if copied:
        notes.append(
            "> " + message("csv_one" if copied == 1 else "csv_many", locale, count=copied)
            + " " + message("csv_note", locale)
        )
    notes.append(
        "> Comparação com `currentCSV` do **canal padrão** do PackageManifest. "
        "Não há Subscription neste dump; o canal realmente instalado pode "
        "diferir do default."
    )
    return "\n\n".join(notes) + "\n\n" + _md_table(
        (
            "Operador",
            "CSV instalado",
            "Versão",
            "Package (canal)",
            "Upgrade",
            "Phase",
            "Reason",
        ),
        rows,
    )


def _pod_inventory_log_reconciliation(ctx: AnalysisContext, locale: str) -> str:
    placements = {
        placement.pod_name
        for workload in ctx.workloads
        for placement in workload.placements
    }
    logged = {log.pod_name for log in ctx.pod_logs}
    placement_only = sorted(placements - logged)
    log_only = sorted(logged - placements)
    completed_jobs = sorted({
        placement.pod_name
        for workload in ctx.workloads
        if workload.is_job_completed
        for placement in workload.placements
    })
    parts = [
        translate_report("Reconciliação de Pods", locale)
        + f": **{len(placements)}** "
        + translate_report("no inventário da Seção 3 e", locale)
        + f" **{len(logged)}** "
        + translate_report("distintos na tabela de logs da Seção 11.", locale)
    ]
    if placement_only:
        parts.append(
            translate_report(
                "Pods sem entrada de log (avulsos/órfãos ou sem coleta)",
                locale,
            ) + ": "
            + ", ".join(f"`{name}`" for name in placement_only)
            + "."
        )
    if log_only:
        parts.append(
            translate_report("Pods presentes apenas nos logs", locale) + ": "
            + ", ".join(f"`{name}`" for name in log_only)
            + "."
        )
    if completed_jobs:
        parts.append(
            translate_report("Pods de Jobs concluídos", locale) + ": "
            + ", ".join(f"`{name}`" for name in completed_jobs)
            + "."
        )
    return " ".join(parts)


def _pod_logs_table(logs: tuple[PodLogSummary, ...], locale: str = "pt-BR") -> str:
    if not logs:
        return translate_report("_Nenhum log de pod coletado._\n", locale)
    rows: list[tuple[str, ...]] = []
    for log in logs:
        levels = ", ".join(f"{k}:{v}" for k, v in sorted(log.levels.items())) or "—"
        container = f"`{log.container_name}`" if log.container_name else "—"
        if log.container_name and log.file_path.endswith(".previous.log"):
            container += " (" + translate_report("amostra anterior", locale) + ")"
        rows.append(
            (
                f"`{log.pod_name}`",
                container,
                str(log.line_count),
                _COLLECTION_STATE_LABELS[log.collection_state],
                levels,
            )
        )
    return _md_table(
        (
            "Pod",
            translate_report("Container", locale),
            translate_report("Linhas", locale),
            translate_report("Estado da coleta", locale),
            translate_report("Níveis detectados", locale),
        ),
        rows,
    )


def _events_summary_table(events: tuple[EventSpec, ...], locale: str) -> str:
    if not events:
        return "_Nenhum Event coletado no dump deste namespace._\n"

    type_counts = Counter((e.event_type or "—") for e in events)
    warning_reasons: Counter[str] = Counter()
    for event in events:
        if (event.event_type or "").lower() == "warning" and event.reason:
            warning_reasons[event.reason] += event.count or 1
    rows = [(kind, str(count)) for kind, count in sorted(type_counts.items())]
    intro = _md_table(("Tipo", "Arquivos"), rows)
    if not warning_reasons:
        return intro + "\n_Nenhum Event Warning com `reason` no dump._\n"
    reason_rows = [
        (reason, str(count))
        for reason, count in warning_reasons.most_common(15)
    ]
    return (
        intro
        + f"\n**{translate_report('Reasons Warning (contagem acumulada)', locale)}:**\n\n"
        + _md_table(
            (
                translate_report("Motivo", locale),
                translate_report("Qtd.", locale),
            ),
            reason_rows,
        )
    )


def _worknodes_inventory_table(nodes: tuple[WorkNode, ...], locale: str) -> str:
    if not nodes:
        return "_Nenhum worknode no dump._\n"
    rows: list[tuple[str, ...]] = []
    for node in nodes:
        cpu = (
            format_cpu_millicores(node.cpu_allocatable.normalized_value)
            if node.cpu_allocatable
            else "—"
        )
        mem = (
            format_memory_bytes(node.memory_allocatable.normalized_value)
            if node.memory_allocatable
            else "—"
        )
        rows.append(
            (
                f"`{node.name}`",
                node.pool or node.role or "—",
                node.region or "—",
                node.zone or "—",
                node.datacenter or "—",
                node_role_label(node),
                f"CPU {cpu} / Mem {mem}",
            )
        )
    return _md_table(
        (
            translate_report("Nó", locale),
            "Pool",
            translate_report("Região", locale),
            translate_report("Zona", locale),
            "Datacenter",
            translate_report("Papel", locale),
            translate_report("Recursos alloc", locale),
        ),
        rows,
    )


def _worknodes_role_summary(nodes: tuple[WorkNode, ...], locale: str) -> str:
    if not nodes:
        return ""
    counts: Counter[tuple[str, str]] = Counter()
    for node in nodes:
        counts[(node.datacenter or "—", node.role or "—")] += 1
    rows = [
        (dc, role, str(count))
        for (dc, role), count in sorted(counts.items())
    ]
    return _md_table(
        (
            "Datacenter",
            translate_report("Papel", locale),
            translate_report("Nós", locale),
        ),
        rows,
    )


def _dc_placement_table(
    workloads: tuple[Workload, ...],
    nodes: tuple[WorkNode, ...],
) -> str:
    node_map = _node_by_name(nodes)

    rows: list[tuple[str, ...]] = []
    for wl in workloads:
        if not wl.placements:
            continue
        dcs: Counter[str] = Counter()
        for placement in wl.placements:
            node = node_map.get(placement.node_name or "")
            dc = node.datacenter if node and node.datacenter else "—"
            dcs[dc] += 1
        rows.append(
            (
                f"`{wl.name}`",
                str(len(wl.placements)),
                ", ".join(
                    f"Sem topologia: {n}" if dc == "—" else f"{dc}: {n}"
                    for dc, n in sorted(dcs.items())
                ),
            )
        )
    if not rows:
        return "_Placement por datacenter indisponível (sem pods com nodeName)._\n"
    return _md_table(("Workload", "Pods", "Datacenters"), rows)


def _referenced_configmap_names(workloads: tuple[Workload, ...]) -> set[str]:
    refs: set[str] = set()
    for wl in workloads:
        refs.update(wl.referenced_configmaps)
    return refs


def _acronyms_legend() -> str:
    parts = [
        "Glossário das siglas e abreviações utilizadas neste relatório.\n",
        "### Categorias de findings\n",
        _md_table(("Sigla", "Descrição"), list(_FINDING_CATEGORY_LEGEND)),
        "### Níveis de severidade\n",
        _md_table(("Sigla", "Descrição"), list(_SEVERITY_LEGEND)),
        "### Níveis de confiança\n",
        _md_table(("Sigla", "Descrição"), list(_CONFIDENCE_LEGEND)),
        "### Termos técnicos\n",
        _md_table(("Sigla", "Descrição"), list(_TECHNICAL_ACRONYMS)),
    ]
    return "\n".join(parts)


_INTRO_ACRONYM_MEANINGS: dict[str, tuple[str, str, str, str]] = {
    "API": ("Application Programming Interface", "Interfaz de programación de aplicaciones", "Interfaccia di programmazione delle applicazioni", "Interface de programação de aplicações"),
    "CPU": ("Central Processing Unit", "Unidad Central de Procesamiento", "Unità centrale di elaborazione", "Unidade Central de Processamento"),
    "CRD": ("CustomResourceDefinition", "CustomResourceDefinition", "CustomResourceDefinition", "CustomResourceDefinition"),
    "CSV": ("ClusterServiceVersion", "ClusterServiceVersion", "ClusterServiceVersion", "ClusterServiceVersion"),
    "DNS": ("Domain Name System", "Sistema de nombres de dominio", "Sistema dei nomi di dominio", "Sistema de Nomes de Domínio"),
    "ECC": ("Elliptic Curve Cryptography", "Criptografía de curva elíptica", "Crittografia a curva ellittica", "Criptografia de Curva Elíptica"),
    "HNDL": ("Harvest Now, Decrypt Later", "Capturar ahora, descifrar después", "Acquisire ora, decifrare dopo", "Coletar Agora, Decifrar Depois"),
    "HPA": ("Horizontal Pod Autoscaler", "Horizontal Pod Autoscaler", "Horizontal Pod Autoscaler", "Horizontal Pod Autoscaler"),
    "K8s": ("Kubernetes", "Kubernetes", "Kubernetes", "Kubernetes"),
    "ML": ("Machine Learning", "Aprendizaje automático", "Apprendimento automatico", "Aprendizado de máquina"),
    "ML-*": ("Prefix for statistical/ML finding IDs", "Prefijo de los ID de hallazgos estadísticos/ML", "Prefisso degli ID dei risultati statistici/ML", "Prefixo dos IDs de findings estatísticos/ML"),
    "OLM": ("Operator Lifecycle Manager", "Operator Lifecycle Manager", "Operator Lifecycle Manager", "Operator Lifecycle Manager"),
    "PDB": ("PodDisruptionBudget", "PodDisruptionBudget", "PodDisruptionBudget", "PodDisruptionBudget"),
    "PKI": ("Public Key Infrastructure", "Infraestructura de clave pública", "Infrastruttura a chiave pubblica", "Infraestrutura de Chave Pública"),
    "PodMetrics": ("Runtime metrics collected through metrics.k8s.io", "Métricas de runtime recopiladas mediante metrics.k8s.io", "Metriche di runtime raccolte tramite metrics.k8s.io", "Métricas de runtime coletadas pela API metrics.k8s.io"),
    "PVC": ("PersistentVolumeClaim", "PersistentVolumeClaim", "PersistentVolumeClaim", "PersistentVolumeClaim"),
    "QoS": ("Quality of Service", "Calidad de servicio", "Qualità del servizio", "Qualidade de Serviço"),
    "RBAC": ("Role-Based Access Control", "Control de acceso basado en roles", "Controllo degli accessi basato sui ruoli", "Controle de Acesso Baseado em Funções"),
    "RES-*": ("Prefix for deterministic finding IDs", "Prefijo de los ID de hallazgos determinísticos", "Prefisso degli ID dei risultati deterministici", "Prefixo dos IDs de findings determinísticos"),
    "RSA": ("Rivest-Shamir-Adleman", "Rivest-Shamir-Adleman", "Rivest-Shamir-Adleman", "Rivest-Shamir-Adleman"),
    "SCC": ("Security Context Constraints", "Restricciones de contexto de seguridad", "Vincoli del contesto di sicurezza", "Restrições de Contexto de Segurança"),
    "SHA-256": ("Secure Hash Algorithm, 256-bit", "Algoritmo de hash seguro de 256 bits", "Algoritmo di hash sicuro a 256 bit", "Algoritmo de Hash Seguro, 256 bits"),
    "TLS": ("Transport Layer Security", "Seguridad de la capa de transporte", "Sicurezza del livello di trasporto", "Segurança da Camada de Transporte"),
}


def _report_introduction(source_content: str, locale: str) -> str:
    parts = [
        f"### {report_intro_message('Como ler este relatório', locale)}",
        "",
        f"- {report_intro_message('Use a navegação do relatório para percorrer as seções numeradas. A tabela do cabeçalho resume namespace, geração, scope, capacidade e ML; os apêndices preservam evidências granulares e fontes.', locale)}",
        f"- {report_intro_message('Evidências observadas vêm diretamente dos artefatos coletados. Evidências derivadas são calculadas a partir desses dados. Inferências são interpretações condicionais e hipóteses; itens ausentes ou não coletados não devem ser tratados como confirmação de ausência de risco.', locale)}",
        f"- {report_intro_message('Cada finding indica uma severidade (impacto esperado) e um nível de confiança (qualidade do suporte evidencial). Limitações, estado da coleta e janela temporal devem ser considerados antes da interpretação.', locale)}",
        f"- {report_intro_message('As recomendações são pontos de partida técnicos, não ordens automáticas. Confirme o achado, valide as evidências no ambiente responsável e avalie impacto, dependências e reversibilidade antes de decidir ou aplicar uma ação.', locale)}",
        "",
        f"### {report_intro_message('Siglas e acrônimos', locale)}",
        "",
    ]
    rows: list[tuple[str, str]] = []
    for acronym, meanings in _INTRO_ACRONYM_MEANINGS.items():
        if acronym.endswith("-*"):
            prefix = re.escape(acronym[:-2])
            pattern = rf"(?<![A-Za-z0-9]){prefix}-[A-Z]+(?:-[A-Z0-9]+)*"
        else:
            pattern = r"(?<![A-Za-z0-9])" + re.escape(acronym) + r"(?![A-Za-z0-9])"
        if not re.search(pattern, source_content):
            continue
        meaning_index = {"en-US": 0, "es-ES": 1, "it-IT": 2, "pt-BR": 3}[locale]
        rows.append((f"`{acronym}`", meanings[meaning_index]))
    if rows:
        parts.append(_md_table(
            (
                report_intro_message("Sigla", locale),
                report_intro_message("Significado", locale),
            ),
            rows,
        ))
    else:
        parts.append(report_intro_message("Siglas e acrônimos", locale))
    parts.extend([
        "",
        f"### {report_intro_message('Isenção de responsabilidade e atualidade', locale)}",
        "",
        report_intro_message(
            "Este relatório representa um snapshot dos dados disponíveis no momento da coleta e análise. Ele não necessariamente representa o estado atual do ambiente, pois o cluster pode ter sido alterado após a execução. Antes de decidir ou aplicar qualquer recomendação, a equipe responsável deve revisar os achados, confirmar que as evidências continuam atuais e validar as ações no contexto do ambiente. As recomendações não garantem um resultado específico. O desenvolvedor da ferramenta não se responsabiliza pelos resultados decorrentes de decisões ou ações tomadas com base neste documento.",
            locale,
        ),
        "",
        "---",
        "",
    ])
    return "\n".join(parts)


def _references_section() -> str:
    redhat_tech_rows = [
        (topic, f"[{title}]({url})")
        for topic, title, url in _REDHAT_TECHNICAL_DOCUMENTATION
    ]
    supplementary_tech_rows = [
        (topic, f"[{title}]({url})")
        for topic, title, url in _SUPPLEMENTARY_TECHNICAL_DOCUMENTATION
    ]
    parts = [
        "Fontes consultadas para fundamentar metodologia, terminologia e "
        "recomendações deste relatório. **Prioridade:** documentação e "
        "publicações Red Hat; referências upstream complementam quando "
        "não há equivalente específico em OpenShift.\n",
        "### Documentação técnica — Red Hat\n",
        _md_table(("Tema", "Referência"), redhat_tech_rows),
        "### Documentação técnica complementar (upstream)\n",
        _md_table(("Tema", "Referência"), supplementary_tech_rows),
        "### Referências bibliográficas — Red Hat\n",
        _md_table(("Referência", "Relevância"), list(_REDHAT_BIBLIOGRAPHIC_REFERENCES)),
        "### Referências bibliográficas complementares\n",
        _md_table(
            ("Referência", "Relevância"),
            list(_SUPPLEMENTARY_BIBLIOGRAPHIC_REFERENCES),
        ),
        "### Ferramentas e métodos analíticos\n",
        _md_table(
            ("Referência", "Relevância"),
            list(_TOOLS_AND_ANALYTICS_REFERENCES),
        ),
    ]
    return "\n".join(parts)


def _build_report_frontmatter(namespace: str, locale: str) -> str:
    """Metadados YAML para conversores (Pandoc, etc.) reconhecerem o locale."""
    title = f"Relatório de Assessment — Namespace {namespace}"
    return (
        "---\n"
        f"title: \"{title}\"\n"
        f"lang: {locale}\n"
        f"babel-lang: {babel_language(locale)}\n"
        "dir: ltr\n"
        "---\n"
    )


def _prepare_report_content(content: str) -> str:
    """Normaliza quebras de linha e garante texto Unicode válido para UTF-8."""
    return content.replace("\r\n", "\n").replace("\r", "\n")


class MarkdownReportGenerator:
    """Monta o relatório principal e o apêndice a partir de um ``AssessmentBundle``."""

    def __init__(self, locale: str | None = None) -> None:
        self._locale = validate_locale(
            locale if locale is not None else resolve_system_locale()
        )

    def generate(
        self,
        bundle: AssessmentBundle,
        *,
        assets_dir: Path | None = None,
    ) -> str:
        main, _ = self.generate_parts(bundle, assets_dir=assets_dir)
        return main

    def generate_appendix(
        self,
        bundle: AssessmentBundle,
        *,
        assets_dir: Path | None = None,
    ) -> str:
        _, appendix = self.generate_parts(bundle, assets_dir=assets_dir)
        return appendix

    def generate_parts(
        self,
        bundle: AssessmentBundle,
        *,
        assets_dir: Path | None = None,
    ) -> tuple[str, str]:
        report = bundle.analysis
        ctx = bundle.context
        diag = bundle.diagnostic
        chart_common = CHARTS_AND_CAPTIONS[self._locale]["common"]
        section_ids = finding_section_ids(report.findings)
        for finding in report.findings:
            if finding.severity == Severity.INFO and not finding.id.startswith("ML-"):
                section_ids[finding.id] = "Achados Informativos"
        assets_prefix = report_assets_prefix(report.namespace)
        renderers = (
            create_renderers(bundle, assets_dir, assets_prefix=assets_prefix)
            if assets_dir is not None
            else None
        )
        visualizations = VisualizationPipeline().build(
            bundle,
            renderers=renderers,
            locale=self._locale,
        )
        ns = report.namespace
        generated = format_locale_datetime(bundle.generated_at, self._locale)
        ml_status = semantic_label("enabled", self._locale) if report.ml_enabled else (
            "⚪ " + translate_report("Desativado", self._locale)
        )

        sources = _SourceRegistry(
            (bundle.config.workloads_base, bundle.config.worknodes_path)
        )
        sources.register_collection_metadata(report.collection_metadata)
        inventory_sources: list[DataSourceRef] = []
        inventory_sources.extend(workload.source for workload in ctx.workloads)
        inventory_sources.extend(node.source for node in ctx.nodes)
        inventory_sources.extend(service.source for service in ctx.services)
        inventory_sources.extend(route.source for route in ctx.routes)
        inventory_sources.extend(pvc.source for pvc in ctx.pvcs)
        inventory_sources.extend(configmap.source for configmap in ctx.configmaps)
        inventory_sources.extend(secret.source for secret in ctx.secrets)
        inventory_sources.extend(operator.source for operator in ctx.operators)
        inventory_sources.extend(event.source for event in ctx.events)
        inventory_sources.extend(certificate.source for certificate in ctx.certificates)
        for source in inventory_sources:
            sources.register_data_source(source)
        prioritized = tuple(
            finding
            for severity in (
                Severity.CRITICAL,
                Severity.HIGH,
                Severity.MEDIUM,
                Severity.LOW,
                Severity.INFO,
            )
            for finding in report.findings
            if finding.severity == severity
        )
        for finding in prioritized:
            sources.finding_ids(finding)

        scope_rows = [
            ("Namespace(s) analisado(s)", f"`{ns}`"),
            (
                "Janela temporal",
                "Registrada na tabela de completude e frescor",
            ),
            (
                "Fontes de coleta",
                "Arquivos YAML e metadados do dump do namespace",
            ),
            (
                "Objetos encontrados/processados",
                f"{diag.files_found_count} / {diag.files_processed_count}",
            ),
            ("Erros de parsing", str(len(diag.parse_errors))),
            ("Arquivos ignorados", str(diag.files_ignored_count)),
        ]
        overview_rows = [
            ("Workloads canônicos", str(len(ctx.workloads)), "Coletado"),
            ("Pods", str(sum(len(workload.placements) for workload in ctx.workloads)), "Coletado"),
            ("Services", str(len(ctx.services)), "Coletado" if ctx.services else "Não encontrado"),
            ("Routes", str(len(ctx.routes)), "Coletado" if ctx.routes else "Não encontrado"),
            ("PVCs", str(len(ctx.pvcs)), "Coletado" if ctx.pvcs else "Não encontrado"),
            ("WorkNodes", str(len(ctx.nodes)), "Coletado" if ctx.nodes else "Não coletado"),
            ("NetworkPolicies", str(len(ctx.network_policies)), "Coletado" if ctx.network_policies else "Não encontrado"),
            ("Findings", str(report.finding_count), "Coletado"),
        ]
        compute_table, dependency_table = _workloads_tables(ctx.workloads)
        certificate = _certificate_assessment_section(
            ctx,
            self._locale,
            bundle.generated_at,
            assets_dir=assets_dir,
        )
        redistribution = _proposed_namespaces_section(
            bundle,
            renderers.diagram if renderers is not None else None,
            locale=self._locale,
            include_sources=False,
        )
        limitation_rows = _limitation_summary_rows(
            report.collection_metadata,
            has_runtime_metrics=ctx.has_runtime_metrics,
        )
        sub_findings_title = CHARTS_AND_CAPTIONS[self._locale]["section14"]["sub_findings_title"]
        if not ctx.workloads:
            sub_findings_title = sub_findings_title.removeprefix("14.2 ")

        sections: list[str] = [
            _build_report_frontmatter(ns, self._locale),
            f"# Relatório de Assessment — `{ns}`",
            "",
            _md_table(
                (
                    "Namespace",
                    "Gerado em",
                    "Versão do Core-AI",
                    "Workloads analisados",
                    "WorkNodes considerados",
                    message("local_ml", self._locale),
                    "Completude geral",
                ),
                [(
                    f"`{ns}`",
                    generated,
                    "`kubeoptix-core-ai`",
                    str(report.workloads_analyzed),
                    str(report.worknodes_considered),
                    ml_status,
                    _overall_completeness(report),
                )],
            ),
            "> **Escopo e interpretação:** este relatório usa apenas os dados coletados "
            "para o namespace e o intervalo informados. Requests/limits são "
            "configuração declarada; usage é métrica observada. Um snapshot não "
            "equivale a uma série histórica. As fontes técnicas estão no Apêndice A.",
            "",
            "{REPORT_INTRO}",
            "{REPORT_NAVIGATION}",
            "",
            "---",
            "",
            "## 1. Sumário executivo",
            "",
            _executive_summary(report, self._locale, section_ids),
            "",
            "### Estado geral",
            "",
            "\n\n".join(_executive_narrative(report, bundle, self._locale)),
            "",
            "> A ausência de finding não confirma ausência de risco quando os dados necessários não foram coletados.",
            "",
            "---",
            "",
            "## 2. Escopo, coleta e qualidade dos dados",
            "",
            "### Escopo",
            "",
            _md_table(("Item", "Resultado"), scope_rows),
            "",
            "### Método",
            "",
            _md_table(
                ("Método", "Estado"),
                [
                    ("Análise determinística", "Ativa"),
                    (
                        "Análise estatística/ML",
                        "Ativa" if report.ml_enabled else "Desativada",
                    ),
                    (
                        "Baseline comparativa",
                        "Não registrada",
                    ),
                    (
                        "Regras e modelos",
                        "Consulte o Apêndice C",
                    ),
                ],
            ),
            "",
            "---",
            "",
            "## 3. Visão geral do namespace",
            "",
            _md_table(
                ("Indicador", "Valor", "Estado/evidência"),
                overview_rows,
            ),
            "",
            _pod_inventory_log_reconciliation(ctx, self._locale),
            "",
            _format_figure_block(
                "Qual é o nível de prontidão operacional de cada workload nos pilares "
                "avaliados (recursos/QoS, probes, disponibilidade e segurança)?",
                "fig-workload-scorecard",
                _workload_scorecard_summary(bundle, self._locale),
                self._locale,
            ) if ctx.workloads else chart_common["not_applicable_no_workloads"],
            "",
            render_section_visualizations(
                visualizations.by_section("namespace_overview"),
                lambda figure_id: _localized_figure_markdown(figure_id, self._locale),
            ),
            "",
            "---",
            "",
            "## 4. Inventário de workloads e dependências",
            "",
            "### Workloads",
            "",
            compute_table,
            _probe_legend(self._locale) if ctx.workloads else "",
            message("batch_inventory_legend", self._locale)
            if any(w.kind in {"Job", "CronJob"} for w in ctx.workloads) else "",
            "### Dependências declaradas",
            "",
            dependency_table,
            "",
            "### Services",
            "",
            _services_table(ctx.services),
            "",
            "---",
            "",
            "## 5. Recursos e capacidade",
            "",
            "### CPU e memória por workload",
            "",
            (
                _format_figure_block(
                    "Como as reservas (`requests`) e tetos (`limits`) de CPU e memória "
                    "se distribuem entre os workloads do namespace?",
                    "fig-workload-sizing",
                    _workload_sizing_summary(ctx, self._locale),
                    self._locale,
                )
                if any(
                    quantity is not None
                    for workload in ctx.workloads
                    for container in workload.containers
                    for quantity in (
                        container.cpu_request,
                        container.cpu_limit,
                        container.memory_request,
                        container.memory_limit,
                    )
                )
                else chart_common["not_applicable_no_workloads"]
                if not ctx.workloads else (
                    "> Nenhum workload declara `requests` ou `limits` de CPU/memória; "
                    "a configuração é 100% QoS BestEffort e o gráfico de sizing foi omitido."
                )
            ),
            "",
            "### Saturação de ResourceQuota",
            "",
            (
                _format_figure_block(
                    "Qual é a taxa de ocupação atual das cotas de objetos e recursos "
                    "impostas ao namespace?",
                    "fig-quota-saturation",
                    _quota_figure_summary(ctx, self._locale),
                    self._locale,
                )
                if ctx.resource_quotas
                else chart_common["not_applicable_no_quota"]
            ),
            "",
            "### Namespace e pools de nós",
            "",
            _namespace_totals_table(bundle, self._locale),
            "",
            "### Comparativo request / limit / uso (snapshot)",
            "",
            _resource_balance_table(bundle),
            "",
            _resource_configuration_suggestions(bundle, self._locale),
            "",
            "---",
            "",
            "## 6. Disponibilidade, escalabilidade e rollout",
            "",
            "### Réplicas, HPA, VPA, PDB e probes",
            "",
            _availability_table(ctx.workloads),
            "",
            _hpa_configuration_suggestions(bundle),
            "",
            "---",
            "",
            "## 7. Scheduling e placement",
            "",
            _scheduling_table(ctx.workloads),
            "",
            "### Worknodes e topologia",
            "",
            _worknodes_inventory_table(ctx.nodes, self._locale),
            "",
            "### Distribuição observada por datacenter",
            "",
            _dc_placement_table(ctx.workloads, ctx.nodes),
            "",
            "---",
            "",
            "## 8. Storage",
            "",
            _storage_table(ctx),
            "",
            "> Uso de storage e backups permanecem não coletados quando o dump não contém esses sinais.",
            "",
            "---",
            "",
            "## 9. Exposição e comunicação",
            "",
            "### Services, Routes e Ingress",
            "",
            _routes_table(ctx.routes),
            "",
            "### Dependências internas/externas",
            "",
            _md_table(
                ("Origem", "Destino", "Relação", "Estado"),
                _dependency_rows(ctx.dependencies, ctx.endpoints),
            ),
            "",
            "> Configuração declarada e comunicação observada são sinais distintos; "
            "ausência de NetworkPolicy não comprova fluxo efetivo.",
            "",
            "---",
            "",
            "## 10. Segurança e isolamento",
            "",
            _security_summary_table(ctx),
            "",
            _format_figure_block(
                "Qual é a superfície de exposição externa do namespace e quais workloads "
                "contam com isolamento por `NetworkPolicy`?",
                "fig-network-exposure",
                _network_exposure_summary(bundle, self._locale),
                self._locale,
            ) if has_network_exposure(bundle) else "",
            "",
            "### Contexto de segurança dos workloads",
            "",
            _security_context_table(ctx),
            "",
            "### ConfigMaps e referências a Secrets",
            "",
            _configmaps_table(ctx.configmaps, _referenced_configmap_names(ctx.workloads), self._locale),
            "",
            _secrets_table(ctx.secret_references),
            "",
            "{KUBEOPTIX_CERTIFICATE_SECTION}",
            "",
            "---",
            "",
            "## 11. Observabilidade e eventos",
            "",
            "### Métricas, logs e coleta",
            "",
            _runtime_metrics_table(ctx.workloads, self._locale),
            "",
            _pod_logs_table(ctx.pod_logs, self._locale),
            "",
            "### Events relevantes",
            "",
            _events_summary_table(ctx.events, self._locale),
            (
                "\n\n" + _format_figure_block(
                    "Como os eventos `Warning` coletados se relacionam com falhas de "
                    "componentes, sondas ou autoscaling no namespace?",
                    "fig-event-chain",
                    _event_chain_summary(bundle, self._locale),
                    self._locale,
                )
                if any(
                    (event.event_type or "").lower() == "warning" and event.reason
                    for event in ctx.events
                )
                else "\n\nNão há Events Warning com reason no snapshot; não há cadeia causal a gerar."
            ),
            "",
            "---",
            "",
            "## 12. Operadores e ciclo de vida",
            "",
            _operators_table(ctx.operators, self._locale),
            "",
            "> PackageManifest representa catálogo; CSV representa estado de instalação.",
            "",
            "---",
            "",
            "## 13. Arquitetura e dependências",
            "",
            _namespace_architecture_section(
                bundle,
                renderers.diagram if renderers is not None else None,
                locale=self._locale,
                include_legend=True,
            ),
            "",
            "### Redistribuição sugerida do namespace" if redistribution else "",
            "",
            redistribution,
            "",
            "---",
            "",
            f"## 14. {CHARTS_AND_CAPTIONS[self._locale]['section14']['s14_title']}",
            "",
            _ml_insights_section(report.findings, ctx.workloads, self._locale),
            "",
            f"### {sub_findings_title}",
            "",
            "> " + translate_report(
                "Validação sugerida: confirme os achados com evidências atuais de runtime, métricas históricas e responsáveis pelos workloads.",
                self._locale,
            ),
            "",
            _prioritized_findings_section(prioritized, sources, self._locale, ctx.workloads),
            "",
            "---",
            "",
            "## 15. Plano de ação",
            "",
            _action_plan_table(report.findings, section_ids, self._locale, ctx.workloads),
            "",
            "---",
            "",
            "## 16. Limitações e itens não avaliados",
            "",
            _md_table(("Domínio", "Estado", "Motivo", "Efeito na conclusão"), limitation_rows)
            if limitation_rows else "_Nenhum domínio com limitação de coleta registrada._",
            "",
            "### Limitações gerais",
            "",
            "\n".join(f"- {item}" for item in report.limitations)
            if report.limitations
            else "- A conclusão está limitada aos artefatos e à janela coletados.",
            "",
            "---",
            "",
            "## 17. Conclusão",
            "",
            _conclusion_text(report, bundle, self._locale),
            "",
            "---",
            "",
            f"## {translate_report('Apêndice', self._locale)}",
            "",
            (
                f"- {translate_report('Apêndice', self._locale)}:"
                f" `{build_appendix_filename(report.namespace)}`"
            ),
        ]
        appendix_sections = [
            "# Apêndices",
            "",
            "## Apêndice A — Registro de fontes e evidências",
            "",
            "{SOURCE_REGISTRY}",
            "",
            "### Convenções de evidência",
            "",
            "- **Observado:** valor presente diretamente na fonte.",
            "- **Derivado:** resultado calculado; a fórmula deve ser registrada.",
            "- **Inferido:** interpretação com confiança e alternativas.",
            "- **Ausente:** diferenciar não encontrado, não coletado e não avaliado.",
            "- **Sensível:** valores de Secret, token, credencial e chave privada são excluídos.",
            "",
            "## Apêndice B — Fontes metodológicas e documentação",
            "",
            _references_section(),
            "",
            "## Apêndice C — Métodos, regras e modelos",
            "",
            "### Completude e frescor",
            "",
            _collection_quality_section(report.collection_metadata),
            "",
            _md_table(
                ("ID/versão", "Tipo", "Inputs", "Parâmetros", "Limitação"),
                [
                    (
                        f"{item.domain}: {item.rule_version or item.model_version or 'não registrado'}",
                        "Determinístico"
                        if item.rule_version
                        else "Estatístico/ML"
                        if item.model_version
                        else "Não classificado",
                        ", ".join(
                            source.field_path or source.source_file
                            for source in item.provenance
                        )
                        or "—",
                        "Não registrado",
                        item.limitation or "Sem limitação registrada.",
                    )
                    for item in report.collection_metadata
                ],
            ),
            "",
            "## Apêndice D — Inventário técnico detalhado",
            "",
            "Arquivos processados (amostra):",
            "",
            *(
                f"- `{_relative_path(path, bundle.config.workloads_base)}`"
                for path in diag.processed_files[:50]
            ),
            "",
            _worknodes_role_summary(ctx.nodes, self._locale),
            "",
            _placement_table(ctx.workloads, ctx.nodes, self._locale),
            "",
            "## Apêndice E — Evidências detalhadas por finding",
            "",
            *(
                block
                for finding in prioritized
                for block in (
                    f"**{finding.id}**",
                    "- Sources: " + (", ".join(sources.finding_ids(finding)) or "—"),
                    _finding_observed_facts(finding, self._locale),
                    "",
                )
            ),
            "_Nenhum finding registrado._" if not prioritized else "",
            "",
            "## Apêndice F — Glossário",
            "",
            _acronyms_legend(),
        ]
        source_main_content = "\n".join(sections) + "\n"
        main_content = translate_report(source_main_content, self._locale)
        main_content = main_content.replace(
            "{REPORT_INTRO}",
            _report_introduction(source_main_content, self._locale),
        )
        appendix_content = translate_report(
            "\n".join(appendix_sections) + "\n",
            self._locale,
        ).replace("{SOURCE_REGISTRY}", sources.table(self._locale), 1)
        if ctx.quantum_evidence is not None:
            from kubeoptix_core_ai.report.quantum import render_route_tls_observations

            certificate += "\n\n" + render_route_tls_observations(
                ctx.quantum_evidence, self._locale, ctx.assessment_certificates,
            )
        main_content = main_content.replace("{KUBEOPTIX_CERTIFICATE_SECTION}", certificate)

        navigation = [f"### {translate_report('Navegação do relatório', self._locale)}", ""]
        navigation.extend(
            f"- {_section_link(title, title)}"
            for title in re.findall(r"^## (.+)$", main_content, re.MULTILINE)
        )
        main_content = main_content.replace(
            "{REPORT_NAVIGATION}", "\n".join(navigation)
        )
        markdown_dir = assets_dir.parent if assets_dir is not None else None
        main_content = embed_markdown_images(
            _prepare_report_content(main_content),
            markdown_dir=markdown_dir,
            reference_dir=assets_dir,
        )
        appendix_content = embed_markdown_images(
            _prepare_report_content(appendix_content),
            markdown_dir=None,
        )
        return main_content, appendix_content


def build_appendix_filename(namespace: str) -> str:
    clean_namespace = namespace.removeprefix("ml-")
    return f"ml-{clean_namespace}_appendix.md"


def write_assessment_report(
    bundle: AssessmentBundle,
    output_dir: Path,
    *,
    inline_images: bool = True,
    locale: str | None = None,
) -> Path:
    """Gera `ml-<namespace>.md` e pasta `ml-<namespace>_assets/` no diretório de saída."""
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_namespace = bundle.analysis.namespace.removeprefix("ml-")
    assets_prefix = report_assets_prefix(bundle.analysis.namespace)
    assets_dir = output_dir / assets_prefix
    path = output_dir / f"ml-{clean_namespace}.md"
    package_path = output_dir / build_package_filename(bundle.analysis.namespace)
    if package_path.is_file():
        package_path.unlink()
    generator = MarkdownReportGenerator(locale)
    content, appendix = generator.generate_parts(bundle, assets_dir=assets_dir)
    if inline_images:
        content = embed_markdown_images(content, markdown_dir=output_dir, reference_dir=assets_dir)
        appendix = embed_markdown_images(appendix, markdown_dir=output_dir, reference_dir=assets_dir)
    path.write_bytes(content.encode(REPORT_FILE_ENCODING))
    appendix_path = output_dir / build_appendix_filename(bundle.analysis.namespace)
    appendix_path.write_bytes(appendix.encode(REPORT_FILE_ENCODING))
    return path


def build_package_filename(namespace: str) -> str:
    clean_namespace = namespace.removeprefix("ml-")
    return f"ml-{clean_namespace}.zip"


def write_assessment_package(
    bundle: AssessmentBundle,
    output_dir: Path,
    *,
    inline_images: bool = True,
    locale: str | None = None,
) -> Path:
    """Legacy compatibility adapter for report ZIP generation from current files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_namespace = bundle.analysis.namespace.removeprefix("ml-")
    assets_prefix = report_assets_prefix(bundle.analysis.namespace)
    assets_dir = output_dir / assets_prefix
    report_path = output_dir / f"ml-{clean_namespace}.md"
    appendix_path = output_dir / build_appendix_filename(bundle.analysis.namespace)
    generator = MarkdownReportGenerator(locale)
    content, appendix = generator.generate_parts(bundle, assets_dir=assets_dir)
    if inline_images:
        content = embed_markdown_images(content, markdown_dir=output_dir, reference_dir=assets_dir)
        appendix = embed_markdown_images(appendix, markdown_dir=output_dir, reference_dir=assets_dir)
    report_path.write_bytes(content.encode(REPORT_FILE_ENCODING))
    appendix_path.write_bytes(appendix.encode(REPORT_FILE_ENCODING))
    package_path = output_dir / build_package_filename(bundle.analysis.namespace)
    with zipfile.ZipFile(
        package_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
    ) as archive:
        archive.write(report_path, arcname=report_path.name)
        archive.write(appendix_path, arcname=appendix_path.name)
        if not inline_images and assets_dir.is_dir():
            for asset in sorted(assets_dir.rglob("*")):
                if asset.is_file() and not asset.is_symlink():
                    archive.write(asset, arcname=asset.relative_to(output_dir).as_posix())
    return package_path


def write_versioned_assessment_package(
    bundle: AssessmentBundle,
    output_dir: Path,
    *,
    inline_images: bool = True,
    locale: str | None = None,
    package_id: str | None = None,
    version_id: str | None = None,
) -> tuple[Path, DocumentPackage]:
    """Generate and persist an immutable package with its complete manifest."""
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_namespace = bundle.analysis.namespace.removeprefix("ml-")
    assets_prefix = report_assets_prefix(bundle.analysis.namespace)
    assets_dir = output_dir / assets_prefix
    report_path = output_dir / f"ml-{clean_namespace}.md"
    appendix_path = output_dir / build_appendix_filename(bundle.analysis.namespace)
    generator = MarkdownReportGenerator(locale)
    content, appendix = generator.generate_parts(bundle, assets_dir=assets_dir)
    if inline_images:
        content = embed_markdown_images(
            content,
            markdown_dir=output_dir,
            reference_dir=assets_dir,
        )
        appendix = embed_markdown_images(
            appendix,
            markdown_dir=output_dir,
            reference_dir=assets_dir,
        )
    report_path.write_bytes(content.encode(REPORT_FILE_ENCODING))
    appendix_path.write_bytes(appendix.encode(REPORT_FILE_ENCODING))
    components = [
        ComponentInput("report", report_path.name, report_path.read_bytes()),
        ComponentInput("appendix", appendix_path.name, appendix_path.read_bytes()),
    ]
    if assets_dir.exists():
        for asset in sorted(assets_dir.rglob("*")):
            if asset.is_symlink():
                raise ValueError(f"Asset simbólico não permitido: {asset.name}")
            if asset.is_file():
                components.append(
                    ComponentInput(
                        "asset",
                        asset.relative_to(output_dir).as_posix(),
                        asset.read_bytes(),
                    )
                )
    package = build_document_package(
        components,
        package_id=package_id,
        version_id=version_id,
    )
    VersionedPackageStore(output_dir / ".document-packages").persist(package)
    package_path = output_dir / build_package_filename(bundle.analysis.namespace)
    package_path.write_bytes(package.zip_bytes())
    return package_path, package


def write_assessment_pdf(
    bundle: AssessmentBundle,
    output_dir: Path,
    *,
    locale: str | None = None,
) -> Path:
    """Export the assessment Markdown as PDF when Pandoc is available.

    PDF conversion is optional; Markdown remains the canonical report artifact.
    """
    import shutil
    import subprocess

    if shutil.which("pandoc") is None:
        raise RuntimeError(
            "PDF export requires Pandoc. Generate the Markdown report instead "
            "or install Pandoc with a PDF engine."
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_namespace = bundle.analysis.namespace.removeprefix("ml-")
    pdf_path = output_dir / f"ml-{clean_namespace}.pdf"
    pdf_source = output_dir / f".{pdf_path.stem}.pdf-source.md"
    assets_dir = output_dir / report_assets_prefix(bundle.analysis.namespace)
    generator = MarkdownReportGenerator(locale)
    markdown, appendix = generator.generate_parts(bundle, assets_dir=assets_dir)
    markdown = embed_markdown_images(markdown, markdown_dir=output_dir, reference_dir=assets_dir)
    appendix = embed_markdown_images(appendix, markdown_dir=output_dir, reference_dir=assets_dir)
    pdf_content = f"{markdown.rstrip()}\n\n{appendix.lstrip()}"
    pdf_content = pdf_content.replace("babel-lang: brazil\n", "")
    pdf_content = pdf_content.replace("lang: pt-BR\n", "lang: en-US\n")
    pdf_source.write_text(pdf_content, encoding=REPORT_FILE_ENCODING)
    try:
        subprocess.run(
            [
                "pandoc",
                str(pdf_source),
                "--from=gfm",
                "--standalone",
                "--pdf-engine=xelatex",
                "-V",
                "lang=en-US",
                "-o",
                str(pdf_path),
            ],
            check=True,
        )
    finally:
        pdf_source.unlink(missing_ok=True)
    return pdf_path
