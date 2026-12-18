"""Parsers for Service endpoints and EndpointSlices."""

from __future__ import annotations

from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.inventory import (
    EndpointAddressSpec,
    EndpointPortSpec,
    ServiceEndpointsSpec,
)
from kubeoptix_core_ai.models.source import FieldRef, source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _target_ref(raw: object) -> dict:
    return raw if isinstance(raw, dict) else {}


def _service_name(document: dict) -> str:
    metadata = document.get("metadata") or {}
    if document.get("kind") == "Endpoints":
        return str(metadata.get("name", ""))
    labels = metadata.get("labels") or {}
    label_name = labels.get("kubernetes.io/service-name") if isinstance(labels, dict) else None
    return str(label_name or "")


def parse_endpoints(file_path: Path) -> ServiceEndpointsSpec:
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "Endpoints":
        raise ParseError(
            f"kind esperado 'Endpoints', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    addresses: list[EndpointAddressSpec] = []
    ports: list[EndpointPortSpec] = []
    for subset_index, subset in enumerate(document.get("subsets") or []):
        if not isinstance(subset, dict):
            continue
        for state, ready in (("addresses", True), ("notReadyAddresses", False)):
            for address_index, raw_address in enumerate(subset.get(state) or []):
                if not isinstance(raw_address, dict):
                    continue
                address = raw_address.get("ip")
                if not address:
                    continue
                target = _target_ref(raw_address.get("targetRef"))
                field_path = f"subsets[{subset_index}].{state}[{address_index}]"
                addresses.append(
                    EndpointAddressSpec(
                        address=str(address),
                        ready=ready,
                        hostname=raw_address.get("hostname"),
                        node_name=raw_address.get("nodeName"),
                        target_kind=target.get("kind"),
                        target_name=target.get("name"),
                        target_namespace=target.get("namespace"),
                        target_uid=target.get("uid"),
                        source=FieldRef(
                            file_path=source.file_path,
                            field_path=field_path,
                        ),
                    )
                )
        for port_index, raw_port in enumerate(subset.get("ports") or []):
            if not isinstance(raw_port, dict):
                continue
            ports.append(
                EndpointPortSpec(
                    name=raw_port.get("name"),
                    port=_optional_int(raw_port.get("port")),
                    protocol=raw_port.get("protocol"),
                    app_protocol=raw_port.get("appProtocol"),
                    source=FieldRef(
                        file_path=source.file_path,
                        field_path=f"subsets[{subset_index}].ports[{port_index}]",
                    ),
                )
            )

    return ServiceEndpointsSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        service_name=_service_name(document),
        resource_kind="Endpoints",
        addresses=tuple(addresses),
        ports=tuple(ports),
        source=source,
    )


def parse_endpoint_slice(file_path: Path) -> ServiceEndpointsSpec:
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "EndpointSlice":
        raise ParseError(
            f"kind esperado 'EndpointSlice', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    addresses: list[EndpointAddressSpec] = []
    ports: list[EndpointPortSpec] = []

    for port_index, raw_port in enumerate(document.get("ports") or []):
        if not isinstance(raw_port, dict):
            continue
        ports.append(
            EndpointPortSpec(
                name=raw_port.get("name"),
                port=_optional_int(raw_port.get("port")),
                protocol=raw_port.get("protocol"),
                app_protocol=raw_port.get("appProtocol"),
                source=FieldRef(
                    file_path=source.file_path,
                    field_path=f"ports[{port_index}]",
                ),
            )
        )

    for endpoint_index, raw_endpoint in enumerate(document.get("endpoints") or []):
        if not isinstance(raw_endpoint, dict):
            continue
        target = _target_ref(raw_endpoint.get("targetRef"))
        conditions = raw_endpoint.get("conditions")
        conditions = conditions if isinstance(conditions, dict) else {}
        for address_index, address in enumerate(raw_endpoint.get("addresses") or []):
            if not address:
                continue
            field_path = f"endpoints[{endpoint_index}].addresses[{address_index}]"
            addresses.append(
                EndpointAddressSpec(
                    address=str(address),
                    ready=conditions.get("ready"),
                    serving=conditions.get("serving"),
                    terminating=conditions.get("terminating"),
                    hostname=raw_endpoint.get("hostname"),
                    node_name=raw_endpoint.get("nodeName"),
                    target_kind=target.get("kind"),
                    target_name=target.get("name"),
                    target_namespace=target.get("namespace"),
                    target_uid=target.get("uid"),
                    source=FieldRef(
                        file_path=source.file_path,
                        field_path=field_path,
                    ),
                )
            )

    return ServiceEndpointsSpec(
        name=str(metadata.get("name", file_path.stem)),
        namespace=str(metadata.get("namespace", "")),
        service_name=_service_name(document),
        resource_kind="EndpointSlice",
        address_type=document.get("addressType"),
        addresses=tuple(addresses),
        ports=tuple(ports),
        source=source,
    )
