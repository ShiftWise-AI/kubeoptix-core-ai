"""Parser de ClusterServiceVersions (OLM) e PackageManifests."""

from __future__ import annotations

import re
from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.inventory import OperatorCSVSpec
from kubeoptix_core_ai.models.source import DataSourceRef, source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file

_CSV_NAME_RE = re.compile(r"^(.+?)\.v[\d]")
_LINE_VALUE_RE = re.compile(r"^(\w+): (.+)$")

# CSV extraído do nome do ClusterServiceVersion vs nome do PackageManifest.
CSV_PACKAGE_ALIASES: dict[str, tuple[str, ...]] = {
    "kiali-operator": ("kiali-ossm",),
}


def _package_name_from_csv(csv_name: str) -> str:
    match = _CSV_NAME_RE.match(csv_name)
    return match.group(1) if match else csv_name


def _parse_csv_fallback(file_path: Path) -> OperatorCSVSpec:
    """Extrai campos essenciais quando o YAML completo é inválido (ex.: alm-examples)."""
    text = file_path.read_text(encoding="utf-8", errors="replace")
    fields: dict[str, str] = {}
    in_metadata = False
    in_spec = False
    in_status = False

    for line in text.splitlines():
        if line == "metadata:":
            in_metadata = True
            in_spec = False
            in_status = False
            continue
        if line == "spec:":
            in_spec = True
            in_metadata = False
            in_status = False
            continue
        if line == "status:":
            in_status = True
            in_metadata = False
            in_spec = False
            continue
        if line and not line.startswith(" ") and line.endswith(":"):
            in_metadata = False
            in_spec = False
            in_status = False

        stripped = line.strip()
        match = _LINE_VALUE_RE.match(stripped)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip().strip('"').strip("'")

        if in_metadata and key == "name" and line.startswith("  name:") and "name" not in fields:
            fields["name"] = value
        elif in_spec and key == "displayName" and line.startswith("  displayName:"):
            fields["displayName"] = value
        elif in_spec and key == "version" and line.startswith("  version:"):
            fields["version"] = value
        elif in_status and key == "phase" and line.startswith("  phase:"):
            fields["phase"] = value
        elif in_status and key == "reason" and line.startswith("  reason:"):
            fields["reason"] = value

    name = fields.get("name", file_path.stem)
    source = DataSourceRef(
        file_path=str(file_path),
        resource_kind="ClusterServiceVersion",
        resource_name=name,
    )
    return OperatorCSVSpec(
        name=name,
        display_name=fields.get("displayName"),
        version=fields.get("version"),
        phase=fields.get("phase"),
        reason=fields.get("reason"),
        package_name=_package_name_from_csv(name),
        source=source,
    )


def parse_clusterserviceversion(file_path: Path) -> OperatorCSVSpec:
    try:
        document = load_yaml_file(file_path)
    except ParseError:
        return _parse_csv_fallback(file_path)

    kind = document.get("kind")
    if kind != "ClusterServiceVersion":
        raise ParseError(
            f"kind esperado 'ClusterServiceVersion', encontrado {kind!r}",
            file_path=file_path,
        )

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    spec = document.get("spec") or {}
    status = document.get("status") or {}

    name = str(metadata.get("name", file_path.stem))
    labels = metadata.get("labels") or {}
    provider = labels.get("provider") if isinstance(labels, dict) else None
    if not provider:
        provider = spec.get("provider", {}).get("name") if isinstance(spec.get("provider"), dict) else None

    return OperatorCSVSpec(
        name=name,
        display_name=spec.get("displayName"),
        version=spec.get("version"),
        provider=str(provider) if provider else None,
        phase=status.get("phase"),
        reason=status.get("reason"),
        package_name=_package_name_from_csv(name),
        source=source,
    )


def parse_packagemanifest(file_path: Path) -> tuple[str, str, str | None]:
    """
  Retorna (package_name, default_channel, current_csv do canal padrão).
    """
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "PackageManifest":
        raise ParseError(
            f"kind esperado 'PackageManifest', encontrado {kind!r}",
            file_path=file_path,
        )

    metadata = document.get("metadata") or {}
    status = document.get("status") or {}
    package_name = str(metadata.get("name", file_path.stem))
    default_channel = status.get("defaultChannel")

    channel_csv: str | None = None
    channels = status.get("channels") or []
    if default_channel and isinstance(channels, list):
        for ch in channels:
            if isinstance(ch, dict) and ch.get("name") == default_channel:
                channel_csv = ch.get("currentCSV")
                break

    return package_name, str(default_channel) if default_channel else "", channel_csv


def packagemanifest_lookup_stems(package_names: set[str]) -> set[str]:
    """Stems de PackageManifest a carregar para os CSVs instalados."""
    stems = set(package_names)
    for package_name in package_names:
        stems.update(CSV_PACKAGE_ALIASES.get(package_name, ()))
    return stems


def catalog_keys_for_packagemanifest(
    package_name: str,
    channel_csv: str | None,
) -> tuple[str, ...]:
    """Chaves de índice: nome do pacote e prefixo do currentCSV do canal."""
    keys = [package_name]
    if channel_csv:
        prefix = _package_name_from_csv(channel_csv)
        if prefix and prefix not in keys:
            keys.append(prefix)
    return tuple(keys)


def _semver_key(value: str | None) -> tuple | None:
    if not value:
        return None
    candidate = value.rsplit(".v", 1)[-1].removeprefix("v")
    match = re.fullmatch(
        r"(?P<core>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\."
        r"(?P<patch>0|[1-9]\d*)"
        r"(?:-(?P<prerelease>[0-9A-Za-z.-]+))?"
        r"(?:\+(?P<build>[0-9A-Za-z.-]+))?",
        candidate,
    )
    if match is None:
        return None

    build = match.group("build")
    if build is not None and any(not identifier for identifier in build.split(".")):
        return None
    prerelease = match.group("prerelease")
    if prerelease is None:
        prerelease_key = (1,)
    else:
        identifiers = prerelease.split(".")
        if any(not identifier for identifier in identifiers):
            return None
        parsed_identifiers: list[tuple[int, int | str]] = []
        for identifier in identifiers:
            if identifier.isdigit():
                if len(identifier) > 1 and identifier.startswith("0"):
                    return None
                parsed_identifiers.append((0, int(identifier)))
            else:
                parsed_identifiers.append((1, identifier))
        prerelease_key = (0, *parsed_identifiers)

    return (
        int(match.group("core")),
        int(match.group("minor")),
        int(match.group("patch")),
        prerelease_key,
    )


def operator_upgrade_status(
    installed_csv: str,
    installed_version: str | None,
    catalog_csv: str | None,
) -> str:
    """Compare installed and default-channel CSV versions using SemVer precedence."""
    installed = _semver_key(installed_version) or _semver_key(installed_csv)
    catalog = _semver_key(catalog_csv)
    if installed is None or catalog is None:
        return "Unknown"
    return "UpgradeAvailable" if installed < catalog else "AtLatestKnown"
