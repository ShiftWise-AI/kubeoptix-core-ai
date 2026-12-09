"""Read a single Harvester quantum-evidence snapshot."""

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.quantum import QuantumEvidence
from kubeoptix_core_ai.models.source import DataSourceRef
from kubeoptix_core_ai.parsers.certificate import _parse_datetime

_CERTIFICATE_EXTENSIONS = frozenset({
    "subject_alternative_name", "basic_constraints", "key_usage",
    "extended_key_usage", "subject_key_identifier", "authority_key_identifier",
})


class Extension(BaseModel):
    value: tuple[str, ...] = ()


class CertificateRecord(BaseModel):
    namespace: str
    resource: str
    key: str
    certificate_index: int
    subject: str | None = None
    issuer: str | None = None
    serial: str | None = None
    not_before: str | None = None
    not_after: str | None = None
    sha256_fingerprint: str | None = None
    signature_algorithm: str | None = None
    public_key_algorithm: str | None = None
    public_key_details: str | None = None
    public_key_curve: str | None = None
    extensions: dict[str, Extension] = Field(default_factory=dict)


class Certificates(BaseModel):
    status: str
    certificates: tuple[CertificateRecord, ...] = ()


def parse_quantum_evidence(path: Path, namespace: str) -> tuple[QuantumEvidence, tuple[CertificateSpec, ...]]:
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema_version") != 2:
            raise ValueError("unsupported schema or invalid document")
        if payload.get("namespace") != namespace:
            raise ValueError("namespace mismatch")
        records = Certificates.model_validate(payload.get("certificate_evidence"))
        if records.status not in ("collected", "not_collected"):
            raise ValueError("invalid certificate collection status")
        if records.status == "not_collected" and records.certificates:
            raise ValueError("uncollected certificates cannot contain entries")
        evidence = QuantumEvidence.model_validate({
            **payload, "source_path": str(path), "certificate_status": records.status,
        })
        certificates = []
        for index, record in enumerate(records.certificates):
            kind, separator, name = record.resource.partition("/")
            if not separator or not name or record.namespace != namespace or record.certificate_index < 1:
                raise ValueError("invalid certificate resource or namespace")
            dates = (_parse_datetime(record.not_before), _parse_datetime(record.not_after))
            if (record.not_before and dates[0] is None) or (record.not_after and dates[1] is None):
                raise ValueError("invalid certificate date")
            bits = re.search(r"\((\d+)\s+bit\)", record.public_key_details or "", re.IGNORECASE)
            extension = record.extensions.get("subject_alternative_name")
            sans = tuple(
                item.strip() for value in (extension.value if extension else ())
                for item in value.split(",") if item.strip()
            )
            resource_kind = {"secrets": "Secret", "configmaps": "ConfigMap", "routes": "Route"}.get(kind, kind)
            route_cert = resource_kind == "Route" and record.key == "certificate"
            certificates.append(CertificateSpec(
                name=f"{record.resource}/{record.key}#{record.certificate_index}",
                namespace=namespace, secret_name=name, resource_key=record.key,
                certificate_index=record.certificate_index, subject=record.subject,
                issuer=record.issuer, serial=record.serial, fingerprint=record.sha256_fingerprint,
                signature_algorithm=record.signature_algorithm,
                public_key_algorithm=record.public_key_algorithm,
                key_size=int(bits.group(1)) if bits else None, curve=record.public_key_curve,
                not_before=dates[0], not_after=dates[1], sans=sans,
                extensions={
                    key: extension.value for key, extension in record.extensions.items()
                    if key in _CERTIFICATE_EXTENSIONS
                },
                usages=("Ingress / Route",) if route_cert else (),
                usage_confidence="HIGH" if route_cert else "UNKNOWN",
                source=DataSourceRef(
                    file_path=f"{path}#/certificate_evidence/certificates/{index}",
                    resource_kind=resource_kind, resource_name=name, namespace=namespace,
                ),
            ))
        return evidence, tuple(certificates)
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError, ValueError, TypeError) as exc:
        raise ParseError("Invalid quantum evidence (schema, namespace, timestamp or data)", file_path=path) from exc
