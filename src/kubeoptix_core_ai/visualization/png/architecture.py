"""Lane-based namespace architecture diagram for the assessment report."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from textwrap import fill

import drawsvg

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.models import DiagramNode, FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import REPORT_HEIGHT, REPORT_WIDTH, WHITE, save_drawing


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
    drawing = drawsvg.Drawing(REPORT_WIDTH, REPORT_HEIGHT, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, REPORT_WIDTH, REPORT_HEIGHT, fill=WHITE))
    drawing.append(drawsvg.Text(dataset.title, 50, 65, 36, fill=theme["text_primary"], font_weight="bold"))
    namespace = dataset.subgraphs[0].title if dataset.subgraphs else "Namespace"
    drawing.append(drawsvg.Rectangle(720, 130, 820, 620, rx=20, fill=theme["cluster_bg"], stroke=theme["cluster_border"], stroke_dasharray="12 10", stroke_width=2))
    drawing.append(drawsvg.Text(namespace, 760, 170, 22, fill=theme["text_secondary"], font_weight="bold"))
    positions = ((50, 220), (340, 220), (630, 220), (850, 220), (1120, 220))
    styles = (
        (theme["bg"], theme["text_muted"]),
        (theme["route_fill"], theme["route_border"]),
        (theme["svc_fill"], theme["svc_border"]),
        (theme["deploy_fill"], theme["deploy_border"]),
        (theme["config_fill"], theme["config_border"]),
    )
    row_step = min(110, 520 / max(len(lanes), 1))
    box_height = min(72, row_step * 0.68)
    for index, lane in enumerate(lanes):
        y = 220 + index * row_step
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
            x, width = positions[column][0], 230
            face, border = styles[column]
            drawing.append(drawsvg.Rectangle(x, y, width, box_height, rx=12, fill=face, stroke=border, stroke_width=2))
            text = "\n".join(fill(part, width=22) for part in label.splitlines())
            drawing.append(drawsvg.Text(text, x + width / 2, y + box_height / 2 + 8, 18, fill=theme["text_primary"], text_anchor="middle"))
            if column:
                previous_x = positions[column - 1][0] + 230
                drawing.append(drawsvg.Line(previous_x + 10, y + box_height / 2, x - 10, y + box_height / 2, stroke=theme["text_muted"], stroke_width=3))
    legend = (
        ("Routes", "route_fill", "route_border"),
        ("Services", "svc_fill", "svc_border"),
        ("Workloads", "deploy_fill", "deploy_border"),
        ("ConfigMaps e Secrets", "config_fill", "config_border"),
    )
    for index, (label, face, border) in enumerate(legend):
        x = 180 + index * 350
        drawing.append(drawsvg.Rectangle(x, 820, 40, 40, rx=8, fill=theme[face], stroke=theme[border], stroke_width=2))
        drawing.append(drawsvg.Text(translate_report(label, locale), x + 55, 850, 20, fill=theme["text_primary"]))
    save_drawing(drawing, output_path)
