from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import httpx
import pytest

from kubeoptix_core_ai.report.package import (
    ArtifactPackageError,
    ChecksumMismatchError,
    ComponentInput,
    ComponentMissingError,
    DocumentPackage,
    DocumentManifest,
    HttpPackageUploader,
    IncompleteVersionError,
    InvalidManifestError,
    VersionedPackageStore,
    build_document_package,
)


def _package(*appendix_or_assets: ComponentInput) -> DocumentPackage:
    return build_document_package(
        [
            ComponentInput("report", "ml-sample.md", b"# report\n"),
            *appendix_or_assets,
        ],
        package_id="package-1",
        version_id="version-1",
    )


def test_manifest_and_zip_are_deterministic() -> None:
    components = [
        ComponentInput("report", "ml-sample.md", b"# report\n"),
        ComponentInput("appendix", "ml-sample_appendix.md", b"# appendix\n"),
        ComponentInput("asset", "ml-sample_assets/chart.png", b"png"),
    ]
    first = build_document_package(
        components,
        package_id="package-1",
        version_id="version-1",
    )
    second = build_document_package(
        components,
        package_id="package-1",
        version_id="version-1",
    )

    assert first.manifest.to_bytes() == second.manifest.to_bytes()
    assert first.zip_bytes() == second.zip_bytes()


@pytest.mark.parametrize(
    "extra_components",
    [
        (),
        (
            ComponentInput("appendix", "appendix-1.md", b"one"),
            ComponentInput("appendix", "appendix-2.md", b"two"),
            ComponentInput("asset", "assets/one.png", b"one"),
            ComponentInput("asset", "assets/two.png", b"two"),
        ),
    ],
)
def test_zip_contains_every_manifest_component(
    extra_components: tuple[ComponentInput, ...],
) -> None:
    package = _package(*extra_components)

    with zipfile.ZipFile(BytesIO(package.zip_bytes())) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        expected = [
            component["logicalPath"] for component in manifest["components"]
        ]
        assert archive.namelist() == [*expected, "manifest.json"]
        assert manifest["versionId"] == "version-1"
        assert manifest["packageId"] == "package-1"
        assert manifest["uploadId"] == "package-1"
        for component in manifest["components"]:
            assert len(archive.read(component["logicalPath"])) == component["size"]
            assert (
                hashlib.sha256(archive.read(component["logicalPath"])).hexdigest()
                == component["sha256"]
            )


def test_package_rejects_invalid_mime_type() -> None:
    with pytest.raises(InvalidManifestError, match="MIME"):
        build_document_package(
            [
                ComponentInput(
                    "report",
                    "report.md",
                    b"report",
                    mime_type="not-a-mime",
                )
            ]
        )


def test_package_rejects_missing_component() -> None:
    package = _package()
    damaged = DocumentPackage(manifest=package.manifest, contents={})

    with pytest.raises(ComponentMissingError, match="ml-sample.md"):
        damaged.validate()


def test_package_rejects_checksum_mismatch() -> None:
    package = _package()
    damaged = DocumentPackage(
        manifest=package.manifest,
        contents={"ml-sample.md": b"changed"},
    )

    with pytest.raises(ChecksumMismatchError):
        damaged.validate()


def test_package_rejects_incomplete_manifest() -> None:
    manifest = DocumentManifest(
        package_id="package-1",
        upload_id="package-1",
        version_id="version-1",
        components=(),
    )

    with pytest.raises(IncompleteVersionError):
        DocumentPackage(manifest=manifest, contents={}).validate()


def test_store_rejects_invalid_manifest_without_disk_fallback(tmp_path: Path) -> None:
    store = VersionedPackageStore(tmp_path / "packages")
    version_dir = tmp_path / "packages" / "version-1"
    version_dir.mkdir(parents=True)
    (version_dir / "manifest.json").write_text("{invalid", encoding="utf-8")
    (tmp_path / "ml-sample.md").write_bytes(b"current report")

    with pytest.raises(InvalidManifestError):
        store.load("version-1")


def test_persisted_version_is_unchanged_after_current_files_change(
    tmp_path: Path,
) -> None:
    package = _package(ComponentInput("appendix", "appendix.md", b"appendix"))
    store = VersionedPackageStore(tmp_path / "packages")
    store.persist(package)
    current_report = tmp_path / "ml-sample.md"
    current_report.write_bytes(b"old")
    current_report.write_bytes(b"new")
    current_report.unlink()

    loaded = store.load("version-1")

    assert loaded.contents["ml-sample.md"] == b"# report\n"
    with zipfile.ZipFile(BytesIO(loaded.zip_bytes())) as archive:
        assert archive.read("ml-sample.md") == b"# report\n"
        assert archive.read("appendix.md") == b"appendix"


def test_store_and_upload_are_idempotent(tmp_path: Path) -> None:
    package = _package()
    store = VersionedPackageStore(tmp_path / "packages")
    first = store.persist(package)
    second = store.persist(package)
    conflicting = build_document_package(
        [ComponentInput("report", "ml-sample.md", b"changed")],
        package_id=package.package_id,
        version_id=package.version_id,
    )

    assert first == second
    with pytest.raises(ArtifactPackageError, match="conteúdo diferente"):
        store.persist(conflicting)


def test_http_uploader_retries_with_stable_idempotency_key() -> None:
    attempts: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers["Idempotency-Key"]
        attempts.append((request.url.path, key))
        if len(attempts) == 1:
            return httpx.Response(503, request=request)
        return httpx.Response(200, request=request)

    uploader = HttpPackageUploader(
        "https://configurations.example/api/packages",
        retries=1,
        transport=httpx.MockTransport(handler),
    )

    assert uploader.publish(_package()) == "version-1"
    assert attempts[0] == attempts[1]
    assert attempts[0][1].startswith("package-1:")
    assert attempts[-1][0].endswith("/version-1/manifest")
    assert attempts[-1][1] == "package-1:manifest"


def test_http_uploader_loads_package_without_filesystem_fallback() -> None:
    package = _package(ComponentInput("asset", "assets/chart.png", b"png"))
    payloads = {
        "/api/packages/version-1/manifest": package.manifest.to_bytes(),
        "/api/packages/version-1/components/ml-sample.md": package.contents[
            "ml-sample.md"
        ],
        "/api/packages/version-1/components/assets/chart.png": package.contents[
            "assets/chart.png"
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        content = payloads.get(request.url.path)
        if content is None:
            return httpx.Response(404, request=request)
        return httpx.Response(200, content=content, request=request)

    uploader = HttpPackageUploader(
        "https://configurations.example/api/packages",
        retries=0,
        transport=httpx.MockTransport(handler),
    )

    loaded = uploader.load("version-1")

    assert loaded.manifest == package.manifest
    assert loaded.contents == package.contents


def test_store_detects_component_checksum_change(tmp_path: Path) -> None:
    package = _package()
    store = VersionedPackageStore(tmp_path / "packages")
    target = store.persist(package)
    (target / "components" / "ml-sample.md").write_bytes(b"tampered")

    with pytest.raises(ChecksumMismatchError):
        store.load(package.version_id)


def test_manifest_rejects_duplicate_paths_and_ordinals() -> None:
    package = _package()
    component = package.manifest.components[0]

    with pytest.raises(InvalidManifestError, match="duplicados"):
        replace(package.manifest, components=(component, component))
