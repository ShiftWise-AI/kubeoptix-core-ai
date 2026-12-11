"""Lane-based namespace architecture diagram for the assessment report."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from textwrap import fill

from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch
import matplotlib.pyplot as plt

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.models import DiagramNode, FlowchartDataset
from kubeoptix_core_ai.visualization.png._mpl import save_figure


@dataclass(frozen=True)
class _Lane:
    client: DiagramNode | None = None
    route: DiagramNode | None = None
    service: DiagramNode | None = None
    workload: DiagramNode | None = None
    configs: tuple[DiagramNode, ...] = ()


def _architecture_lanes(dataset: FlowchartDataset) -> tuple[_Lane, ...]:
    nodes = {node.id: node for node in dataset.nodes}
    outgoing: dict[str, list[str]] = {}
    incoming: dict[str, list[str]] = {}
    for edge in dataset.edges:
        if edge.source_id not in nodes or edge.target_id not in nodes:
            raise ValueError(f"Architecture edge references an unknown node: {edge}")
        outgoing.setdefault(edge.source_id, []).append(edge.target_id)
        incoming.setdefault(edge.target_id, []).append(edge.source_id)

    lanes: list[_Lane] = []
    seen_services: set[str] = set()
    seen_workloads: set[str] = set()

    def add_service(service: DiagramNode, client: DiagramNode | None, route: DiagramNode | None) -> None:
        seen_services.add(service.id)
        workloads = [nodes[target] for target in outgoing.get(service.id, ()) if nodes[target].node_type == "workload"]
        if not workloads:
            lanes.append(_Lane(client=client, route=route, service=service))
        for workload in workloads:
            seen_workloads.add(workload.id)
            configs = tuple(nodes[target] for target in outgoing.get(workload.id, ()) if nodes[target].node_type == "config")
            lanes.append(_Lane(client, route, service, workload, configs))

    for route in (node for node in dataset.nodes if node.node_type == "route"):
        clients = [nodes[source] for source in incoming.get(route.id, ()) if nodes[source].node_type == "external"]
        client = clients[0] if clients else None
        services = [nodes[target] for target in outgoing.get(route.id, ()) if nodes[target].node_type == "service"]
        if not services:
            lanes.append(_Lane(client=client, route=route))
        for service in services:
            add_service(service, client, route)
    for service in (node for node in dataset.nodes if node.node_type == "service" and node.id not in seen_services):
        add_service(service, None, None)
    for workload in (node for node in dataset.nodes if node.node_type == "workload" and node.id not in seen_workloads):
        configs = tuple(nodes[target] for target in outgoing.get(workload.id, ()) if nodes[target].node_type == "config")
        lanes.append(_Lane(workload=workload, configs=configs))
    return tuple(lanes)


def render_architecture_png(dataset: FlowchartDataset, output_path: Path, locale: str) -> None:
    lanes = _architecture_lanes(dataset)
    if not lanes:
        raise ValueError("Architecture diagram contains no displayable resources")
    theme = KUBEOPTIX_THEME
    fig, ax = plt.subplots(figsize=(8, 4.5), facecolor=theme["bg"])
    ax.set_position((0, 0, 1, 1))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.text(3, 96, dataset.title, fontsize=12, weight="bold", color=theme["text_primary"], va="center")
    ax.add_patch(FancyBboxPatch(
        (55, 13), 43, 74, boxstyle="round,pad=0.25",
        facecolor=theme["cluster_bg"], edgecolor=theme["cluster_border"], linestyle="--", linewidth=1,
    ))
    namespace = dataset.subgraphs[0].title if dataset.subgraphs else "Namespace"
    ax.text(56, 85, namespace, fontsize=7, weight="bold", color=theme["text_secondary"], va="center")
    positions = ((2, 14), (19, 14), (36, 14), (58, 16), (79, 17))
    styles = (
        (theme["bg"], theme["text_muted"]),
        (theme["route_fill"], theme["route_border"]),
        (theme["svc_fill"], theme["svc_border"]),
        (theme["deploy_fill"], theme["deploy_border"]),
        (theme["config_fill"], theme["config_border"]),
    )
    row_height = min(8.0, 64.0 / len(lanes))
    box_height = row_height * 0.68
    font_size = min(7.5, max(3.0, row_height * 0.85))

    for index, lane in enumerate(lanes):
        y = 81 - (index + 0.5) * 64 / len(lanes)
        labels = (
            lane.client.label if lane.client else None,
            lane.route.label if lane.route else None,
            lane.service.label if lane.service else None,
            lane.workload.label if lane.workload else None,
            "\n".join(node.label for node in lane.configs) if lane.configs else None,
        )
        for column, label in enumerate(labels):
            if label is None:
                continue
            x, width = positions[column]
            face, border = styles[column]
            ax.add_patch(FancyBboxPatch(
                (x, y - box_height / 2), width, box_height,
                boxstyle="round,pad=0.15", facecolor=face, edgecolor=border, linewidth=0.8,
            ))
            lines = "\n".join(fill(part, width=22) for part in label.splitlines())
            text_size = min(font_size, max(2.2, box_height * 1.7 / max(1, lines.count("\n") + 1)))
            ax.text(x + width / 2, y, lines, ha="center", va="center", fontsize=text_size,
                    color=theme["text_primary"], clip_on=True)
            if column and labels[column - 1] is not None:
                previous_x, previous_width = positions[column - 1]
                ax.add_patch(FancyArrowPatch(
                    (previous_x + previous_width + 0.2, y), (x - 0.2, y),
                    arrowstyle="-|>", mutation_scale=6, linewidth=0.8,
                    linestyle="--" if column == 4 else "-", color=theme["text_muted"],
                ))
    legend = (
        ("Routes", "route_fill", "route_border"),
        ("Services", "svc_fill", "svc_border"),
        ("Workloads", "deploy_fill", "deploy_border"),
        ("ConfigMaps e Secrets", "config_fill", "config_border"),
    )
    handles = [Patch(facecolor=theme[face], edgecolor=theme[border], label=translate_report(label, locale))
               for label, face, border in legend]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.015),
              ncol=4, frameon=False, fontsize=7)
    save_figure(fig, output_path)
    plt.close(fig)
