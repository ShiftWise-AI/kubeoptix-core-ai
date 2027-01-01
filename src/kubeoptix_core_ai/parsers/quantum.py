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
    certificate_version: str | int | None = None
    public_key_oid: str | None = None
    signature_algorithm_oid: str | None = None
    certificate_format: str | None = None
    certificate_source: dict[str, Any] | None = None
    validity: dict[str, Any] = Field(default_factory=dict)
    cryptographic_metadata: dict[str, Any] = Field(default_factory=dict)
    quantum_assessment: dict[str, Any] = Field(default_factory=dict)
    legacy_assessment: dict[str, Any] = Field(default_factory=dict)
    chain_metadata: dict[str, Any] = Field(default_factory=dict)
    extensions: dict[str, Extension] = Field(default_factory=dict)


class Certificates(BaseModel):
    status: str
    certificates: tuple[CertificateRecord, ...] = ()


def parse_quantum_evidence(path: Path, namespace: str) -> tuple[QuantumEvidence, tuple[CertificateSpec, ...]]:
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema_version") not in (2, 3, 4):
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
            cryptographic = record.cryptographic_metadata
            validity = record.validity
            not_before = record.not_before or validity.get("not_before")
            not_after = record.not_after or validity.get("not_after")
            signature_algorithm = (
                cryptographic.get("signature_algorithm")
                or record.signature_algorithm
            )
            public_key_algorithm = (
                cryptographic.get("public_key_algorithm")
                or record.public_key_algorithm
            )
            public_key_details = record.public_key_details
            if public_key_details is None and cryptographic.get("public_key_size") is not None:
                public_key_details = f"({cryptographic['public_key_size']} bit)"
            public_key_curve = (
                cryptographic.get("named_curve")
                or record.public_key_curve
            )
            dates = (_parse_datetime(not_before), _parse_datetime(not_after))
            if (not_before and dates[0] is None) or (not_after and dates[1] is None):
                raise ValueError("invalid certificate date")
            bits = re.search(r"\((\d+)\s+bit\)", public_key_details or "", re.IGNORECASE)
            if bits is None and isinstance(cryptographic.get("public_key_size"), int):
                bits = re.search(r"(\d+)", str(cryptographic["public_key_size"]))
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
                certificate_id=record.sha256_fingerprint,
                certificate_format=record.certificate_format,
                public_key_oid=record.public_key_oid or cryptographic.get("public_key_oid"),
                signature_algorithm_oid=(
                    record.signature_algorithm_oid
                    or cryptographic.get("signature_algorithm_oid")
                ),
                signature_hash_algorithm=cryptographic.get("signature_hash_algorithm"),
                signature_algorithm=signature_algorithm,
                public_key_algorithm=public_key_algorithm,
                key_size=int(bits.group(1)) if bits else None, curve=public_key_curve,
                not_before=dates[0], not_after=dates[1], sans=sans,
                extensions={
                    key: extension.value for key, extension in record.extensions.items()
                    if key in _CERTIFICATE_EXTENSIONS
                },
                is_self_signed=record.chain_metadata.get("is_self_signed")
                if "is_self_signed" in record.chain_metadata else None,
                chain_verified=(
                    True
                    if record.chain_metadata.get("chain_validation_status") == "verified"
                    else False
                    if record.chain_metadata.get("chain_validation_status") in ("invalid", "failed")
                    else None
                ),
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
