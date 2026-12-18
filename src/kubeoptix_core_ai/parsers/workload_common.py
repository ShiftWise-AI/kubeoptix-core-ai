"""Funções compartilhadas para parsing de controllers com pod template."""

from __future__ import annotations

from kubeoptix_core_ai.models.inventory import WorkloadResourceReference
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.security import (
    ContainerSecurityContextSpec,
    PodSecurityContextSpec,
)
from kubeoptix_core_ai.models.storage import VolumeMountSpec, VolumeSpec
from kubeoptix_core_ai.models.workload import ContainerSpec, ProbeSpec
from kubeoptix_core_ai.normalize.quantities import parse_cpu_quantity, parse_memory_quantity


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def field_ref(
    source: DataSourceRef,
    field_path: str,
    raw: str | int | float | None,
) -> FieldRef:
    return FieldRef(
        file_path=source.file_path,
        field_path=field_path,
        raw_value=str(raw) if raw is not None else None,
    )


def _optional_ints(value: object) -> tuple[int, ...]:
    if not isinstance(value, list):
        return ()
    result: list[int] = []
    for item in value:
        try:
            result.append(int(str(item)))
        except (TypeError, ValueError):
            continue
    return tuple(result)


def parse_pod_security_context(value: object) -> PodSecurityContextSpec | None:
    if not isinstance(value, dict):
        return None
    selinux = value.get("seLinuxOptions")
    seccomp = value.get("seccompProfile")
    return PodSecurityContextSpec(
        host_network=(
            value["hostNetwork"] if isinstance(value.get("hostNetwork"), bool) else None
        ),
        host_pid=value["hostPID"] if isinstance(value.get("hostPID"), bool) else None,
        host_ipc=value["hostIPC"] if isinstance(value.get("hostIPC"), bool) else None,
        run_as_non_root=(
            value["runAsNonRoot"] if isinstance(value.get("runAsNonRoot"), bool) else None
        ),
        run_as_user=_optional_int(value.get("runAsUser")),
        run_as_group=_optional_int(value.get("runAsGroup")),
        fs_group=_optional_int(value.get("fsGroup")),
        supplemental_groups=_optional_ints(value.get("supplementalGroups")),
        se_linux_options=dict(selinux) if isinstance(selinux, dict) else {},
        seccomp_profile=dict(seccomp) if isinstance(seccomp, dict) else {},
    )


def _parse_container_security_context(value: object) -> ContainerSecurityContextSpec | None:
    if not isinstance(value, dict):
        return None
    capabilities = value.get("capabilities") or {}
    if not isinstance(capabilities, dict):
        capabilities = {}
    selinux = value.get("seLinuxOptions")
    seccomp = value.get("seccompProfile")
    return ContainerSecurityContextSpec(
        privileged=(
            value["privileged"] if isinstance(value.get("privileged"), bool) else None
        ),
        allow_privilege_escalation=(
            value["allowPrivilegeEscalation"]
            if isinstance(value.get("allowPrivilegeEscalation"), bool)
            else None
        ),
        read_only_root_filesystem=(
            value["readOnlyRootFilesystem"]
            if isinstance(value.get("readOnlyRootFilesystem"), bool)
            else None
        ),
        run_as_non_root=(
            value["runAsNonRoot"] if isinstance(value.get("runAsNonRoot"), bool) else None
        ),
        run_as_user=_optional_int(value.get("runAsUser")),
        run_as_group=_optional_int(value.get("runAsGroup")),
        capabilities_add=tuple(str(item) for item in capabilities.get("add") or []),
        capabilities_drop=tuple(
            str(item) for item in capabilities.get("drop") or []
        ),
        se_linux_options=dict(selinux) if isinstance(selinux, dict) else {},
        seccomp_profile=dict(seccomp) if isinstance(seccomp, dict) else {},
    )


def parse_probe(
    probe_data: dict,
    probe_type: str,
    source: DataSourceRef,
    base_path: str,
) -> ProbeSpec:
    handler_type = None
    path = None
    port: int | str | None = None

    if "httpGet" in probe_data:
        handler_type = "httpGet"
        http_get = probe_data["httpGet"]
        path = http_get.get("path")
        port = http_get.get("port")
    elif "tcpSocket" in probe_data:
        handler_type = "tcpSocket"
        port = probe_data["tcpSocket"].get("port")
    elif "exec" in probe_data:
        handler_type = "exec"

    return ProbeSpec(
        probe_type=probe_type,
        handler_type=handler_type,
        path=path,
        port=port,
        initial_delay_seconds=_optional_int(probe_data.get("initialDelaySeconds")),
        period_seconds=_optional_int(probe_data.get("periodSeconds")),
        timeout_seconds=_optional_int(probe_data.get("timeoutSeconds")),
        success_threshold=_optional_int(probe_data.get("successThreshold")),
        failure_threshold=_optional_int(probe_data.get("failureThreshold")),
        termination_grace_period_seconds=_optional_int(
            probe_data.get("terminationGracePeriodSeconds")
        ),
        source=field_ref(source, base_path, None),
    )


def parse_container(
    container_data: dict,
    index: int,
    source: DataSourceRef,
    base_prefix: str = "spec.template.spec",
    container_collection: str = "containers",
) -> ContainerSpec:
    name = str(container_data.get("name", f"container-{index}"))
    base = f"{base_prefix}.{container_collection}[{index}]"

    resources = container_data.get("resources") or {}
    requests = resources.get("requests") or {}
    limits = resources.get("limits") or {}

    cpu_request = None
    cpu_limit = None
    memory_request = None
    memory_limit = None

    if "cpu" in requests:
        cpu_request = parse_cpu_quantity(
            requests["cpu"],
            source=source,
            field_path=f"{base}.resources.requests.cpu",
        )
    if "cpu" in limits:
        cpu_limit = parse_cpu_quantity(
            limits["cpu"],
            source=source,
            field_path=f"{base}.resources.limits.cpu",
        )
    if "memory" in requests:
        memory_request = parse_memory_quantity(
            requests["memory"],
            source=source,
            field_path=f"{base}.resources.requests.memory",
        )
    if "memory" in limits:
        memory_limit = parse_memory_quantity(
            limits["memory"],
            source=source,
            field_path=f"{base}.resources.limits.memory",
        )

    readiness_probe = None
    liveness_probe = None
    startup_probe = None

    if probe := container_data.get("readinessProbe"):
        if isinstance(probe, dict):
            readiness_probe = parse_probe(probe, "readinessProbe", source, f"{base}.readinessProbe")
    if probe := container_data.get("livenessProbe"):
        if isinstance(probe, dict):
            liveness_probe = parse_probe(probe, "livenessProbe", source, f"{base}.livenessProbe")
    if probe := container_data.get("startupProbe"):
        if isinstance(probe, dict):
            startup_probe = parse_probe(probe, "startupProbe", source, f"{base}.startupProbe")

    image = container_data.get("image")
    if image is not None:
        image = str(image)

    return ContainerSpec(
        name=name,
        image=image,
        cpu_request=cpu_request,
        cpu_limit=cpu_limit,
        memory_request=memory_request,
        memory_limit=memory_limit,
        readiness_probe=readiness_probe,
        liveness_probe=liveness_probe,
        startup_probe=startup_probe,
        security_context=_parse_container_security_context(
            container_data.get("securityContext")
        ),
        source=DataSourceRef(
            file_path=source.file_path,
            resource_kind=source.resource_kind,
            resource_name=source.resource_name,
            namespace=source.namespace,
        ),
    )


def parse_volumes(template_spec: dict, source: DataSourceRef, base_prefix: str) -> tuple[VolumeSpec, ...]:
    volumes: list[VolumeSpec] = []
    for idx, vol in enumerate(template_spec.get("volumes") or []):
        if not isinstance(vol, dict):
            continue
        name = str(vol.get("name", f"volume-{idx}"))
        base = f"{base_prefix}.volumes[{idx}]"
        volume_type = "unknown"
        claim_name = None

        if "persistentVolumeClaim" in vol:
            volume_type = "persistentVolumeClaim"
            pvc = vol["persistentVolumeClaim"]
            if isinstance(pvc, dict):
                claim_name = pvc.get("claimName")
                if claim_name is not None:
                    claim_name = str(claim_name)
        elif "emptyDir" in vol:
            volume_type = "emptyDir"
        elif "configMap" in vol:
            volume_type = "configMap"
        elif "secret" in vol:
            volume_type = "secret"
        elif "projected" in vol:
            volume_type = "projected"

        volumes.append(
            VolumeSpec(
                name=name,
                volume_type=volume_type,
                claim_name=claim_name,
                source=field_ref(source, base, volume_type),
            )
        )
    return tuple(volumes)


def parse_volume_mounts(
    containers_data: list,
    source: DataSourceRef,
    base_prefix: str,
) -> tuple[VolumeMountSpec, ...]:
    mounts: list[VolumeMountSpec] = []
    for c_idx, container in enumerate(containers_data):
        if not isinstance(container, dict):
            continue
        c_name = str(container.get("name", f"container-{c_idx}"))
        for m_idx, mount in enumerate(container.get("volumeMounts") or []):
            if not isinstance(mount, dict):
                continue
            base = f"{base_prefix}.containers[{c_idx}].volumeMounts[{m_idx}]"
            mounts.append(
                VolumeMountSpec(
                    name=str(mount.get("name", "")),
                    mount_path=mount.get("mountPath"),
                    read_only=mount.get("readOnly"),
                    container_name=c_name,
                    source=field_ref(source, base, mount.get("mountPath")),
                )
            )
    return tuple(mounts)


def extract_resource_refs(
    template_spec: dict,
    containers_data: list,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    configmaps: set[str] = set()
    secrets: set[str] = set()
    pull_secrets: set[str] = set()

    for ips in template_spec.get("imagePullSecrets") or []:
        if isinstance(ips, dict) and ips.get("name"):
            pull_secrets.add(str(ips["name"]))
            secrets.add(str(ips["name"]))

    for vol in template_spec.get("volumes") or []:
        if not isinstance(vol, dict):
            continue
        if "configMap" in vol and isinstance(vol["configMap"], dict):
            name = vol["configMap"].get("name")
            if name:
                configmaps.add(str(name))
        if "secret" in vol and isinstance(vol["secret"], dict):
            name = vol["secret"].get("secretName")
            if name:
                secrets.add(str(name))
        projected = vol.get("projected")
        if isinstance(projected, dict):
            for source in projected.get("sources") or []:
                if not isinstance(source, dict):
                    continue
                configmap = source.get("configMap")
                if isinstance(configmap, dict) and configmap.get("name"):
                    configmaps.add(str(configmap["name"]))
                secret = source.get("secret")
                if isinstance(secret, dict) and secret.get("name"):
                    secrets.add(str(secret["name"]))

    for container in containers_data:
        if not isinstance(container, dict):
            continue
        for env_from in container.get("envFrom") or []:
            if not isinstance(env_from, dict):
                continue
            if "configMapRef" in env_from and isinstance(env_from["configMapRef"], dict):
                name = env_from["configMapRef"].get("name")
                if name:
                    configmaps.add(str(name))
            if "secretRef" in env_from and isinstance(env_from["secretRef"], dict):
                name = env_from["secretRef"].get("name")
                if name:
                    secrets.add(str(name))
        for env in container.get("env") or []:
            if not isinstance(env, dict):
                continue
            value_from = env.get("valueFrom")
            if not isinstance(value_from, dict):
                continue
            if "configMapKeyRef" in value_from:
                ref = value_from["configMapKeyRef"]
                if isinstance(ref, dict) and ref.get("name"):
                    configmaps.add(str(ref["name"]))
            if "secretKeyRef" in value_from:
                ref = value_from["secretKeyRef"]
                if isinstance(ref, dict) and ref.get("name"):
                    secrets.add(str(ref["name"]))

    return (
        tuple(sorted(configmaps)),
        tuple(sorted(secrets)),
        tuple(sorted(pull_secrets)),
    )


def extract_workload_resource_refs(
    template_spec: dict,
    containers_data: list,
    source: DataSourceRef,
    base_prefix: str,
) -> tuple[WorkloadResourceReference, ...]:
    refs: list[WorkloadResourceReference] = []

    def add(
        *,
        resource_kind: str,
        name: object,
        usage: str,
        field_path: str,
        container_name: str | None = None,
        key: object | None = None,
        optional: object | None = None,
    ) -> None:
        if name is None or str(name) == "":
            return
        refs.append(
            WorkloadResourceReference(
                resource_kind=resource_kind,
                name=str(name),
                usage=usage,
                container_name=container_name,
                key=str(key) if key is not None else None,
                optional=bool(optional) if isinstance(optional, bool) else None,
                source=field_ref(source, field_path, name),
            )
        )

    for index, raw_pull_secret in enumerate(template_spec.get("imagePullSecrets") or []):
        if not isinstance(raw_pull_secret, dict):
            continue
        add(
            resource_kind="Secret",
            name=raw_pull_secret.get("name"),
            usage="imagePullSecrets",
            field_path=f"{base_prefix}.imagePullSecrets[{index}].name",
        )

    for volume_index, volume in enumerate(template_spec.get("volumes") or []):
        if not isinstance(volume, dict):
            continue
        volume_path = f"{base_prefix}.volumes[{volume_index}]"
        pvc = volume.get("persistentVolumeClaim")
        if isinstance(pvc, dict):
            add(
                resource_kind="PersistentVolumeClaim",
                name=pvc.get("claimName"),
                usage="volume",
                field_path=f"{volume_path}.persistentVolumeClaim.claimName",
            )
        configmap = volume.get("configMap")
        if isinstance(configmap, dict):
            items = configmap.get("items")
            if isinstance(items, list) and items:
                for item_index, item in enumerate(items):
                    if isinstance(item, dict):
                        add(
                            resource_kind="ConfigMap",
                            name=configmap.get("name"),
                            usage="volumeKey",
                            field_path=f"{volume_path}.configMap.items[{item_index}]",
                            key=item.get("key"),
                            optional=configmap.get("optional"),
                        )
            else:
                add(
                    resource_kind="ConfigMap",
                    name=configmap.get("name"),
                    usage="volume",
                    field_path=f"{volume_path}.configMap.name",
                    optional=configmap.get("optional"),
                )
        secret = volume.get("secret")
        if isinstance(secret, dict):
            items = secret.get("items")
            if isinstance(items, list) and items:
                for item_index, item in enumerate(items):
                    if isinstance(item, dict):
                        add(
                            resource_kind="Secret",
                            name=secret.get("secretName"),
                            usage="volumeKey",
                            field_path=f"{volume_path}.secret.items[{item_index}]",
                            key=item.get("key"),
                            optional=secret.get("optional"),
                        )
            else:
                add(
                    resource_kind="Secret",
                    name=secret.get("secretName"),
                    usage="volume",
                    field_path=f"{volume_path}.secret.secretName",
                    optional=secret.get("optional"),
                )
        projected = volume.get("projected")
        if isinstance(projected, dict):
            for source_index, projected_source in enumerate(projected.get("sources") or []):
                if not isinstance(projected_source, dict):
                    continue
                projected_path = f"{volume_path}.projected.sources[{source_index}]"
                projected_configmap = projected_source.get("configMap")
                if isinstance(projected_configmap, dict):
                    items = projected_configmap.get("items")
                    if isinstance(items, list) and items:
                        for item_index, item in enumerate(items):
                            if isinstance(item, dict):
                                add(
                                    resource_kind="ConfigMap",
                                    name=projected_configmap.get("name"),
                                    usage="projectedVolumeKey",
                                    field_path=(
                                        f"{projected_path}.configMap.items[{item_index}]"
                                    ),
                                    key=item.get("key"),
                                    optional=projected_configmap.get("optional"),
                                )
                    else:
                        add(
                            resource_kind="ConfigMap",
                            name=projected_configmap.get("name"),
                            usage="projectedVolume",
                            field_path=f"{projected_path}.configMap.name",
                            optional=projected_configmap.get("optional"),
                        )
                projected_secret = projected_source.get("secret")
                if isinstance(projected_secret, dict):
                    items = projected_secret.get("items")
                    if isinstance(items, list) and items:
                        for item_index, item in enumerate(items):
                            if isinstance(item, dict):
                                add(
                                    resource_kind="Secret",
                                    name=projected_secret.get("name"),
                                    usage="projectedVolumeKey",
                                    field_path=f"{projected_path}.secret.items[{item_index}]",
                                    key=item.get("key"),
                                    optional=projected_secret.get("optional"),
                                )
                    else:
                        add(
                            resource_kind="Secret",
                            name=projected_secret.get("name"),
                            usage="projectedVolume",
                            field_path=f"{projected_path}.secret.name",
                            optional=projected_secret.get("optional"),
                        )

    for container_index, container in enumerate(containers_data):
        if not isinstance(container, dict):
            continue
        container_name = str(container.get("name", f"container-{container_index}"))
        container_path = f"{base_prefix}.containers[{container_index}]"
        for env_from_index, env_from in enumerate(container.get("envFrom") or []):
            if not isinstance(env_from, dict):
                continue
            env_from_path = f"{container_path}.envFrom[{env_from_index}]"
            configmap = env_from.get("configMapRef")
            if isinstance(configmap, dict):
                add(
                    resource_kind="ConfigMap",
                    name=configmap.get("name"),
                    usage="envFrom",
                    container_name=container_name,
                    field_path=f"{env_from_path}.configMapRef.name",
                    optional=configmap.get("optional"),
                )
            secret = env_from.get("secretRef")
            if isinstance(secret, dict):
                add(
                    resource_kind="Secret",
                    name=secret.get("name"),
                    usage="envFrom",
                    container_name=container_name,
                    field_path=f"{env_from_path}.secretRef.name",
                    optional=secret.get("optional"),
                )
        for env_index, env in enumerate(container.get("env") or []):
            if not isinstance(env, dict):
                continue
            value_from = env.get("valueFrom")
            if not isinstance(value_from, dict):
                continue
            env_path = f"{container_path}.env[{env_index}].valueFrom"
            configmap = value_from.get("configMapKeyRef")
            if isinstance(configmap, dict):
                add(
                    resource_kind="ConfigMap",
                    name=configmap.get("name"),
                    usage="envKeyRef",
                    container_name=container_name,
                    key=configmap.get("key"),
                    optional=configmap.get("optional"),
                    field_path=f"{env_path}.configMapKeyRef",
                )
            secret = value_from.get("secretKeyRef")
            if isinstance(secret, dict):
                add(
                    resource_kind="Secret",
                    name=secret.get("name"),
                    usage="envKeyRef",
                    container_name=container_name,
                    key=secret.get("key"),
                    optional=secret.get("optional"),
                    field_path=f"{env_path}.secretKeyRef",
                )

    return tuple(
        sorted(
            refs,
            key=lambda ref: (
                ref.resource_kind,
                ref.name,
                ref.usage,
                ref.container_name or "",
                ref.key or "",
                ref.source.field_path,
            ),
        )
    )
