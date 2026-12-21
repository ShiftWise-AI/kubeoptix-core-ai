"""Internationalization support for Markdown assessment reports."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal

import httpx

from kubeoptix_core_ai.errors import ConfigurationError
from kubeoptix_core_ai.report.i18n_charts_and_captions import CHARTS_AND_CAPTIONS as CHARTS_AND_CAPTIONS
from kubeoptix_core_ai.report.i18n_report_messages import (
    CERTIFICATE_FINDING_MESSAGES,
    REPORT_INTRO_MESSAGES,
    REPORT_MESSAGES,
    REPORT_PATTERNS,
)

SYSTEM_SETTINGS_BASE_URL = "http://localhost:8000"
SYSTEM_SETTINGS_PATH = "/system-settings"
SUPPORTED_LOCALES = ("pt-BR", "en-US", "es-ES", "it-IT")
_BABEL_LANGUAGES = {
    "pt-BR": "brazil",
    "en-US": "american",
    "es-ES": "spanish",
    "it-IT": "italian",
}

SEMANTIC_TOKENS: dict[str, tuple[str, dict[str, str]]] = {
    "critical": ("🔴", {"en-US": "CRITICAL", "pt-BR": "CRÍTICO", "es-ES": "CRÍTICO", "it-IT": "CRITICO"}),
    "high": ("🟠", {"en-US": "HIGH", "pt-BR": "ALTO", "es-ES": "ALTO", "it-IT": "ALTO"}),
    "medium": ("🟡", {"en-US": "MEDIUM", "pt-BR": "MÉDIO", "es-ES": "MEDIO", "it-IT": "MEDIO"}),
    "low": ("🔵", {"en-US": "LOW", "pt-BR": "BAIXO", "es-ES": "BAJO", "it-IT": "BASSO"}),
    "enabled": ("🟢", {"en-US": "Enabled", "pt-BR": "Ativo", "es-ES": "Activo", "it-IT": "Attivo"}),
    "ready": ("🟢", {"en-US": "Ready", "pt-BR": "Pronto", "es-ES": "Listo", "it-IT": "Pronto"}),
    "unavailable": ("⚪", {"en-US": "Unavailable", "pt-BR": "Indisponível", "es-ES": "No disponible", "it-IT": "Non disponibile"}),
}

# Certificate messages are translated before metadata is interpolated, so names,
# issuers, SANs and algorithm identifiers remain exactly as collected.
_CERTIFICATE_MESSAGES: dict[str, tuple[str, str, str]] = {
    "Executive dashboard · Certificate classification and post-quantum readiness": ("Painel executivo · Classificação de certificados e prontidão pós-quântica", "Panel ejecutivo · Clasificación de certificados y preparación poscuántica", "Pannello esecutivo · Classificazione dei certificati e preparazione post-quantistica"),
    "Total certificates": ("Total de certificados", "Total de certificados", "Totale certificati"),
    "Post-quantum vulnerability": ("Vulnerabilidade pós-quântica", "Vulnerabilidad poscuántica", "Vulnerabilità post-quantistica"),
    "Expired certificates": ("Certificados expirados", "Certificados caducados", "Certificati scaduti"),
    "Quantum readiness": ("Prontidão quântica", "Preparación cuántica", "Preparazione quantistica"),
    "Algorithm classification": ("Classificação dos algoritmos dos certificados", "Clasificación de los algoritmos de certificados", "Classificazione degli algoritmi dei certificati"),
    "Total": ("Total", "Total", "Totale"),
    "Algorithms": ("Algoritmos", "Algoritmos", "Algoritmi"),
    "Expiration window": ("Janela de vencimento", "Plazo de vencimiento", "Finestra di scadenza"),
    "Time remaining until certificate expiration": ("Prazo restante para expiração dos certificados", "Tiempo restante hasta el vencimiento de los certificados", "Tempo rimanente alla scadenza dei certificati"),
    "Up to 30 days": ("≤ 30 dias", "≤ 30 días", "≤ 30 giorni"),
    "Over 90 days": ("> 90 dias", "> 90 días", "> 90 giorni"),
    "Unknown expiration": ("Vencimento desconhecido", "Vencimiento desconocido", "Scadenza sconosciuta"),
    "Digital Certificate Security": ("Segurança de certificados digitais", "Seguridad de certificados digitales", "Sicurezza dei certificati digitali"),
    "Certificate assessment overview": ("Visão geral da avaliação de certificados", "Resumen de la evaluación de certificados", "Panoramica della valutazione dei certificati"),
    "Quantum vulnerable": ("Vulneráveis a ataques quânticos", "Vulnerables a ataques cuánticos", "Vulnerabili agli attacchi quantistici"),
    "Quantum readiness distribution": ("Distribuição da prontidão quântica", "Distribución de preparación cuántica", "Distribuzione della preparazione quantistica"),
    "Quantum safe": ("Resistente a ataques quânticos", "Resistente a ataques cuánticos", "Resistente agli attacchi quantistici"),
    "Quantum-Safe": ("Resistente a ataques quânticos", "Resistente a ataques cuánticos", "Resistente agli attacchi quantistici"),
    "Quantum-Vulnerable": ("Vulnerável a ataques quânticos", "Vulnerable a ataques cuánticos", "Vulnerabile agli attacchi quantistici"),
    "Hybrid": ("Híbrido", "Híbrido", "Ibrido"),
    "Legacy": ("Legado", "Heredado", "Obsoleto"),
    "Certificate expiration": ("Vencimento de certificados", "Vencimiento de certificados", "Scadenza dei certificati"),
    "0–7 days": ("0–7 dias", "0–7 días", "0–7 giorni"),
    "8–30 days": ("8–30 dias", "8–30 días", "8–30 giorni"),
    "31–60 days": ("31–60 dias", "31–60 días", "31–60 giorni"),
    "61–90 days": ("61–90 dias", "61–90 días", "61–90 giorni"),
    "More than 90 days": ("Mais de 90 dias", "Más de 90 días", "Oltre 90 giorni"),
    "Namespace risk": ("Risco por namespace", "Riesgo por namespace", "Rischio per namespace"),
    "Risk is the highest certificate risk in this namespace.": ("Risco: maior risco dos certificados no namespace.", "Riesgo: el mayor riesgo de los certificados del namespace.", "Rischio: il rischio più alto dei certificati nel namespace."),
    "Deployment location": ("Onde está implantado", "Dónde está desplegado", "Dove è distribuito"),
    "Quantum status": ("Classificação quântica", "Clasificación cuántica", "Classificazione quantistica"),
    "Assessment limitations": ("Limitações da avaliação", "Limitaciones de la evaluación", "Limiti della valutazione"),
    "Certificate records are counted per resource; the same certificate may appear more than once.": (
        "Os registros são contados por recurso; um mesmo certificado pode aparecer mais de uma vez.",
        "Los registros se cuentan por recurso; un certificado puede aparecer más de una vez.",
        "I record sono conteggiati per risorsa; uno stesso certificato può comparire più volte.",
    ),
    "Certificate classifications do not establish end-to-end quantum readiness, TLS compatibility or trust; independent validation is required.": (
        "A classificação dos certificados não comprova prontidão quântica fim a fim, compatibilidade TLS ou confiança; é necessária validação independente.",
        "La clasificación de certificados no demuestra preparación cuántica integral, compatibilidad TLS ni confianza; se requiere validación independiente.",
        "La classificazione dei certificati non dimostra la preparazione quantistica end-to-end, la compatibilità TLS o la fiducia; è necessaria una verifica indipendente.",
    ),
    "Collection status": ("Estado da coleta de certificados", "Estado de recopilación de certificados", "Stato della raccolta dei certificati"),
    "Collected": ("Coletados", "Recopilados", "Raccolti"),
    "Not collected": ("Não coletados", "No recopilados", "Non raccolti"),
    "Quantum evidence unavailable or ambiguous": (
        "Evidência quântica indisponível ou ambígua",
        "Evidencia cuántica no disponible o ambigua",
        "Evidenza quantistica non disponibile o ambigua",
    ),
    "Digital Certificate Security & Quantum Readiness": (
        "Segurança de certificados digitais e prontidão quântica",
        "Seguridad de certificados digitales y preparación cuántica",
        "Sicurezza dei certificati digitali e preparazione quantistica",
    ),
    "Executive Summary": ("Sumário executivo", "Resumen ejecutivo", "Riepilogo esecutivo"),
    "Certificate Inventory": ("Inventário de certificados", "Inventario de certificados", "Inventario dei certificati"),
    "Certificate Lifecycle Analysis": ("Análise do ciclo de vida dos certificados", "Análisis del ciclo de vida de los certificados", "Analisi del ciclo di vita dei certificati"),
    "Legacy Cryptography Detection": ("Detecção de criptografia legada", "Detección de criptografía heredada", "Rilevamento della crittografia obsoleta"),
    "Quantum Vulnerability Assessment": ("Avaliação de vulnerabilidade quântica", "Evaluación de vulnerabilidad cuántica", "Valutazione della vulnerabilità quantistica"),
    "Quantum Readiness Assessment": ("Avaliação de prontidão quântica", "Evaluación de preparación cuántica", "Valutazione della preparazione quantistica"),
    "Risk Distribution by Namespace": ("Distribuição de risco por namespace", "Distribución de riesgos por namespace", "Distribuzione del rischio per namespace"),
    "Critical Findings": ("Achados críticos", "Hallazgos críticos", "Risultati critici"),
    "Recommended Actions": ("Ações recomendadas", "Acciones recomendadas", "Azioni consigliate"),
    "Migration Roadmap": ("Roteiro de migração", "Hoja de ruta de migración", "Piano di migrazione"),
    "Certificate": ("Certificado", "Certificado", "Certificato"),
    "Algorithm": ("Algoritmo", "Algoritmo", "Algoritmo"),
    "Resource": ("Recurso", "Recurso", "Risorsa"),
    "Key / Index": ("Chave / Índice", "Clave / Índice", "Chiave / Indice"),
    "Subject / CN": ("Subject / CN", "Subject / CN", "Subject / CN"),
    "Issuer": ("Emissor", "Emisor", "Emittente"),
    "Signature": ("Assinatura", "Firma", "Firma"),
    "Public key": ("Chave pública", "Clave pública", "Chiave pubblica"),
    "Key bits / Curve": ("Bits da chave / Curva", "Bits de clave / Curva", "Bit della chiave / Curva"),
    "Not Before": ("Válido a partir de", "Válido desde", "Valido dal"),
    "Not After": ("Válido até", "Válido hasta", "Valido fino al"),
    "Days remaining": ("Dias restantes", "Días restantes", "Giorni rimanenti"),
    "Usage": ("Uso", "Uso", "Utilizzo"),
    "Confidence": ("Confiança", "Confianza", "Affidabilità"),
    "Lifecycle status": ("Estado do ciclo de vida", "Estado del ciclo de vida", "Stato del ciclo di vita"),
    "Self-signed": ("Autoassinado", "Autofirmado", "Autofirmato"),
    "Chain verified": ("Cadeia verificada", "Cadena verificada", "Catena verificata"),
    "Risk": ("Risco", "Riesgo", "Rischio"),
    "Evidence": ("Evidências", "Evidencias", "Evidenze"),
    "Priority action": ("Ação prioritária", "Acción prioritaria", "Azione prioritaria"),
    "Source": ("Origem", "Origen", "Origine"),
    "Serial": ("Número de série", "Número de serie", "Numero di serie"),
    "SHA-256 fingerprint": ("Impressão digital SHA-256", "Huella digital SHA-256", "Impronta SHA-256"),
    "Workloads": ("Workloads", "Workloads", "Workload"),
    "Certificate chain": ("Cadeia de certificados", "Cadena de certificados", "Catena dei certificati"),
    "Extensions": ("Extensões", "Extensiones", "Estensioni"),
    "Signature quantum status": ("Estado quântico da assinatura", "Estado cuántico de la firma", "Stato quantistico della firma"),
    "Public-key quantum status": ("Estado quântico da chave pública", "Estado cuántico de la clave pública", "Stato quantistico della chiave pubblica"),
    "Unknown": ("Desconhecido", "Desconocido", "Sconosciuto"),
    "Yes": ("Sim", "Sí", "Sì"),
    "No": ("Não", "No", "No"),
    "Critical": ("Crítico", "Crítico", "Critico"),
    "High": ("Alto", "Alto", "Alto"),
    "Medium": ("Médio", "Medio", "Medio"),
    "Low": ("Baixo", "Bajo", "Basso"),
    "Expired": ("Expirado", "Caducado", "Scaduto"),
    "Expiring soon": ("Próximo do vencimento", "Próximo a caducar", "In scadenza"),
    "Not yet valid": ("Ainda não válido", "Aún no válido", "Non ancora valido"),
    "Valid": ("Válido", "Válido", "Valido"),
    "Certificates identified": ("Certificados identificados", "Certificados identificados", "Certificati identificati"),
    "Identified quantum-vulnerable certificates": ("Certificados identificados como vulneráveis a ataques quânticos", "Certificados identificados como vulnerables a ataques cuánticos", "Certificati identificati come vulnerabili agli attacchi quantistici"),
    "Certificates requiring lifecycle attention": ("Certificados que requerem atenção ao ciclo de vida", "Certificados que requieren atención a su ciclo de vida", "Certificati che richiedono attenzione al ciclo di vita"),
    "Explainable Certificate Risk Scores": ("Scores explicáveis de risco de certificados", "Puntuaciones explicables de riesgo de certificados", "Punteggi spiegabili del rischio dei certificati"),
    "Quantum-safe certificates": ("Certificados quantum-safe", "Certificados resistentes a ataques cuánticos", "Certificati resistenti agli attacchi quantistici"),
    "Quantum-hybrid certificates": ("Certificados híbridos quânticos", "Certificados híbridos cuánticos", "Certificati quantistico-ibridi"),
    "Unknown/incomplete quantum certificates": ("Certificados quânticos desconhecidos ou incompletos", "Certificados cuánticos desconocidos o incompletos", "Certificati quantistici sconosciuti o incompleti"),
    "Inventory coverage": ("Cobertura do inventário", "Cobertura del inventario", "Copertura dell'inventario"),
    "Overall": ("Geral", "General", "Generale"),
    "Conventional": ("Convencional", "Convencional", "Convenzionale"),
    "Quantum": ("Quântico", "Cuántico", "Quantistico"),
    "Lifecycle": ("Ciclo de vida", "Ciclo de vida", "Ciclo di vita"),
    "Hygiene": ("Higiene", "Higiene", "Igiene"),
    "Data completeness": ("Completude dos dados", "Integridad de los datos", "Completezza dei dati"),
    "Confidence": ("Confiança", "Confianza", "Attendibilità"),
    "Scoring rules": ("Regras de pontuação", "Reglas de puntuación", "Regole di punteggio"),
    "Certificates with identified legacy algorithms": ("Certificados com algoritmos legados identificados", "Certificados con algoritmos heredados identificados", "Certificati con algoritmi obsoleti identificati"),
    "Certificates with identified RSA keys": ("Certificados com chaves RSA identificadas", "Certificados con claves RSA identificadas", "Certificati con chiavi RSA identificate"),
    "Certificates with identified ECC keys": ("Certificados com chaves ECC identificadas", "Certificados con claves ECC identificadas", "Certificati con chiavi ECC identificate"),
    "Post-quantum components identified": ("Componentes pós-quânticos identificados", "Componentes poscuánticos identificados", "Componenti post-quantistici identificati"),
    "Metadata insufficient": ("Metadados insuficientes", "Metadatos insuficientes", "Metadati insufficienti"),
    "Quantum vulnerability distribution": ("Distribuição de vulnerabilidade quântica", "Distribución de vulnerabilidad cuántica", "Distribuzione della vulnerabilità quantistica"),
    "Certificate distribution by risk": ("Distribuição de certificados por risco", "Distribución de certificados por riesgo", "Distribuzione dei certificati per rischio"),
    "Certificate distribution by public-key algorithm": ("Distribuição de certificados por algoritmo de chave pública", "Distribución de certificados por algoritmo de clave pública", "Distribuzione dei certificati per algoritmo di chiave pubblica"),
    "Certificates": ("Certificados", "Certificados", "Certificati"),
    "Horizon": ("Horizonte", "Horizonte", "Orizzonte"),
    "Actions": ("Ações", "Acciones", "Azioni"),
    "Immediate": ("Imediato", "Inmediato", "Immediato"),
    "Short/Medium Term": ("Curto/médio prazo", "Corto/medio plazo", "Breve/medio termine"),
    "Long Term": ("Longo prazo", "Largo plazo", "Lungo termine"),
    "No digital certificate metadata was found under resources/certificates/ or in collected Secrets.": (
        "Nenhum metadado de certificado digital foi encontrado em resources/certificates/ ou nos Secrets coletados.",
        "No se encontraron metadatos de certificados digitales en resources/certificates/ ni en los Secrets recopilados.",
        "Nessun metadato di certificato digitale trovato in resources/certificates/ o nei Secret raccolti.",
    ),
    "Certificates from the platform ConfigMaps `openshift-service-ca.crt` and `kube-root-ca.crt` are excluded from this assessment.": (
        "Os certificados dos ConfigMaps de plataforma `openshift-service-ca.crt` e `kube-root-ca.crt` estão excluídos desta avaliação.",
        "Los certificados de los ConfigMaps de plataforma `openshift-service-ca.crt` y `kube-root-ca.crt` están excluidos de esta evaluación.",
        "I certificati dei ConfigMap di piattaforma `openshift-service-ca.crt` e `kube-root-ca.crt` sono esclusi da questa valutazione.",
    ),
    "No certificates remain in scope after excluding platform certificates.": (
        "Nenhum certificado permanece no escopo após a exclusão dos certificados de plataforma.",
        "No quedan certificados en el alcance tras excluir los certificados de plataforma.",
        "Nessun certificato rimane nell'ambito dopo l'esclusione dei certificati di piattaforma.",
    ),
    "Only collected metadata is assessed. Missing algorithms, trust validation and TLS negotiation remain unknown; a fingerprint hash does not identify the signature algorithm.": (
        "Somente os metadados coletados são avaliados. Algoritmos ausentes, validação de confiança e negociação TLS permanecem desconhecidos; o hash da impressão digital não identifica o algoritmo de assinatura.",
        "Solo se evalúan los metadatos recopilados. Los algoritmos ausentes, la validación de confianza y la negociación TLS siguen siendo desconocidos; el hash de la huella no identifica el algoritmo de firma.",
        "Sono valutati solo i metadati raccolti. Algoritmi mancanti, verifica della fiducia e negoziazione TLS restano sconosciuti; l'hash dell'impronta non identifica l'algoritmo di firma.",
    ),
    "Readiness requires validation of clients, servers, TLS libraries and PKI. HNDL sensitivity cannot be inferred from certificate metadata alone.": (
        "A prontidão exige validação de clientes, servidores, bibliotecas TLS e PKI. A sensibilidade a HNDL não pode ser inferida apenas dos metadados do certificado.",
        "La preparación requiere validar clientes, servidores, bibliotecas TLS y PKI. La sensibilidad a HNDL no puede inferirse solo de los metadatos del certificado.",
        "La preparazione richiede la verifica di client, server, librerie TLS e PKI. La sensibilità a HNDL non può essere dedotta dai soli metadati del certificato.",
    ),
    "Rules check SHA-1, MD5, DSA, weak RSA keys and obsolete ECC curves when algorithm metadata is available.": (
        "As regras verificam SHA-1, MD5, DSA, chaves RSA fracas e curvas ECC obsoletas quando os metadados de algoritmos estão disponíveis.",
        "Las reglas verifican SHA-1, MD5, DSA, claves RSA débiles y curvas ECC obsoletas cuando hay metadatos de algoritmos disponibles.",
        "Le regole verificano SHA-1, MD5, DSA, chiavi RSA deboli e curve ECC obsolete quando sono disponibili metadati sugli algoritmi.",
    ),
    "Renew expired certificates; replace unsafe algorithms and weak keys.": (
        "Renovar certificados expirados; substituir algoritmos inseguros e chaves fracas.",
        "Renovar certificados caducados; sustituir algoritmos inseguros y claves débiles.",
        "Rinnovare i certificati scaduti; sostituire algoritmi insicuri e chiavi deboli.",
    ),
    "Validate trust chains, automate renewal and modernize PKI, TLS and cryptographic libraries.": (
        "Validar cadeias de confiança, automatizar renovações e modernizar PKI, TLS e bibliotecas criptográficas.",
        "Validar cadenas de confianza, automatizar renovaciones y modernizar PKI, TLS y bibliotecas criptográficas.",
        "Verificare le catene di fiducia, automatizzare i rinnovi e modernizzare PKI, TLS e librerie crittografiche.",
    ),
    "Evaluate ML-DSA, SLH-DSA and ML-KEM interoperability; plan a staged, crypto-agile migration.": (
        "Avaliar a interoperabilidade de ML-DSA, SLH-DSA e ML-KEM; planejar uma migração gradual e criptoágil.",
        "Evaluar la interoperabilidad de ML-DSA, SLH-DSA y ML-KEM; planificar una migración gradual y criptoágil.",
        "Valutare l'interoperabilità di ML-DSA, SLH-DSA e ML-KEM; pianificare una migrazione graduale e cripto-agile.",
    ),
    "Collect missing algorithm metadata and validate certificate usage and trust.": (
        "Coletar metadados de algoritmos ausentes e validar o uso e a confiança do certificado.",
        "Recopilar los metadatos de algoritmos ausentes y validar el uso y la confianza del certificado.",
        "Raccogliere i metadati mancanti sugli algoritmi e verificare utilizzo e fiducia del certificato.",
    ),
    "No critical findings were identified in the available metadata.": (
        "Nenhum achado crítico foi identificado nos metadados disponíveis.",
        "No se identificaron hallazgos críticos en los metadatos disponibles.",
        "Nessun risultato critico identificato nei metadati disponibili.",
    ),
    "The certificate is expired.": ("O certificado está expirado.", "El certificado ha caducado.", "Il certificato è scaduto."),
    "The certificate is not yet valid.": ("O certificado ainda não é válido.", "El certificado aún no es válido.", "Il certificato non è ancora valido."),
    "The certificate expires within 30 days.": ("O certificado expira em até 30 dias.", "El certificado caduca en un plazo de 30 días.", "Il certificato scade entro 30 giorni."),
    "The signature algorithm is legacy or cryptographically weak.": ("O algoritmo de assinatura é legado ou criptograficamente fraco.", "El algoritmo de firma es heredado o criptográficamente débil.", "L'algoritmo di firma è obsoleto o crittograficamente debole."),
    "The public-key size or curve is inadequately weak.": ("O tamanho da chave pública ou a curva é inadequadamente fraco.", "El tamaño de la clave pública o la curva es inadecuadamente débil.", "La dimensione della chiave pubblica o la curva è inadeguatamente debole."),
    "A legacy cryptographic algorithm is identified.": ("Um algoritmo criptográfico legado foi identificado.", "Se identificó un algoritmo criptográfico heredado.", "È stato identificato un algoritmo crittografico obsoleto."),
    "The certificate includes a signature or public-key mechanism vulnerable to Shor's algorithm.": ("O certificado inclui assinatura ou mecanismo de chave pública vulnerável ao algoritmo de Shor.", "El certificado incluye una firma o mecanismo de clave pública vulnerable al algoritmo de Shor.", "Il certificato include una firma o un meccanismo a chiave pubblica vulnerabile all'algoritmo di Shor."),
    "A standardized post-quantum cryptographic component is identified.": ("Um componente criptográfico pós-quântico padronizado foi identificado.", "Se identificó un componente criptográfico poscuántico estandarizado.", "È stato identificato un componente crittografico post-quantistico standardizzato."),
    "A hybrid traditional/post-quantum configuration is identified.": ("Uma configuração híbrida tradicional/pós-quântica foi identificada.", "Se identificó una configuración híbrida tradicional/poscuántica.", "È stata identificata una configurazione ibrida tradizionale/post-quantistica."),
    "Certificate metadata is insufficient for a complete cryptographic classification.": ("Os metadados do certificado são insuficientes para uma classificação criptográfica completa.", "Los metadatos del certificado son insuficientes para una clasificación criptográfica completa.", "I metadati del certificato sono insufficienti per una classificazione crittografica completa."),
}


def certificate_message(message: str, locale: str) -> str:
    """Localize certificate prose without translating collected metadata."""
    validate_locale(locale)
    if locale == "en-US":
        return message
    index = ("pt-BR", "es-ES", "it-IT").index(locale)
    return _CERTIFICATE_MESSAGES[message][index]

_TRANSLATIONS: dict[str, dict[str, str]] = {
    "pt-BR": {},
    "en-US": {
        "Este relatório foi produzido exclusivamente a partir dos artefatos YAML ingeridos pelo agente. Nenhum dado foi inventado; onde a evidência é insuficiente, isso é indicado explicitamente. **Request/limit** referem-se a configuração declarada; **usage** refere-se a métricas de runtime (PodMetrics), quando disponíveis.": "This report was produced exclusively from the YAML artifacts ingested by the agent. No data was invented; insufficient evidence is explicitly identified. **Request/limit** refer to declared configuration; **usage** refers to runtime metrics (PodMetrics), when available.",
        "Tipos de artefato considerados nesta execução:": "Artifact types considered in this run:",
        "**Correlação:** pods são associados ao controller canônico via ownerReferences (Pod → ReplicaSet → Deployment, Pod → StatefulSet, Job → CronJob, etc.). A pasta `apps/{app_group}/` é varrida recursivamente e fundida com `resources/`. ReplicaSets históricos não geram workloads duplicados.": "**Correlation:** pods are associated with the canonical controller through ownerReferences (Pod → ReplicaSet → Deployment, Pod → StatefulSet, Job → CronJob, etc.). The `apps/{app_group}/` directory is scanned recursively and merged with `resources/`. Historical ReplicaSets do not create duplicate workloads.",
        "**Não analisados sem evidência coletada:** conteúdo de Secrets (apenas referências por nome), NetworkPolicies e séries temporais.": "**Not analyzed without collected evidence:** Secret contents (name references only), NetworkPolicies, and time series.",
        "Nenhum conteúdo de Secret foi lido ou reproduzido — apenas nomes e forma de uso.": "No Secret content was read or reproduced—only names and usage methods.",
        "Diagrama gerado a partir dos manifests YAML do namespace.": "Diagram generated from the namespace YAML manifests.",
        "Legenda de cores (agrupamentos)": "Color legend (groups)",
        "Leitura sugerida": "Suggested reading",
        "Tipos de aresta": "Edge types",
        "Conteúdo no diagrama": "Diagram contents",
        "Manifests YAML utilizados": "YAML manifests used",
        "Uso real é **snapshot pontual** (PodMetrics); requests/limits são configuração declarada nos controllers de workload.": "Actual usage is a **point-in-time snapshot** (PodMetrics); requests/limits are the configuration declared in workload controllers.",
        "Evidências": "Evidence",
        "Categoria": "Category",
        "Itens agrupados": "Grouped items",
        "Workloads afetados": "Affected workloads",
        "Findings equivalentes do mesmo padrão ML; detalhes por item na tabela.": "Equivalent findings from the same ML pattern; per-item details are shown in the table.",
        "Nenhuma evidência estruturada registrada.": "No structured evidence recorded.",
        "Chaves": "Keys",
        "Consumido por workload?": "Consumed by workload?",
        "Forma de uso": "Usage",
        "Linhas": "Lines",
        "Vazio?": "Empty?",
        "Níveis detectados": "Detected levels",
        "Não": "No",
        "Sim": "Yes",
        "Nó": "Node",
        "Papel do nó": "Node role",
        "Estratégia/Schedule": "Strategy/Schedule",
        "Afinidade": "Affinity",
        "Prioridade": "Priority",
        "Ação": "Action",
        "Critério de aceite": "Acceptance criteria",
        "Alta": "High",
        "Média": "Medium",
        "Baixa": "Low",
        "Lista consolidada": "Consolidated list",
        "Documentação técnica": "Technical documentation",
        "Referências bibliográficas": "Bibliographic references",
        "Ferramentas e métodos analíticos": "Tools and analytical methods",
        "Fontes consultadas para fundamentar metodologia, terminologia e recomendações deste relatório.": "Sources consulted to support this report's methodology, terminology, and recommendations.",
        "Relatório de Assessment": "Assessment Report",
        "Namespace analisado": "Analyzed namespace",
        "Fonte dos dados": "Data source",
        "Worknodes": "Worknodes",
        "Data de geração": "Generated at",
        "Gerado por": "Generated by",
        "Sumário executivo": "Executive summary",
        "Inventário do namespace / aplicações": "Namespace / application inventory",
        "Arquitetura reversa": "Reverse architecture",
        "Recursos de CPU e memória": "CPU and memory resources",
        "Sugestões de configuração Kubernetes/OpenShift": "Kubernetes/OpenShift configuration suggestions",
        "HPA (Horizontal Pod Autoscaler)": "HPA (Horizontal Pod Autoscaler)",
        "A configuração abaixo só reproduz valores explicitamente declarados no assessment. Snapshots pontuais não justificam novos limites de réplicas nem targets de utilização.": "The configuration below only reproduces values explicitly declared in the assessment. Point-in-time snapshots do not justify new replica limits or utilization targets.",
        "Nenhum HPA foi identificado. Os dados disponíveis não são suficientes para justificar `minReplicas`, `maxReplicas` ou targets de métricas.": "No HPA was identified. The available data is insufficient to justify `minReplicas`, `maxReplicas`, or metric targets.",
        "O HPA existente não contém dados suficientes para gerar um exemplo configurável: são necessários `maxReplicas`, um alvo suportado e pelo menos um target percentual de CPU/memória com requests declarados. Os campos ausentes ou não verificáveis foram omitidos.": "The existing HPA does not contain enough data to generate a configurable example: `maxReplicas`, a supported target, and at least one CPU/memory percentage target with declared requests are required. Missing or unverifiable fields were omitted.",
        "Justificativa: `maxReplicas`, o alvo, os targets percentuais e os requests foram encontrados no assessment; nenhum valor foi inferido. `minReplicas` só é incluído quando foi declarado.": "Rationale: `maxReplicas`, the target, percentage targets, and requests were found in the assessment; no value was inferred. `minReplicas` is included only when declared.",
        "Os valores sugeridos reproduzem apenas requests e limits declarados nos manifests do assessment. Métricas de uso são snapshots pontuais e não permitem calcular novos valores de sizing; campos não declarados são indicados como indisponíveis e omitidos do YAML.": "Suggested values reproduce only requests and limits declared in the assessment manifests. Usage metrics are point-in-time snapshots and cannot be used to calculate new sizing values; undeclared fields are marked unavailable and omitted from the YAML.",
        "Nenhum workload/container com dados de recursos foi encontrado no assessment.": "No workload/container with resource data was found in the assessment.",
        "Campo": "Field",
        "Valor no assessment": "Assessment value",
        "Não declarado no assessment": "Not declared in the assessment",
        "Workload:": "Workload:",
        "Container:": "Container:",
        "Observabilidade (métricas, logs, monitoramento)": "Observability (metrics, logs, monitoring)",
        "ConfigMaps e dados sensíveis (secrets, chaves, certificados)": "ConfigMaps and sensitive data (secrets, keys, certificates)",
        "Plano de ação": "Action plan",
        "Referências utilizadas": "References",
        "Arquivos processados (amostra)": "Processed files (sample)",
        "Workloads consolidados": "Consolidated workloads",
        "Detalhamento por workload": "Workload details",
        "Placement observado": "Observed placement",
        "Redistribuição sugerida do namespace": "Suggested namespace redistribution",
        "Comparativo request / limit / uso (snapshot)": "Request / limit / usage comparison (snapshot)",
        "Visualizações": "Visualizations",
        "Secrets referenciados": "Referenced Secrets",
        "Logs de pods (amostra)": "Pod logs (sample)",
        "Finding de arquitetura / redistribuição de namespace": "Architecture / namespace redistribution finding",
        "Findings de Events": "Event findings",
        "Findings de observabilidade e logs": "Observability and log findings",
        "Principais achados": "Key findings",
        "Fontes de dados": "Data sources",
        "Workloads analisados": "Analyzed workloads",
        "Worknodes considerados": "Worknodes considered",
        "Arquivos encontrados": "Files found",
        "Arquivos processados": "Files processed",
        "Arquivos ignorados": "Files ignored",
        "Erros de parsing": "Parsing errors",
        "Camada ML local": "Local ML layer",
        "ativada": "enabled",
        "desativada": "disabled",
        "Nenhum dado disponível.": "No data available.",
        "Nenhuma": "None",
        "indisponível": "unavailable",
        "Observação": "Note",
        "Métrica": "Metric",
        "Valor": "Value",
        "Workload": "Workload",
        "Quantidade": "Count",
        "Réplicas": "Replicas",
        "Serviço": "Service",
        "Serviço destino": "Target service",
        "Tipo": "Type",
        "Seletor": "Selector",
        "Evidência": "Evidence",
        "Análise": "Analysis",
        "Impacto potencial": "Potential impact",
        "Recomendação": "Recommendation",
        "Limitação": "Limitation",
        "Origem dos dados": "Data origin",
        "Confiança": "Confidence",
        "Severidade": "Severity",
        "Nenhuma recomendação específica gerada.": "No specific recommendation was generated.",
        "Nenhum risco classificado como HIGH ou CRITICAL.": "No risk classified as HIGH or CRITICAL.",
        "Nenhuma oportunidade de otimização identificada com os dados atuais.": "No optimization opportunity identified with the current data.",
        "Referência": "Reference",
        "Relevância": "Relevance",
        "Tema": "Topic",
        "Descrição": "Description",
        "Sigla": "Abbreviation",
        "Termos técnicos": "Technical terms",
        "Categorias de findings": "Finding categories",
        "Níveis de severidade": "Severity levels",
        "Níveis de confiança": "Confidence levels",
    },
    "es-ES": {
        "Este relatório foi produzido exclusivamente a partir dos artefatos YAML ingeridos pelo agente. Nenhum dado foi inventado; onde a evidência é insuficiente, isso é indicado explicitamente. **Request/limit** referem-se a configuração declarada; **usage** refere-se a métricas de runtime (PodMetrics), quando disponíveis.": "Este informe se produjo exclusivamente a partir de los artefactos YAML procesados por el agente. No se inventó ningún dato; cuando la evidencia es insuficiente, se indica explícitamente. **Request/limit** se refieren a la configuración declarada; **usage** se refiere a métricas de ejecución (PodMetrics), cuando están disponibles.",
        "Tipos de artefato considerados nesta execução:": "Tipos de artefactos considerados en esta ejecución:",
        "**Correlação:** pods são associados ao controller canônico via ownerReferences (Pod → ReplicaSet → Deployment, Pod → StatefulSet, Job → CronJob, etc.). A pasta `apps/{app_group}/` é varrida recursivamente e fundida com `resources/`. ReplicaSets históricos não geram workloads duplicados.": "**Correlación:** los pods se asocian al controlador canónico mediante ownerReferences (Pod → ReplicaSet → Deployment, Pod → StatefulSet, Job → CronJob, etc.). La carpeta `apps/{app_group}/` se recorre de forma recursiva y se combina con `resources/`. Los ReplicaSets históricos no generan workloads duplicados.",
        "**Não analisados sem evidência coletada:** conteúdo de Secrets (apenas referências por nome), NetworkPolicies e séries temporais.": "**No analizados sin evidencia recopilada:** contenido de Secrets (solo referencias por nombre), NetworkPolicies y series temporales.",
        "Nenhum conteúdo de Secret foi lido ou reproduzido — apenas nomes e forma de uso.": "No se leyó ni reprodujo el contenido de ningún Secret; solo sus nombres y formas de uso.",
        "Diagrama gerado a partir dos manifests YAML do namespace.": "Diagrama generado a partir de los manifiestos YAML del namespace.",
        "Legenda de cores (agrupamentos)": "Leyenda de colores (agrupaciones)",
        "Leitura sugerida": "Lectura sugerida",
        "Tipos de aresta": "Tipos de arista",
        "Conteúdo no diagrama": "Contenido del diagrama",
        "Manifests YAML utilizados": "Manifiestos YAML utilizados",
        "Uso real é **snapshot pontual** (PodMetrics); requests/limits são configuração declarada nos controllers de workload.": "El uso real es una **instantánea puntual** (PodMetrics); requests/limits son la configuración declarada en los controladores de workload.",
        "Evidências": "Evidencias",
        "Categoria": "Categoría",
        "Itens agrupados": "Elementos agrupados",
        "Workloads afetados": "Workloads afectados",
        "Findings equivalentes do mesmo padrão ML; detalhes por item na tabela.": "Hallazgos equivalentes del mismo patrón ML; los detalles de cada elemento se muestran en la tabla.",
        "Nenhuma evidência estruturada registrada.": "No se registró evidencia estructurada.",
        "Chaves": "Claves",
        "Consumido por workload?": "¿Consumido por un workload?",
        "Forma de uso": "Forma de uso",
        "Linhas": "Líneas",
        "Vazio?": "¿Vacío?",
        "Níveis detectados": "Niveles detectados",
        "Não": "No",
        "Sim": "Sí",
        "Nó": "Nodo",
        "Papel do nó": "Rol del nodo",
        "Estratégia/Schedule": "Estrategia/Schedule",
        "Afinidade": "Afinidad",
        "Prioridade": "Prioridad",
        "Ação": "Acción",
        "Critério de aceite": "Criterio de aceptación",
        "Alta": "Alta",
        "Média": "Media",
        "Baixa": "Baja",
        "Lista consolidada": "Lista consolidada",
        "Documentação técnica": "Documentación técnica",
        "Referências bibliográficas": "Referencias bibliográficas",
        "Ferramentas e métodos analíticos": "Herramientas y métodos analíticos",
        "Fontes consultadas para fundamentar metodologia, terminologia e recomendações deste relatório.": "Fuentes consultadas para fundamentar la metodología, la terminología y las recomendaciones de este informe.",
        "Relatório de Assessment": "Informe de evaluación",
        "Namespace analisado": "Namespace analizado",
        "Fonte dos dados": "Fuente de datos",
        "Data de geração": "Fecha de generación",
        "Gerado por": "Generado por",
        "Sumário executivo": "Resumen ejecutivo",
        "Inventário do namespace / aplicações": "Inventario del namespace / aplicaciones",
        "Arquitetura reversa": "Arquitectura inversa",
        "Recursos de CPU e memória": "Recursos de CPU y memoria",
        "Sugestões de configuração Kubernetes/OpenShift": "Sugerencias de configuración de Kubernetes/OpenShift",
        "HPA (Horizontal Pod Autoscaler)": "HPA (Horizontal Pod Autoscaler)",
        "A configuração abaixo só reproduz valores explicitamente declarados no assessment. Snapshots pontuais não justificam novos limites de réplicas nem targets de utilização.": "La configuración siguiente solo reproduce valores declarados explícitamente en la evaluación. Las instantáneas puntuales no justifican nuevos límites de réplicas ni objetivos de utilización.",
        "Nenhum HPA foi identificado. Os dados disponíveis não são suficientes para justificar `minReplicas`, `maxReplicas` ou targets de métricas.": "No se identificó ningún HPA. Los datos disponibles no son suficientes para justificar `minReplicas`, `maxReplicas` ni objetivos de métricas.",
        "O HPA existente não contém dados suficientes para gerar um exemplo configurável: são necessários `maxReplicas`, um alvo suportado e pelo menos um target percentual de CPU/memória com requests declarados. Os campos ausentes ou não verificáveis foram omitidos.": "El HPA existente no contiene datos suficientes para generar un ejemplo configurable: se necesitan `maxReplicas`, un destino compatible y al menos un objetivo porcentual de CPU/memoria con requests declarados. Se omitieron los campos ausentes o no verificables.",
        "Justificativa: `maxReplicas`, o alvo, os targets percentuais e os requests foram encontrados no assessment; nenhum valor foi inferido. `minReplicas` só é incluído quando foi declarado.": "Justificación: `maxReplicas`, el destino, los objetivos porcentuales y los requests se encontraron en la evaluación; no se infirió ningún valor. `minReplicas` solo se incluye cuando se declaró.",
        "Os valores sugeridos reproduzem apenas requests e limits declarados nos manifests do assessment. Métricas de uso são snapshots pontuais e não permitem calcular novos valores de sizing; campos não declarados são indicados como indisponíveis e omitidos do YAML.": "Los valores sugeridos reproducen únicamente los requests y limits declarados en los manifiestos de la evaluación. Las métricas de uso son instantáneas puntuales y no permiten calcular nuevos valores de dimensionamiento; los campos no declarados se indican como no disponibles y se omiten del YAML.",
        "Nenhum workload/container com dados de recursos foi encontrado no assessment.": "No se encontró ningún workload/container con datos de recursos en la evaluación.",
        "Campo": "Campo",
        "Valor no assessment": "Valor en la evaluación",
        "Não declarado no assessment": "No declarado en la evaluación",
        "Workload:": "Workload:",
        "Container:": "Contenedor:",
        "Observabilidade (métricas, logs, monitoramento)": "Observabilidad (métricas, registros, monitorización)",
        "ConfigMaps e dados sensíveis (secrets, chaves, certificados)": "ConfigMaps y datos sensibles (secretos, claves, certificados)",
        "Plano de ação": "Plan de acción",
        "Referências utilizadas": "Referencias utilizadas",
        "Fontes de dados": "Fuentes de datos",
        "Workloads consolidados": "Workloads consolidados",
        "Detalhamento por workload": "Detalles por workload",
        "Placement observado": "Placement observado",
        "Redistribuição sugerida do namespace": "Redistribución sugerida del namespace",
        "Visualizações": "Visualizaciones",
        "Secrets referenciados": "Secrets referenciados",
        "Logs de pods (amostra)": "Registros de pods (muestra)",
        "Comparativo request / limit / uso (snapshot)": "Comparación request / limit / uso (instantánea)",
        "Principais achados": "Hallazgos principales",
        "Workloads analisados": "Workloads analizados",
        "Worknodes considerados": "Worknodes considerados",
        "Arquivos encontrados": "Archivos encontrados",
        "Arquivos processados": "Archivos procesados",
        "Arquivos ignorados": "Archivos ignorados",
        "Erros de parsing": "Errores de análisis",
        "Camada ML local": "Capa ML local",
        "ativada": "activada",
        "desativada": "desactivada",
        "Nenhum dado disponível.": "No hay datos disponibles.",
        "Nenhuma": "Ninguna",
        "indisponível": "no disponible",
        "Observação": "Observación",
        "Métrica": "Métrica",
        "Valor": "Valor",
        "Quantidade": "Cantidad",
        "Réplicas": "Réplicas",
        "Serviço destino": "Servicio destino",
        "Tipo": "Tipo",
        "Seletor": "Selector",
        "Evidência": "Evidencia",
        "Análise": "Análisis",
        "Impacto potencial": "Impacto potencial",
        "Recomendação": "Recomendación",
        "Limitação": "Limitación",
        "Origem dos dados": "Origen de los datos",
        "Confiança": "Confianza",
        "Severidade": "Severidad",
        "Referência": "Referencia",
        "Relevância": "Relevancia",
        "Tema": "Tema",
        "Descrição": "Descripción",
        "Termos técnicos": "Términos técnicos",
    },
    "it-IT": {
        "Este relatório foi produzido exclusivamente a partir dos artefatos YAML ingeridos pelo agente. Nenhum dado foi inventado; onde a evidência é insuficiente, isso é indicado explicitamente. **Request/limit** referem-se a configuração declarada; **usage** refere-se a métricas de runtime (PodMetrics), quando disponíveis.": "Questo rapporto è stato prodotto esclusivamente dagli artefatti YAML acquisiti dall'agente. Nessun dato è stato inventato; quando le evidenze sono insufficienti, ciò viene indicato esplicitamente. **Request/limit** si riferiscono alla configurazione dichiarata; **usage** si riferisce alle metriche di runtime (PodMetrics), quando disponibili.",
        "Tipos de artefato considerados nesta execução:": "Tipi di artefatti considerati in questa esecuzione:",
        "Secrets (referências por nome nos workloads)": "Secrets (riferimenti per nome nei workload)",
        "Logs de pods": "Log dei pod",
        "**Correlação:** pods são associados ao controller canônico via ownerReferences (Pod → ReplicaSet → Deployment, Pod → StatefulSet, Job → CronJob, etc.). A pasta `apps/{app_group}/` é varrida recursivamente e fundida com `resources/`. ReplicaSets históricos não geram workloads duplicados.": "**Correlazione:** i pod sono associati al controller canonico tramite ownerReferences (Pod → ReplicaSet → Deployment, Pod → StatefulSet, Job → CronJob, ecc.). La cartella `apps/{app_group}/` viene analizzata ricorsivamente e unita a `resources/`. I ReplicaSet storici non generano workload duplicati.",
        "**Não analisados sem evidência coletada:** conteúdo de Secrets (apenas referências por nome), NetworkPolicies e séries temporais.": "**Non analizzati senza prove raccolte:** contenuto dei Secret (solo riferimenti per nome), NetworkPolicy e serie temporali.",
        "Nenhum conteúdo de Secret foi lido ou reproduzido — apenas nomes e forma de uso.": "Nessun contenuto dei Secret è stato letto o riprodotto: solo i nomi e le modalità d'uso.",
        "Diagrama gerado a partir dos manifests YAML do namespace.": "Diagramma generato dai manifest YAML del namespace.",
        "Relacionamentos são apenas os comprováveis no inventário": "Le relazioni mostrate sono esclusivamente quelle verificabili nell'inventario",
        "Legenda de cores (agrupamentos)": "Legenda dei colori (raggruppamenti)",
        "fundo azul-claro; pods equivalentes aparecem **uma vez**, com o rótulo": "sfondo azzurro; i pod equivalenti vengono mostrati **una sola volta**, con l'etichetta",
        "fundo azul": "sfondo blu",
        "fundo verde": "sfondo verde",
        "fundo âmbar": "sfondo ambra",
        "fundo cinza": "sfondo grigio",
        "fundo lilás": "sfondo lilla",
        "Services exibem a porta": "i Service mostrano la porta",
        "no diagrama de placement": "nel diagramma di placement",
        "Leitura sugerida": "Lettura suggerita",
        "faixas horizontais em **largura de página** (paisagem). Cada agrupamento ocupa uma faixa da esquerda para a direita; as faixas seguem de cima para baixo": "fasce orizzontali a **larghezza pagina** (orizzontale). Ogni raggruppamento occupa una fascia da sinistra a destra; le fasce procedono dall'alto verso il basso",
        "Tipos de aresta": "Tipi di arco",
        "tracejada": "tratteggiato",
        "referência direta": "riferimento diretto",
        "sólida": "continua",
        "pontilhada": "punteggiata",
        "Artefatos de Build": "Gli artefatti di build",
        "artefatos padrão de plataforma": "gli artefatti standard della piattaforma",
        "e recursos derivados": "e le risorse derivate",
        "são omitidos para legibilidade": "vengono omessi per migliorare la leggibilità",
        "Ajustes por ambiente": "Impostazioni per ambiente",
        "Conteúdo no diagrama": "Contenuto del diagramma",
        "Manifests YAML utilizados": "Manifest YAML utilizzati",
        "Grupo de aplicação": "Gruppo applicativo",
        "Namespace sugerido": "Namespace suggerito",
        "Papel": "Ruolo",
        "Comunicação com outros grupos": "Comunicazione con altri gruppi",
        "dados / stateful": "dati / stateful",
        "exposição HTTP": "esposizione HTTP",
        "nenhuma evidenciada": "nessuna rilevata",
        "A comunicação residual passaria a ser entre namespaces e exige NetworkPolicy, DNS (`svc.namespace.svc`) e RBAC explícitos. Tráfego real (service mesh) não está no dump — validar antes de migrar.": "La comunicazione residua avverrebbe tra namespace e richiede NetworkPolicy, DNS (`svc.namespace.svc`) e RBAC espliciti. Il traffico reale (service mesh) non è presente nel dump: verificarlo prima della migrazione.",
        "A tabela sugere um namespace por grupo: aplicações só são unidas quando há comunicação comprovável (Service selector, `env`) ou dependência dedicada (PVC, Secret/ConfigMap de uso restrito).": "La tabella suggerisce un namespace per gruppo: le applicazioni vengono unite solo quando esiste una comunicazione comprovata (Service selector, `env`) o una dipendenza dedicata (PVC, Secret/ConfigMap a uso ristretto).",
        "Avaliar a criação dos namespaces da tabela": "Valutare la creazione dei namespace della tabella",
        "Sem comunicação comprovável entre os grupos (Service selector, env, PVC ou Secret/ConfigMap dedicado), cada grupo é candidato a um namespace próprio": "Senza comunicazioni comprovate tra i gruppi (Service selector, env, PVC o Secret/ConfigMap dedicato), ogni gruppo è candidato a un namespace separato",
        "mantendo juntos apenas workloads que se comunicam ou compartilham dependências dedicadas.": "mantenendo insieme solo i workload che comunicano o condividono dipendenze dedicate.",
        "Arquitetura proposta": "Architettura proposta",
        "Composição proposta": "Composizione proposta",
        "Arestas de comunicação residual entre grupos": "Archi di comunicazione residua tra gruppi",
        "Namespaces superpovoados dificultam RBAC, cotas, NetworkPolicy e o ciclo de vida independente das aplicações.": "Namespace sovraffollati rendono più difficili RBAC, quote, NetworkPolicy e il ciclo di vita indipendente delle applicazioni.",
        "A proposta usa evidência estática (selector, env, volumes). Tráfego real, service mesh e NetworkPolicies não estão no dump; a quebra deve ser validada com o time dono da aplicação.": "La proposta usa evidenze statiche (selector, env, volumi). Il traffico reale, il service mesh e le NetworkPolicy non sono presenti nel dump; la suddivisione deve essere convalidata con il team proprietario dell'applicazione.",
        "Uso real é **snapshot pontual** (PodMetrics); requests/limits são configuração declarada nos controllers de workload.": "L'uso reale è uno **snapshot puntuale** (PodMetrics); request/limit sono la configurazione dichiarata nei controller dei workload.",
        "Pool de scheduling relevante": "Pool di scheduling pertinente",
        "todos os nós coletados": "tutti i nodi raccolti",
        "nó(s)": "nodi",
        "CPU request (soma namespace)": "CPU request (somma del namespace)",
        "CPU limit (soma namespace)": "CPU limit (somma del namespace)",
        "Memória request (soma namespace)": "Request di memoria (somma del namespace)",
        "Memória limit (soma namespace)": "Limit di memoria (somma del namespace)",
        "Nós worker (coletados)": "Nodi worker (raccolti)",
        "Total no dump de worknodes": "Totale nel dump dei worknode",
        "CPU allocatable (pool relevante)": "CPU allocatable (pool pertinente)",
        "Memória allocatable (pool relevante)": "Memoria allocatable (pool pertinente)",
        "Recurso": "Risorsa",
        "Total request": "Request totale",
        "Total limit": "Limit totale",
        "Uso real (snapshot)": "Uso reale (snapshot)",
        "Uso vs request": "Uso rispetto alla request",
        "Uso vs limit": "Uso rispetto al limit",
        "Memória": "Memoria",
        "Requests do namespace × capacidade allocatable do pool": "Request del namespace × capacità allocatable del pool",
        "Os requests agregados do namespace cabem no pool de scheduling relevante?": "Le request aggregate del namespace rientrano nel pool di scheduling pertinente?",
        "Fato observado / valor calculado": "Fatto osservato / valore calcolato",
        "gráfico derivado dos workloads e worknodes coletados. Séries": "grafico derivato dai workload e dai worknode raccolti. Serie",
        "Valores agregados do namespace são **cálculos** (soma request × réplicas). Não confundir com uso real (PodMetrics).": "I valori aggregati del namespace sono **calcoli** (somma request × repliche). Non vanno confusi con l'uso reale (PodMetrics).",
        "Valores": "Valori",
        "Valores agregados": "Valori aggregati",
        "Distribuição de QoS": "Distribuzione QoS",
        "Como os workloads se distribuem entre classes QoS?": "Come sono distribuiti i workload tra le classi QoS?",
        "Valor calculado": "Valore calcolato",
        "Contagens derivadas dos dados ingeridos, sem inferência adicional.": "Conteggi derivati dai dati acquisiti, senza ulteriori inferenze.",
        "distribuição entre": "distribuzione tra",
        "unidade(s)": "unità",
        "Evento Warning agregado": "Evento Warning aggregato",
        "Evento Warning observado no namespace.": "Evento Warning osservato nel namespace.",
        "ocorrências": "occorrenze",
        "arquivos": "file",
        "Mensagem (amostra)": "Messaggio (campione)",
        "Investigar o Evento Warning no namespace.": "Analizzare l'evento Warning nel namespace.",
        "Snapshot de Events do dump; sem série temporal nem garantia de que o problema persiste.": "Snapshot degli Event del dump; senza serie temporali né garanzia che il problema persista.",
        "Findings de inventário / observabilidade": "Finding di inventario / osservabilità",
        "Findings de observabilidade e logs": "Finding di osservabilità e log",
        "Findings de Events": "Finding relativi agli Event",
        "Categoria": "Categoria",
        "Evidências": "Evidenze",
        "Itens agrupados": "Elementi raggruppati",
        "Workloads afetados": "Workload interessati",
        "Findings equivalentes do mesmo padrão ML; detalhes por item na tabela.": "Finding equivalenti dello stesso pattern ML; dettagli per elemento nella tabella.",
        "Nenhuma evidência estruturada registrada.": "Nessuna evidenza strutturata registrata.",
        "Sinal operacional detectado em logs": "Segnale operativo rilevato nei log",
        "Serviço interno não resolvido por DNS": "Servizio interno non risolto dal DNS",
        "Os logs de `kubeoptix-dashboard` mostram falha de resolução de DNS/Service interno (`ENOTFOUND`, `fetch failed` ou `getaddrinfo`), sugerindo serviço ausente ou ordem de inicialização incorreta.": "I log di `kubeoptix-dashboard` mostrano un errore di risoluzione DNS/Service interno (`ENOTFOUND`, `fetch failed` o `getaddrinfo`), che suggerisce un servizio assente o un ordine di avvio errato.",
        "Dependências internas deixam de resolver e a aplicação falha ao se conectar a serviços do cluster.": "Le dipendenze interne non vengono risolte e l'applicazione non riesce a connettersi ai servizi del cluster.",
        "Validar `Service`, `Endpoints`, `CoreDNS`, `selector` e ordem de startup; conferir se o nome do serviço está correto e se o workload já está pronto.": "Convalidare `Service`, `Endpoints`, `CoreDNS`, `selector` e l'ordine di avvio; verificare che il nome del servizio sia corretto e che il workload sia pronto.",
        "O workload `kubeoptix-dashboard` falha ao resolver o serviço interno `analyzer-api` durante a inicialização/execução, o que indica problema de descoberta de DNS ou ordem de startup entre dependências do namespace. A aplicação referencia esse endpoint também em ConfigMap/env (`analyzer-api`), confirmando a dependência esperada do namespace.": "Il workload `kubeoptix-dashboard` non riesce a risolvere il servizio interno `analyzer-api` durante l'avvio o l'esecuzione, indicando un problema di individuazione DNS o di ordine di avvio tra le dipendenze del namespace. L'applicazione fa riferimento allo stesso endpoint anche in ConfigMap/env (`analyzer-api`), confermando la dipendenza prevista.",
        "A aplicação não consegue alcançar um serviço do mesmo namespace e pode ficar em erro durante processamento de requisições.": "L'applicazione non riesce a raggiungere un servizio dello stesso namespace e può entrare in errore durante l'elaborazione delle richieste.",
        "Validar o `Service`, `Endpoints` e readiness do workload alvo; verificar a ordem de startup e garantir que o nome do serviço esteja consistente com os endpoints e o ConfigMap/env da aplicação.": "Convalidare `Service`, `Endpoints` e la readiness del workload di destinazione; verificare l'ordine di avvio e assicurarsi che il nome del servizio sia coerente con gli endpoint e con ConfigMap/env dell'applicazione.",
        "Os logs de `kubeoptix-analyzer` registram respostas HTTP 5xx em endpoints de API do namespace, indicando falha de processamento interno ou dependência indisponível.": "I log di `kubeoptix-analyzer` registrano risposte HTTP 5xx negli endpoint API del namespace, indicando un errore di elaborazione interno o una dipendenza non disponibile.",
        "Os logs de `kubeoptix-analyzer` registram respostas HTTP 5xx em endpoints de API do namespace, indicando falha de processamento interno ou dependência non disponibile.": "I log di `kubeoptix-analyzer` registrano risposte HTTP 5xx negli endpoint API del namespace, indicando un errore di elaborazione interno o una dipendenza non disponibile.",
        "Requisições de clientes ou do próprio sistema passam a falhar com erro 500, impactando experiência e observabilidade.": "Le richieste dei client o del sistema stesso falliscono con errore 500, compromettendo l'esperienza e l'osservabilità.",
        "Analisar stack trace do endpoint/handler, verificar dependências internas e monitorar os códigos de erro 5xx em produção.": "Analizzare lo stack trace dell'endpoint/handler, verificare le dipendenze interne e monitorare i codici di errore 5xx in produzione.",
        "O workload `kubeoptix-db` registra autenticação `trust` para conexões locais no PostgreSQL; isso reduz a segurança de autenticação do banco em contexto local.": "Il workload `kubeoptix-db` registra l'autenticazione `trust` per le connessioni locali in PostgreSQL; ciò riduce la sicurezza dell'autenticazione del database nel contesto locale.",
        "Conexões locais podem aceitar acessos sem credenciais, ampliando risco de autorização indevida em ambientes compartilhados.": "Le connessioni locali possono accettare accessi senza credenziali, aumentando il rischio di autorizzazioni indebite in ambienti condivisi.",
        "Revisar `pg_hba.conf`/ConfigMap de PostgreSQL e remover `trust` para conexões locais, preferindo `scram-sha-256` ou autenticação com secret explícito.": "Rivedere `pg_hba.conf`/ConfigMap di PostgreSQL e rimuovere `trust` per le connessioni locali, preferendo `scram-sha-256` o l'autenticazione con un secret esplicito.",
        "Chaves": "Chiavi",
        "Consumido por workload?": "Utilizzato da un workload?",
        "Forma de uso": "Modalità d'uso",
        "Linhas": "Righe",
        "Vazio?": "Vuoto?",
        "Níveis detectados": "Livelli rilevati",
        "Não": "No",
        "Sim": "Sì",
        "Nó": "Nodo",
        "Papel do nó": "Ruolo del nodo",
        "Estratégia/Schedule": "Strategia/Schedule",
        "Afinidade": "Affinità",
        "Réplicas (desej./prontas)": "Repliche (desiderate/pronte)",
        "Porta → TargetPort": "Porta → TargetPort",
        "Política insegura": "Policy non sicura",
        "Prioridade": "Priorità",
        "Ação": "Azione",
        "Critério de aceite": "Criterio di accettazione",
        "Alta": "Alta",
        "Média": "Media",
        "Baixa": "Bassa",
        "Validar em ambiente não produtivo antes de promover": "Convalidare in un ambiente non produttivo prima della promozione",
        "Validar com métricas históricas de 7–30 dias antes de promover a produção": "Convalidare con metriche storiche di 7–30 giorni prima della promozione in produzione",
        "Uso de memória confortavelmente abaixo do novo request em métricas de 7 dias": "Uso della memoria nettamente inferiore alla nuova request nelle metriche di 7 giorni",
        "Probes respondem OK em ambiente saudável; pod reinicia em falha simulada": "Le probe rispondono OK in un ambiente sano; il pod si riavvia in caso di errore simulato",
        "Réplicas distribuídas em nós distintos": "Repliche distribuite su nodi distinti",
        "Investigação documentada; sem ação obrigatória sem evidência adicional": "Indagine documentata; nessuna azione obbligatoria senza ulteriori evidenze",
        "Warning deixou de se repetir em `oc get events` após a correção": "Il Warning non si ripete più in `oc get events` dopo la correzione",
        "Avaliar a criação dos namespaces da tabela **Redistribuição sugerida do namespace**, mantendo juntos apenas workloads que se comunicam ou compartilham dependências dedicadas.": "Valutare la creazione dei namespace della tabella **Ridistribuzione suggerita del namespace**, mantenendo insieme solo i workload che comunicano o condividono dipendenze dedicate.",
        "Revisar dimensionamento de CPU request e validar se o pool comporta crescimento de réplicas/HPA.": "Rivedere il dimensionamento della CPU request e verificare che il pool supporti la crescita delle repliche/HPA.",
        "Validar sizing e crescimento de réplicas no pool.": "Convalidare il dimensionamento e la crescita delle repliche nel pool.",
        "Adicionar readinessProbe HTTP/TCP adequada ao endpoint de saúde.": "Aggiungere una readinessProbe HTTP/TCP adeguata all'endpoint di salute.",
        "Adicionar livenessProbe para detectar deadlocks.": "Aggiungere una livenessProbe per rilevare i deadlock.",
        "Avaliar aumento de réplicas ou HPA para cargas que exigem HA.": "Valutare l'aumento delle repliche o l'uso di HPA per carichi che richiedono HA.",
        "Aumentar réplicas ou ajustar PDB para permitir manutenção de nós.": "Aumentare le repliche o regolare il PDB per consentire la manutenzione dei nodi.",
        "Validar manualmente se a configuração é intencional antes de alterar requests ou limits.": "Verificare manualmente che la configurazione sia intenzionale prima di modificare request o limit.",
        "Definir CPU limit para conter picos de consumo.": "Definire un CPU limit per contenere i picchi di consumo.",
        "Definir request e limit de forma consistente.": "Definire request e limit in modo coerente.",
        "Revisar discrepâncias de recursos entre workloads dentro do mesmo grupo identificado.": "Rivedere le discrepanze di risorse tra i workload dello stesso gruppo identificato.",
        "Se um dos workloads apresentar métricas de runtime divergentes, investigar diferenças de código, tráfego ou configuração não capturada nas features numéricas.": "Se uno dei workload presenta metriche di runtime divergenti, analizzare differenze di codice, traffico o configurazione non rilevate nelle feature numeriche.",
        "Considerar startupProbe para apps com boot longo.": "Considerare una startupProbe per le applicazioni con avvio lungo.",
        "Fontes consultadas para fundamentar metodologia, terminologia e recomendações deste relatório.": "Fonti consultate a supporto della metodologia, della terminologia e delle raccomandazioni di questo rapporto.",
        "documentação e publicações Red Hat; referências upstream complementam quando não há equivalente específico em OpenShift.": "documentazione e pubblicazioni Red Hat; i riferimenti upstream integrano le fonti quando non esiste un equivalente specifico in OpenShift.",
        "Visão geral de workloads": "Panoramica dei workload",
        "Gerenciamento de workloads": "Gestione dei workload",
        "CPU e memória (requests/limits)": "CPU e memoria (request/limit)",
        "Recursos de computação para scheduling": "Risorse di calcolo per lo scheduling",
        "QoS e overcommit": "QoS e overcommit",
        "Overcommit de recursos no cluster": "Overcommit delle risorse nel cluster",
        "Monitoramento de saúde de aplicações": "Monitoraggio dello stato delle applicazioni",
        "Scheduling e placement": "Scheduling e placement",
        "Sobre o scheduler de Pods": "Informazioni sullo scheduler dei Pod",
        "HPA e réplicas": "HPA e repliche",
        "Autoscaling de Pods": "Autoscaling dei Pod",
        "Monitoramento e métricas": "Monitoraggio e metriche",
        "Visão geral de monitoramento": "Panoramica del monitoraggio",
        "Storage e PVCs": "Storage e PVC",
        "Armazenamento persistente": "Storage persistente",
        "Routes e TLS": "Route e TLS",
        "Configuração de Routes": "Configurazione delle Route",
        "Operadores (OLM)": "Operatori (OLM)",
        "Atualização de Operators": "Aggiornamento degli Operator",
        "ConfigMaps em aplicações": "ConfigMap nelle applicazioni",
        "Métricas de runtime (PodMetrics)": "Metriche di runtime (PodMetrics)",
        "Pipeline de métricas de recursos": "Pipeline delle metriche delle risorse",
        "Referência upstream de recursos": "Riferimento upstream sulle risorse",
        "Gerenciamento de recursos de Pods e containers": "Gestione delle risorse di Pod e container",
        "Referência primária para operação, networking, operadores e workloads.": "Riferimento principale per operazioni, networking, operatori e workload.",
        "Desenvolvimento e operação de aplicações em OpenShift.": "Sviluppo e gestione di applicazioni in OpenShift.",
        "Padrões de design para workloads em plataformas Kubernetes/OpenShift.": "Pattern di progettazione per workload su piattaforme Kubernetes/OpenShift.",
        "Dimensionamento de recursos, réplicas e capacidade de cluster.": "Dimensionamento delle risorse, repliche e capacità del cluster.",
        "Práticas complementares de confiabilidade e observabilidade.": "Pratiche complementari di affidabilità e osservabilità.",
        "Contexto histórico de orquestração em larga escala.": "Contesto storico dell'orchestrazione su larga scala.",
        "Ferramentas e métodos analíticos": "Strumenti e metodi analitici",
        "ferramenta open source para diagramas Kubernetes": "strumento open source per diagrammi Kubernetes",
        "Geração dos diagramas de arquitetura e comunicação a partir dos manifests YAML ingeridos pelo agente.": "Generazione dei diagrammi di architettura e comunicazione dai manifest YAML acquisiti dall'agente.",
        "Biblioteca utilizada na camada local de análise estatística e ML": "Libreria utilizzata nel livello locale di analisi statistica e ML",
        "padronização de features": "standardizzazione delle feature",
        "Detecção multivariada de anomalias em perfis de recursos": "Rilevamento multivariato delle anomalie nei profili delle risorse",
        "Agrupamento K-Means de workloads por vetor de recursos": "Raggruppamento K-Means dei workload per vettore di risorse",
        "Métodos estatísticos robustos": "Metodi statistici robusti",
        "distância ao centroide": "distanza dal centroide",
        "similaridade por cosseno": "similarità del coseno",
        "Análise offline sobre features numéricas estruturadas dos workloads": "Analisi offline sulle feature numeriche strutturate dei workload",
        "Executada localmente, sem LLM externo nem APIs de IA generativa.": "Eseguita localmente, senza LLM esterni né API di IA generativa.",
        "Documentação técnica": "Documentazione tecnica",
        "Documentação oficial": "Documentazione ufficiale",
        "complementar": "supplementare",
        "Referências bibliográficas": "Riferimenti bibliografici",
        "referência primária para operação, networking, operadores e workloads.": "riferimento principale per operazioni, networking, operatori e workload.",
        "Prioridade:": "Priorità:",
        "Lista consolidada": "Elenco consolidato",
        "Relatório de Assessment": "Rapporto di valutazione",
        "Namespace analisado": "Namespace analizzato",
        "Fonte dos dados": "Origine dei dati",
        "Data de geração": "Data di generazione",
        "Gerado por": "Generato da",
        "Sumário executivo": "Riepilogo esecutivo",
        "Inventário do namespace / aplicações": "Inventario del namespace / applicazioni",
        "Arquitetura reversa": "Architettura inversa",
        "Recursos de CPU e memória": "Risorse CPU e memoria",
        "Sugestões de configuração Kubernetes/OpenShift": "Suggerimenti di configurazione Kubernetes/OpenShift",
        "HPA (Horizontal Pod Autoscaler)": "HPA (Horizontal Pod Autoscaler)",
        "A configuração abaixo só reproduz valores explicitamente declarados no assessment. Snapshots pontuais não justificam novos limites de réplicas nem targets de utilização.": "La configurazione seguente riproduce solo i valori dichiarati esplicitamente nell'assessment. Gli snapshot puntuali non giustificano nuovi limiti di repliche né target di utilizzo.",
        "Nenhum HPA foi identificado. Os dados disponíveis não são suficientes para justificar `minReplicas`, `maxReplicas` ou targets de métricas.": "Non è stato identificato alcun HPA. I dati disponibili non sono sufficienti per giustificare `minReplicas`, `maxReplicas` o target delle metriche.",
        "O HPA existente não contém dados suficientes para gerar um exemplo configurável: são necessários `maxReplicas`, um alvo suportado e pelo menos um target percentual de CPU/memória com requests declarados. Os campos ausentes ou não verificáveis foram omitidos.": "L'HPA esistente non contiene dati sufficienti per generare un esempio configurabile: sono necessari `maxReplicas`, un target supportato e almeno un target percentuale di CPU/memoria con request dichiarati. I campi mancanti o non verificabili sono stati omessi.",
        "Justificativa: `maxReplicas`, o alvo, os targets percentuais e os requests foram encontrados no assessment; nenhum valor foi inferido. `minReplicas` só é incluído quando foi declarado.": "Motivazione: `maxReplicas`, il target, i target percentuali e i request sono stati trovati nell'assessment; non è stato dedotto alcun valore. `minReplicas` è incluso solo se dichiarato.",
        "Os valores sugeridos reproduzem apenas requests e limits declarados nos manifests do assessment. Métricas de uso são snapshots pontuais e não permitem calcular novos valores de sizing; campos não declarados são indicados como indisponíveis e omitidos do YAML.": "I valori suggeriti riproducono esclusivamente request e limit dichiarati nei manifest dell'assessment. Le metriche di utilizzo sono snapshot puntuali e non consentono di calcolare nuovi valori di dimensionamento; i campi non dichiarati sono indicati come non disponibili e omessi dal YAML.",
        "Nenhum workload/container com dados de recursos foi encontrado no assessment.": "Nessun workload/container con dati sulle risorse è stato trovato nell'assessment.",
        "Campo": "Campo",
        "Valor no assessment": "Valore nell'assessment",
        "Não declarado no assessment": "Non dichiarato nell'assessment",
        "Workload:": "Workload:",
        "Container:": "Container:",
        "Observabilidade (métricas, logs, monitoramento)": "Osservabilità (metriche, log, monitoraggio)",
        "ConfigMaps e dados sensíveis (secrets, chaves, certificados)": "ConfigMaps e dati sensibili (segreti, chiavi, certificati)",
        "Plano de ação": "Piano d'azione",
        "Referências utilizadas": "Riferimenti utilizzati",
        "Fontes de dados": "Fonti dei dati",
        "Workloads consolidados": "Workload consolidati",
        "Detalhamento por workload": "Dettagli del workload",
        "Placement observado": "Placement osservato",
        "Redistribuição sugerida do namespace": "Ridistribuzione suggerita del namespace",
        "Visualizações": "Visualizzazioni",
        "Secrets referenciados": "Secret referenziati",
        "Logs de pods (amostra)": "Log dei pod (campione)",
        "Comparativo request / limit / uso (snapshot)": "Confronto request / limit / uso (istantanea)",
        "Principais achados": "Risultati principali",
        "Scheduling e resiliência": "Scheduling e resilienza",
        "concentração de réplicas ou placement fora do pool esperado — avaliar nodeSelector, podAntiAffinity e topologySpreadConstraints.": "concentrazione di repliche o placement fuori dal pool previsto: valutare nodeSelector, podAntiAffinity e topologySpreadConstraints.",
        "Observabilidade (logs)": "Osservabilità (log)",
        "achado(s) em logs coletados — nível DEBUG dominante ou arquivos vazios.": "finding nei log raccolti: livello DEBUG dominante o file vuoti.",
        "Sinais ML locais": "Segnali ML locali",
        "indício(s) estatístico(s) complementar(es) — interpretar como hipóteses para investigação, não como defeitos confirmados.": "indicazioni statistiche supplementari: interpretarle come ipotesi da analizzare, non come difetti confermati.",
        "Workloads analisados": "Workload analizzati",
        "Worknodes considerados": "Worknode considerati",
        "Arquivos encontrados": "File trovati",
        "Arquivos processados": "File elaborati",
        "Arquivos ignorados": "File ignorati",
        "Erros de parsing": "Errori di parsing",
        "Camada ML local": "Livello ML locale",
        "ativada": "attivata",
        "desativada": "disattivata",
        "Nenhum dado disponível.": "Nessun dato disponibile.",
        "Nenhuma": "Nessuna",
        "indisponível": "non disponibile",
        "Observação": "Nota",
        "Métrica": "Metrica",
        "Valor": "Valore",
        "Quantidade": "Quantità",
        "Réplicas": "Repliche",
        "Serviço destino": "Servizio di destinazione",
        "Tipo": "Tipo",
        "Seletor": "Selettore",
        "Evidências": "Evidenze",
        "Evidência": "Evidenza",
        "Análise": "Analisi",
        "Impacto potencial": "Impatto potenziale",
        "Recomendação": "Raccomandazione",
        "Limitação": "Limitazione",
        "Origem dos dados": "Origine dei dati",
        "Confiança": "Affidabilità",
        "Severidade": "Gravità",
        "Referências": "Riferimenti",
        "Referência": "Riferimento",
        "Relevância": "Rilevanza",
        "Tema": "Argomento",
        "Descrição": "Descrizione",
        "Termos técnicos": "Termini tecnici",
    },
}

_PATTERN_TRANSLATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "pt-BR": (
        (
            r"\*\*Events Warning\*\*: (\d+) grupo\(s\) de eventos de alta severidade \(HPA, volume, crash/OOM\)\.",
            r"**Eventos Warning**: total de grupos de eventos de alta severidade: \1 (HPA, volume, crash/OOM).",
        ),
        (
            r"O namespace (`[^`]+`) concentra \*\*(\d+) workloads\*\* em \*\*(\d+) grupo\(s\) de aplicação\*\*\.",
            r"O namespace \1 concentra **\2 workloads**. Grupos de aplicação: **\3**.",
        ),
        (
            r"(\d+) workload\(s\) com papel de ([^;.\n]+); acoplados por ([^.]+)\.",
            r"Workloads: \1; papel: \2; acoplados por \3.",
        ),
        (
            r"(\d+) workload\(s\) com papel de ([^.\n]+)\.",
            r"Workloads: \1; papel: \2.",
        ),
        (
            r"(\d+) workload\(s\) do grupo (`[^`]+`) sem chamadas de Service evidenciadas entre si\.",
            r"Workloads: \1; grupo: \2; sem chamadas de Service evidenciadas entre eles.",
        ),
    ),
    "en-US": (
        (
            r"O namespace (`[^`]+`) foi analisado com \*\*(\d+) (?:workload\(s\)|workloads)\*\* "
            r"e \*\*(\d+) (?:nó\(s\) worker|nós worker)\*\* no dump coletado\. Foram registrados "
            r"\*\*(\d+) findings\*\*",
            r"The namespace \1 was analyzed with **\2 workloads** and **\3 worker nodes** "
            r"in the collected dump. **\4 findings** were recorded",
        ),
        (r"_… e mais (\d+) arquivo\(s\)_", r"_… and \1 more files_"),
    ),
    "es-ES": (
        (
            r"O namespace (`[^`]+`) foi analisado com \*\*(\d+) (?:workload\(s\)|workloads)\*\* "
            r"e \*\*(\d+) (?:nó\(s\) worker|nós worker)\*\* no dump coletado\. Foram registrados "
            r"\*\*(\d+) findings\*\*",
            r"El namespace \1 se analizó con **\2 workloads** y **\3 nodos worker** "
            r"en el volcado recopilado. Se registraron **\4 hallazgos**",
        ),
        (r"_… e mais (\d+) arquivo\(s\)_", r"_… y \1 archivos más_"),
    ),
    "it-IT": (
        (
            r"O namespace (`[^`]+`) foi analisado com \*\*(\d+) (?:workload\(s\)|workloads)\*\* "
            r"e \*\*(\d+) (?:nó\(s\) worker|nós worker)\*\* no dump coletado\. Foram registrados "
            r"\*\*(\d+) findings\*\*",
            r"Il namespace \1 è stato analizzato con **\2 workload** e **\3 nodi worker** "
            r"nel dump raccolto. Sono stati registrati **\4 finding**",
        ),
        (
            r"_… e mais (\d+) arquivo\(s\)_",
            r"_… e altri \1 file_",
        ),
        (
            r"(\d+) workload\(s\) com papel de ([^;]+); acoplados por ([^.]+)\.",
            r"\1 workload con ruolo \2; collegati tramite \3.",
        ),
        (
            r"(\d+) workload\(s\) do grupo (`[^`]+`) sem chamadas de Service "
            r"evidenciadas entre si\.",
            r"\1 workload del gruppo \2 senza chiamate Service rilevate tra loro.",
        ),
        (
            r"O namespace (`[^`]+`) concentra \*\*(\d+) workloads\*\* em "
            r"\*\*(\d+) grupo\(s\) de aplicação\*\*\.",
            r"Il namespace \1 concentra **\2 workload** in **\3 gruppi applicativi**.",
        ),
        (
            r"O namespace (`[^`]+`) concentra (\d+) workloads em grupos de "
            r"aplicação distintos\.",
            r"Il namespace \1 concentra \2 workload in gruppi applicativi distinti.",
        ),
        (
            r"Os logs de (`[^`]+`) mostram falha de resolução de DNS/Service interno "
            r"\(([^)]+)\), sugerindo serviço ausente ou ordem de inicialização incorreta\.",
            r"I log di \1 mostrano un errore di risoluzione DNS/Service interno "
            r"(\2), che suggerisce un servizio assente o un ordine di avvio errato.",
        ),
        (
            r"Os logs de (`[^`]+`) registram respostas HTTP 5xx em endpoints de API "
            r"do namespace, indicando falha de processamento interno ou dependência "
            r"(?:indisponível|non disponibile)\.",
            r"I log di \1 registrano risposte HTTP 5xx negli endpoint API del namespace, "
            r"indicando un errore di elaborazione interno o una dipendenza non disponibile.",
        ),
        (
            r"O workload (`[^`]+`) registra autenticação (`[^`]+`) para conexões locais "
            r"no PostgreSQL; isso reduz a segurança de autenticação do banco em contexto local\.",
            r"Il workload \1 registra l'autenticazione \2 per le connessioni locali in "
            r"PostgreSQL; ciò riduce la sicurezza dell'autenticazione del database nel "
            r"contesto locale.",
        ),
    ),
}


def validate_locale(language: object) -> str:
    """Validate an exact, case-sensitive supported BCP 47 locale."""
    if not isinstance(language, str) or language not in SUPPORTED_LOCALES:
        received = repr(language)
        raise ConfigurationError(
            f"Locale não suportado recebido de /system-settings: {received}. "
            "Informe exatamente um destes locales: "
            + ", ".join(SUPPORTED_LOCALES)
        )
    return language


def report_intro_message(key: str, locale: str) -> str:
    """Return a localized fixed report-introduction message."""
    locale = validate_locale(locale)
    translations = REPORT_INTRO_MESSAGES[key]
    if locale == "pt-BR":
        return key
    index = ("en-US", "es-ES", "it-IT").index(locale)
    return translations[index]


def _system_settings_endpoint(url: str | None = None) -> str:
    base_url = (
        url
        or os.getenv("SYSTEM_SETTINGS_URL", "").strip()
        or os.getenv("KUBEOPTIX_SYSTEM_SETTINGS_URL", "").strip()
        or SYSTEM_SETTINGS_BASE_URL
    ).rstrip("/")
    if base_url.endswith(SYSTEM_SETTINGS_PATH):
        return base_url
    return f"{base_url}{SYSTEM_SETTINGS_PATH}"


def resolve_system_locale(*, url: str | None = None, timeout: float = 5.0) -> str:
    """Read and validate the report locale from the system-settings service."""
    endpoint = _system_settings_endpoint(url)
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            response = client.get(endpoint, headers={"Accept": "application/json"})
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPStatusError as exc:
        body = exc.response.content.decode("utf-8", errors="replace").strip()
        detail = f": {body}" if body else ""
        if exc.response.status_code == 404:
            detail += (
                ". Verifique SYSTEM_SETTINGS_URL e se as configurações do sistema "
                "foram criadas na configurations API. Configure language com um "
                "locale suportado: " + ", ".join(SUPPORTED_LOCALES)
            )
        raise ConfigurationError(
            f"Falha ao consultar {endpoint} (HTTP {exc.response.status_code}){detail}"
        ) from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        raise ConfigurationError(
            f"Não foi possível acessar {endpoint}: {exc}"
        ) from exc
    except (OSError, TimeoutError, json.JSONDecodeError) as exc:
        raise ConfigurationError(
            f"Não foi possível consultar {endpoint}: {exc}"
        ) from exc
    if not isinstance(payload, Mapping):
        raise ConfigurationError("Resposta de /system-settings inválida.")
    return validate_locale(payload.get("language"))


def babel_language(locale: str) -> str:
    return _BABEL_LANGUAGES[validate_locale(locale)]


def format_locale_number(value: int | float | Decimal, locale: str, *, decimals: int = 2) -> str:
    """Format a number without changing process-global locale settings."""
    validate_locale(locale)
    if decimals < 0:
        raise ValueError("decimals must be non-negative")
    formatted = f"{value:,.{decimals}f}"
    if locale != "en-US":
        formatted = formatted.translate(str.maketrans({",": ".", ".": ","}))
    return formatted


def format_locale_percent(value: int | float | Decimal, locale: str, *, decimals: int = 2) -> str:
    return f"{format_locale_number(value, locale, decimals=decimals)}%"


def format_locale_datetime(value: datetime, locale: str) -> str:
    validate_locale(locale)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must include a timezone")
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def pluralize(locale: str, count: int, singular: str, plural: str | None = None) -> str:
    """Return a localized noun for a count without parenthesized plural forms."""
    locale = validate_locale(locale)
    if count == 1:
        return singular
    if plural:
        return plural
    forms = {
        "pt-BR": {"nó": "nós", "workload": "workloads", "finding": "findings", "container": "containers", "pod": "pods"},
        "en-US": {"node": "nodes", "workload": "workloads", "finding": "findings", "container": "containers", "pod": "pods"},
        "es-ES": {"nodo": "nodos", "nó": "nodos", "workload": "workloads", "finding": "hallazgos", "container": "contenedores", "pod": "pods"},
        "it-IT": {"nodo": "nodi", "nó": "nodi", "workload": "workload", "finding": "risultati", "container": "container", "pod": "pod"},
    }
    return forms[locale].get(singular, f"{singular}s")


def semantic_label(semantic: str, locale: str) -> str:
    key = semantic.lower()
    aliases = {
        "info": "low", "ml": "low", "on": "enabled",
        "missing": "unavailable", "na": "unavailable",
    }
    key = aliases.get(key, key)
    token, labels = SEMANTIC_TOKENS[key]
    return f"{token} {labels[validate_locale(locale)]}"


def _sub_report_text(
    pattern: str,
    replacement: str,
    content: str,
    *,
    literal: bool = False,
    allowed_inline: str | None = None,
) -> str:
    if not re.search(pattern, content):
        return content
    protected = tuple(
        re.finditer(r"```[^\n]*\n[\s\S]*?```|`[^`\n]*`|https?://[^\s)>]+", content)
    )

    def replace(match: re.Match[str]) -> str:
        for span in protected:
            if span.start() > match.start():
                break
            if span.start() < match.start() and match.end() <= span.end():
                if allowed_inline is not None and span.group() == f"`{allowed_inline}`":
                    break
                return match.group()
        return replacement if literal else match.expand(replacement)

    return re.sub(pattern, replace, content)


def _replace_catalog_entry(content: str, source: str, target: str) -> str:
    if source not in content:
        return content
    pattern = re.escape(source)
    if source[0].isalnum():
        pattern = rf"(?<!\w){pattern}"
    if source[-1].isalnum():
        pattern = rf"{pattern}(?!\w)"
    allowed_inline = (
        source if source in ("Não declarado no assessment", "todos os nós coletados") else None
    )
    return _sub_report_text(pattern, target, content, literal=True, allowed_inline=allowed_inline)


def translate_report(content: str, locale: str) -> str:
    """Translate user-facing report fragments while preserving technical values."""
    locale = validate_locale(locale)
    if locale != "en-US":
        certificate_index = ("pt-BR", "es-ES", "it-IT").index(locale)
        certificate_patterns = (
            (
                r"Digital certificate (`[^`]+`) was classified as ([A-Z_]+) risk, with quantum resistance ([A-Z_]+)\.",
                (
                    r"O certificado digital \1 foi classificado com risco \2 e resistência quântica \3.",
                    r"El certificado digital \1 se clasificó con riesgo \2 y resistencia cuántica \3.",
                    r"Il certificato digitale \1 è stato classificato con rischio \2 e resistenza quantistica \3.",
                ),
            ),
            (
                r"The certificate expires within (\d+) days\.",
                (
                    r"O certificado expira em até \1 dias.",
                    r"El certificado caduca en un plazo de \1 días.",
                    r"Il certificato scade entro \1 giorni.",
                ),
            ),
        )
        for pattern, replacements in certificate_patterns:
            content = _sub_report_text(pattern, replacements[certificate_index], content)

    for pattern, replacement in _PATTERN_TRANSLATIONS[locale]:
        content = _sub_report_text(pattern, replacement, content)
    if locale == "pt-BR":
        content = _sub_report_text(
            r"K-Means \(k=(\d+)\) agrupou os 1 workloads do namespace em perfis numéricos: ([^\n]+)",
            r"K-Means (k=\1) agrupou 1 workload do namespace em perfis numéricos: \2",
            content,
        )
    if locale != "pt-BR":
        index = ("en-US", "es-ES", "it-IT").index(locale)
        for pattern, replacements in REPORT_PATTERNS:
            content = _sub_report_text(pattern, replacements[index], content)
        single_workload_patterns = (
            (
                r"K-Means \(k=(\d+)\) grouped the 1 namespace workloads into numerical profiles: ([^\n]+)",
                r"K-Means (k=\1) grouped 1 namespace workload into numerical profiles: \2",
            ),
            (
                r"K-Means \(k=(\d+)\) agrupó los 1 workloads del namespace en perfiles numéricos: ([^\n]+)",
                r"K-Means (k=\1) agrupó 1 workload del namespace en perfiles numéricos: \2",
            ),
            (
                r"K-Means \(k=(\d+)\) ha raggruppato i 1 workload del namespace in profili numerici: ([^\n]+)",
                r"K-Means (k=\1) ha raggruppato 1 workload del namespace in profili numerici: \2",
            ),
        )
        single_workload_pattern, single_workload_replacement = single_workload_patterns[index]
        content = _sub_report_text(
            single_workload_pattern, single_workload_replacement, content,
        )
        pool_descriptions = (
            r"`selector=all collected nodes, nodes=\1`",
            r"`selector=todos los nodos recopilados, nodos=\1`",
            r"`selector=tutti i nodi raccolti, nodi=\1`",
        )
        content = _sub_report_text(
            r"`selector=todos os nós coletados, nós=(\d+)`",
            pool_descriptions[index],
            content,
        )
        content = _sub_report_text(
            r"`(selector=[^`\n]+), nós=(\d+)`",
            (
                r"`\1, nodes=\2`",
                r"`\1, nodos=\2`",
                r"`\1, nodi=\2`",
            )[index],
            content,
        )
    translations = dict(_TRANSLATIONS[locale])
    if locale != "pt-BR":
        translations.update({source: targets[index] for source, targets in REPORT_MESSAGES.items()})
    if locale != "en-US":
        translations.update({
            source: targets[certificate_index]
            for source, targets in CERTIFICATE_FINDING_MESSAGES.items()
        })
    for source, target in sorted(translations.items(), key=lambda item: len(item[0]), reverse=True):
        content = _replace_catalog_entry(content, source, target)

    enum_labels = {
        "pt-BR": {
            "matched": "correspondente", "unmatched": "sem correspondência",
            "routes_to": "encaminha para", "publishes_endpoints": "publica endpoints",
            "selects": "seleciona", "Admitted": "Admitida",
            "Unknown": "Desconhecido", "AtLatestKnown": "Na versão mais recente conhecida",
            "UpgradeAvailable": "Atualização disponível", "Succeeded": "Concluído",
            "Copied": "Copiado",
        },
        "en-US": {
            "matched": "matched", "unmatched": "unmatched",
            "routes_to": "routes to", "publishes_endpoints": "publishes endpoints",
            "selects": "selects", "Admitted": "Admitted",
            "Unknown": "Unknown", "AtLatestKnown": "At latest known",
            "UpgradeAvailable": "Upgrade available", "Succeeded": "Succeeded",
            "Copied": "Copied",
        },
        "es-ES": {
            "matched": "correspondiente", "unmatched": "sin correspondencia",
            "routes_to": "redirige a", "publishes_endpoints": "publica endpoints",
            "selects": "selecciona", "Admitted": "Admitida",
            "Unknown": "Desconocido", "AtLatestKnown": "En la última versión conocida",
            "UpgradeAvailable": "Actualización disponible", "Succeeded": "Correcto",
            "Copied": "Copiado",
        },
        "it-IT": {
            "matched": "corrispondente", "unmatched": "senza corrispondenza",
            "routes_to": "indirizza a", "publishes_endpoints": "pubblica endpoint",
            "selects": "seleziona", "Admitted": "Amessa",
            "Unknown": "Sconosciuto", "AtLatestKnown": "Alla versione più recente nota",
            "UpgradeAvailable": "Aggiornamento disponibile", "Succeeded": "Completato",
            "Copied": "Copiato",
        },
    }[locale]
    protected = tuple(re.finditer(r"```[\s\S]*?```|`[^`\n]*`", content))

    def replace_enum(match: re.Match[str]) -> str:
        for span in protected:
            if span.start() > match.start():
                break
            if span.start() <= match.start() and match.end() <= span.end():
                return match.group()
        return enum_labels.get(match.group(), match.group())

    enum_pattern = re.compile(
        r"\b(?:matched|unmatched|routes_to|publishes_endpoints|selects|Admitted|"
        r"Unknown|AtLatestKnown|UpgradeAvailable|Succeeded|Copied)\b"
    )
    content = enum_pattern.sub(replace_enum, content)

    residual_labels = {
        "pt-BR": {
            "WorkNodes": "Nós Worker", "WorkNodes considerados": "Nós Worker considerados",
            "Worknodes": "Worknodes", "Relação": "Relação", "Estado": "Estado",
            "Saturação de ResourceQuota": "Saturação de ResourceQuota",
            "incomplete": "incompleto",
        },
        "en-US": {
            "WorkNodes": "Worker Nodes", "WorkNodes considerados": "Worker Nodes considered",
            "Worknodes": "Worker nodes", "Relação": "Relation", "Estado": "State",
            "Saturação de ResourceQuota": "ResourceQuota Saturation",
            "incomplete": "incomplete",
        },
        "es-ES": {
            "WorkNodes": "Nodos Worker", "WorkNodes considerados": "Nodos Worker considerados",
            "Worknodes": "Nodos worker", "Relação": "Relación", "Estado": "Estado",
            "Saturação de ResourceQuota": "Saturación de ResourceQuota",
            "incomplete": "incompleto",
        },
        "it-IT": {
            "WorkNodes": "Nodi Worker", "WorkNodes considerados": "Nodi Worker considerati",
            "Worknodes": "Nodi worker", "Relação": "Relazione", "Estado": "Stato",
            "Saturação de ResourceQuota": "Saturazione della ResourceQuota",
            "incomplete": "incompleto",
        },
    }[locale]
    for source, target in residual_labels.items():
        content = content.replace(source, target)

    for severity, localized in (
        ("CRITICAL", enum_labels.get("CRITICAL")),
        ("HIGH", enum_labels.get("HIGH")),
        ("MEDIUM", enum_labels.get("MEDIUM")),
    ):
        if localized:
            content = re.sub(rf"\b(\d+)\s+{severity}\b", rf"\1 {localized}", content)
    if locale == "pt-BR":
        content = re.sub(r"\b(\d+)\s+CRITICAL\b", r"\1 CRÍTICO", content)
        content = re.sub(r"\b(\d+)\s+HIGH\b", r"\1 ALTO", content)
        content = re.sub(r"\b(\d+)\s+MEDIUM\b", r"\1 MÉDIO", content)
    elif locale == "es-ES":
        content = re.sub(r"\b(\d+)\s+CRITICAL\b", r"\1 CRÍTICO", content)
        content = re.sub(r"\b(\d+)\s+HIGH\b", r"\1 ALTO", content)
        content = re.sub(r"\b(\d+)\s+MEDIUM\b", r"\1 MEDIO", content)
    elif locale == "it-IT":
        content = re.sub(r"\b(\d+)\s+CRITICAL\b", r"\1 CRITICO", content)
        content = re.sub(r"\b(\d+)\s+HIGH\b", r"\1 ALTO", content)
        content = re.sub(r"\b(\d+)\s+MEDIUM\b", r"\1 MEDIO", content)

    if locale == "pt-BR":
        content = re.sub(r"\bworkload\(s\)", "workload", content)
        content = re.sub(r"\bfinding\(s\)", "finding", content)
        content = re.sub(r"\bcontainer\(s\)", "container", content)
        content = re.sub(r"\bnó\(s\)", "nó", content)
        content = re.sub(r"\bNamespace\(s\)", "Namespace", content)
        content = re.sub(r"\b([^\s`]+)\(s\)", r"\1", content)
        content = re.sub(r"\b([^\s`]+)\(is\)", r"\1", content)
        content = re.sub(r"\b1 workloads\b", "1 workload", content)
        content = re.sub(r"\b1 containers\b", "1 container", content)
        content = re.sub(r"\b1 findings\b", "1 finding", content)
        content = re.sub(r"\b1 nós\b", "1 nó", content)
    elif locale == "en-US":
        content = re.sub(r"\b([^\s`]+)\(s\)", r"\1", content)
        content = re.sub(r"\b(\w+)\(es\)", r"\1", content)
    elif locale == "es-ES":
        content = re.sub(r"\b([^\s`]+)\(s\)", r"\1", content)
        content = re.sub(r"\b([^\s`]+)\(es\)", r"\1", content)
    elif locale == "it-IT":
        content = re.sub(r"\b([^\s`]+)\(s\)", r"\1", content)

    no_app_labels = {
        "pt-BR": "workloads sem label de aplicação",
        "en-US": "unlabeled workloads",
        "es-ES": "cargas sin etiqueta de aplicación",
        "it-IT": "workload senza etichetta applicazione",
    }
    content = content.replace("__no_app__", no_app_labels[locale]).replace("_no_app_", no_app_labels[locale])

    for english, key in (
        ("CRITICAL", "critical"),
        ("HIGH", "high"),
        ("MEDIUM", "medium"),
        ("LOW", "low"),
    ):
        if locale != "en-US":
            label = SEMANTIC_TOKENS[key][1][locale]
            content = re.sub(rf"\b{english}\b", label, content)

    if locale == "pt-BR":
        content = re.sub(r"\b(\d+) pod\b", lambda m: f"{m.group(1)} {'pod' if m.group(1) == '1' else 'pods'}", content)
        content = re.sub(r"\b(\d+) pod\(s\)\b", lambda m: f"{m.group(1)} {'pod' if m.group(1) == '1' else 'pods'}", content)
        content = re.sub(r"\b(\d+) unidade\(s\)\b", lambda m: f"{m.group(1)} {'unidade' if m.group(1) == '1' else 'unidades'}", content)
        content = re.sub(r"\b(\d+) indício\(s\) estatístico\(s\)\b", lambda m: f"{m.group(1)} {'indício estatístico' if m.group(1) == '1' else 'indícios estatísticos'}", content)
        content = re.sub(r"\b1 coletadas\b", "1 coletada", content)
        content = re.sub(r"\b1 indisponíveis\b", "1 indisponível", content)
    elif locale == "es-ES":
        content = re.sub(r"\b(\d+) pod\(s\)\b", lambda m: f"{m.group(1)} {'pod' if m.group(1) == '1' else 'pods'}", content)
        content = re.sub(r"\b(\d+) unidad\(es\)\b", lambda m: f"{m.group(1)} {'unidad' if m.group(1) == '1' else 'unidades'}", content)
        content = re.sub(r"\b1 recopiladas\b", "1 recopilada", content)
        content = re.sub(r"\b1 no disponibles\b", "1 no disponible", content)
    elif locale == "it-IT":
        content = re.sub(r"\b(\d+) pod\(s\)\b", lambda m: f"{m.group(1)} {'pod' if m.group(1) == '1' else 'pod'}", content)
        content = re.sub(r"\b(\d+) unità\b", lambda m: f"{m.group(1)} unità", content)
        content = re.sub(r"\b1 raccolte\b", "1 raccolta", content)
        content = re.sub(r"\b1 non disponibili\b", "1 non disponibile", content)

    # Remove accidental count suffix duplication in every supported language.
    suffixes = r"(ocorrências|occurrences|ocurrencias|occorrenze)"
    content = re.sub(
        rf"\((\d+) {suffixes}\)\s*\(\d+ {suffixes}\)",
        lambda m: f"({m.group(1)} {m.group(2)})",
        content,
    )

    return content
