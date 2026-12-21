"""Localized chart labels and editorial figure captions."""

from __future__ import annotations

from typing import TypedDict


class FigureText(TypedDict):
    alt: str
    caption: str


class ChartsAndCaptions(TypedDict):
    common: dict[str, str]
    severity_legend: dict[str, str]
    event_chain_svg: dict[str, str]
    section5_svg: dict[str, str]
    section14: dict[str, str]
    figures: dict[str, FigureText]


CHARTS_AND_CAPTIONS: dict[str, ChartsAndCaptions] = {'pt-BR': {'common': {'caption_prefix': 'Legenda',
                      'not_applicable_no_workloads': '_Visualização omitida: nenhum workload computacional '
                                                     'foi identificado neste namespace._',
                      'not_applicable_no_quota': '_Não há ResourceQuota declarada no namespace; o gráfico de '
                                                 'saturação por quota não se aplica._'},
           'severity_legend': {'critical': 'Crítico', 'high': 'Alto', 'medium': 'Médio',
                               'low': 'Baixo', 'info': 'Informativo'},
           'event_chain_svg': {
               'subtitle': 'FLUXO CAUSAL DE DIAGNÓSTICO — EVENTOS E SINAIS DO NAMESPACE',
               'critical_badge': 'CRÍTICO', 'warning_badge': 'AVISO', 'info_badge': 'INFO',
           },
           'section5_svg': {'sizing_title': 'Dimensionamento de CPU e Memória por Workload',
                            'sizing_subtitle': 'Comparação entre recursos solicitados (Request) e limites '
                                               'máximos (Limit) declarados nos manifests',
                            'cpu_panel_title': 'CPU (millicores)',
                            'mem_panel_title': 'Memória (MiB)',
                            'legend_request': 'Request (garantido)',
                            'legend_limit': 'Limit (teto)',
                            'no_req_lim_badge': 'Sem req/lim (BestEffort)',
                            'quota_title': 'Saturação de ResourceQuota do Namespace',
                            'quota_subtitle': 'Consumo alocado em relação ao limite rígido (hard limit) '
                                              'definido na quota',
                            'quota_leg_normal': 'Normal (< 60%)',
                            'quota_leg_warn': 'Atenção (60%–79%)',
                            'quota_leg_crit': 'Crítico (>= 80%)',
                            'quota_leg_threshold': 'Limiar de alerta (80%)'},
           'section14': {'s14_title': 'Findings priorizados',
                         'sub_ml_title': '14.1 Visão estatística e Machine Learning local',
                         'sub_ml_intro': 'Os sinais abaixo combinam agrupamento não supervisionado e '
                                         'comparação estatística contra percentis da frota para apoiar '
                                         'investigações de right-sizing e padronização. Diferentemente das '
                                         'regras determinísticas (`RES-*`), sinais `ML-*` indicam '
                                         'atipicidade estatística e devem ser validados com métricas reais '
                                         'de runtime.',
                         'sub_findings_title': '14.2 Detalhamento dos findings priorizados',
                         'ml_svg_title': 'Insights Estatísticos e Machine Learning',
                         'ml_svg_subtitle': 'Agrupamento de perfis de recursos e posicionamento frente aos '
                                            'percentis históricos da frota',
                         'kmeans_title': 'K-Means — Agrupamento por Perfil de Recursos',
                         'kmeans_leg_group': 'Grupo {n} (perfil compartilhado)',
                         'kmeans_leg_singleton': 'Perfil isolado (1 workload)',
                         'kmeans_leg_outside': 'Workloads fora dos clusters',
                         'kmeans_features_note': 'Variáveis avaliadas: CPU request/limit, memória '
                                                 'request/limit, contagem de réplicas e cobertura de probes.',
                         'fleet_title': 'Percentis da Frota — Posição vs. P10 / P50 / P90',
                         'fleet_leg_band': 'Faixa típica da frota (P10–P90)',
                         'fleet_leg_median': 'Mediana da frota (P50)',
                         'fleet_leg_outlier': 'Valor do workload (fora da faixa)',
                         'fleet_leg_deviation': 'Amplitude do desvio'},
           'figures': {'fig_findings_pareto': {'alt': 'Distribuição de findings por categoria e severidade',
                                               'caption': 'As barras horizontais empilham o volume de '
                                                          'achados por domínio técnico, diferenciando '
                                                          'severidade Crítica (vermelho), Alta (laranja), '
                                                          'Média (âmbar) e Informativa/ML (azul/cinza). '
                                                          'Categorias no topo concentram o maior esforço de '
                                                          'remediação do namespace.'},
                       'fig_workload_scorecard': {'alt': 'Matriz de maturidade operacional dos workloads',
                                                  'caption': 'Cada linha avalia um workload nos controles '
                                                             'essenciais de operabilidade e segurança '
                                                             '(requests/limits, probes, réplicas, PDB, '
                                                             'contexto de segurança e rede). Células verdes '
                                                             'indicam conformidade declarada, âmbar alerta '
                                                             'configuração parcial, laranja/vermelho aponta '
                                                             'lacuna de risco e cinza indica critério não '
                                                             'aplicável.'},
                       'fig_capacity': {'alt': 'Requests do namespace versus capacidade alocável do pool',
                                        'caption': 'As barras normalizadas (0% a 100%) mostram a fração da '
                                                   'capacidade alocável total dos worker nodes reservada '
                                                   'pelos requests agregados de CPU (azul) e memória '
                                                   '(verde-azulado) deste namespace sobre o trilho cinza de '
                                                   'capacidade total do pool.'},
                       'fig_qos': {'alt': 'Distribuição de classes de QoS dos workloads',
                                   'caption': 'Proporção dos workloads entre as três classes de Quality of '
                                              'Service do Kubernetes: Guaranteed (verde, requests iguais aos '
                                              'limits), Burstable (âmbar, reserva parcial com margem de '
                                              'burst) e BestEffort (laranja, sem reserva garantida e maior '
                                              'prioridade de despejo sob pressão de memória).'},
                       'fig_workload_sizing': {'alt': 'Dimensionamento de CPU e memória por workload',
                                               'caption': 'À esquerda, alocação de CPU em millicores; à '
                                                          'direita, alocação de memória em MiB para cada '
                                                          'workload alinhado na mesma linha. A barra escura '
                                                          'representa o Request reservado no scheduler, a '
                                                          'barra clara estendida representa o Limit máximo '
                                                          'permitido, e o selo âmbar identifica workloads '
                                                          'BestEffort sem recursos declarados.'},
                       'fig_quota_saturation': {'alt': 'Saturação da ResourceQuota do namespace',
                                                'caption': 'Percentual utilizado frente ao limite máximo '
                                                           '(hard) de cada recurso controlado por '
                                                           'ResourceQuota. Barras azuis indicam uso saudável '
                                                           '(< 60%), âmbar sinaliza faixa de atenção '
                                                           '(60%–79%), vermelho indica saturação crítica (>= '
                                                           '80%) e a linha tracejada vertical marca o limiar '
                                                           'preventivo de 80%.'},
                       'fig_network_exposure': {'alt': 'Superfície de exposição e isolamento de rede',
                                                'caption': 'Mapeamento da exposição externa e interna dos '
                                                           'serviços do namespace, relacionando '
                                                           'Routes/Ingresses, Services, portas expostas e '
                                                           'cobertura de NetworkPolicies. Destaca caminhos '
                                                           'com tráfego aberto ou sem política restritiva de '
                                                           'ingresso/egresso declarada.'},
                       'fig_certificate_dashboard': {'alt': 'Postura de segurança de certificados digitais e '
                                                            'prontidão quântica',
                                                     'caption': 'Painel consolidado de saúde criptográfica '
                                                                'dos certificados X.509 coletados (excluindo '
                                                                'CAs internas de plataforma), detalhando '
                                                                'validade temporal, tamanho de '
                                                                'chave/algoritmo e classificação de '
                                                                'resistência pós-quântica (resistente, '
                                                                'híbrido, vulnerável a ataques quânticos ou '
                                                                'legado).'},
                       'fig_event_chain': {'alt': 'Cadeia causal e frequência de eventos do namespace',
                                           'caption': 'Agrupamento dos eventos de aviso e erro registrados '
                                                      'no namespace por razão Kubernetes e volume de '
                                                      'ocorrências, conectando sintomas recorrentes (como '
                                                      'falhas de métricas, probes ou resolução DNS) aos '
                                                      'objetos afetados.'},
                       'fig_arch': {'alt': 'Arquitetura reversa declarada do namespace',
                                    'caption': 'Topologia reconstruída a partir dos vínculos estáticos '
                                               'declarados nos manifests (não representa tráfego medido em '
                                               'runtime). Setas sólidas indicam o fluxo de rede (Cliente '
                                               'Externo → Route/Ingress → Service → Workload) e linhas '
                                               'tracejadas indicam dependências de configuração e segredos '
                                               '(ConfigMaps, Secrets e PVCs).'},
                       'fig_proposed_ns': {'alt': 'Arquitetura proposta para redistribuição do namespace',
                                           'caption': 'Simulação de isolamento arquitetural agrupando apenas '
                                                      'os workloads que compartilham comunicação direta ou '
                                                      'dependências dedicadas, reduzindo o acoplamento de '
                                                      'RBAC, quotas e NetworkPolicies em relação ao '
                                                      'namespace original.'},
                       'fig_ml_insights': {'alt': 'Insights estatísticos e Machine Learning local',
                                           'caption': 'No painel superior (K-Means), workloads de mesma cor '
                                                      'compartilham perfil semelhante de dimensionamento, '
                                                      'enquanto itens isolados indicam configuração única no '
                                                      'namespace. No painel inferior (Percentis da Frota), a '
                                                      'faixa azul clara representa o intervalo típico '
                                                      'P10–P90, o traço azul escuro marca a mediana (P50) e '
                                                      'o marcador laranja destaca desvios estatísticos para '
                                                      'revisão de right-sizing.'},
                       'fig_ml_insights_local_only': {
                           'alt': 'Insights de Machine Learning local sem percentis da frota',
                           'caption': 'O painel K-Means agrupa workloads com perfis de dimensionamento '
                                      'semelhantes; itens isolados indicam configurações únicas no namespace.',
                       }}},
 'en-US': {'common': {'caption_prefix': 'Caption',
                      'not_applicable_no_workloads': '_Visualization omitted: no compute workloads were '
                                                     'identified in this namespace._',
                      'not_applicable_no_quota': '_No ResourceQuota is declared in this namespace; the quota '
                                                 'saturation chart is not applicable._'},
           'severity_legend': {'critical': 'Critical', 'high': 'High', 'medium': 'Medium',
                               'low': 'Low', 'info': 'Info'},
           'event_chain_svg': {
               'subtitle': 'CAUSAL DIAGNOSTIC FLOW — NAMESPACE EVENTS AND SIGNALS',
               'critical_badge': 'CRITICAL', 'warning_badge': 'WARNING', 'info_badge': 'INFO',
           },
           'section5_svg': {'sizing_title': 'CPU and Memory Sizing by Workload',
                            'sizing_subtitle': 'Comparison between requested resources (Request) and maximum '
                                               'limits (Limit) declared in manifests',
                            'cpu_panel_title': 'CPU (millicores)',
                            'mem_panel_title': 'Memory (MiB)',
                            'legend_request': 'Request (guaranteed)',
                            'legend_limit': 'Limit (ceiling)',
                            'no_req_lim_badge': 'No req/lim (BestEffort)',
                            'quota_title': 'Namespace ResourceQuota Saturation',
                            'quota_subtitle': 'Allocated consumption relative to the hard limit defined in '
                                              'the quota',
                            'quota_leg_normal': 'Normal (< 60%)',
                            'quota_leg_warn': 'Warning (60%–79%)',
                            'quota_leg_crit': 'Critical (>= 80%)',
                            'quota_leg_threshold': 'Alert threshold (80%)'},
           'section14': {'s14_title': 'Statistical Insights and Prioritized Findings',
                         'sub_ml_title': '14.1 Statistical Overview and Local Machine Learning',
                         'sub_ml_intro': 'The signals below combine unsupervised clustering and statistical '
                                         'comparison against fleet percentiles to support right-sizing and '
                                         'standardization reviews. Unlike deterministic rules (`RES-*`), '
                                         '`ML-*` signals indicate statistical outliers and should be '
                                         'validated against live runtime metrics.',
                         'sub_findings_title': '14.2 Prioritized Findings Breakdown',
                         'ml_svg_title': 'Statistical and Machine Learning Insights',
                         'ml_svg_subtitle': 'Resource profile clustering and workload positioning against '
                                            'historical fleet percentiles',
                         'kmeans_title': 'K-Means — Resource Profile Clustering',
                         'kmeans_leg_group': 'Cluster {n} (shared profile)',
                         'kmeans_leg_singleton': 'Isolated profile (1 workload)',
                         'kmeans_leg_outside': 'Workloads outside clusters',
                         'kmeans_features_note': 'Evaluated features: CPU request/limit, memory '
                                                 'request/limit, replica count, and probe coverage.',
                         'fleet_title': 'Fleet Percentiles — Position vs. P10 / P50 / P90',
                         'fleet_leg_band': 'Typical fleet range (P10–P90)',
                         'fleet_leg_median': 'Fleet median (P50)',
                         'fleet_leg_outlier': 'Workload value (out of range)',
                         'fleet_leg_deviation': 'Deviation magnitude'},
           'figures': {'fig_findings_pareto': {'alt': 'Findings distribution by category and severity',
                                               'caption': 'Horizontal bars stack finding counts across '
                                                          'technical domains, distinguishing Critical (red), '
                                                          'High (orange), Medium (amber), and '
                                                          'Informational/ML (blue/gray) severities. '
                                                          'Top-ranked categories concentrate the highest '
                                                          'remediation effort in the namespace.'},
                       'fig_workload_scorecard': {'alt': 'Workload operational maturity matrix',
                                                  'caption': 'Each row scores a workload across core '
                                                             'operability and security controls '
                                                             '(requests/limits, probes, replicas, PDB, '
                                                             'security context, and network isolation). '
                                                             'Green cells indicate declared compliance, '
                                                             'amber denotes partial configuration, '
                                                             'orange/red highlights risk gaps, and gray '
                                                             'marks non-applicable checks.'},
                       'fig_capacity': {'alt': 'Namespace requests versus allocatable pool capacity',
                                        'caption': 'Normalized bars (0% to 100%) show the share of total '
                                                   'allocatable worker node capacity reserved by aggregate '
                                                   'namespace CPU (blue) and memory (teal) requests over the '
                                                   'gray full-pool capacity track.'},
                       'fig_qos': {'alt': 'Workload QoS class distribution',
                                   'caption': 'Proportion of workloads across the three Kubernetes Quality '
                                              'of Service classes: Guaranteed (green, requests equal '
                                              'limits), Burstable (amber, partial reservation with burst '
                                              'headroom), and BestEffort (orange, no guaranteed reservation '
                                              'and highest eviction priority under memory pressure).'},
                       'fig_workload_sizing': {'alt': 'CPU and memory sizing by workload',
                                               'caption': 'Left panel shows CPU allocation in millicores; '
                                                          'right panel shows memory allocation in MiB '
                                                          'aligned row by row per workload. Dark bars '
                                                          'represent scheduler-reserved Requests, light '
                                                          'extended bars represent maximum Limits, and amber '
                                                          'badges mark BestEffort workloads without declared '
                                                          'resources.'},
                       'fig_quota_saturation': {'alt': 'Namespace ResourceQuota saturation',
                                                'caption': 'Percentage consumed against the hard limit for '
                                                           'each quota-governed resource. Blue bars indicate '
                                                           'healthy usage (< 60%), amber indicates warning '
                                                           'range (60%–79%), red flags critical saturation '
                                                           '(>= 80%), and the vertical dashed line marks the '
                                                           '80% preventive threshold.'},
                       'fig_network_exposure': {'alt': 'Network exposure surface and isolation posture',
                                                'caption': 'Summary of external and internal service '
                                                           'exposure across Routes/Ingresses, Services, '
                                                           'exposed ports, and NetworkPolicy coverage, '
                                                           'highlighting open traffic paths or workloads '
                                                           'lacking explicit ingress/egress isolation '
                                                           'policies.'},
                       'fig_certificate_dashboard': {'alt': 'Digital certificate security posture and '
                                                            'quantum readiness',
                                                     'caption': 'Consolidated cryptographic health view of '
                                                                'collected X.509 certificates (excluding '
                                                                'platform root/service CAs), detailing '
                                                                'expiration status, key algorithm/strength, '
                                                                'and post-quantum readiness classification '
                                                                '(quantum-resistant, hybrid, '
                                                                'quantum-vulnerable, or legacy).'},
                       'fig_event_chain': {'alt': 'Namespace event frequency and causal chain',
                                           'caption': 'Grouping of warning and error events recorded in the '
                                                      'namespace by Kubernetes reason and occurrence count, '
                                                      'linking recurring operational symptoms (such as '
                                                      'metric collection, probe, or DNS failures) to '
                                                      'affected resources.'},
                       'fig_arch': {'alt': 'Declared reverse architecture of the namespace',
                                    'caption': 'Topology reconstructed from static relationships declared in '
                                               'manifests (does not represent observed runtime traffic). '
                                               'Solid arrows show network routing (External Client → '
                                               'Route/Ingress → Service → Workload) and dashed lines '
                                               'indicate configuration, secret, and storage bindings '
                                               '(ConfigMaps, Secrets, and PVCs).'},
                       'fig_proposed_ns': {'alt': 'Proposed target architecture for namespace redistribution',
                                           'caption': 'Architectural isolation simulation grouping together '
                                                      'only workloads that share direct communication or '
                                                      'dedicated dependencies, reducing RBAC, quota, and '
                                                      'NetworkPolicy blast radius compared to the original '
                                                      'namespace.'},
                       'fig_ml_insights': {'alt': 'Statistical and local Machine Learning insights',
                                           'caption': 'In the upper panel (K-Means), same-colored chips '
                                                      'group workloads with similar sizing profiles, while '
                                                      'singletons denote unique configurations in the '
                                                      'namespace. In the lower panel (Fleet Percentiles), '
                                                      'the light-blue band spans the typical P10–P90 range, '
                                                      'the dark-blue tick marks the median (P50), and the '
                                                      'orange marker highlights statistical outliers for '
                                                      'right-sizing review.'},
                       'fig_ml_insights_local_only': {
                           'alt': 'Local Machine Learning insights without fleet percentiles',
                           'caption': 'The K-Means panel groups workloads with similar sizing profiles; '
                                      'singletons indicate unique configurations in the namespace.',
                       }}},
 'es-ES': {'common': {'caption_prefix': 'Leyenda',
                      'not_applicable_no_workloads': '_Visualización omitida: no se identificaron workloads '
                                                     'computacionales en este namespace._',
                      'not_applicable_no_quota': '_No hay ResourceQuota declarada en el namespace; el '
                                                 'gráfico de saturación por cuota no aplica._'},
           'severity_legend': {'critical': 'Crítico', 'high': 'Alto', 'medium': 'Medio',
                               'low': 'Bajo', 'info': 'Informativo'},
           'event_chain_svg': {
               'subtitle': 'FLUJO CAUSAL DE DIAGNÓSTICO — EVENTOS Y SEÑALES DEL NAMESPACE',
               'critical_badge': 'CRÍTICO', 'warning_badge': 'ADVERTENCIA', 'info_badge': 'INFO',
           },
           'section5_svg': {'sizing_title': 'Dimensionamiento de CPU y Memoria por Workload',
                            'sizing_subtitle': 'Comparación entre recursos solicitados (Request) y límites '
                                               'máximos (Limit) declarados en los manifiestos',
                            'cpu_panel_title': 'CPU (millicores)',
                            'mem_panel_title': 'Memoria (MiB)',
                            'legend_request': 'Request (garantizado)',
                            'legend_limit': 'Limit (tope)',
                            'no_req_lim_badge': 'Sin req/lim (BestEffort)',
                            'quota_title': 'Saturación de ResourceQuota del Namespace',
                            'quota_subtitle': 'Consumo asignado respecto al límite estricto (hard limit) '
                                              'definido en la cuota',
                            'quota_leg_normal': 'Normal (< 60%)',
                            'quota_leg_warn': 'Atención (60%–79%)',
                            'quota_leg_crit': 'Crítico (>= 80%)',
                            'quota_leg_threshold': 'Umbral de alerta (80%)'},
           'section14': {'s14_title': 'Insights estadísticos y hallazgos priorizados',
                         'sub_ml_title': '14.1 Visión estadística y Machine Learning local',
                         'sub_ml_intro': 'Las señales siguientes combinan agrupamiento no supervisado y '
                                         'comparación estadística frente a percentiles de la flota para '
                                         'apoyar revisiones de right-sizing y estandarización. A diferencia '
                                         'de las reglas deterministas (`RES-*`), las señales `ML-*` indican '
                                         'atipicidad estadística y deben validarse con métricas reales en '
                                         'ejecución.',
                         'sub_findings_title': '14.2 Detalle de hallazgos priorizados',
                         'ml_svg_title': 'Insights Estadísticos y Machine Learning',
                         'ml_svg_subtitle': 'Agrupamiento de perfiles de recursos y posición frente a los '
                                            'percentiles históricos de la flota',
                         'kmeans_title': 'K-Means — Agrupamiento por Perfil de Recursos',
                         'kmeans_leg_group': 'Grupo {n} (perfil compartido)',
                         'kmeans_leg_singleton': 'Perfil aislado (1 workload)',
                         'kmeans_leg_outside': 'Workloads fuera de los clústeres',
                         'kmeans_features_note': 'Variables evaluadas: CPU request/limit, memoria '
                                                 'request/limit, número de réplicas y cobertura de probes.',
                         'fleet_title': 'Percentiles de la Flota — Posición vs. P10 / P50 / P90',
                         'fleet_leg_band': 'Rango típico de la flota (P10–P90)',
                         'fleet_leg_median': 'Mediana de la flota (P50)',
                         'fleet_leg_outlier': 'Valor del workload (fuera de rango)',
                         'fleet_leg_deviation': 'Magnitud de la desviación'},
           'figures': {'fig_findings_pareto': {'alt': 'Distribución de hallazgos por categoría y severidad',
                                               'caption': 'Las barras horizontales apilan el volumen de '
                                                          'hallazgos por dominio técnico, diferenciando '
                                                          'severidad Crítica (rojo), Alta (naranja), Media '
                                                          '(ámbar) e Informativa/ML (azul/gris). Las '
                                                          'categorías superiores concentran la mayor '
                                                          'prioridad de remediación en el namespace.'},
                       'fig_workload_scorecard': {'alt': 'Matriz de madurez operativa de los workloads',
                                                  'caption': 'Cada fila evalúa un workload frente a '
                                                             'controles esenciales de operabilidad y '
                                                             'seguridad (requests/limits, probes, réplicas, '
                                                             'PDB, contexto de seguridad y aislamiento de '
                                                             'red). Las celdas verdes indican cumplimiento '
                                                             'declarado, ámbar señala configuración parcial, '
                                                             'naranja/rojo destaca brechas de riesgo y gris '
                                                             'indica criterio no aplicable.'},
                       'fig_capacity': {'alt': 'Requests del namespace frente a la capacidad asignable del '
                                               'pool',
                                        'caption': 'Las barras normalizadas (0% a 100%) muestran la '
                                                   'proporción de la capacidad asignable total de los worker '
                                                   'nodes reservada por los requests agregados de CPU (azul) '
                                                   'y memoria (verde azulado) del namespace sobre el carril '
                                                   'gris del pool total.'},
                       'fig_qos': {'alt': 'Distribución de clases de QoS de los workloads',
                                   'caption': 'Proporción de workloads entre las tres clases de Quality of '
                                              'Service de Kubernetes: Guaranteed (verde, requests iguales a '
                                              'limits), Burstable (ámbar, reserva parcial con margen de '
                                              'ráfaga) y BestEffort (naranja, sin reserva garantizada y '
                                              'mayor prioridad de desalojo bajo presión de memoria).'},
                       'fig_workload_sizing': {'alt': 'Dimensionamiento de CPU y memoria por workload',
                                               'caption': 'A la izquierda se muestra la asignación de CPU en '
                                                          'millicores y a la derecha la memoria en MiB '
                                                          'alineada fila por fila por workload. La barra '
                                                          'oscura representa el Request reservado en el '
                                                          'scheduler, la barra clara extendida indica el '
                                                          'Limit máximo permitido y la etiqueta ámbar '
                                                          'identifica workloads BestEffort sin recursos '
                                                          'declarados.'},
                       'fig_quota_saturation': {'alt': 'Saturación de ResourceQuota del namespace',
                                                'caption': 'Porcentaje consumido frente al límite máximo '
                                                           '(hard) de cada recurso regulado por '
                                                           'ResourceQuota. Las barras azules indican uso '
                                                           'saludable (< 60%), ámbar advierte zona de '
                                                           'atención (60%–79%), rojo señala saturación '
                                                           'crítica (>= 80%) y la línea vertical discontinua '
                                                           'marca el umbral preventivo del 80%.'},
                       'fig_network_exposure': {'alt': 'Superficie de exposición y aislamiento de red',
                                                'caption': 'Mapa de exposición externa e interna de los '
                                                           'servicios del namespace, relacionando '
                                                           'Routes/Ingresses, Services, puertos expuestos y '
                                                           'cobertura de NetworkPolicies. Destaca rutas '
                                                           'abiertas o workloads sin políticas explícitas de '
                                                           'aislamiento de entrada/salida.'},
                       'fig_certificate_dashboard': {'alt': 'Postura de seguridad de certificados digitales '
                                                            'y preparación cuántica',
                                                     'caption': 'Panel consolidado de salud criptográfica de '
                                                                'los certificados X.509 recolectados '
                                                                '(excluyendo CAs internas de plataforma), '
                                                                'detallando vigencia temporal, '
                                                                'algoritmo/tamaño de clave y clasificación '
                                                                'de resistencia poscuántica (resistente, '
                                                                'híbrido, vulnerable a ataques cuánticos o '
                                                                'heredado).'},
                       'fig_event_chain': {'alt': 'Frecuencia y cadena causal de eventos del namespace',
                                           'caption': 'Agrupación de eventos de advertencia y error '
                                                      'registrados en el namespace por razón de Kubernetes y '
                                                      'volumen de ocurrencias, vinculando síntomas '
                                                      'operativos recurrentes (como fallos de métricas, '
                                                      'probes o DNS) con los objetos afectados.'},
                       'fig_arch': {'alt': 'Arquitectura inversa declarada del namespace',
                                    'caption': 'Topología reconstruida a partir de los vínculos estáticos '
                                               'declarados en los manifiestos (no representa tráfico medido '
                                               'en ejecución). Las flechas continuas muestran el flujo de '
                                               'red (Cliente Externo → Route/Ingress → Service → Workload) y '
                                               'las líneas discontinuas indican dependencias de '
                                               'configuración, secretos y almacenamiento (ConfigMaps, '
                                               'Secrets y PVCs).'},
                       'fig_proposed_ns': {'alt': 'Arquitectura propuesta para redistribución del namespace',
                                           'caption': 'Simulación de aislamiento arquitectónico que agrupa '
                                                      'únicamente los workloads con comunicación directa o '
                                                      'dependencias dedicadas compartidas, reduciendo el '
                                                      'acoplamiento de RBAC, cuotas y NetworkPolicies '
                                                      'respecto al namespace original.'},
                       'fig_ml_insights': {'alt': 'Insights estadísticos y Machine Learning local',
                                           'caption': 'En el panel superior (K-Means), los elementos del '
                                                      'mismo color agrupan workloads con perfil de '
                                                      'dimensionamiento similar, mientras que los elementos '
                                                      'aislados señalan configuraciones únicas en el '
                                                      'namespace. En el panel inferior (Percentiles de la '
                                                      'Flota), la franja azul clara representa el rango '
                                                      'típico P10–P90, la marca azul oscura indica la '
                                                      'mediana (P50) y el marcador naranja destaca valores '
                                                      'atípicos para revisión de right-sizing.'},
                       'fig_ml_insights_local_only': {
                           'alt': 'Insights de Machine Learning local sin percentiles de la flota',
                           'caption': 'El panel K-Means agrupa workloads con perfiles de dimensionamiento '
                                      'similares; los elementos aislados indican configuraciones únicas '
                                      'en el namespace.',
                       }}},
 'it-IT': {'common': {'caption_prefix': 'Didascalia',
                      'not_applicable_no_workloads': '_Visualizzazione omessa: nessun workload '
                                                     'computazionale è stato identificato in questo '
                                                     'namespace._',
                      'not_applicable_no_quota': '_Nessuna ResourceQuota dichiarata nel namespace; il '
                                                 'grafico di saturazione della quota non è applicabile._'},
           'severity_legend': {'critical': 'Critico', 'high': 'Alto', 'medium': 'Medio',
                               'low': 'Basso', 'info': 'Informativo'},
           'event_chain_svg': {
               'subtitle': 'FLUSSO CAUSALE DIAGNOSTICO — EVENTI E SEGNALI DEL NAMESPACE',
               'critical_badge': 'CRITICO', 'warning_badge': 'AVVISO', 'info_badge': 'INFO',
           },
           'section5_svg': {'sizing_title': 'Dimensionamento di CPU e Memoria per Workload',
                            'sizing_subtitle': 'Confronto tra risorse richieste (Request) e limiti massimi '
                                               '(Limit) dichiarati nei manifest',
                            'cpu_panel_title': 'CPU (millicore)',
                            'mem_panel_title': 'Memoria (MiB)',
                            'legend_request': 'Request (garantito)',
                            'legend_limit': 'Limit (tetto)',
                            'no_req_lim_badge': 'Senza req/lim (BestEffort)',
                            'quota_title': 'Saturazione della ResourceQuota del Namespace',
                            'quota_subtitle': 'Consumo allocato rispetto al limite massimo (hard limit) '
                                              'definito nella quota',
                            'quota_leg_normal': 'Normale (< 60%)',
                            'quota_leg_warn': 'Attenzione (60%–79%)',
                            'quota_leg_crit': 'Critico (>= 80%)',
                            'quota_leg_threshold': 'Soglia di allerta (80%)'},
           'section14': {'s14_title': 'Insight statistici e rilievi prioritizzati',
                         'sub_ml_title': '14.1 Panoramica statistica e Machine Learning locale',
                         'sub_ml_intro': 'I segnali seguenti combinano clustering non supervisionato e '
                                         'confronto statistico rispetto ai percentili della flotta per '
                                         'supportare analisi di right-sizing e standardizzazione. A '
                                         'differenza delle regole deterministiche (`RES-*`), i segnali '
                                         '`ML-*` indicano anomalie statistiche e vanno validati con le '
                                         'metriche reali a runtime.',
                         'sub_findings_title': '14.2 Dettaglio dei rilievi prioritizzati',
                         'ml_svg_title': 'Insight Statistici e Machine Learning',
                         'ml_svg_subtitle': 'Clustering dei profili di risorse e posizionamento rispetto ai '
                                            'percentili storici della flotta',
                         'kmeans_title': 'K-Means — Raggruppamento per Profilo di Risorse',
                         'kmeans_leg_group': 'Gruppo {n} (profilo condiviso)',
                         'kmeans_leg_singleton': 'Profilo isolato (1 workload)',
                         'kmeans_leg_outside': 'Workload fuori dai cluster',
                         'kmeans_features_note': 'Variabili valutate: CPU request/limit, memoria '
                                                 'request/limit, numero di repliche e copertura delle probe.',
                         'fleet_title': 'Percentili della Flotta — Posizione vs. P10 / P50 / P90',
                         'fleet_leg_band': 'Intervallo tipico della flotta (P10–P90)',
                         'fleet_leg_median': 'Mediana della flotta (P50)',
                         'fleet_leg_outlier': 'Valore del workload (fuori intervallo)',
                         'fleet_leg_deviation': 'Ampiezza dello scostamento'},
           'figures': {'fig_findings_pareto': {'alt': 'Distribuzione dei rilievi per categoria e severità',
                                               'caption': 'Le barre orizzontali impilano il numero di '
                                                          'rilievi per dominio tecnico, distinguendo '
                                                          'severità Critica (rosso), Alta (arancione), Media '
                                                          '(ambra) e Informativa/ML (blu/grigio). Le '
                                                          'categorie in alto concentrano la priorità '
                                                          'maggiore di mitigazione nel namespace.'},
                       'fig_workload_scorecard': {'alt': 'Matrice di maturità operativa dei workload',
                                                  'caption': 'Ogni riga valuta un workload rispetto ai '
                                                             'controlli essenziali di operabilità e '
                                                             'sicurezza (request/limit, probe, repliche, '
                                                             'PDB, contesto di sicurezza e isolamento di '
                                                             'rete). Le celle verdi indicano conformità '
                                                             'dichiarata, ambra segnala configurazione '
                                                             'parziale, arancione/rosso evidenzia lacune di '
                                                             'rischio e grigio indica criterio non '
                                                             'applicabile.'},
                       'fig_capacity': {'alt': 'Request del namespace rispetto alla capacità allocabile del '
                                               'pool',
                                        'caption': 'Le barre normalizzate (da 0% a 100%) mostrano la quota '
                                                   'della capacità allocabile totale dei worker node '
                                                   'riservata dalle request aggregate di CPU (blu) e memoria '
                                                   '(ottanio) del namespace rispetto alla barra grigia '
                                                   "dell'intero pool."},
                       'fig_qos': {'alt': 'Distribuzione delle classi QoS dei workload',
                                   'caption': 'Ripartizione dei workload tra le tre classi Quality of '
                                              'Service di Kubernetes: Guaranteed (verde, request uguali ai '
                                              'limit), Burstable (ambra, prenotazione parziale con margine '
                                              'di burst) e BestEffort (arancione, nessuna risorsa garantita '
                                              'e massima priorità di eviction in caso di pressione sulla '
                                              'memoria).'},
                       'fig_workload_sizing': {'alt': 'Dimensionamento di CPU e memoria per workload',
                                               'caption': "A sinistra è mostrata l'allocazione di CPU in "
                                                          'millicore e a destra la memoria in MiB, allineate '
                                                          'riga per riga per ciascun workload. La barra '
                                                          'scura rappresenta la Request riservata dallo '
                                                          'scheduler, la barra chiara estesa indica il Limit '
                                                          'massimo consentito e il badge ambra identifica i '
                                                          'workload BestEffort privi di risorse dichiarate.'},
                       'fig_quota_saturation': {'alt': 'Saturazione della ResourceQuota del namespace',
                                                'caption': 'Percentuale utilizzata rispetto al limite '
                                                           'massimo (hard) per ciascuna risorsa regolata da '
                                                           'ResourceQuota. Le barre blu indicano utilizzo '
                                                           'regolare (< 60%), ambra segnala fascia di '
                                                           'attenzione (60%–79%), rosso evidenzia '
                                                           'saturazione critica (>= 80%) e la linea '
                                                           'verticale tratteggiata segna la soglia '
                                                           "preventiva dell'80%."},
                       'fig_network_exposure': {'alt': 'Superficie di esposizione e isolamento di rete',
                                                'caption': "Mappa dell'esposizione esterna e interna dei "
                                                           'servizi del namespace attraverso Route/Ingress, '
                                                           'Service, porte esposte e copertura delle '
                                                           'NetworkPolicy, evidenziando percorsi aperti o '
                                                           'workload privi di politiche esplicite di '
                                                           'isolamento in ingresso/uscita.'},
                       'fig_certificate_dashboard': {'alt': 'Postura di sicurezza dei certificati digitali e '
                                                            'prontezza quantistica',
                                                     'caption': 'Quadro consolidato della salute '
                                                                'crittografica dei certificati X.509 '
                                                                'acquisiti (escluse le CA interne di '
                                                                'piattaforma), con dettaglio su scadenza, '
                                                                'algoritmo/lunghezza della chiave e '
                                                                'classificazione di resistenza '
                                                                'post-quantistica (resistente, ibrido, '
                                                                'vulnerabile ad attacchi quantistici o '
                                                                'legacy).'},
                       'fig_event_chain': {'alt': 'Frequenza e catena causale degli eventi del namespace',
                                           'caption': 'Raggruppamento degli eventi di avviso ed errore '
                                                      'registrati nel namespace per causale Kubernetes e '
                                                      'numero di occorrenze, collegando sintomi operativi '
                                                      'ricorrenti (come errori di metriche, probe o '
                                                      'risoluzione DNS) alle risorse coinvolte.'},
                       'fig_arch': {'alt': 'Architettura inversa dichiarata del namespace',
                                    'caption': 'Topologia ricostruita dai legami statici dichiarati nei '
                                               'manifest (non rappresenta traffico osservato a runtime). Le '
                                               'frecce continue indicano il flusso di rete (Client Esterno → '
                                               'Route/Ingress → Service → Workload), mentre le linee '
                                               'tratteggiate indicano dipendenze da ConfigMap, Secret e '
                                               'PVC.'},
                       'fig_proposed_ns': {'alt': 'Architettura proposta per la ridistribuzione del '
                                                  'namespace',
                                           'caption': 'Simulazione di isolamento architetturale che mantiene '
                                                      'uniti solo i workload con comunicazione diretta o '
                                                      'dipendenze dedicate condivise, riducendo il perimetro '
                                                      "d'impatto su RBAC, quote e NetworkPolicy rispetto al "
                                                      'namespace originale.'},
                       'fig_ml_insights': {'alt': 'Insight statistici e Machine Learning locale',
                                           'caption': 'Nel pannello superiore (K-Means), i badge dello '
                                                      'stesso colore raggruppano workload con profilo di '
                                                      'dimensionamento simile, mentre gli elementi singoli '
                                                      'indicano configurazioni uniche nel namespace. Nel '
                                                      'pannello inferiore (Percentili della Flotta), la '
                                                      "fascia azzurra rappresenta l'intervallo tipico "
                                                      'P10–P90, il tratto blu scuro segna la mediana (P50) e '
                                                      "l'indicatore arancione evidenzia gli outlier "
                                                      "statistici per l'analisi di right-sizing."},
                       'fig_ml_insights_local_only': {
                           'alt': 'Insight di Machine Learning locale senza percentili della flotta',
                           'caption': 'Il pannello K-Means raggruppa i workload con profili di '
                                      'dimensionamento simili; gli elementi isolati indicano '
                                      'configurazioni uniche nel namespace.',
                       }}}}
