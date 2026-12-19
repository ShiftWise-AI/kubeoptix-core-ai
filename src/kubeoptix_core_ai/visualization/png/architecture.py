"""Four-column architecture diagrams for the original and proposed namespaces."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from textwrap import wrap

import drawsvg

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.models import DiagramNode, FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import WHITE, ellipsize, save_drawing

WIDTH = 1400
_COLUMN_X = (48, 390, 732, 1074)
_CARD_WIDTH = 278
_CARD_GAP = 16
_CARDS_TOP = 158
_COLUMN = {"route": 0, "service": 1, "workload": 2, "config": 3, "external_service": 3}
_STYLES = {
    "route": ("#F5F3FF", "#7C3AED", None),
    "service": ("#F0FDFA", "#0D9488", None),
    "workload": ("#EFF6FF", "#2563EB", None),
    "config": ("#F8FAFC", "#64748B", None),
    "unmatched": ("#FFF7ED", "#EA580C", "6,4"),
    "external_service": ("#F0FDFA", "#0D9488", "6,4"),
}
_LEGEND = (
    ("route", "Routes / Ingress"),
    ("service", "Services"),
    ("workload", "Workloads"),
    ("config", "ConfigMaps / Secrets / PVCs"),
    ("unmatched", "Ausente na coleta"),
    ("external_service", "Chamada entre namespaces"),
)


@dataclass(frozen=True)
class _Card:
    column: int
    heading: str
    lines: tuple[str, ...]
    style: str
    top: int

    @property
    def x(self) -> int:
        return _COLUMN_X[self.column]

    @property
    def height(self) -> int:
        return 42 + 17 * len(self.lines)


def _column_order(
    nodes: dict[str, DiagramNode], links: tuple[tuple[str, str, str], ...],
) -> list[list[str]]:
    columns: list[list[str]] = [[] for _ in _COLUMN_X]
    neighbors: dict[str, set[str]] = defaultdict(set)
    for left, right, _ in links:
        if abs(_COLUMN[nodes[left].node_type] - _COLUMN[nodes[right].node_type]) == 1:
            neighbors[left].add(right)
            neighbors[right].add(left)
    for node in sorted(nodes.values(), key=lambda node: (not neighbors[node.id], node.label, node.id)):
        columns[_COLUMN[node.node_type]].append(node.id)
    # Alternate sweeps so shared backends and dependencies stay close to their peers.
    for sweep in ((1, 2, 3), (2, 1, 0), (1, 2, 3)):
        for column in sweep:
            ranks = {
                node_id: (index + 0.5) / len(ids)
                for ids in columns for index, node_id in enumerate(ids)
            }
            columns[column].sort(key=lambda node_id: (
                median(ranks[peer] for peer in neighbors[node_id]) if neighbors[node_id] else 2,
                ranks[node_id],
            ))
    return columns


def _draw_card(drawing: drawsvg.Drawing, card: _Card) -> None:
    fill, stroke, dash = _STYLES[card.style]
    drawing.append(drawsvg.Rectangle(
        card.x, card.top, _CARD_WIDTH, card.height, rx=10,
        fill=fill, stroke=stroke, stroke_width=2, stroke_dasharray=dash,
    ))
    drawing.append(drawsvg.Text(
        f"{card.heading}:", 17, card.x + 14, card.top + 23,
        fill=KUBEOPTIX_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
    ))
    for index, line in enumerate(card.lines):
        drawing.append(drawsvg.Text(
            line, 13, card.x + 14, card.top + 44 + 17 * index,
            fill=KUBEOPTIX_THEME["text_secondary"], font_family="DejaVu Sans Mono",
        ))


def _draw_links(
    drawing: drawsvg.Drawing, cards: dict[str, _Card], links: tuple[tuple[str, str, str], ...],
) -> None:
    corridors: dict[int, list[int]] = defaultdict(list)
    ports: dict[tuple[str, bool], list[int]] = defaultdict(list)
    ordered = []
    for index, (source, target, relation) in enumerate(links):
        forward = cards[source].column < cards[target].column
        left, right = (source, target) if forward else (target, source)
        corridors[cards[left].column].append(index)
        ports[left, True].append(index)
        ports[right, False].append(index)
        ordered.append((left, right, forward, relation))

    offsets = {
        index: 12 + 40 * (rank + 1) / (len(indices) + 1)
        for indices in corridors.values() for rank, index in enumerate(indices)
    }
    port_y = {
        (node, side, index): cards[node].top + cards[node].height * (rank + 1) / (len(indices) + 1)
        for (node, side), indices in ports.items() for rank, index in enumerate(indices)
    }
    for index, (left, right, forward, relation) in enumerate(ordered):
        lc, rc = cards[left], cards[right]
        x1, x2 = lc.x + _CARD_WIDTH, rc.x
        y1, y2 = port_y[left, True, index], port_y[right, False, index]
        bend = x1 + offsets[index]
        color = _STYLES["external_service"][1] if rc.style == "external_service" else "#64748B"
        drawing.append(drawsvg.Lines(
            x1, y1, bend, y1, bend, y2, x2, y2, fill="none", stroke=color, stroke_width=1.6,
            stroke_dasharray="5,4" if relation in {"references", "calls"} else None,
        ))
        x, y, tip = (x2, y2, x2 - 7) if forward else (x1, y1, x1 + 7)
        drawing.append(drawsvg.Lines(tip, y - 4, x, y, tip, y + 4, close=True, fill=color))


def render_architecture_png(dataset: FlowchartDataset, output_path: Path, locale: str) -> None:
    nodes = {node.id: node for node in dataset.nodes if node.node_type in _COLUMN}
    if not nodes:
        raise ValueError("Architecture diagram contains no displayable resources")
    relations = tuple(dict.fromkeys(
        (edge.source_id, edge.target_id, edge.edge_type)
        for edge in dataset.edges
        if edge.source_id in nodes and edge.target_id in nodes
        and _COLUMN[nodes[edge.source_id].node_type] != _COLUMN[nodes[edge.target_id].node_type]
    ))
    span = {
        relation: abs(_COLUMN[nodes[relation[0]].node_type] - _COLUMN[nodes[relation[1]].node_type])
        for relation in relations
    }
    links = tuple(relation for relation in relations if span[relation] == 1)
    # Lines may only use corridors between adjacent columns; longer relations
    # (e.g. Route -> TLS Secret) are annotated on both cards instead.
    annotations: dict[str, list[str]] = defaultdict(list)
    for source, target, _ in (relation for relation in relations if span[relation] > 1):
        annotations[source].append(f"→ {nodes[target].label}")
        annotations[target].append(f"← {nodes[source].label}")
    cards: dict[str, _Card] = {}
    bottom = _CARDS_TOP
    for column, ids in enumerate(_column_order(nodes, links)):
        top = _CARDS_TOP
        for node_id in ids:
            node = nodes[node_id]
            heading, _, name = node.label.partition("/")
            unmatched = "unmatched" in node.details
            entries = (name, *(detail for detail in node.details if detail != "unmatched"))
            if unmatched:
                entries += (translate_report("Ausente na coleta", locale),)
            entries += tuple(annotations[node_id])
            lines = tuple(line for entry in entries for line in wrap(entry, 31, break_on_hyphens=False))
            card = _Card(column, heading, lines, "unmatched" if unmatched else node.node_type, top)
            cards[node_id] = card
            top += card.height + _CARD_GAP
        bottom = max(bottom, top - _CARD_GAP)

    cluster_bottom = bottom + 24
    height = cluster_bottom + 62
    drawing = drawsvg.Drawing(WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, height, fill=WHITE))
    theme = KUBEOPTIX_THEME
    drawing.append(drawsvg.Text(
        ellipsize(dataset.title, 86), 30, 32, 43,
        fill=theme["text_primary"], font_family="DejaVu Sans", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        dataset.question, 16, 32, 71, fill=theme["text_secondary"], font_family="DejaVu Sans",
    ))
    drawing.append(drawsvg.Rectangle(
        32, 92, WIDTH - 64, cluster_bottom - 92, rx=16,
        fill="#F8FAFC", stroke="#CBD5E1", stroke_dasharray="7,6", stroke_width=1.5,
    ))
    namespace = dataset.subgraphs[0].title if dataset.subgraphs else "Namespace"
    for index, line in enumerate(namespace.splitlines()):
        drawing.append(drawsvg.Text(
            line, 15, 48, 117 + index * 20,
            fill=theme["text_primary"], font_family="DejaVu Sans", font_weight="bold",
        ))
    _draw_links(drawing, cards, links)
    for card in cards.values():
        _draw_card(drawing, card)
    for index, (style, label) in enumerate(_LEGEND):
        x, y = 48 + index * 219, cluster_bottom + 22
        fill, stroke, dash = _STYLES[style]
        drawing.append(drawsvg.Rectangle(
            x, y, 16, 16, rx=4, fill=fill, stroke=stroke, stroke_width=1.5, stroke_dasharray=dash,
        ))
        drawing.append(drawsvg.Text(
            translate_report(label, locale), 13, x + 23, y + 13,
            fill=theme["text_primary"], font_family="DejaVu Sans",
        ))
    save_drawing(drawing, output_path)
