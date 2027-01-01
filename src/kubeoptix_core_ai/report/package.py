"""Versioned, verifiable document packages for generated assessment artifacts."""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final, Mapping, Protocol, Sequence
from urllib.parse import quote

import httpx

MANIFEST_FILENAME: Final = "manifest.json"
MANIFEST_SCHEMA_VERSION: Final = "1.0"
_COMPONENT_TYPES: Final = frozenset({"report", "appendix", "asset"})
_MIME_PATTERN: Final = re.compile(
    r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$"
)
_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")


class ArtifactPackageError(ValueError):
    """Base error for invalid, incomplete, or unavailable artifact packages."""

    code = "INVALID_MANIFEST"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        self.code = code or type(self).code
        super().__init__(message)


class InvalidManifestError(ArtifactPackageError):
    code = "INVALID_MANIFEST"


class ComponentMissingError(ArtifactPackageError):
    code = "COMPONENT_MISSING"


class ChecksumMismatchError(ArtifactPackageError):
    code = "CHECKSUM_MISMATCH"


class IncompleteVersionError(ArtifactPackageError):
    code = "INCOMPLETE_VERSION"


class PackagePersistenceError(ArtifactPackageError):
    code = "CONTENT_STORE_UNAVAILABLE"


@dataclass(frozen=True)
class ManifestComponent:
    component_type: str
    logical_path: str
    mime_type: str
    ordinal: int
    size: int
    sha256: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.component_type, str)
            or self.component_type not in _COMPONENT_TYPES
        ):
            raise InvalidManifestError(
                f"Tipo de componente inválido: {self.component_type!r}"
            )
        if not isinstance(self.logical_path, str) or not _valid_logical_path(
            self.logical_path
        ):
            raise InvalidManifestError(
                f"Caminho lógico inválido: {self.logical_path!r}"
            )
        if (
            not isinstance(self.mime_type, str)
            or self.mime_type != self.mime_type.lower()
            or not _MIME_PATTERN.fullmatch(self.mime_type)
        ):
            raise InvalidManifestError(f"MIME inválido: {self.mime_type!r}")
        if (
            not isinstance(self.ordinal, int)
            or isinstance(self.ordinal, bool)
            or self.ordinal < 0
        ):
            raise InvalidManifestError(
                f"Ordinal inválido para componente {self.logical_path!r}"
            )
        if (
            not isinstance(self.size, int)
            or isinstance(self.size, bool)
            or self.size < 0
        ):
            raise InvalidManifestError(
                f"Tamanho inválido para componente {self.logical_path!r}"
            )
        if not isinstance(self.sha256, str) or not _SHA256_PATTERN.fullmatch(
            self.sha256
        ):
            raise InvalidManifestError(
                f"SHA-256 inválido para componente {self.logical_path!r}"
            )

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> ManifestComponent:
        required = ("type", "logicalPath", "mimeType", "ordinal", "size", "sha256")
        missing = [key for key in required if key not in payload]
        if missing:
            raise InvalidManifestError(
                "Campos obrigatórios ausentes no componente: " + ", ".join(missing)
            )
        component_type = payload["type"]
        logical_path = payload["logicalPath"]
        mime_type = payload["mimeType"]
        ordinal = payload["ordinal"]
        size = payload["size"]
        checksum = payload["sha256"]
        if not isinstance(component_type, str):
            raise InvalidManifestError("Tipo do componente deve ser uma string.")
        if not isinstance(logical_path, str):
            raise InvalidManifestError("Caminho lógico deve ser uma string.")
        if not isinstance(mime_type, str):
            raise InvalidManifestError("MIME do componente deve ser uma string.")
        if not isinstance(ordinal, int) or isinstance(ordinal, bool):
            raise InvalidManifestError("Ordinal do componente deve ser um inteiro.")
        if not isinstance(size, int) or isinstance(size, bool):
            raise InvalidManifestError("Tamanho do componente deve ser um inteiro.")
        if not isinstance(checksum, str):
            raise InvalidManifestError("SHA-256 do componente deve ser uma string.")
        return cls(
            component_type=component_type,
            logical_path=logical_path,
            mime_type=mime_type,
            ordinal=ordinal,
            size=size,
            sha256=checksum,
        )

    def to_mapping(self) -> dict[str, object]:
        return {
            "type": self.component_type,
            "logicalPath": self.logical_path,
            "mimeType": self.mime_type,
            "ordinal": self.ordinal,
            "size": self.size,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class DocumentManifest:
    package_id: str
    upload_id: str
    version_id: str
    components: tuple[ManifestComponent, ...]
    schema_version: str = MANIFEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name, value in (
            ("packageId", self.package_id),
            ("uploadId", self.upload_id),
            ("versionId", self.version_id),
        ):
            if not _valid_identifier(value):
                raise InvalidManifestError(f"{name} inválido: {value!r}")
        if self.schema_version != MANIFEST_SCHEMA_VERSION:
            raise InvalidManifestError(
                f"Versão de schema de manifesto não suportada: {self.schema_version!r}"
            )
        paths = [component.logical_path for component in self.components]
        ordinals = [component.ordinal for component in self.components]
        if len(paths) != len(set(paths)):
            raise InvalidManifestError("Manifesto contém caminhos lógicos duplicados.")
        if len(ordinals) != len(set(ordinals)):
            raise InvalidManifestError("Manifesto contém ordinais duplicados.")
        if MANIFEST_FILENAME in paths:
            raise InvalidManifestError(
                f"{MANIFEST_FILENAME!r} é reservado para o manifesto."
            )

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> DocumentManifest:
        package_id = payload.get("packageId")
        upload_id = payload.get("uploadId", package_id)
        version_id = payload.get("versionId")
        schema_version = payload.get("schemaVersion", MANIFEST_SCHEMA_VERSION)
        raw_components = payload.get("components")
        if not all(
            isinstance(value, str)
            for value in (package_id, upload_id, version_id, schema_version)
        ):
            raise InvalidManifestError(
                "Manifesto exige packageId, uploadId, versionId e schemaVersion válidos."
            )
        if not isinstance(raw_components, list):
            raise InvalidManifestError("components deve ser uma lista.")
        components: list[ManifestComponent] = []
        for raw_component in raw_components:
            if not isinstance(raw_component, Mapping):
                raise InvalidManifestError("Cada componente deve ser um objeto.")
            components.append(ManifestComponent.from_mapping(raw_component))
        return cls(
            package_id=package_id,
            upload_id=upload_id,
            version_id=version_id,
            schema_version=schema_version,
            components=tuple(components),
        )

    def to_mapping(self) -> dict[str, object]:
        return {
            "schemaVersion": self.schema_version,
            "packageId": self.package_id,
            "uploadId": self.upload_id,
            "versionId": self.version_id,
            "components": [
                component.to_mapping()
                for component in sorted(
                    self.components,
                    key=lambda item: (item.ordinal, item.logical_path),
                )
            ],
        }

    def to_bytes(self) -> bytes:
        return (
            json.dumps(
                self.to_mapping(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")

    def require_complete(self) -> None:
        reports = [
            component
            for component in self.components
            if component.component_type == "report"
        ]
        if len(reports) != 1:
            raise IncompleteVersionError(
                "Uma versão completa exige exatamente um componente report."
            )


@dataclass(frozen=True)
class DocumentPackage:
    manifest: DocumentManifest
    contents: Mapping[str, bytes]

    @property
    def package_id(self) -> str:
        return self.manifest.package_id

    @property
    def upload_id(self) -> str:
        return self.manifest.upload_id

    @property
    def version_id(self) -> str:
        return self.manifest.version_id

    def validate(self) -> None:
        self.manifest.require_complete()
        expected_paths = {component.logical_path for component in self.manifest.components}
        actual_paths = set(self.contents)
        for missing in sorted(expected_paths - actual_paths):
            raise ComponentMissingError(f"Componente ausente: {missing}")
        unexpected = sorted(actual_paths - expected_paths)
        if unexpected:
            raise InvalidManifestError(
                "Pacote contém componentes ausentes do manifesto: " + ", ".join(unexpected)
            )
        for component in self.manifest.components:
            content = self.contents[component.logical_path]
            if len(content) != component.size:
                raise ChecksumMismatchError(
                    f"Tamanho divergente para {component.logical_path}"
                )
            if hashlib.sha256(content).hexdigest() != component.sha256:
                raise ChecksumMismatchError(
                    f"Checksum divergente para {component.logical_path}"
                )

    def zip_bytes(self) -> bytes:
        self.validate()
        stream = io.BytesIO()
        with zipfile.ZipFile(
            stream,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            for component in sorted(
                self.manifest.components,
                key=lambda item: (item.ordinal, item.logical_path),
            ):
                archive.writestr(
                    _zip_info(component.logical_path),
                    self.contents[component.logical_path],
                )
            archive.writestr(_zip_info(MANIFEST_FILENAME), self.manifest.to_bytes())
        return stream.getvalue()


class PackageUploader(Protocol):
    def publish(self, package: DocumentPackage) -> str:
        """Persist a package idempotently and return its version id."""


class PackageReader(Protocol):
    def load(self, version_id: str) -> DocumentPackage:
        """Load and verify a persisted package by version id."""


class HttpPackageUploader:
    """Uploads package components and manifest to a configurable package API."""

    def __init__(
        self,
        package_upload_url: str,
        *,
        timeout: float = 10.0,
        retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not package_upload_url.strip():
            raise PackagePersistenceError("URL de upload do pacote não configurada.")
        self._package_upload_url = package_upload_url.rstrip("/")
        self._timeout = timeout
        self._retries = max(0, retries)
        self._transport = transport

    def publish(self, package: DocumentPackage) -> str:
        package.validate()
        with httpx.Client(
            follow_redirects=True,
            timeout=self._timeout,
            transport=self._transport,
        ) as client:
            for component in sorted(
                package.manifest.components,
                key=lambda item: (item.ordinal, item.logical_path),
            ):
                url = (
                    f"{self._package_upload_url}/{quote(package.version_id, safe='')}/"
                    f"components/{quote(component.logical_path, safe='/')}"
                )
                self._request(
                    client,
                    "PUT",
                    url,
                    content=package.contents[component.logical_path],
                    headers={
                        "Content-Type": component.mime_type,
                        "Idempotency-Key": (
                            f"{package.upload_id}:{component.sha256}"
                        ),
                        "X-KubeOptix-Package-Id": package.package_id,
                    },
                )
            manifest_url = (
                f"{self._package_upload_url}/{quote(package.version_id, safe='')}/"
                "manifest"
            )
            self._request(
                client,
                "PUT",
                manifest_url,
                content=package.manifest.to_bytes(),
                headers={
                    "Content-Type": "application/json",
                    "Idempotency-Key": f"{package.upload_id}:manifest",
                    "X-KubeOptix-Package-Id": package.package_id,
                },
            )
        return package.version_id

    def load(self, version_id: str) -> DocumentPackage:
        if not _valid_identifier(version_id):
            raise InvalidManifestError(f"versionId inválido: {version_id!r}")
        base_url = f"{self._package_upload_url}/{quote(version_id, safe='')}"
        with httpx.Client(
            follow_redirects=True,
            timeout=self._timeout,
            transport=self._transport,
        ) as client:
            response = self._request(
                client,
                "GET",
                f"{base_url}/manifest",
                headers={"Accept": "application/json"},
                missing_is_component=True,
            )
            try:
                raw_manifest = response.json()
            except json.JSONDecodeError as exc:
                raise InvalidManifestError(
                    f"Manifesto inválido para a versão {version_id}."
                ) from exc
            if not isinstance(raw_manifest, Mapping):
                raise InvalidManifestError("Manifesto deve ser um objeto JSON.")
            manifest = DocumentManifest.from_mapping(raw_manifest)
            if manifest.version_id != version_id:
                raise InvalidManifestError(
                    "versionId consultado difere do versionId do manifesto."
                )
            contents: dict[str, bytes] = {}
            for component in sorted(
                manifest.components,
                key=lambda item: (item.ordinal, item.logical_path),
            ):
                component_response = self._request(
                    client,
                    "GET",
                    (
                        f"{base_url}/components/"
                        f"{quote(component.logical_path, safe='/')}"
                    ),
                    headers={"Accept": component.mime_type},
                    missing_is_component=True,
                )
                contents[component.logical_path] = component_response.content
        package = DocumentPackage(manifest=manifest, contents=contents)
        package.validate()
        return package

    def _request(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        content: bytes | None = None,
        headers: Mapping[str, str],
        missing_is_component: bool = False,
    ) -> httpx.Response:
        for attempt in range(self._retries + 1):
            try:
                response = client.request(
                    method,
                    url,
                    content=content,
                    headers=dict(headers),
                )
                if response.status_code < 500 or attempt == self._retries:
                    try:
                        response.raise_for_status()
                    except httpx.HTTPStatusError as exc:
                        if missing_is_component and response.status_code == 404:
                            raise ComponentMissingError(
                                f"Componente remoto ausente: {url}"
                            ) from exc
                        raise PackagePersistenceError(
                            f"Falha ao persistir pacote ({response.status_code})."
                        ) from exc
                    return response
            except httpx.RequestError as exc:
                if attempt == self._retries:
                    raise PackagePersistenceError(
                        f"Não foi possível persistir o pacote em {url}."
                    ) from exc
        raise PackagePersistenceError(f"Não foi possível persistir o pacote em {url}.")


class VersionedPackageStore:
    """Filesystem snapshot store used as a transition adapter for version downloads."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    @property
    def root(self) -> Path:
        return self._root

    def persist(self, package: DocumentPackage) -> Path:
        package.validate()
        target = self._version_dir(package.version_id)
        if target.exists():
            existing = self.load(package.version_id)
            if existing.manifest != package.manifest:
                raise ArtifactPackageError(
                    f"versionId já persistido com conteúdo diferente: {package.version_id}",
                    code="IDEMPOTENCY_CONFLICT",
                )
            return target

        self._root.mkdir(parents=True, exist_ok=True)
        staging = self._root / f".{package.version_id}.{uuid.uuid4().hex}.tmp"
        staging.mkdir()
        try:
            for component in package.manifest.components:
                component_path = staging / "components" / component.logical_path
                component_path.parent.mkdir(parents=True, exist_ok=True)
                component_path.write_bytes(package.contents[component.logical_path])
            (staging / MANIFEST_FILENAME).write_bytes(package.manifest.to_bytes())
            staging.rename(target)
        except OSError as exc:
            shutil.rmtree(staging, ignore_errors=True)
            raise PackagePersistenceError(
                f"Não foi possível persistir a versão {package.version_id}."
            ) from exc
        return target

    def load(self, version_id: str) -> DocumentPackage:
        if not _valid_identifier(version_id):
            raise InvalidManifestError(f"versionId inválido: {version_id!r}")
        version_dir = self._version_dir(version_id)
        manifest_path = version_dir / MANIFEST_FILENAME
        if version_dir.is_symlink():
            raise InvalidManifestError(f"Versão insegura: {version_id}")
        if not manifest_path.is_file() or manifest_path.is_symlink():
            raise ComponentMissingError(f"Versão não encontrada: {version_id}")
        try:
            raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidManifestError(
                f"Manifesto inválido para a versão {version_id}."
            ) from exc
        if not isinstance(raw_manifest, Mapping):
            raise InvalidManifestError("Manifesto deve ser um objeto JSON.")
        manifest = DocumentManifest.from_mapping(raw_manifest)
        if manifest.version_id != version_id:
            raise InvalidManifestError(
                "versionId do caminho difere do versionId do manifesto."
            )
        contents: dict[str, bytes] = {}
        components_root = version_dir / "components"
        if components_root.is_symlink():
            raise InvalidManifestError(f"Diretório de componentes inseguro: {version_id}")
        expected_paths = {
            component.logical_path for component in manifest.components
        }
        if components_root.exists():
            actual_paths = {
                path.relative_to(components_root).as_posix()
                for path in components_root.rglob("*")
                if path.is_file() or path.is_symlink()
            }
            unexpected_paths = actual_paths - expected_paths
            if unexpected_paths:
                raise InvalidManifestError(
                    "Versão contém arquivos não declarados no manifesto: "
                    + ", ".join(sorted(unexpected_paths))
                )
        for component in manifest.components:
            path = components_root / component.logical_path
            if not path.is_file() or path.is_symlink():
                raise ComponentMissingError(
                    f"Componente ausente: {component.logical_path}"
                )
            try:
                contents[component.logical_path] = path.read_bytes()
            except OSError as exc:
                raise ComponentMissingError(
                    f"Componente inacessível: {component.logical_path}"
                ) from exc
        package = DocumentPackage(manifest=manifest, contents=contents)
        package.validate()
        return package

    def _version_dir(self, version_id: str) -> Path:
        return self._root / version_id


@dataclass(frozen=True)
class ComponentInput:
    component_type: str
    logical_path: str
    content: bytes
    mime_type: str | None = None


def build_document_package(
    components: Sequence[ComponentInput],
    *,
    package_id: str | None = None,
    upload_id: str | None = None,
    version_id: str | None = None,
) -> DocumentPackage:
    package_id = package_id or str(uuid.uuid4())
    upload_id = upload_id or package_id
    version_id = version_id or str(uuid.uuid4())
    manifest_components: list[ManifestComponent] = []
    contents: dict[str, bytes] = {}
    for ordinal, component in enumerate(components):
        mime_type = component.mime_type or mime_type_for_path(component.logical_path)
        manifest_component = ManifestComponent(
            component_type=component.component_type,
            logical_path=component.logical_path,
            mime_type=mime_type,
            ordinal=ordinal,
            size=len(component.content),
            sha256=hashlib.sha256(component.content).hexdigest(),
        )
        manifest_components.append(manifest_component)
        contents[component.logical_path] = component.content
    manifest = DocumentManifest(
        package_id=package_id,
        upload_id=upload_id,
        version_id=version_id,
        components=tuple(manifest_components),
    )
    package = DocumentPackage(manifest=manifest, contents=contents)
    package.validate()
    return package


def mime_type_for_path(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    return {
        ".md": "text/markdown",
        ".markdown": "text/markdown",
        ".json": "application/json",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".svg": "image/svg+xml",
        ".webp": "image/webp",
    }.get(suffix, "application/octet-stream")


def _valid_logical_path(value: str) -> bool:
    if not value or "\\" in value or value.startswith("/"):
        return False
    parts = value.split("/")
    return (
        all(part not in {"", ".", ".."} for part in parts)
        and PurePosixPath(value).as_posix() == value
    )


def _valid_identifier(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 200
        and all(character.isalnum() or character in "._:-" for character in value)
    )


def _zip_info(filename: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(filename=filename, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info
