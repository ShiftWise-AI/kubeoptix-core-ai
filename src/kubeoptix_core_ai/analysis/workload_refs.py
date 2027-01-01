"""Referências de comunicação extraídas dos YAMLs de workload (sem inferência)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.inventory import PLATFORM_CA_CONFIGMAPS, ConfigMapSpec
from kubeoptix_core_ai.models.workload import Workload
from kubeoptix_core_ai.parsers.base import load_yaml_file

_DATABASE_SECRET_MARKERS = (
    "database",
    "db-",
    "-db",
    "jdbc",
    "postgres",
    "oracle",
    "mysql",
    "mongo",
    "mariadb",
    "sql",
)

_URL_HOST = re.compile(r"\b[a-z][a-z0-9+.-]*://(?:[^/@\s]+@)?([a-z0-9.-]+)(?=[:/?#\s\"']|$)", re.I)
_BARE_HOST = re.compile(r"([a-z0-9.-]+)(?::\d+)?", re.I)
_SERVICE_KEY = re.compile(
    r"(?:url|host(?:name)?|endpoint|uri|server|addr(?:ess)?|service|svc|gateway|backend|broker)s?$"
    r"|^(?:api|db|database|redis|cache)$", re.I,
)
_NON_ENDPOINT_KEY = re.compile(r"password|passwd|secret|token|credential|private|api[_-]?key|user(?:name)?$", re.I)
_PLATFORM_SECRET = re.compile(r"(?:.+-(?:token|dockercfg)-[a-z0-9]+|(?:default|deployer|builder)-(?:token|dockercfg))")


def application_objects(workload: Workload) -> tuple[tuple[str, str], ...]:
    objects = {("ConfigMap", name) for name in workload.referenced_configmaps}
    objects.update(("Secret", name) for name in workload.referenced_secrets)
    objects.update(("PVC", volume.claim_name) for volume in workload.volumes if volume.claim_name)
    for ref in workload.resource_references:
        if ref.resource_kind in {"ConfigMap", "Secret", "PersistentVolumeClaim"} and ref.usage != "imagePullSecrets":
            kind = "PVC" if ref.resource_kind == "PersistentVolumeClaim" else ref.resource_kind
            objects.add((kind, ref.name))
    return tuple(sorted(
        (kind, name) for kind, name in objects
        if not (kind == "ConfigMap" and name in PLATFORM_CA_CONFIGMAPS)
        and not (kind == "Secret" and _PLATFORM_SECRET.fullmatch(name))
    ))


def config_value_service_names(
    value: str, *, key: str | None = None, namespace: str = "",
) -> tuple[str, ...]:
    """Extract hosts, never URL paths, external domains or another namespace's Services."""
    if key and _NON_ENDPOINT_KEY.search(key):
        return ()
    hosts = _URL_HOST.findall(value)
    if not hosts and (match := _BARE_HOST.fullmatch(value.strip())):
        host = match[1]
        if ".svc" in host or key is None or _SERVICE_KEY.search(key):
            hosts = [host]
    names: set[str] = set()
    for host in hosts:
        name, _, suffix = host.rstrip(".").lower().partition(".")
        if suffix and suffix not in {namespace, f"{namespace}.svc", f"{namespace}.svc.cluster.local"}:
            continue
        if re.fullmatch(r"[a-z][a-z0-9-]*", name) and name not in {"localhost", "true", "false"}:
            names.add(name)
    return tuple(sorted(names))


@dataclass(frozen=True)
class ServiceReference:
    name: str
    field_path: str
    key: str
    configmap: str | None = None
    config_key: str | None = None


def load_deployment_document(workload: Workload) -> dict | None:
    try:
        return load_yaml_file(Path(workload.source.file_path))
    except (OSError, ParseError):
        return None


def container_specs(workload: Workload) -> list[dict]:
    document = load_deployment_document(workload)
    if not document:
        return []
    template_spec = ((document.get("spec") or {}).get("template") or {}).get("spec") or {}
    containers = template_spec.get("containers") or []
    return [c for c in containers if isinstance(c, dict)]


def is_database_secret_name(name: str) -> bool:
    lower = name.lower()
    return any(marker in lower for marker in _DATABASE_SECRET_MARKERS)


def extract_database_refs(workload: Workload) -> tuple[tuple[str, str], ...]:
    """Referências a banco de dados via nome de Secret no YAML (sem ler conteúdo)."""
    refs: list[tuple[str, str]] = []
    for c_idx, container in enumerate(container_specs(workload)):
        for ef_idx, env_from in enumerate(container.get("envFrom") or []):
            if not isinstance(env_from, dict):
                continue
            secret_ref = env_from.get("secretRef")
            if not isinstance(secret_ref, dict):
                continue
            name = secret_ref.get("name")
            if not name or not is_database_secret_name(str(name)):
                continue
            field_path = (
                f"spec.template.spec.containers[{c_idx}].envFrom[{ef_idx}].secretRef"
            )
            refs.append((str(name), field_path))
        for e_idx, env in enumerate(container.get("env") or []):
            if not isinstance(env, dict):
                continue
            value = env.get("value")
            if not isinstance(value, str):
                continue
            if "jdbc:" in value.lower() or "database" in value.lower():
                refs.append(
                    (
                        value[:48],
                        f"spec.template.spec.containers[{c_idx}].env[{e_idx}].value",
                    )
                )
    return tuple(refs)


def declared_service_references(
    workload: Workload,
    configmaps: tuple[ConfigMapSpec, ...] | list[ConfigMapSpec] = (),
) -> tuple[ServiceReference, ...]:
    refs: list[ServiceReference] = []
    cm_index = {
        cm.name: cm for cm in configmaps
        if cm.namespace in {"", workload.namespace} and cm.name not in PLATFORM_CA_CONFIGMAPS
    }

    def add(value: str, key: str, path: str, cm: str | None = None, cm_key: str | None = None) -> None:
        for name in config_value_service_names(value, key=key, namespace=workload.namespace):
            refs.append(ServiceReference(name, path, key, cm, cm_key))

    spec = (load_deployment_document(workload) or {}).get("spec") or {}
    prefix = "spec"
    if workload.kind == "CronJob":
        spec = (spec.get("jobTemplate") or {}).get("spec") or {}
        prefix += ".jobTemplate.spec"
    pod = (spec.get("template") or {}).get("spec") or {}
    prefix += ".template.spec"
    cm_refs: set[tuple[str, str | None, str, str | None]] = set()
    for field in ("containers", "initContainers"):
        for index, container in enumerate(pod.get(field) or ()):
            if not isinstance(container, dict):
                continue
            base = f"{prefix}.{field}[{index}]"
            for env_index, env in enumerate(container.get("env") or ()):
                if not isinstance(env, dict):
                    continue
                path = f"{base}.env[{env_index}]"
                env_name = str(env.get("name", ""))
                if isinstance(value := env.get("value"), str):
                    add(value, env_name, f"{path}.value")
                value_from = env.get("valueFrom")
                ref = value_from.get("configMapKeyRef") if isinstance(value_from, dict) else None
                if isinstance(ref, dict) and ref.get("name") and ref.get("key"):
                    cm_refs.add((ref["name"], ref["key"], f"{path}.valueFrom.configMapKeyRef", env_name))
            for env_index, env_from in enumerate(container.get("envFrom") or ()):
                ref = env_from.get("configMapRef") if isinstance(env_from, dict) else None
                if isinstance(ref, dict) and ref.get("name"):
                    cm_refs.add((ref["name"], None, f"{base}.envFrom[{env_index}].configMapRef", None))

    env_paths = {path for _, _, path, _ in cm_refs}
    cm_refs.update((ref.name, ref.key, ref.source.field_path, None) for ref in workload.resource_references
                   if ref.resource_kind == "ConfigMap" and ref.source.field_path not in env_paths)
    detailed_names = {name for name, _, _, _ in cm_refs}
    cm_refs.update((name, None, prefix, None) for name in workload.referenced_configmaps if name not in detailed_names)
    for cm_name, ref_key, path, env_name in sorted(cm_refs, key=lambda ref: (ref[0], ref[2], ref[1] or "")):
        if cm := cm_index.get(cm_name):
            for key, value in cm.data.items():
                if (ref_key is None or key == ref_key) and not _NON_ENDPOINT_KEY.search(key):
                    context = env_name if env_name and (_SERVICE_KEY.search(env_name) or _NON_ENDPOINT_KEY.search(env_name)) else key
                    add(value, context, path, cm_name, key)
    return tuple(dict.fromkeys(refs))


def extract_service_calls(
    workload: Workload,
    service_names: set[str],
    configmaps: tuple | list = (),
) -> tuple[tuple[str, str, str], ...]:
    """Chamadas declaradas cujos Services de destino constam no inventário."""
    return tuple(
        (ref.name, ref.field_path, ref.key)
        for ref in declared_service_references(workload, configmaps)
        if ref.name in service_names
    )


def extract_cross_namespace_service_refs(
    workload: Workload,
) -> tuple[tuple[str, str, str], ...]:
    """Secrets/ConfigMaps em outros namespaces referenciados explicitamente no YAML."""
    refs: list[tuple[str, str, str]] = []
    for c_idx, container in enumerate(container_specs(workload)):
        for e_idx, env in enumerate(container.get("env") or []):
            if not isinstance(env, dict):
                continue
            value_from = env.get("valueFrom")
            if not isinstance(value_from, dict):
                continue
            for ref_key in ("configMapKeyRef", "secretKeyRef"):
                if ref_key not in value_from or not isinstance(value_from[ref_key], dict):
                    continue
                ref = value_from[ref_key]
                other_ns = ref.get("namespace")
                name = ref.get("name")
                if not other_ns or not name or other_ns == workload.namespace:
                    continue
                if not is_database_secret_name(str(name)):
                    continue
                field_path = (
                    f"spec.template.spec.containers[{c_idx}].env[{e_idx}]"
                    f".valueFrom.{ref_key}"
                )
                refs.append((str(other_ns), str(name), field_path))
    return tuple(refs)
