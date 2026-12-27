"""Locale-keyed prose shared by deterministic analysis and report renderers."""

from __future__ import annotations

SUPPORTED_LOCALES = ("pt-BR", "en-US", "es-ES", "it-IT")

MESSAGES: dict[str, tuple[str, str, str, str]] = {
    "unlabeled_group": (
        "workloads sem label de aplicação", "unlabeled workloads",
        "cargas sin etiqueta de aplicación", "workload senza etichetta applicazione",
    ),
    "local_ml": ("ML local", "Local ML", "ML local", "ML locale"),
    "singleton_table_note": (
        "Grupos com um único workload sem vínculos adicionais aparecem apenas na tabela.",
        "Single-workload groups with no additional dependencies appear only in the table.",
        "Los grupos con un único workload sin dependencias adicionales aparecen solo en la tabla.",
        "I gruppi con un solo workload senza dipendenze aggiuntive sono riportati solo nella tabella.",
    ),
    "dependency_services": ("Services internos referenciados", "Referenced internal Services", "Servicios internos referenciados", "Service interni referenziati"),
    "dependency_containers": ("Containers sem readinessProbe ou startupProbe", "Containers without readinessProbe or startupProbe", "Contenedores sin readinessProbe ni startupProbe", "Container senza readinessProbe né startupProbe"),
    "dependency_analysis": (
        "Dependências declaradas por `{workload}`: {services}. Há containers sem `readinessProbe` ou `startupProbe`.",
        "Dependencies declared by `{workload}`: {services}. Some containers have neither a `readinessProbe` nor a `startupProbe`.",
        "Dependencias declaradas por `{workload}`: {services}. Hay contenedores sin `readinessProbe` ni `startupProbe`.",
        "Dipendenze dichiarate da `{workload}`: {services}. Alcuni container non hanno né `readinessProbe` né `startupProbe`.",
    ),
    "dependency_impact": (
        "A app pode entrar em serviço antes que o backend esteja pronto, resultando em DNS, timeout ou 5xx em transições de deploy.",
        "The application may enter service before the backend is ready, resulting in DNS errors, timeouts or 5xx responses during deployment transitions.",
        "La aplicación puede entrar en servicio antes de que el backend esté listo, lo que puede provocar errores DNS, esperas agotadas o respuestas 5xx durante el despliegue.",
        "L'applicazione potrebbe entrare in servizio prima che il backend sia pronto, causando errori DNS, timeout o risposte 5xx durante il deployment.",
    ),
    "dependency_action": (
        "Definir `readinessProbe` segundo as condições para receber tráfego e, se necessário, `startupProbe` para proteger a inicialização.",
        "Define a `readinessProbe` that reflects when traffic can be accepted and, if needed, a `startupProbe` to protect startup.",
        "Definir una `readinessProbe` que indique cuándo se puede recibir tráfico y, si es necesario, una `startupProbe` para proteger el arranque.",
        "Definire una `readinessProbe` che indichi quando è possibile ricevere traffico e, se necessario, una `startupProbe` per proteggere l'avvio.",
    ),
    "dependency_limitation": (
        "As referências declaradas não comprovam tráfego nem falha de inicialização.",
        "Declared references do not establish actual traffic or a startup failure.",
        "Las referencias declaradas no demuestran tráfico ni un fallo de arranque.",
        "I riferimenti dichiarati non dimostrano né traffico né un errore di avvio.",
    ),
    "dependency_acceptance": (
        "Confirmar que o Pod recebe tráfego apenas quando está pronto e testar a inicialização com a dependência indisponível",
        "Confirm that the Pod receives traffic only when ready and test startup with the dependency unavailable",
        "Confirmar que el Pod recibe tráfico solo cuando está listo y probar el arranque con la dependencia no disponible",
        "Verificare che il Pod riceva traffico solo quando è pronto e testare l'avvio con la dipendenza non disponibile",
    ),
    "batch_inventory_legend": (
        "_⚪ N/A: readiness para tráfego, HPA, PDB e alta disponibilidade por réplicas não são exigidos para Jobs e CronJobs._",
        "_⚪ N/A: traffic readiness, HPA, PDB and replica-based high availability are not required for Jobs or CronJobs._",
        "_⚪ N/A: los Jobs y CronJobs no requieren readiness para tráfico, HPA, PDB ni alta disponibilidad mediante réplicas._",
        "_⚪ N/A: Job e CronJob non richiedono readiness per il traffico, HPA, PDB o alta disponibilità tramite repliche._",
    ),
    "no_applicable_controls": (
        "N/A: nenhum workload possui controles aplicáveis à pontuação.",
        "N/A: no workload has applicable controls to score.",
        "N/A: ningún workload tiene controles aplicables para puntuar.",
        "N/A: nessun workload presenta controlli applicabili al punteggio.",
    ),
    "batch_ha_na": (
        "HPA, PDB, múltiplas réplicas: N/A",
        "HPA, PDB, multiple replicas: N/A",
        "HPA, PDB, múltiples réplicas: N/A",
        "HPA, PDB, più repliche: N/A",
    ),
    "eligible_workload_score": (
        "Pontuação dos workloads avaliáveis: {score}%. Controles N/A não entram na pontuação.",
        "Score for eligible workloads: {score}%. N/A controls are not scored.",
        "Puntuación de los workloads evaluables: {score}%. Los controles N/A no se puntúan.",
        "Punteggio dei workload valutabili: {score}%. I controlli N/A non concorrono al punteggio.",
    ),
    "reservation_exclusions": (
        "Excluídos da reserva ativa (Jobs concluídos ou CronJobs sem réplicas fixas):",
        "Excluded from active reservations (completed Jobs or CronJobs without fixed replicas):",
        "Excluidos de las reservas activas (Jobs completados o CronJobs sin réplicas fijas):",
        "Esclusi dalle riserve attive (Job completati o CronJob senza repliche fisse):",
    ),
    "wnode_concentration": (
        "`{workload}` possui {count} pods no nó `{node}`.",
        "`{workload}` has {count} pods on node `{node}`.",
        "`{workload}` tiene {count} pods en el nodo `{node}`.",
        "`{workload}` ha {count} pod sul nodo `{node}`.",
    ),
    "wnode_rules_declared": (
        "O workload já declara regras de distribuição, mas o cluster possui apenas 1 nó worker.",
        "The workload already defines distribution rules, but the cluster has only 1 worker node.",
        "El workload ya declara reglas de distribución, pero el clúster solo tiene 1 nodo worker.",
        "Il workload definisce già regole di distribuzione, ma il cluster ha un solo nodo worker.",
    ),
    "wnode_rules_missing": (
        "O workload não declara regras de distribuição e o cluster possui apenas 1 nó worker.",
        "The workload does not define distribution rules, and the cluster has only 1 worker node.",
        "El workload no declara reglas de distribución y el clúster solo tiene 1 nodo worker.",
        "Il workload non definisce regole di distribuzione e il cluster ha un solo nodo worker.",
    ),
    "wnode_single_action": (
        "Documentar a limitação de nó único; se for necessária tolerância à falha de um nó, avaliar a adição de outro worker.",
        "Document the single-node limitation; if node fault tolerance is required, consider adding another worker.",
        "Documentar la limitación de un solo nodo; si se necesita tolerancia al fallo de un nodo, evaluar la incorporación de otro worker.",
        "Documentare il limite del nodo singolo; se occorre tollerare il guasto di un nodo, valutare l'aggiunta di un altro worker.",
    ),
    "wnode_single_criterion": (
        "Registrar a limitação de nó único ou, após expandir o cluster, confirmar a distribuição dos Pods",
        "Record the single-node limitation or, after expanding the cluster, confirm pod distribution",
        "Registrar la limitación de un solo nodo o, tras ampliar el clúster, confirmar la distribución de los pods",
        "Registrare il limite del nodo singolo o, dopo aver ampliato il cluster, verificare la distribuzione dei pod",
    ),
    "missing_pvc_evidence": (
        "PVC referenciado não encontrado na coleta", "Referenced PVC not found in collection",
        "PVC referenciado no encontrado en la recopilación", "PVC referenziato non trovato nella raccolta",
    ),
    "missing_pvc_analysis": (
        "O volume `{volume}` referencia PVC `{claim}`, ausente dos PVCs coletados.",
        "Volume `{volume}` references PVC `{claim}`, which is missing from the collected PVCs.",
        "El volumen `{volume}` hace referencia al PVC `{claim}`, que no se encontró entre los PVC recopilados.",
        "Il volume `{volume}` fa riferimento al PVC `{claim}`, non presente tra i PVC raccolti.",
    ),
    "missing_pvc_impact": (
        "O workload pode não montar o volume ou a referência pode apontar para outro namespace.",
        "The workload may fail to mount the volume, or the reference may point to another namespace.",
        "Es posible que el workload no pueda montar el volumen o que la referencia apunte a otro namespace.",
        "Il workload potrebbe non riuscire a montare il volume oppure il riferimento potrebbe puntare a un altro namespace.",
    ),
    "missing_pvc_recommendation": (
        "Confirmar o PVC referenciado no namespace e corrigir a referência ou restaurar o PVC necessário.",
        "Confirm the PVC in the namespace and correct the reference or restore the required PVC.",
        "Confirmar el PVC en el namespace y corregir la referencia o restaurar el PVC necesario.",
        "Confermare il PVC nel namespace e correggere il riferimento o ripristinare il PVC necessario.",
    ),
    "missing_pvc_limitation": (
        "A existência do PVC fora do namespace ou em uma fonte não coletada não pode ser determinada.",
        "The PVC's existence outside the namespace or in an uncollected source cannot be determined.",
        "No se puede determinar si el PVC existe fuera del namespace o en una fuente no recopilada.",
        "Non è possibile determinare l'esistenza del PVC al di fuori del namespace o in una fonte non raccolta.",
    ),
    "readiness_one": (
        "{count} container sem readinessProbe", "{count} container without a readinessProbe",
        "{count} contenedor sin readinessProbe", "{count} container senza readinessProbe",
    ),
    "readiness_many": (
        "{count} containers sem readinessProbe", "{count} containers without a readinessProbe",
        "{count} contenedores sin readinessProbe", "{count} container senza readinessProbe",
    ),
    "readiness_traffic": (
        "Services podem encaminhar tráfego a pods não prontos.",
        "Services may route traffic to pods that are not ready.",
        "Los Services pueden enviar tráfico a pods que no están listos.",
        "I Service possono indirizzare il traffico a pod non pronti.",
    ),
    "disruption_one": ("disrupção", "disruption", "interrupción", "interruzione"),
    "disruption_many": ("disrupções", "disruptions", "interrupciones", "interruzioni"),
    "csv_one": (
        "{count} CSV com reason `Copied` é uma cópia cluster-wide.",
        "{count} CSV with reason `Copied` is a cluster-wide copy.",
        "{count} CSV con motivo `Copied` es una copia de ámbito de clúster.",
        "{count} CSV con motivo `Copied` è una copia a livello di cluster.",
    ),
    "csv_many": (
        "{count} CSVs com reason `Copied` são cópias cluster-wide.",
        "{count} CSVs with reason `Copied` are cluster-wide copies.",
        "{count} CSV con motivo `Copied` son copias de ámbito de clúster.",
        "{count} CSV con motivo `Copied` sono copie a livello di cluster.",
    ),
    "csv_note": (
        "O administrador do cluster, não o dono do namespace, gerencia o upgrade. A tabela não duplica o inventário de aplicações.",
        "The cluster administrator, not the namespace owner, manages upgrades. The table does not duplicate the application inventory.",
        "El administrador del clúster, no el propietario del namespace, gestiona las actualizaciones. La tabla no duplica el inventario de aplicaciones.",
        "Gli aggiornamenti sono gestiti dall’amministratore del cluster, non dal proprietario del namespace. La tabella non duplica l’inventario delle applicazioni.",
    ),
    "severity_one": (
        "{count} finding {severity}", "{count} {severity} finding",
        "{count} hallazgo de gravedad {severity}", "{count} risultato di gravità {severity}",
    ),
    "severity_many": (
        "{count} findings {severity}", "{count} {severity} findings",
        "{count} hallazgos de gravedad {severity}", "{count} risultati di gravità {severity}",
    ),
    "severity_summary": (
        "Findings registrados: {critical} e {high}.", "Recorded: {critical} and {high}.",
        "Hallazgos registrados: {critical} y {high}.", "Risultati registrati: {critical} e {high}.",
    ),
}


def message(key: str, locale: str = "pt-BR", **fields: str | int) -> str:
    return MESSAGES[key][SUPPORTED_LOCALES.index(locale)].format(**fields)
