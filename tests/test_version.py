from __future__ import annotations

from importlib import metadata
from unittest.mock import patch

import kubeoptix_core_ai
from kubeoptix_core_ai.cli import build_parser


def test_installed_package_version_matches_distribution_metadata() -> None:
    expected = metadata.version(kubeoptix_core_ai.PACKAGE_NAME)

    assert kubeoptix_core_ai.resolve_version() == expected
    assert kubeoptix_core_ai.__version__ == expected


def test_cli_reports_package_version(capsys) -> None:
    parser = build_parser()

    try:
        parser.parse_args(["--version"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--version did not exit")

    assert capsys.readouterr().out.strip() == (
        f"kubeoptix-core-ai {kubeoptix_core_ai.__version__}"
    )


def test_version_override_reports_exact_build_version(
    monkeypatch,
) -> None:
    monkeypatch.setenv("KUBEOPTIX_VERSION", "1.0.12")

    with patch.object(
        kubeoptix_core_ai.metadata,
        "version",
        return_value="1.0.0",
    ):
        assert kubeoptix_core_ai.resolve_version() == "1.0.12"


def test_uninstalled_package_falls_back_to_development_version(
    monkeypatch,
) -> None:
    monkeypatch.delenv("KUBEOPTIX_VERSION", raising=False)

    with patch.object(
        kubeoptix_core_ai.metadata,
        "version",
        side_effect=metadata.PackageNotFoundError,
    ):
        assert kubeoptix_core_ai.resolve_version() == "0.0.0-dev"


def test_build_revision_is_kept_separate_from_version(monkeypatch) -> None:
    revision = "a" * 40
    monkeypatch.setenv("KUBEOPTIX_BUILD_REVISION", revision)

    assert kubeoptix_core_ai.resolve_build_revision() == revision
