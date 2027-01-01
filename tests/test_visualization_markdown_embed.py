"""Testes de incorporação de imagens no Markdown."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from kubeoptix_core_ai.visualization.chart_theme import build_chart_id, chart_container_open
from kubeoptix_core_ai.visualization.markdown import (
    ImageReferenceCollector,
    _markdown_architecture_image,
    _markdown_image,
    embed_markdown_images,
)


def test_image_reference_collector_writes_definitions_at_eof() -> None:
    collector = ImageReferenceCollector()
    png = b"\x89PNG\r\n\x1a\nimage"
    image = collector.add("fig-arch", "Architecture [view]", png)
    assert collector.add("fig-arch", "Other view", png) == "![Other view][fig-arch]"
    result = collector.append_to(f"# Report\n\n{image}\n\nConclusion\n")

    body, definitions = result.split("\n\n[fig-arch]: ")
    assert image == r"![Architecture \[view\]][fig-arch]"
    assert "data:image/png;base64," not in body
    assert definitions.startswith("data:image/png;base64,")
    assert result.count("[fig-arch]:") == 1


def test_image_reference_collector_omits_unused_and_code_only_images() -> None:
    collector = ImageReferenceCollector()
    png = b"\x89PNG\r\n\x1a\nimage"
    image = collector.add("fig-used", "Used", png)
    collector.add("fig-unused", "Unused", png)
    collector.add("fig-code", "Code", png)

    result = collector.append_to(f"{image}\n\n`![Code][fig-code]`")

    assert "[fig-used]: data:image/png;base64," in result
    assert "[fig-unused]:" not in result
    assert "[fig-code]:" not in result


def test_reference_images_are_resolved_only_in_report_assets(tmp_path: Path) -> None:
    first = tmp_path / "ml-first_assets"
    second = tmp_path / "ml-second_assets"
    first.mkdir()
    second.mkdir()
    (first / "workload_scorecard.png").write_bytes(b"\x89PNG\r\n\x1a\nfirst")
    png = b"\x89PNG\r\n\x1a\nsecond"
    (second / "workload_scorecard.png").write_bytes(png)

    result = embed_markdown_images(
        "![Scorecard][fig-workload-scorecard]",
        markdown_dir=tmp_path,
        reference_dir=second,
    )

    assert base64.b64encode(png).decode("ascii") in result
    (second / "workload_scorecard.png").unlink()
    missing = embed_markdown_images(
        "![Scorecard][fig-workload-scorecard]",
        markdown_dir=tmp_path,
        reference_dir=second,
    )
    assert "data:image/png;base64," not in missing


def test_image_reference_collector_rejects_conflicts_without_mutating() -> None:
    collector = ImageReferenceCollector()
    png = b"\x89PNG\r\n\x1a\nimage"
    with pytest.raises(ValueError):
        collector.add("fig-arch", "invalid\nalt", png)
    assert collector.append_to("body") == "body"
    collector.add("fig-arch", "view", png)
    with pytest.raises(ValueError):
        collector.add("FIG-ARCH", "view", png + b"different")
    with pytest.raises(ValueError):
        collector.append_to("[FIG-ARCH]: existing")
    with pytest.raises(ValueError):
        collector.add("bad id", "view", png)
    with pytest.raises(ValueError):
        collector.add("fig-other", "view", b"not a PNG")


def test_markdown_image_uses_relative_prefix() -> None:
    assert _markdown_image("CPU", "ns_assets/cpu.png") == "![CPU](./ns_assets/cpu.png)"


def test_chart_ids_remain_deterministic_and_content_specific() -> None:
    chart_id = build_chart_id("bar", "CPU usage", "namespace-a")
    assert chart_id == build_chart_id("bar", "CPU usage", "namespace-a")
    assert chart_id.startswith("kubeoptix-bar-cpu-usage-")
    assert len(chart_id.rsplit("-", 1)[1]) == 8
    assert chart_id != build_chart_id("bar", "CPU usage", "namespace-b")
    assert chart_id != build_chart_id("bar", "Memory usage", "namespace-a")


def test_chart_container_and_css_reference_the_same_id() -> None:
    chart_id = build_chart_id("bar", "CPU usage", "namespace-a")
    rendered = chart_container_open(chart_id, "chart", "CPU usage", segment_class="segment")
    assert f'id="{chart_id}"' in rendered
    assert f"#{chart_id} .segment:hover" in rendered


def test_markdown_architecture_image_uses_full_page_width() -> None:
    rendered = _markdown_architecture_image(
        "Arquitetura",
        "ns_assets/namespace_architecture.png",
    )
    assert "![Arquitetura](./ns_assets/namespace_architecture.png)" in rendered
    assert "width=100%" in rendered
    assert "<img" not in rendered


def test_embed_markdown_images_strips_legacy_width_attribute(tmp_path: Path) -> None:
    assets = tmp_path / "ns_assets"
    assets.mkdir()
    png = assets / "arch.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")

    content = "![Architecture](./ns_assets/arch.png){ width=100% }\n"
    embedded = embed_markdown_images(content, markdown_dir=tmp_path)

    assert "data:image/png;base64," in embedded
    assert "{ width=100% }" not in embedded


def test_embed_markdown_images_inlines_html_full_width(tmp_path: Path) -> None:
    assets = tmp_path / "ns_assets"
    assets.mkdir()
    png = assets / "arch.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")

    content = (
        '<img src="./ns_assets/arch.png" alt="Arquitetura" '
        'style="width:100%;max-width:100%;height:auto;" />\n'
    )
    embedded = embed_markdown_images(content, markdown_dir=tmp_path)

    assert "data:image/png;base64," in embedded
    assert "![Arquitetura][fig-arch]" in embedded
    assert "<img" not in embedded
    assert "./ns_assets/" not in embedded


def test_embed_markdown_images_inlines_local_png(tmp_path: Path) -> None:
    assets = tmp_path / "ns_assets"
    assets.mkdir()
    png = assets / "chart.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n")

    content = "![Chart](./ns_assets/chart.png)\n"
    embedded = embed_markdown_images(content, markdown_dir=tmp_path)

    assert "data:image/png;base64," in embedded
    assert "./ns_assets/" not in embedded


def test_embed_images_collects_inline_and_local_without_touching_code(tmp_path: Path) -> None:
    png = b"\x89PNG\r\n\x1a\n"
    (tmp_path / "namespace_architecture.png").write_bytes(png)
    content = (
        "![Architecture](./namespace_architecture.png)\n\n"
        "![Status](data:image/png;base64,iVBORw0KGgo=)\n\n"
        "```text\n![Example](./namespace_architecture.png)\n```\n"
    )
    embedded = embed_markdown_images(content, markdown_dir=tmp_path)
    assert "![Architecture][fig-arch]" in embedded
    assert "![Status][fig-image]" in embedded
    assert "```text\n![Example](./namespace_architecture.png)\n```" in embedded
    body, definitions = embedded.split("\n\n[fig-arch]:", 1)
    assert "data:image/png;base64," not in body
    assert "[fig-image]: data:image/png;base64," in definitions
    assert embed_markdown_images(embedded, markdown_dir=tmp_path) == embedded
