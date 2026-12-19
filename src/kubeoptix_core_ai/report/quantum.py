"""Conservative, localized presentation of a single quantum evidence snapshot."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.quantum import HndlDeclarations, QuantumEvidence, TLSProbeObservation

_TEXT = {
    "en-US": (
        "Quantum readiness evidence", "Overall and all dimensions: INSUFFICIENT EVIDENCE",
        "Scope and collection", "Selected collection", "Certificate collection status",
        "Missing or ambiguous snapshot; no quantum readiness can be established.",
        "Criteria, complete scope and independent verification were not provided. Operator declarations are assertions, not independently verified evidence.",
        "Dimension", "Classification", "Evidence / gap", "INSUFFICIENT EVIDENCE",
        "Scope, clients, servers and integrations", "Inventory and applicability are incomplete.",
        "TLS key exchange and authentication", "Each observation is one collector OpenSSL connection, not an interoperability or PQC test.",
        "Certificates and PKI operations", "Certificate metadata does not verify issuance, distribution, renewal, revocation or trust.",
        "Policy and key protection", "Applicable policy and key protection must be independently verified.",
        "Interoperability, performance, monitoring and recovery", "Tests and coverage must be independently verified.",
        "Routes and TLS observations", "Route", "Host", "Termination", "Status", "Protocol", "Cipher", "Key exchange", "Verification error",
        "Collector TLS client", "TLS probe summary", "Pods and container images", "Pod", "Container", "Image", "Image ID",
        "HNDL declarations (separate from readiness)", "Object", "Annotations", "Operator file", "Conflict",
        "HNDL impact cannot be determined without data classification, exposure and confidentiality requirements. Conflicting declarations require resolution.",
        "yes", "no", "unknown", "Operator-declared evidence (not independently verified)", "Category", "Subject", "Source", "Observed at", "Details", "References",
        "Some free-text details or references are withheld to avoid exposing secrets; inspect the source evidence securely.",
        "Prioritized next tests", "1. Define scope, applicable policy and acceptance criteria; resolve missing evidence and declaration conflicts.",
        "2. Test each client/server connection and its key exchange, authentication and certificate chain; record the exact configurations.",
        "3. Verify PKI lifecycle, key protection, interoperability, performance, monitoring and recovery; independently validate operator references.",
        "4. Assess HNDL using declared data classification, actual exposure and required confidentiality duration.",
        "No entries recorded.", "Snapshot is selected by collected_at; certificate entries come only from that snapshot.",
        "Collection limitations", "Collection limitations are available in the source evidence; free text is withheld to avoid disclosing secrets.",
        "Signature and public-key components are assessed separately; a signature alone does not establish key-exchange or connection security.",
        "Certificate signature", "Certificate public key",
        "Declaration coverage (presence only, not completeness or verification)",
        "Failure reason", "Additional unverified observations",
        "This additional observation does not authenticate the server and may reach a different backend.",
    ),
    "pt-BR": (
        "Evidências de prontidão quântica", "Conclusão geral e todas as dimensões: EVIDÊNCIA INSUFICIENTE",
        "Escopo e coleta", "Coleta selecionada", "Estado da coleta de certificados",
        "Coleta ausente ou ambígua; não é possível determinar a prontidão quântica.",
        "Critérios, escopo completo e verificação independente não foram fornecidos. Declarações do operador são afirmações não verificadas independentemente.",
        "Dimensão", "Classificação", "Evidência / lacuna", "EVIDÊNCIA INSUFICIENTE",
        "Escopo, clientes, servidores e integrações", "Inventário e aplicabilidade incompletos.",
        "Troca de chaves e autenticação TLS", "Cada observação é uma conexão OpenSSL do coletor, não um teste de interoperabilidade ou PQC.",
        "Certificados e operações de PKI", "Metadados de certificados não verificam emissão, distribuição, renovação, revogação ou confiança.",
        "Política e proteção de chaves", "A política aplicável e a proteção de chaves exigem verificação independente.",
        "Interoperabilidade, desempenho, monitoramento e recuperação", "Testes e cobertura exigem verificação independente.",
        "Routes e observações TLS", "Route", "Host", "Terminação", "Estado", "Protocolo", "Cipher", "Troca de chaves", "Erro de verificação",
        "Cliente TLS do coletor", "Resumo das sondagens TLS", "Pods e imagens dos containers", "Pod", "Container", "Imagem", "ID da imagem",
        "Declarações HNDL (separadas da prontidão)", "Objeto", "Anotações", "Arquivo do operador", "Conflito",
        "O impacto HNDL não pode ser determinado sem classificação dos dados, exposição e requisitos de confidencialidade. Conflitos exigem resolução.",
        "sim", "não", "desconhecido", "Evidências declaradas pelo operador (não verificadas independentemente)", "Categoria", "Objeto", "Origem", "Data da observação", "Detalhes", "Referências",
        "Alguns detalhes ou referências em texto livre foram omitidos para evitar exposição de segredos; consulte a evidência original com segurança.",
        "Próximos testes prioritários", "1. Definir escopo, política aplicável e critérios de aceitação; resolver lacunas e conflitos de declarações.",
        "2. Testar cada conexão cliente/servidor, troca de chaves, autenticação e cadeia de certificados; registrar as configurações.",
        "3. Verificar o ciclo de vida da PKI, proteção de chaves, interoperabilidade, desempenho, monitoramento e recuperação; validar referências independentemente.",
        "4. Avaliar HNDL usando classificação declarada, exposição real e duração necessária da confidencialidade.",
        "Nenhum registro disponível.", "A coleta é selecionada por collected_at; certificados provêm apenas dessa coleta.",
        "Limitações da coleta", "As limitações estão na evidência original; texto livre foi omitido para evitar exposição de segredos.",
        "Assinatura e chave pública são componentes distintos; a assinatura não comprova a segurança da troca de chaves ou da conexão.",
        "Assinatura do certificado", "Chave pública do certificado",
        "Cobertura de declarações (apenas presença; não comprova completude nem verificação)",
        "Motivo da falha", "Observações adicionais não verificadas",
        "Esta observação adicional não autentica o servidor e pode alcançar outro backend.",
    ),
    "es-ES": (
        "Evidencias de preparación cuántica", "Conclusión general y todas las dimensiones: EVIDENCIA INSUFICIENTE",
        "Alcance y recopilación", "Recopilación seleccionada", "Estado de recopilación de certificados",
        "Recopilación ausente o ambigua; no se puede determinar la preparación cuántica.",
        "No se proporcionaron criterios, alcance completo ni verificación independiente. Las declaraciones del operador no están verificadas independientemente.",
        "Dimensión", "Clasificación", "Evidencia / brecha", "EVIDENCIA INSUFICIENTE",
        "Alcance, clientes, servidores e integraciones", "Inventario y aplicabilidad incompletos.",
        "Intercambio de claves y autenticación TLS", "Cada observación es una conexión OpenSSL del colector, no una prueba de interoperabilidad o PQC.",
        "Certificados y operaciones de PKI", "Los metadatos de certificados no verifican emisión, distribución, renovación, revocación ni confianza.",
        "Política y protección de claves", "La política aplicable y la protección de claves requieren verificación independiente.",
        "Interoperabilidad, rendimiento, monitorización y recuperación", "Las pruebas y su cobertura requieren verificación independiente.",
        "Routes y observaciones TLS", "Route", "Host", "Terminación", "Estado", "Protocolo", "Cifrado", "Intercambio de claves", "Error de verificación",
        "Cliente TLS del colector", "Resumen de sondeos TLS", "Pods e imágenes de contenedores", "Pod", "Contenedor", "Imagen", "ID de imagen",
        "Declaraciones HNDL (separadas de la preparación)", "Objeto", "Anotaciones", "Archivo del operador", "Conflicto",
        "El impacto HNDL no puede determinarse sin clasificación de datos, exposición y requisitos de confidencialidad. Los conflictos requieren resolución.",
        "sí", "no", "desconocido", "Evidencias declaradas por el operador (sin verificación independiente)", "Categoría", "Objeto", "Origen", "Fecha de observación", "Detalles", "Referencias",
        "Se omiten algunos detalles o referencias de texto libre para evitar exponer secretos; consulte la evidencia original de forma segura.",
        "Próximas pruebas prioritarias", "1. Definir alcance, política aplicable y criterios de aceptación; resolver brechas y conflictos.",
        "2. Probar cada conexión cliente/servidor, intercambio de claves, autenticación y cadena de certificados; registrar configuraciones.",
        "3. Verificar el ciclo de vida de PKI, protección de claves, interoperabilidad, rendimiento, monitorización y recuperación; validar referencias independientemente.",
        "4. Evaluar HNDL usando clasificación declarada, exposición real y duración requerida de confidencialidad.",
        "No hay registros.", "La recopilación se selecciona por collected_at; los certificados provienen solo de esa recopilación.",
        "Limitaciones de la recopilación", "Las limitaciones están en la evidencia original; se omite texto libre para evitar exponer secretos.",
        "La firma y la clave pública son componentes distintos; la firma no demuestra la seguridad del intercambio de claves ni de la conexión.",
        "Firma del certificado", "Clave pública del certificado",
        "Cobertura de declaraciones (solo presencia; no demuestra completitud ni verificación)",
        "Motivo del fallo", "Observaciones adicionales no verificadas",
        "Esta observación adicional no autentica al servidor y puede alcanzar otro backend.",
    ),
    "it-IT": (
        "Evidenze di preparazione quantistica", "Conclusione generale e tutte le dimensioni: EVIDENZA INSUFFICIENTE",
        "Ambito e raccolta", "Raccolta selezionata", "Stato della raccolta dei certificati",
        "Raccolta assente o ambigua; non è possibile determinare la preparazione quantistica.",
        "Criteri, ambito completo e verifica indipendente non sono stati forniti. Le dichiarazioni dell'operatore non sono verificate indipendentemente.",
        "Dimensione", "Classificazione", "Evidenza / lacuna", "EVIDENZA INSUFFICIENTE",
        "Ambito, client, server e integrazioni", "Inventario e applicabilità incompleti.",
        "Scambio di chiavi e autenticazione TLS", "Ogni osservazione è una connessione OpenSSL del raccoglitore, non un test di interoperabilità o PQC.",
        "Certificati e operazioni PKI", "I metadati dei certificati non verificano emissione, distribuzione, rinnovo, revoca o fiducia.",
        "Politica e protezione delle chiavi", "La politica applicabile e la protezione delle chiavi richiedono verifica indipendente.",
        "Interoperabilità, prestazioni, monitoraggio e ripristino", "Test e copertura richiedono verifica indipendente.",
        "Route e osservazioni TLS", "Route", "Host", "Terminazione", "Stato", "Protocollo", "Cifratura", "Scambio di chiavi", "Errore di verifica",
        "Client TLS del raccoglitore", "Riepilogo sonde TLS", "Pod e immagini dei container", "Pod", "Container", "Immagine", "ID immagine",
        "Dichiarazioni HNDL (separate dalla preparazione)", "Oggetto", "Annotazioni", "File dell'operatore", "Conflitto",
        "L'impatto HNDL non è determinabile senza classificazione dei dati, esposizione e requisiti di riservatezza. I conflitti richiedono risoluzione.",
        "sì", "no", "sconosciuto", "Evidenze dichiarate dall'operatore (non verificate indipendentemente)", "Categoria", "Oggetto", "Origine", "Data osservazione", "Dettagli", "Riferimenti",
        "Alcuni dettagli o riferimenti liberi sono omessi per evitare la divulgazione di segreti; consultare la fonte in sicurezza.",
        "Prossimi test prioritari", "1. Definire ambito, politica applicabile e criteri di accettazione; risolvere lacune e conflitti.",
        "2. Testare ogni connessione client/server, scambio di chiavi, autenticazione e catena dei certificati; registrare le configurazioni.",
        "3. Verificare ciclo di vita PKI, protezione delle chiavi, interoperabilità, prestazioni, monitoraggio e ripristino; validare i riferimenti indipendentemente.",
        "4. Valutare HNDL usando classificazione dichiarata, esposizione effettiva e durata richiesta della riservatezza.",
        "Nessun dato registrato.", "La raccolta è selezionata per collected_at; i certificati provengono solo da tale raccolta.",
        "Limitazioni della raccolta", "Le limitazioni sono nella fonte; il testo libero è omesso per evitare la divulgazione di segreti.",
        "Firma e chiave pubblica sono componenti distinti; la firma non dimostra la sicurezza dello scambio di chiavi o della connessione.",
        "Firma del certificato", "Chiave pubblica del certificato",
        "Copertura delle dichiarazioni (sola presenza; non dimostra completezza o verifica)",
        "Motivo dell'errore", "Osservazioni aggiuntive non verificate",
        "Questa osservazione aggiuntiva non autentica il server e può raggiungere un backend diverso.",
    ),
}

# Each value is indexed by the English text, keeping translations aligned.
_KEYS = _TEXT["en-US"]
_SENSITIVE = re.compile(r"(?i)(password|passwd|secret|token|credential|api.?key|private.?key|authorization|bearer|-----BEGIN)")


def _safe(value: object, unknown: str) -> str:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return unknown
    text = str(value).strip()
    if not text or len(text) > 256 or _SENSITIVE.search(text) or any(ord(c) < 32 for c in text):
        return unknown
    if "://" in text:
        url = urlsplit(text)
        if url.username or url.password or url.query or url.fragment:
            return unknown
    return text.replace("|", "\\|").replace("`", "'")


def render_route_tls_observations(
    evidence: QuantumEvidence, locale: str, certificates: tuple[CertificateSpec, ...] = (),
) -> str:
    t = dict(zip(_KEYS, _TEXT[locale], strict=True)).__getitem__
    unknown = t("unknown")

    def safe(value: object) -> str:
        return _safe(value, unknown)

    def table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
        if not rows:
            return t("No entries recorded.")
        return "\n".join((
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(
                (":---:" if index not in (0, len(headers) - 1) else ":---")
                for index in range(len(headers))
            ) + " |",
            *("| " + " | ".join(row) + " |" for row in rows),
        ))

    def fields(observation: TLSProbeObservation | None) -> tuple[str, ...]:
        if observation is None:
            return (unknown,) * 6
        return tuple(safe(value) for value in (
            observation.status, observation.protocol, observation.cipher, observation.key_exchange,
            observation.verification_error, observation.failure_reason,
        ))

    headers = tuple(t(k) for k in (
        "Route", "Host", "Termination", "Status", "Protocol", "Cipher", "Key exchange",
        "Verification error", "Failure reason",
    ))
    summary = evidence.tls_probe_summary
    sections = [
        f"#### {t('Routes and TLS observations')}",
        f"- {t('Collector TLS client')}: {safe(evidence.tls_client)}",
        f"- {t('TLS probe summary')}: " + (
            f"{safe(summary.status)}, eligible={safe(summary.eligible)}, attempted={safe(summary.attempted)}, "
            f"verified={safe(summary.verified)}, failed={safe(summary.failed)}" if summary else unknown
        ),
        "",
        "**Estado e Terminação da Rota**",
        "",
        table(headers[:4], [
            (f"{safe(route.name)} (`#/routes/{index}`)", safe(route.host), safe(route.tls_termination),
             fields(route.tls_observation)[0])
            for index, route in enumerate(evidence.routes)
        ]),
        "",
        "**Parâmetros Criptográficos e Diagnóstico**",
        "",
        table((headers[4], headers[5], headers[6], t("Certificate signature"), t("Certificate public key"), headers[7]), [
            (*fields(route.tls_observation)[1:4],
             ", ".join(safe(c.signature_algorithm) for c in certificates
                       if c.source.resource_kind == "Route" and c.source.resource_name == route.name
                       and c.resource_key == "certificate") or unknown,
             ", ".join(safe(c.public_key_algorithm) for c in certificates
                       if c.source.resource_kind == "Route" and c.source.resource_name == route.name
                       and c.resource_key == "certificate") or unknown,
             fields(route.tls_observation)[4])
            for route in evidence.routes
        ]),
        "",
        "**Diagnóstico da sondagem**",
        "",
        table((t("Route"), t("Status"), t("Failure reason"), t("Verification error")), [
            (safe(route.name), fields(route.tls_observation)[0],
             fields(route.tls_observation)[5], fields(route.tls_observation)[4])
            for route in evidence.routes
        ]),
    ]
    additional = [
        (f"{safe(route.name)} (`#/routes/{index}/tls_observation/unverified_observation`)",
         safe(route.host), safe(route.tls_termination), *fields(route.tls_observation.unverified_observation))
        for index, route in enumerate(evidence.routes)
        if route.tls_observation is not None and route.tls_observation.unverified_observation is not None
    ]
    if additional:
        sections.extend([
            "", f"**{t('Additional unverified observations')}**",
            "",
            t("This additional observation does not authenticate the server and may reach a different backend."),
            "",
            table((t("Route"), t("Host"), t("Termination"), t("Status")), [
                row[:4] for row in additional
            ]),
            "",
            table((t("Route"), t("Protocol"), t("Cipher"), t("Key exchange"), t("Verification error"), t("Failure reason")), [
                (row[0], row[4], row[5], row[6], row[7], row[8])
                for row in additional
            ]),
        ])
    return "\n".join(sections)


def render_quantum_evidence(
    evidence: QuantumEvidence | None, locale: str, error: str | None = None,
    certificates: tuple[CertificateSpec, ...] = (),
) -> str:
    translations = dict(zip(_KEYS, _TEXT[locale], strict=True))
    t = translations.__getitem__
    unknown = t("unknown")

    def safe(value: object) -> str:
        return _safe(value, unknown)

    def table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
        if not rows:
            return t("No entries recorded.")
        return "\n".join((
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(
                (":---:" if index not in (0, len(headers) - 1) else ":---")
                for index in range(len(headers))
            ) + " |",
            *("| " + " | ".join(row) + " |" for row in rows),
        ))

    def declarations(value: HndlDeclarations | None) -> tuple[str, str, str]:
        if value is None:
            return unknown, unknown, unknown
        def display(part):
            return unknown if part is None else (
                f"data_classification={safe(part.data_classification)}, "
                f"confidentiality_years={safe(part.confidentiality_years)}"
            )
        a, b = value.annotations, value.operator_file
        conflict = any(
            getattr(a, field) is not None and getattr(b, field) is not None
            and getattr(a, field) != getattr(b, field)
            for field in ("data_classification", "confidentiality_years")
        ) if a and b else False
        return display(a), display(b), t("yes") if conflict else (t("no") if a and b else unknown)

    sections = [f"### {t('Quantum readiness evidence')}", "", f"**{t('Overall and all dimensions: INSUFFICIENT EVIDENCE')}**", ""]
    if evidence is None:
        sections.append(t("Missing or ambiguous snapshot; no quantum readiness can be established."))
        if error:
            sections.append(f"`{error}`")
    else:
        sections.extend([
            f"#### {t('Scope and collection')}", "",
            f"- Namespace: `{safe(evidence.namespace)}`",
            f"- {t('Selected collection')}: `{evidence.collected_at.isoformat()}` — `{safe(evidence.source_path)}`",
            f"- {t('Certificate collection status')}: `{safe(evidence.certificate_status)}`",
            t("Snapshot is selected by collected_at; certificate entries come only from that snapshot."),
            t("Criteria, complete scope and independent verification were not provided. Operator declarations are assertions, not independently verified evidence."),
            t("Signature and public-key components are assessed separately; a signature alone does not establish key-exchange or connection security."),
            "", f"#### {t('Collection limitations')}",
            t("Collection limitations are available in the source evidence; free text is withheld to avoid disclosing secrets."),
            "", table((t("Dimension"), t("Classification"), t("Evidence / gap")), [
                (t(d), t("INSUFFICIENT EVIDENCE"), t(g)) for d, g in (
                    ("Scope, clients, servers and integrations", "Inventory and applicability are incomplete."),
                    ("TLS key exchange and authentication", "Each observation is one collector OpenSSL connection, not an interoperability or PQC test."),
                    ("Certificates and PKI operations", "Certificate metadata does not verify issuance, distribution, renewal, revocation or trust."),
                    ("Policy and key protection", "Applicable policy and key protection must be independently verified."),
                    ("Interoperability, performance, monitoring and recovery", "Tests and coverage must be independently verified."),
                )
            ]),
            "", render_route_tls_observations(evidence, locale, certificates),
        ])
        sections.extend(["", f"#### {t('Pods and container images')}", table(
            tuple(t(k) for k in ("Pod", "Container", "Image", "Image ID")),
            [(f"{safe(p.name)} (`#/pods/{index}`)", safe(c.name), safe(c.image), safe(c.image_id))
             for index, p in enumerate(evidence.pods) for c in p.containers],
        ), "", f"#### {t('HNDL declarations (separate from readiness)')}",
            f"**{t('INSUFFICIENT EVIDENCE')}** — {t('HNDL impact cannot be determined without data classification, exposure and confidentiality requirements. Conflicting declarations require resolution.')}",
            table(tuple(t(k) for k in ("Object", "Annotations", "Operator file", "Conflict")),
                  [(f"Route/{safe(r.name)}", *declarations(r.hndl_declarations)) for r in evidence.routes]
                  + [(f"Pod/{safe(p.name)}", *declarations(p.hndl_declarations)) for p in evidence.pods]),
            "", f"#### {t('Operator-declared evidence (not independently verified)')}",
            table(tuple(t(k) for k in ("Category", "Subject", "Status", "Source", "Observed at", "Details", "References")), [
                (f"{safe(d.category)} (`#/declared_evidence/{index}`)", safe(d.subject), safe(d.status), safe(d.source), safe(d.observed_at),
                 ", ".join(f"{safe(k)}={safe(v)}" for k, v in d.details.items() if k in ("operation", "result", "scope")) or unknown,
                 ", ".join(safe(ref) for ref in d.references) or unknown)
                for index, d in enumerate(evidence.declared_evidence)
            ]),
            "", f"#### {t('Declaration coverage (presence only, not completeness or verification)')}",
            table((t("Category"), t("Status")), [
                (category, safe(evidence.declared_evidence_coverage.get(category)))
                for category in (
                    "clients", "servers", "tls_libraries", "integrations", "tls_interoperability",
                    "pki", "cryptographic_policy", "key_protection", "performance", "monitoring",
                    "recovery", "hndl",
                )
            ]),
            t("Some free-text details or references are withheld to avoid exposing secrets; inspect the source evidence securely."),
        ])
    sections.extend(["", f"#### {t('Prioritized next tests')}", *(
        f"- {t(line)}" for line in _KEYS[55:59]
    )])
    return "\n\n".join(sections)
