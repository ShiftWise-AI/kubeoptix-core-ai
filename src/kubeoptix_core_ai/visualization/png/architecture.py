"""Lane-based namespace architecture diagram for the assessment report."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby, pairwise
from math import ceil
from pathlib import Path
from textwrap import wrap

import drawsvg

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.models import DiagramNode, FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import (
    REPORT_WIDTH,
    report_canvas,
    save_drawing,
)

_COLUMNS = ((32, 174), (266, 283), (608, 253), (930, 278), (1268, 262))
_STYLES = {
    "route": ("route_fill", "route_border"),
    "service": ("svc_fill", "svc_border"),
    "workload": ("deploy_fill", "deploy_border"),
    "config": ("config_fill", "config_border"),
}
_ICONS = {
    "external": "M2 3H22V18H2Z M8 22H16 M12 18V22",
    "route": "M2 6H5L17 18H22 M2 18H5L17 6H22 M19 3L22 6L19 9 M19 15L22 18L19 21",
    "service": "M9 2H15V8H9Z M12 8V12 M4 16V12H20V16 M12 12V16 M1 16H7V22H1Z M9 16H15V22H9Z M17 16H23V22H17Z",
    "workload": "M20 11A8 8 0 1 0 11 20 M16 9L20 13L23 9",
    "config": "M4 3H17V21H4Z M7 8H14 M7 12H14 M7 16H12",
    "secret": "M6 10V7A6 6 0 0 1 18 7V10 M4 10H20V22H4Z M12 14V18",
}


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


@dataclass(frozen=True)
class _Card:
    kind: str
    heading: str
    x: int
    width: int
    lines: tuple[str, ...]
    unmatched: bool = False

    @property
    def height(self) -> int:
        return 44 + 20 * len(self.lines)


@dataclass(frozen=True)
class _PlacedCard:
    card: _Card
    y: float


def _card(
    kind: str,
    heading: str,
    column: int,
    entries: tuple[str, ...] = (),
    *,
    unmatched: bool = False,
) -> _Card:
    x, width = _COLUMNS[column]
    # DejaVu Sans Mono glyphs are about 0.60 em wide.
    characters = int((width - 32) / (16 * 0.61))
    lines = tuple(line for entry in entries for line in wrap(entry, characters, break_on_hyphens=False))
    return _Card(kind, heading, x, width, lines, unmatched)


def _resource_card(node: DiagramNode, column: int) -> _Card:
    kind, separator, name = node.label.partition("/")
    unmatched = "unmatched" in node.details
    details = tuple(detail for detail in node.details if detail != "unmatched")
    return _card(
        node.node_type,
        kind,
        column,
        ((name,) if separator else ()) + details,
        unmatched=unmatched,
    )


def _config_cards(nodes: tuple[DiagramNode, ...]) -> tuple[_Card, ...]:
    groups: dict[tuple[str, bool], list[str]] = {}
    for node in nodes:
        kind, _, name = node.label.partition("/")
        unmatched = "unmatched" in node.details
        groups.setdefault((kind, unmatched), []).append(name)
    return tuple(
        _card("config", kind, 4, tuple(dict.fromkeys(names)), unmatched=unmatched)
        for (kind, unmatched), names in groups.items()
    )


def _draw_card(drawing: drawsvg.Drawing, placed: _PlacedCard) -> None:
    card, y = placed.card, placed.y
    theme = KUBEOPTIX_THEME
    if card.kind == "external":
        cx = card.x + card.width / 2
        drawing.append(drawsvg.Path(
            d=_ICONS["external"], transform=f"translate({cx - 24} {y - 66}) scale(2)",
            fill="none", stroke=theme["text_secondary"], stroke_width=1.5, stroke_linejoin="round",
        ))
        drawing.append(drawsvg.Text(
            card.heading, x=cx, y=y + 12, font_size=19, fill=theme["text_primary"],
            font_weight="bold", text_anchor="middle",
        ))
        return
    top = y - card.height / 2
    face, border = _STYLES[card.kind]
    fill = "#FFF7ED" if card.unmatched else theme[face]
    stroke = "#EA580C" if card.unmatched else theme[border]
    drawing.append(drawsvg.Rectangle(
        card.x, top, card.width, card.height, rx=12, fill=fill, stroke=stroke,
        stroke_width=2, stroke_dasharray="6,4" if card.unmatched else None,
    ))
    icon = "secret" if card.kind == "config" and card.heading == "Secret" else card.kind
    drawing.append(drawsvg.Path(
        d=_ICONS[icon], transform=f"translate({card.x + 12} {top + 10}) scale(0.9)", fill="none",
        stroke=theme[border], stroke_width=2, stroke_linecap="round", stroke_linejoin="round",
    ))
    drawing.append(drawsvg.Text(
        f"{card.heading}:", x=card.x + 45, y=top + 28, font_size=19,
        fill=theme["text_primary"], font_weight="bold",
    ))
    for index, line in enumerate(card.lines):
        drawing.append(drawsvg.Text(
            line, x=card.x + 16, y=top + 47 + index * 20, font_size=16,
            fill=theme["text_primary"] if index == 0 else theme["text_secondary"], font_family="DejaVu Sans Mono",
        ))


def _connect(drawing: drawsvg.Drawing, source: _PlacedCard, targets: list[_PlacedCard]) -> None:
    x1, x2 = source.card.x + source.card.width, targets[0].card.x
    mid = (x1 + x2) / 2
    dashed = targets[0].card.kind == "config"
    color = KUBEOPTIX_THEME["text_muted"]
    style = {"stroke": color, "stroke_width": 2, "stroke_dasharray": "6 5" if dashed else None}
    ys = [source.y, *(target.y for target in targets)]
    drawing.append(drawsvg.Line(x1, source.y, mid, source.y, **style))
    if min(ys) != max(ys):
        drawing.append(drawsvg.Line(mid, min(ys), mid, max(ys), **style))
    for target in targets:
        drawing.append(drawsvg.Line(mid, target.y, x2 - (0 if dashed else 8), target.y, **style))
        if not dashed:
            drawing.append(drawsvg.Lines(x2 - 9, target.y - 6, x2, target.y, x2 - 9, target.y + 6, close=True, fill=color))


def render_architecture_png(dataset: FlowchartDataset, output_path: Path, locale: str) -> None:
    lanes = _architecture_lanes(dataset)
    if not lanes:
        raise ValueError("Architecture diagram contains no displayable resources")
    rows = [(lane.client, lane.route, lane.service, lane.workload) for lane in lanes]
    columns = [
        [_resource_card(node, column) if node else None for node in nodes]
        for column, nodes in enumerate(zip(*rows, strict=True))
    ]
    configs = [_config_cards(lane.configs) for lane in lanes]
    config_heights = [sum(card.height for card in cards) + 10 * max(0, len(cards) - 1) for cards in configs]
    heights = [
        max(config_height, *(card.height if card else 0 for card in row))
        for config_height, row in zip(config_heights, zip(*columns, strict=True), strict=True)
    ]

    namespace = dataset.subgraphs[0].title if dataset.subgraphs else "Namespace"
    badge = [line for text in namespace.splitlines() for line in wrap(text, width=40)]
    badge_height = 18 + 24 * len(badge)
    cluster_x, cluster_width, cluster_top = 901, 657, 186
    cluster_center = cluster_x + cluster_width / 2
    top = cluster_top + badge_height / 2 + 20
    gap = max(16, (795 - top - sum(heights)) / len(lanes))
    centers = []
    y = top + gap / 2
    for height in heights:
        centers.append(y + height / 2)
        y += height + gap
    cluster_bottom = y - gap / 2 + 18
    canvas_height = max(420, ceil(cluster_bottom + 87))
    drawing = report_canvas(canvas_height)
    theme = KUBEOPTIX_THEME
    center_x = REPORT_WIDTH / 2
    drawing.append(drawsvg.Text(
        dataset.title, x=center_x, y=76, font_size=36, fill=theme["text_primary"],
        text_anchor="middle", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        dataset.question, x=center_x, y=111, font_size=22, fill=theme["text_secondary"], text_anchor="middle",
    ))
    drawing.append(drawsvg.Rectangle(
        cluster_x, cluster_top, cluster_width, cluster_bottom - cluster_top, rx=22,
        fill=theme["cluster_bg"], stroke=theme["config_border"], stroke_dasharray="7 6", stroke_width=1.5,
    ))
    badge_top = cluster_top - badge_height / 2
    drawing.append(drawsvg.Rectangle(
        cluster_center - 270, badge_top, 540, badge_height, rx=12,
        fill=theme["cluster_bg"], stroke=theme["cluster_border"], stroke_width=2,
    ))
    for index, line in enumerate(badge):
        drawing.append(drawsvg.Text(
            line, x=cluster_center, y=badge_top + 26 + index * 24, font_size=22 if index == 0 else 18,
            fill=theme["text_primary"], font_weight="bold" if index == 0 else "normal", text_anchor="middle",
        ))

    placed_columns: list[list[_PlacedCard | None]] = []
    for column, cards in enumerate(columns):
        placed = []
        # A shared upstream resource gets one card across consecutive traffic lanes.
        for _, group in groupby(range(len(lanes)), key=lambda index: rows[index][column]):
            indices = list(group)
            card = cards[indices[0]]
            item = _PlacedCard(card, (centers[indices[0]] + centers[indices[-1]]) / 2) if card else None
            placed.extend(item for _ in indices)
        placed_columns.append(placed)
    links: dict[_PlacedCard, list[_PlacedCard]] = {}
    config_placements = []
    for row, cards, config_height, center in zip(
        zip(*placed_columns, strict=True), configs, config_heights, centers, strict=True,
    ):
        for source, target in pairwise(row):
            if source and target:
                targets = links.setdefault(source, [])
                if target not in targets:
                    targets.append(target)
        y = center - config_height / 2
        workload = row[-1]
        for card in cards:
            item = _PlacedCard(card, y + card.height / 2)
            config_placements.append(item)
            if workload:
                links.setdefault(workload, []).append(item)
            y += card.height + 10
    for source, targets in links.items():
        _connect(drawing, source, targets)
    for column in placed_columns:
        for item in dict.fromkeys(column):
            if item:
                _draw_card(drawing, item)
    for item in config_placements:
        _draw_card(drawing, item)

    legend = (
        ("Routes", "route_fill", "route_border"),
        ("Services", "svc_fill", "svc_border"),
        ("Workloads", "deploy_fill", "deploy_border"),
        ("ConfigMaps e Secrets", "config_fill", "config_border"),
    )
    for index, (label, face, border) in enumerate(legend):
        x, y = 380 + index * 205, canvas_height - 49
        drawing.append(drawsvg.Rectangle(x, y, 20, 20, rx=4, fill=theme[face], stroke=theme[border], stroke_width=2))
        drawing.append(drawsvg.Text(
            translate_report(label, locale), x=x + 29, y=y + 17, font_size=17, fill=theme["text_primary"],
        ))
    save_drawing(drawing, output_path)
