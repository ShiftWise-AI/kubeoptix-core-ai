"""Certificate metadata parsing from Kubernetes Secret artifacts.

The parser intentionally never retains private-key material.  It uses only
certificate and explicitly collected metadata fields.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.source import DataSourceRef, source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple, set)):
        return tuple(sorted({str(v).strip() for v in value if str(v).strip()}))
    text = _text(value)
    if not text:
        return ()
    return tuple(v.strip() for v in text.replace(";", ",").split(",") if v.strip())


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = _text(value)
    if not text:
        return None
    normalized = text.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        try:
            return datetime.strptime(text, "%b %d %H:%M:%S %Y %Z").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            return None


def parse_certificate_metadata(file_path: Path, namespace: str) -> CertificateSpec:
    """Read the harvester's public OpenSSL headers, never source key material."""
    try:
        lines = file_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ParseError("Cannot read certificate metadata", file_path=file_path) from exc

    fields: dict[str, str] = {}
    sans: list[str] = []
    san_section = False
    for line in lines:
        stripped = line.strip()
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            fields[key.strip()] = value.strip()
        if stripped.startswith("X509v3 Subject Alternative Name:"):
            san_section = True
        elif san_section and line[:1].isspace():
            sans.extend(part.strip() for part in stripped.split(",") if part.strip())
        else:
            san_section = False

    resource = fields.get("resource", "")
    kind, separator, name = resource.partition("/")
    if not separator or not name or not any(
        fields.get(key) for key in ("subject", "issuer", "notBefore", "notAfter")
    ):
        raise ParseError("Invalid certificate metadata headers", file_path=file_path)
    index = fields.get("certificate_index")
    try:
        certificate_index = int(index) if index is not None else None
    except ValueError as exc:
        raise ParseError("Invalid certificate index", file_path=file_path) from exc

    for key in ("notBefore", "notAfter"):
        if fields.get(key) and _parse_datetime(fields[key]) is None:
            raise ParseError("Invalid certificate validity date", file_path=file_path)

    resource_kind = {
        "secrets": "Secret",
        "configmaps": "ConfigMap",
        "routes": "Route",
        "routes.route.openshift.io": "Route",
    }.get(kind, kind)
    subject = fields.get("subject")
    cn = re.search(r"(?:^|(?<!\\),)CN=((?:\\.|[^,])*)", subject or "")
    key = fields.get("key")
    route_certificate = resource_kind == "Route" and key == "certificate"
    key_details = fields.get("public_key_details", "")
    bits = re.search(r"\((\d+)\s+bit\)", key_details, re.IGNORECASE)
    return CertificateSpec(
        name=f"{resource}/{key or file_path.stem}#{certificate_index or 1}",
        namespace=fields.get("namespace") or namespace,
        secret_name=name,
        resource_key=key,
        certificate_index=certificate_index,
        serial=fields.get("serial"),
        fingerprint=next(
            (
                value
                for key, value in fields.items()
                if key.lower() == "sha256 fingerprint"
            ),
            None,
        ),
        signature_algorithm=fields.get("signature_algorithm"),
        public_key_algorithm=fields.get("public_key_algorithm"),
        key_size=int(bits.group(1)) if bits else None,
        curve=fields.get("public_key_curve"),
        subject=subject,
        common_name=cn.group(1) if cn else None,
        issuer=fields.get("issuer"),
        sans=tuple(sans),
        not_before=_parse_datetime(fields.get("notBefore")),
        not_after=_parse_datetime(fields.get("notAfter")),
        usages=("Ingress / Route",) if route_certificate else (),
        usage_confidence="HIGH" if route_certificate else "UNKNOWN",
        source=DataSourceRef(
            file_path=str(file_path),
            namespace=fields.get("namespace") or namespace,
            resource_kind=resource_kind,
            resource_name=name,
        ),
    )


def _decode_secret_value(value: Any) -> bytes | None:
    text = _text(value)
    if not text:
        return None
    try:
        return base64.b64decode(text, validate=True)
    except Exception:
        return text.encode("utf-8")


def _metadata_values(document: dict[str, Any]) -> dict[str, Any]:
    metadata = document.get("metadata") or {}
    annotations = metadata.get("annotations") or {}
    values: dict[str, Any] = {}
    if isinstance(annotations, dict):
        for key, value in annotations.items():
            normalized = str(key).lower().rsplit("/", 1)[-1].replace("-", "_")
            values[normalized] = value
    data = document.get("data") or {}
    if isinstance(data, dict):
        for key, value in data.items():
            lk = str(key).lower()
            if lk in {"certificate_metadata", "certificate-metadata", "cert_metadata", "x509_metadata", "metadata.json"}:
                decoded = _decode_secret_value(value)
                if decoded:
                    try:
                        parsed = json.loads(decoded.decode("utf-8"))
                        if isinstance(parsed, dict):
                            values.update({str(k).lower().replace("-", "_"): v for k, v in parsed.items()})
                    except Exception:
                        pass
    return values


def _first(metadata: dict[str, Any], *keys: str) -> Any:
    lowered = {str(k).lower().replace("-", "_"): v for k, v in metadata.items()}
    for key in keys:
        value = lowered.get(key.lower().replace("-", "_"))
        if value is not None:
            return value
    return None


def _certificate_pem(document: dict[str, Any]) -> bytes | None:
    data = document.get("data") or {}
    if not isinstance(data, dict):
        return None
    for key in ("tls.crt", "tls-cert", "tls_cert", "crt", "certificate", "cert", "cert.pem"):
        if key in data:
            return _decode_secret_value(data[key])
    for key, value in data.items():
        lk = str(key).lower()
        if lk.endswith((".crt", ".pem", "_certificate", "-certificate", "certificate")):
            decoded = _decode_secret_value(value)
            if decoded:
                return decoded
    return None


def _parse_pem(pem: bytes | None) -> dict[str, Any]:
    if not pem:
        return {}
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed25519, ed448, rsa
    except Exception:
        return {}

    try:
        certificate = x509.load_pem_x509_certificate(pem)
    except Exception:
        return {}

    public_key = certificate.public_key()
    if isinstance(public_key, rsa.RSAPublicKey):
        public_algorithm = "RSA"
        key_size = public_key.key_size
        curve = None
    elif isinstance(public_key, ec.EllipticCurvePublicKey):
        public_algorithm = "ECC"
        key_size = public_key.key_size
        curve = public_key.curve.name
    elif isinstance(public_key, dsa.DSAPublicKey):
        public_algorithm = "DSA"
        key_size = public_key.key_size
        curve = None
    elif isinstance(public_key, (ed25519.Ed25519PublicKey, ed448.Ed448PublicKey)):
        public_algorithm = public_key.__class__.__name__.replace("PublicKey", "").upper()
        key_size = None
        curve = None
    else:
        public_algorithm = public_key.__class__.__name__
        key_size = getattr(public_key, "key_size", None)
        curve = None

    sans: list[str] = []
    try:
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        sans.extend(str(name) for name in san)
    except Exception:
        pass

    issuer = certificate.issuer.rfc4514_string()
    subject = certificate.subject.rfc4514_string()
    common_names = certificate.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
    common_name = common_names[0].value if common_names else None
    try:
        chain = tuple(cert.issuer.rfc4514_string() for cert in (certificate,))
    except Exception:
        chain = ()

    return {
        "issuer": issuer,
        "subject": subject,
        "common_name": common_name,
        "sans": tuple(sans),
        "signature_algorithm": certificate.signature_algorithm_oid._name,
        "public_key_algorithm": public_algorithm,
        "key_size": key_size,
        "curve": curve,
        "not_before": getattr(certificate, "not_valid_before_utc", None)
        or certificate.not_valid_before.replace(tzinfo=timezone.utc),
        "not_after": getattr(certificate, "not_valid_after_utc", None)
        or certificate.not_valid_after.replace(tzinfo=timezone.utc),
        "is_self_signed": certificate.issuer == certificate.subject,
        "certificate_chain": chain,
    }


def parse_certificate_secret(file_path: Path) -> CertificateSpec | None:
    """Parse a Secret and return public certificate metadata, if identifiable."""
    document = load_yaml_file(file_path, include_yaml_error_details=False)
    metadata = document.get("metadata") or {}
    name = str(metadata.get("name") or file_path.stem)
    namespace = str(metadata.get("namespace") or "unknown")
    if namespace == "unknown":
        for index, part in enumerate(file_path.parts):
            if part == "resources" and index > 0:
                namespace = file_path.parts[index - 1]
                break
    secret_type = _text(document.get("type"))
    data = document.get("data") or {}
    if not isinstance(data, dict):
        data = {}

    pem = _certificate_pem(document)
    parsed = _parse_pem(pem)
    explicit = _metadata_values(document)

    issuer = _text(_first(explicit, "issuer", "certificate_issuer", "ca"))
    subject = _text(_first(explicit, "subject", "certificate_subject"))
    common_name = _text(_first(explicit, "common_name", "certificate_common_name", "cn"))
    signature_algorithm = _text(_first(explicit, "signature_algorithm", "certificate_signature_algorithm", "signing_algorithm"))
    public_key_algorithm = _text(_first(explicit, "public_key_algorithm", "certificate_public_key_algorithm", "key_algorithm"))
    key_size = _first(explicit, "key_size", "certificate_key_size", "key_bits", "bits")
    try:
        key_size_int = int(key_size) if key_size is not None else None
    except (TypeError, ValueError):
        key_size_int = None

    is_self_signed = _first(explicit, "is_self_signed", "self_signed")
    if isinstance(is_self_signed, str):
        is_self_signed = is_self_signed.lower() in {"true", "yes", "1"}
    trusted_ca = _first(explicit, "trusted_ca", "trusted")
    if isinstance(trusted_ca, str):
        trusted_ca = trusted_ca.lower() in {"true", "yes", "1"}
    chain_verified = _first(explicit, "chain_verified", "certificate_chain_verified")
    if isinstance(chain_verified, str):
        chain_verified = chain_verified.lower() in {"true", "yes", "1"}

    result = {
        "issuer": issuer or parsed.get("issuer"),
        "subject": subject or parsed.get("subject"),
        "common_name": common_name or parsed.get("common_name"),
        "sans": _as_tuple(_first(explicit, "sans", "subject_alternative_names"))
        or parsed.get("sans", ())
        ,
        "signature_algorithm": signature_algorithm or parsed.get("signature_algorithm"),
        "public_key_algorithm": public_key_algorithm or parsed.get("public_key_algorithm"),
        "key_size": key_size_int or parsed.get("key_size"),
        "curve": _text(_first(explicit, "curve", "curve_name", "elliptic_curve")) or parsed.get("curve"),
        "not_before": _parse_datetime(_first(explicit, "not_before", "valid_from", "not_valid_before"))
        or parsed.get("not_before"),
        "not_after": _parse_datetime(_first(explicit, "not_after", "expires_at", "expiry", "not_valid_after"))
        or parsed.get("not_after"),
        "certificate_chain": _as_tuple(_first(explicit, "certificate_chain", "chain")),
        "is_self_signed": is_self_signed if isinstance(is_self_signed, bool) else parsed.get("is_self_signed"),
        "chain_verified": chain_verified if isinstance(chain_verified, bool) else None,
        "trusted_ca": trusted_ca if isinstance(trusted_ca, bool) else None,
    }

    has_certificate = bool(pem or _first(
        explicit,
        "not_after",
        "not_valid_after",
        "issuer",
        "certificate_issuer",
        "subject",
        "certificate_subject",
        "common_name",
        "certificate_common_name",
        "certificate",
        "certificate_metadata",
    ))
    if not has_certificate:
        return None

    source = source_from_document(file_path, document)
    usages: tuple[str, ...] = ()
    usage_confidence = "UNKNOWN"
    if secret_type in {"kubernetes.io/tls"}:
        usages = ("TLS/HTTPS",)
        usage_confidence = "HIGH"

    certificate_type = _text(_first(explicit, "certificate_type", "type"))
    if not certificate_type:
        certificate_type = "TLS certificate" if secret_type == "kubernetes.io/tls" else None

    return CertificateSpec(
        name=name,
        namespace=namespace,
        secret_name=name,
        certificate_type=certificate_type,
        source=source,
        usages=usages,
        usage_confidence=usage_confidence,
        **result,
    )
