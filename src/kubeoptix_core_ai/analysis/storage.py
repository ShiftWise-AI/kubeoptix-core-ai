"""Análise de storage baseada somente em evidência coletada."""

from __future__ import annotations

from collections import defaultdict

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.models.evidence import CollectionState
from kubeoptix_core_ai.models.finding import Confidence, EvidenceItem, Severity
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec

_COMPLETE_STATES = {
    CollectionState.COLLECTED,
    CollectionState.EMPTY,
    CollectionState.NOT_FOUND,
}


def _resource_collection_complete(ctx: AnalysisContext, *domains: str) -> bool:
    matching = [
        metadata
        for metadata in ctx.bundle.collection_metadata
        if metadata.domain in domains
    ]
    if not matching:
        return True
    return all(metadata.state in _COMPLETE_STATES for metadata in matching)


def _quantity(raw_pvc: PersistentVolumeClaimSpec) -> str:
    capacity = raw_pvc.capacity
    request = raw_pvc.storage_request
    if capacity and request:
        return f"{request.raw} solicitado / {capacity.raw} efetivo"
    if capacity:
        return f"{capacity.raw} efetivo"
    if request:
        return f"{request.raw} solicitado / capacidade indisponível"
    return "capacidade indisponível"


def _pvc_workload_refs(ctx: AnalysisContext) -> dict[str, list[tuple[str, str | None]]]:
    refs: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    for workload in ctx.workloads:
        mount_modes = {
            mount.name: mount.read_only for mount in workload.volume_mounts
        }
        for volume in workload.volumes:
            if volume.volume_type == "persistentVolumeClaim" and volume.claim_name:
                refs[volume.claim_name].append(
                    (workload.name, mount_modes.get(volume.name))
                )
    return refs


def _workload_nodes(ctx: AnalysisContext, pvc_name: str) -> dict[str, set[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    for workload in ctx.workloads:
        if not any(
            volume.volume_type == "persistentVolumeClaim"
            and volume.claim_name == pvc_name
            for volume in workload.volumes
        ):
            continue
        for placement in workload.placements:
            if placement.node_name:
                result[workload.name].add(placement.node_name)
    return result


def _topology_matches(node_labels: dict[str, str], topology: tuple[dict[str, str], ...]) -> bool:
    for term in topology:
        if all(
            key in node_labels and node_labels[key] in set(value.split(","))
            for key, value in term.items()
        ):
            return True
    return False


def analyze_storage(ctx: AnalysisContext, builder: FindingBuilder) -> None:
    namespace = ctx.namespace
    pvc_by_name = {pvc.name: pvc for pvc in ctx.pvcs}
    pv_by_name = {pv.name: pv for pv in ctx.persistent_volumes}
    sc_by_name = {sc.name: sc for sc in ctx.storage_classes}
    pvc_refs = _pvc_workload_refs(ctx)
    attachment_by_pv: dict[str, list] = defaultdict(list)
    for attachment in ctx.volume_attachments:
        if attachment.persistent_volume_name:
            attachment_by_pv[attachment.persistent_volume_name].append(attachment)
    nodes_by_name = {node.name: node for node in ctx.nodes}
    pvc_collection_complete = _resource_collection_complete(
        ctx,
        "persistentvolumeclaims",
        "pvc",
    )

    for workload in ctx.workloads:
        for volume in workload.volumes:
            if volume.volume_type != "persistentVolumeClaim" or not volume.claim_name:
                continue
            pvc = pvc_by_name.get(volume.claim_name)
            if pvc is None and pvc_collection_complete:
                builder.add(
                    category="STORAGE",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.MEDIUM,
                    namespace=namespace,
                    workload=workload.name,
                    evidence=(
                        EvidenceItem(
                            description="PVC referenciado não encontrado na coleta",
                            value=volume.claim_name,
                            field_path=volume.source.field_path,
                            file_path=volume.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"O volume `{volume.name}` referencia PVC "
                        f"`{volume.claim_name}`, ausente dos PVCs coletados."
                    ),
                    impact=(
                        "O workload pode não montar o volume ou a referência pode "
                        "apontar para outro namespace."
                    ),
                    recommendation=(
                        "Confirmar o PVC referenciado no namespace e corrigir a referência "
                        "ou restaurar o PVC necessário."
                    ),
                    limitation=(
                        "A existência do PVC fora do namespace ou em uma fonte não "
                        "coletada não pode ser determinada."
                    ),
                    sources=(workload.source,),
                )

            if pvc and {"ReadOnlyMany"} <= set(pvc.access_modes):
                mounts = [
                    mount
                    for mount in workload.volume_mounts
                    if mount.name == volume.name and mount.read_only is not True
                ]
                for mount in mounts:
                    builder.add(
                        category="STORAGE",
                        severity=Severity.HIGH,
                        confidence=Confidence.HIGH,
                        namespace=namespace,
                        workload=workload.name,
                        container=mount.container_name,
                        evidence=(
                            EvidenceItem(
                                description="PVC ROX montado sem readOnly",
                                value=(
                                    f"pvc={pvc.name}, accessModes={pvc.access_modes}, "
                                    f"mount.readOnly={mount.read_only}"
                                ),
                                field_path=mount.source.field_path,
                                file_path=mount.source.file_path,
                                container=mount.container_name,
                            ),
                        ),
                        analysis=(
                            f"O PVC `{pvc.name}` é ReadOnlyMany, mas o mount "
                            f"`{mount.name}` não foi declarado read-only."
                        ),
                        impact="A montagem pode falhar ou permitir uma expectativa incorreta de escrita.",
                        recommendation=(
                            "Declarar `readOnly: true` no volumeMount ou selecionar um "
                            "volume com modo de acesso gravável."
                        ),
                        sources=(pvc.source, workload.source),
                    )

        for mount in workload.volume_mounts:
            builder.add(
                category="STORAGE",
                severity=Severity.INFO,
                confidence=Confidence.HIGH,
                namespace=namespace,
                workload=workload.name,
                container=mount.container_name,
                evidence=(
                    EvidenceItem(
                        description="volumeMount configurado",
                        value=f"{mount.name} → {mount.mount_path}",
                        field_path=mount.source.field_path,
                        file_path=mount.source.file_path,
                        container=mount.container_name,
                    ),
                ),
                analysis=(
                    f"Container `{mount.container_name}` monta volume `{mount.name}` "
                    f"em `{mount.mount_path}`."
                ),
                limitation=(
                    "A configuração do mount não comprova utilização ou capacidade "
                    "efetivamente consumida."
                ),
                sources=(workload.source,),
            )

    for pvc in ctx.pvcs:
        phase = pvc.phase or "desconhecido"
        modes = ", ".join(pvc.access_modes) or "não informado"
        storage_class = pvc.storage_class or "default/ausente"
        volume_ref = f", PV={pvc.volume_name}" if pvc.volume_name else ""
        severity = Severity.HIGH if phase == "Pending" else Severity.INFO
        impact = (
            "O PVC ainda não está Bound e os pods que o referenciam podem permanecer Pending."
            if phase == "Pending"
            else None
        )
        recommendation = (
            "Validar StorageClass, provisioner CSI, capacidade e topology do volume."
            if phase == "Pending"
            else None
        )
        builder.add(
            category="STORAGE",
            severity=severity,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="PVC, capacidade, acesso e binding",
                    value=(
                        f"name={pvc.name}, phase={phase}, modes={modes}, "
                        f"class={storage_class}, {_quantity(pvc)}{volume_ref}"
                    ),
                    file_path=pvc.source.file_path,
                ),
            ),
            analysis=(
                f"PVC `{pvc.name}` está `{phase}` com modo(s) `{modes}`; "
                f"StorageClass `{storage_class}`; {_quantity(pvc)}."
            ),
            impact=impact,
            recommendation=recommendation,
            limitation=(
                "Request/status declarados são um snapshot; ausência de métricas de "
                "volume impede medir usage, espaço livre, IOPS e latência."
            ),
            sources=(pvc.source,),
        )

        if "ReadWriteOnce" in pvc.access_modes and len(
            {workload for workload, _ in pvc_refs.get(pvc.name, [])}
        ) > 1:
            workloads = ", ".join(
                sorted({workload for workload, _ in pvc_refs.get(pvc.name, [])})
            )
            builder.add(
                category="STORAGE",
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                evidence=(
                    EvidenceItem(
                        description="PVC RWO referenciado por múltiplos workloads",
                        value=f"pvc={pvc.name}, workloads={workloads}",
                        file_path=pvc.source.file_path,
                    ),
                ),
                analysis=(
                    f"O PVC ReadWriteOnce `{pvc.name}` é referenciado por múltiplos "
                    f"workloads: {workloads}."
                ),
                impact=(
                    "Se os pods forem agendados em nós diferentes, anexação e escrita "
                    "podem ser bloqueadas pelo driver ou pelo tipo de volume."
                ),
                recommendation=(
                    "Validar a topologia do provisionador; use ReadWriteMany somente "
                    "quando o backend suportar acesso concorrente."
                ),
                limitation="Referência declarada não prova concorrência simultânea.",
                sources=(pvc.source,),
            )

        if pvc.volume_name and pvc.volume_name not in pv_by_name:
            builder.add(
                category="STORAGE",
                severity=Severity.INFO,
                confidence=Confidence.LOW,
                namespace=namespace,
                evidence=(
                    EvidenceItem(
                        description="Binding informado sem PV no dump",
                        value=f"pvc={pvc.name}, pv={pvc.volume_name}",
                        file_path=pvc.source.file_path,
                    ),
                ),
                analysis=(
                    f"O PVC `{pvc.name}` informa binding ao PV `{pvc.volume_name}`, "
                    "mas o PV não foi encontrado no snapshot."
                ),
                limitation=(
                    "Ausência do PV neste dump não invalida o PVC nem comprova que o "
                    "binding esteja ausente no cluster."
                ),
                sources=(pvc.source,),
            )
        pv = pv_by_name.get(pvc.volume_name or "")
        if pv is not None:
            workload_names = sorted(
                {workload for workload, _ in pvc_refs.get(pvc.name, [])}
            )
            builder.add(
                category="STORAGE",
                severity=Severity.INFO,
                confidence=Confidence.HIGH,
                namespace=namespace,
                evidence=(
                    EvidenceItem(
                        description="Correlação PVC, PV e workloads",
                        value=(
                            f"pvc={pvc.name}, pv={pv.name}, "
                            f"workloads={','.join(workload_names) or 'sem referência coletada'}"
                        ),
                        file_path=pvc.source.file_path,
                    ),
                ),
                analysis=(
                    f"PVC `{pvc.name}` está correlacionado ao PV `{pv.name}`"
                    + (
                        f" e aos workloads `{', '.join(workload_names)}`."
                        if workload_names
                        else "; nenhum workload coletado referencia este PVC."
                    )
                ),
                limitation=(
                    "A correlação usa binding declarativo; usage, IOPS e latência "
                    "do backend não foram fornecidos."
                ),
                sources=(pvc.source, pv.source)
                + tuple(
                    workload.source
                    for workload in ctx.workloads
                    if workload.name in workload_names
                ),
            )

            attachments = attachment_by_pv.get(pv.name, [])
            if pv.csi_driver and not attachments:
                builder.add(
                    category="STORAGE",
                    severity=Severity.INFO,
                    confidence=Confidence.LOW,
                    namespace=namespace,
                    evidence=(
                        EvidenceItem(
                            description="Attachment CSI ausente no snapshot",
                            value=f"pv={pv.name}, pvc={pvc.name}, driver={pv.csi_driver}",
                            file_path=pv.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"O PV CSI `{pv.name}` foi correlacionado ao PVC `{pvc.name}`, "
                        "mas nenhum VolumeAttachment foi coletado."
                    ),
                    limitation=(
                        "O volume pode estar montado sem attachment no snapshot, "
                        "desanexado ou a coleção de VolumeAttachment estar incompleta."
                    ),
                    sources=(pvc.source, pv.source),
                )
            attachment_nodes = {
                attachment.node_name
                for attachment in attachments
                if attachment.node_name
            }
            observed_nodes = {
                node
                for values in _workload_nodes(ctx, pvc.name).values()
                for node in values
            }
            if "ReadWriteOnce" in pvc.access_modes and (
                len(attachment_nodes) > 1
                or len(observed_nodes) > 1
                or (attachment_nodes and observed_nodes and attachment_nodes != observed_nodes)
            ):
                builder.add(
                    category="STORAGE",
                    severity=Severity.HIGH,
                    confidence=Confidence.HIGH,
                    namespace=namespace,
                    evidence=(
                        EvidenceItem(
                            description="PVC RWO e nós de attachment divergentes",
                            value=(
                                f"pvc={pvc.name}, pv={pv.name}, "
                                f"attachedNodes={','.join(sorted(attachment_nodes)) or '—'}, "
                                f"workloadNodes={','.join(sorted(observed_nodes)) or '—'}"
                            ),
                            file_path=pv.source.file_path,
                        ),
                    ),
                    analysis=(
                        f"O PV RWO `{pv.name}` é observado em nós de attachment "
                        "ou de workload incompatíveis."
                    ),
                    impact=(
                        "A anexação multi-attach pode impedir inicialização ou "
                        "manutenção dos Pods."
                    ),
                    recommendation=(
                        "Consolidar Pods no mesmo nó/topologia ou usar um modo e "
                        "backend compatíveis com acesso concorrente."
                    ),
                    sources=(pvc.source, pv.source)
                    + tuple(item.source for item in attachments),
                )

            topology_nodes = attachment_nodes | observed_nodes
            if pv.topology and topology_nodes and nodes_by_name:
                mismatches = sorted(
                    node_name
                    for node_name in topology_nodes
                    if node_name in nodes_by_name
                    and not _topology_matches(nodes_by_name[node_name].labels, pv.topology)
                )
                if mismatches:
                    builder.add(
                        category="STORAGE",
                        severity=Severity.HIGH,
                        confidence=Confidence.HIGH,
                        namespace=namespace,
                        evidence=(
                            EvidenceItem(
                                description="Topologia do PV incompatível com nó observado",
                                value=(
                                    f"pv={pv.name}, nodes={','.join(mismatches)}, "
                                    f"topology={pv.topology}"
                                ),
                                file_path=pv.source.file_path,
                            ),
                        ),
                        analysis=(
                            f"O PV `{pv.name}` restringe topologia que não corresponde "
                            f"aos nós observados `{', '.join(mismatches)}`."
                        ),
                        impact="Montagem ou attachment do volume pode ficar bloqueado.",
                        recommendation=(
                            "Alinhar node affinity do workload, PV e topologia do provisionador."
                        ),
                        sources=(pv.source,)
                        + tuple(nodes_by_name[node].source for node in mismatches)
                        + tuple(item.source for item in attachments),
                    )
        if pvc.storage_class and pvc.storage_class not in sc_by_name and _resource_collection_complete(
            ctx,
            "storageclasses",
            "storageclasses.storage.k8s.io",
        ):
            builder.add(
                category="STORAGE",
                severity=Severity.MEDIUM,
                confidence=Confidence.HIGH,
                namespace=namespace,
                evidence=(
                    EvidenceItem(
                        description="StorageClass referenciada ausente",
                        value=f"pvc={pvc.name}, storageClass={pvc.storage_class}",
                        file_path=pvc.source.file_path,
                    ),
                ),
                analysis=(
                    f"A StorageClass `{pvc.storage_class}` referenciada pelo PVC "
                    f"`{pvc.name}` não foi encontrada no snapshot."
                ),
                impact="Provisonamento ou expansão dinâmica pode estar indisponível.",
                sources=(pvc.source,),
            )

    for pv in ctx.persistent_volumes:
        phase = pv.phase or "desconhecido"
        severity = Severity.HIGH if phase in {"Pending", "Failed", "Released"} else Severity.INFO
        topology = (
            "; ".join(
                ", ".join(f"{key}={value}" for key, value in term.items())
                for term in pv.topology
            )
            or "não informada"
        )
        binding = (
            f"{pv.claim_namespace or namespace}/{pv.claim_name}"
            if pv.claim_name
            else "não vinculado"
        )
        builder.add(
            category="STORAGE",
            severity=severity,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="PV, CSI, capacidade e topology",
                    value=(
                        f"name={pv.name}, phase={phase}, claim={binding}, "
                        f"class={pv.storage_class or '—'}, "
                        f"capacity={pv.capacity.raw if pv.capacity else '—'}, "
                        f"csi={pv.csi_driver or '—'}, topology={topology}"
                    ),
                    file_path=pv.source.file_path,
                ),
            ),
            analysis=(
                f"PV `{pv.name}` está `{phase}`, vinculado a `{binding}`; "
                f"driver CSI `{pv.csi_driver or 'não informado'}` e topology {topology}."
            ),
            limitation=(
                "A presença e o phase são snapshots; telemetria de uso e saúde do "
                "backend não foi coletada."
            ),
            sources=(pv.source,),
        )

    for attachment in ctx.volume_attachments:
        pv = pv_by_name.get(attachment.persistent_volume_name or "")
        pvc = (
            next(
                (
                    item
                    for item in ctx.pvcs
                    if item.volume_name == attachment.persistent_volume_name
                ),
                None,
            )
            if attachment.persistent_volume_name
            else None
        )
        failed = bool(attachment.attach_error or attachment.detach_error)
        severity = (
            Severity.HIGH
            if failed or attachment.attached is False
            else Severity.INFO
        )
        builder.add(
            category="STORAGE",
            severity=severity,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="VolumeAttachment CSI",
                    value=(
                        f"name={attachment.name}, attached={attachment.attached}, "
                        f"pv={attachment.persistent_volume_name or '—'}, "
                        f"node={attachment.node_name or '—'}, "
                        f"attacher={attachment.attacher or '—'}"
                    ),
                    file_path=attachment.source.file_path,
                ),
            ),
            analysis=(
                f"VolumeAttachment `{attachment.name}` está "
                f"{'attached' if attachment.attached else 'não attached ou sem status'} "
                f"ao PV `{attachment.persistent_volume_name or 'não informado'}`."
            ),
            impact=(
                "A anexação CSI pode impedir o volume de ser montado pelo Pod."
                if failed or attachment.attached is False
                else None
            ),
            recommendation=(
                "Validar o driver CSI, nó alvo e eventos de attachment."
                if failed or attachment.attached is False
                else None
            ),
            limitation=(
                "O VolumeAttachment não mede uso, IOPS nem latência do volume; "
                "a saúde do backend não é inferida."
            ),
            sources=(attachment.source,)
            + ((pv.source,) if pv is not None else ())
            + ((pvc.source,) if pvc is not None else ()),
        )

    for storage_class in ctx.storage_classes:
        builder.add(
            category="STORAGE",
            severity=Severity.INFO,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="StorageClass e provisionamento",
                    value=(
                        f"name={storage_class.name}, provisioner={storage_class.provisioner or '—'}, "
                        f"binding={storage_class.volume_binding_mode or '—'}, "
                        f"expansion={storage_class.allow_volume_expansion}, "
                        f"default={storage_class.is_default}"
                    ),
                    file_path=storage_class.source.file_path,
                ),
            ),
            analysis=(
                f"StorageClass `{storage_class.name}` usa provisioner "
                f"`{storage_class.provisioner or 'não informado'}` com binding "
                f"`{storage_class.volume_binding_mode or 'não informado'}`."
            ),
            limitation="Capacidade do backend e quota da StorageClass não constam no manifesto.",
            sources=(storage_class.source,),
        )

    for snapshot in ctx.volume_snapshots:
        ready = snapshot.ready_to_use
        builder.add(
            category="STORAGE",
            severity=Severity.HIGH if ready is False else Severity.INFO,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="VolumeSnapshot coletado",
                    value=(
                        f"name={snapshot.name}, pvc={snapshot.source_pvc or '—'}, "
                        f"readyToUse={ready}"
                    ),
                    file_path=snapshot.source.file_path,
                ),
            ),
            analysis=(
                f"VolumeSnapshot `{snapshot.name}` para PVC "
                f"`{snapshot.source_pvc or 'não informado'}` está "
                f"{'pronto' if ready is True else 'não pronto' if ready is False else 'sem estado confirmado'}."
            ),
            impact=(
                "A recuperação por snapshot não está confirmada."
                if ready is False
                else None
            ),
            limitation="O snapshot observado não comprova política de retenção, restore testado ou backup externo.",
            sources=(snapshot.source,),
        )

    for backup in ctx.storage_backups:
        phase = backup.phase or "desconhecido"
        failed = phase.lower() in {
            "failed",
            "failedvalidation",
            "partiallyfailed",
            "error",
        }
        builder.add(
            category="STORAGE",
            severity=Severity.HIGH if failed else Severity.INFO,
            confidence=Confidence.HIGH,
            namespace=namespace,
            evidence=(
                EvidenceItem(
                    description="Backup coletado",
                    value=(
                        f"kind={backup.resource_kind}, name={backup.name}, "
                        f"phase={phase}, completed={backup.completion_time or '—'}"
                    ),
                    file_path=backup.source.file_path,
                ),
            ),
            analysis=f"Backup `{backup.name}` apresenta phase `{phase}`.",
            impact="A recuperação dos volumes pode não estar assegurada." if failed else None,
            limitation=(
                "A existência do objeto de backup não garante validade do restore, "
                "cobertura total ou retenção fora do cluster."
            ),
            sources=(backup.source,),
        )
