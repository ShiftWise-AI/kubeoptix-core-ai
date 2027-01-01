"""Flowchart PNG rendering with drawsvg."""

from __future__ import annotations

from collections import Counter, deque
from pathlib import Path
from textwrap import wrap

import drawsvg

from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME as THEME
from kubeoptix_core_ai.visualization.models import FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import (
    EMPTY_HEIGHT,
    OUTER_PADDING,
    REPORT_HEIGHT,
    REPORT_WIDTH,
    report_canvas,
    save_drawing,
)

_NODE_COLORS = {
    "route": ("route_fill", "route_border"),
    "service": ("svc_fill", "svc_border"),
    "deployment": ("deploy_fill", "deploy_border"),
    "workload": ("deploy_fill", "deploy_border"),
    "node": ("route_fill", "route_border"),
}
_MAX_COLUMNS = 4
_CARD_WIDTH = 260
_LINE_HEIGHT = 22


def _empty_chart(output_path: Path, title: str, locale: str) -> None:
    from kubeoptix_core_ai.report.i18n import translate_report

    drawing = report_canvas(EMPTY_HEIGHT)
    drawing.append(drawsvg.Text(title, x=OUTER_PADDING, y=46, font_size=28, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(
        translate_report("Sem dados para exibir", locale),
        x=OUTER_PADDING,
        y=EMPTY_HEIGHT / 2 + 24,
        font_size=22,
        fill="#64748B",
    ))
    save_drawing(drawing, output_path)


def render_flowchart_png(dataset: FlowchartDataset, output_path: Path) -> None:
    """Draw only the nodes and relationships present in the dataset."""
    if not dataset.nodes:
        _empty_chart(output_path, dataset.title, dataset.locale)
        return

    nodes = {node.id: node for node in dataset.nodes}
    if len(nodes) != len(dataset.nodes):
        raise ValueError("Flowchart contains duplicate node IDs")
    edges = {
        (edge.source_id, edge.target_id, edge.edge_type, edge.label, edge.communication_scope): edge
        for edge in dataset.edges
    }.values()
    outgoing: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    targets: set[str] = set()
    for edge in edges:
        if edge.source_id not in nodes or edge.target_id not in nodes:
            raise ValueError(f"Flowchart edge references an unknown node: {edge}")
        outgoing[edge.source_id].append(edge.target_id)
        targets.add(edge.target_id)

    columns: dict[str, int] = {}
    queue = deque((node_id, 0) for node_id in nodes if node_id not in targets)
    remaining = iter(nodes)
    # Seed any remaining component separately so cycles and isolated nodes stay visible.
    while len(columns) < len(nodes):
        if not queue:
            seed = next(node_id for node_id in remaining if node_id not in columns)
            queue.append((seed, 0))
        node_id, column = queue.popleft()
        if node_id not in columns:
            columns[node_id] = column
            queue.extend((target, min(column + 1, _MAX_COLUMNS - 1)) for target in outgoing[node_id])

    title = wrap(dataset.title.replace("`", ""), width=68)
    question = wrap(dataset.question, width=110)
    header_height = 96 + 34 * len(title) + 24 * len(question)
    column_count = max(columns.values()) + 1
    column_width = min(390, REPORT_WIDTH / column_count)
    positions: dict[str, tuple[float, float, float]] = {}
    card_lines: dict[str, list[str]] = {}
    bottoms = [header_height] * column_count
    subgraphs = {group.id: group.title for group in dataset.subgraphs}
    for node_id, column in columns.items():
        node = nodes[node_id]
        group = subgraphs.get(node.subgraph) if node.subgraph is not None else None
        lines = [
            line for item in (node.label, *node.details, group or "")
            for part in item.splitlines() for line in wrap(part, width=24)
        ]
        card_lines[node_id] = lines
        height = max(65, 24 + len(lines) * _LINE_HEIGHT)
        x = (REPORT_WIDTH - column_width * column_count) / 2 + (column_width - _CARD_WIDTH) / 2 + column * column_width
        positions[node_id] = x, bottoms[column], height
        bottoms[column] += height + 36

    edge_bottom = max(bottoms)
    labels: list[str] = []
    elements = []
    color = THEME["text_muted"]
    incoming_counts = Counter(edge.target_id for edge in edges)
    source_ports: Counter[str] = Counter()
    target_ports: Counter[str] = Counter()
    for edge in edges:
        source, target = columns[edge.source_id], columns[edge.target_id]
        x1, top1, height1 = positions[edge.source_id]
        x2, top2, height2 = positions[edge.target_id]
        source_ports[edge.source_id] += 1
        target_ports[edge.target_id] += 1
        y1 = top1 + 8 + (height1 - 16) * source_ports[edge.source_id] / (len(outgoing[edge.source_id]) + 1)
        y2 = top2 + 8 + (height2 - 16) * target_ports[edge.target_id] / (incoming_counts[edge.target_id] + 1)
        direction = 1 if source < target else -1
        x1 += _CARD_WIDTH if direction > 0 or source == target else 0
        x2 += _CARD_WIDTH if direction < 0 else 0
        if edge.source_id == edge.target_id and abs(y1 - y2) < 12:
            y1, y2 = y1 - 12, y2 + 12
        path = drawsvg.Path(fill="none", stroke=color, stroke_width=2).M(x1, y1)
        mid = (x1 + x2) / 2
        if source == target:
            path.H(x1 + 40).V(y2).H(x2)
        elif abs(source - target) == 1:
            path.C(mid, y1, mid, y2, x2, y2)
        else:
            # Route across the footer rather than through an intermediate card.
            edge_bottom += 16
            path.H(x1 + direction * 28).V(edge_bottom).H(x2 - direction * 28).V(y2).H(x2)
        arrow = drawsvg.Lines(x2 - direction * 9, y2 - 5, x2, y2, x2 - direction * 9, y2 + 5, close=True, fill=color)
        elements.extend((path, arrow))
        if edge.label:
            number = len(labels) + 1
            labels.append(edge.label)
            elements.append(drawsvg.Text(
                str(number), x=x2 - direction * 16, y=y2 - 8,
                font_size=14, fill=THEME["text_primary"], text_anchor="middle",
            ))

    legend = [line for number, label in enumerate(labels, 1) for line in wrap(f"{number}. {label}", width=120)]
    drawing = report_canvas(max(REPORT_HEIGHT, edge_bottom + 66 + _LINE_HEIGHT * len(legend)))
    y = 52
    for lines, size, step in ((title, 28, 34), (question, 18, 24)):
        for line in lines:
            drawing.append(drawsvg.Text(
                line, x=REPORT_WIDTH / 2, y=y, text_anchor="middle",
                font_size=size, fill=THEME["text_primary"],
            ))
            y += step
    for element in elements:
        drawing.append(element)
    for node_id, (x, y, height) in positions.items():
        face, border = _NODE_COLORS.get(nodes[node_id].node_type, ("config_fill", "config_border"))
        drawing.append(drawsvg.Rectangle(x, y, _CARD_WIDTH, height, rx=14, fill=THEME[face], stroke=THEME[border], stroke_width=2))
        for index, line in enumerate(card_lines[node_id]):
            drawing.append(drawsvg.Text(
                line, x=x + _CARD_WIDTH / 2, y=y + 25 + index * _LINE_HEIGHT,
                font_size=16, fill=THEME["text_primary"], text_anchor="middle",
                font_family="DejaVu Sans Mono",
            ))
    for index, line in enumerate(legend):
        drawing.append(drawsvg.Text(
            line, x=65, y=edge_bottom + 40 + index * _LINE_HEIGHT,
            font_size=16, fill=THEME["text_secondary"],
        ))
    save_drawing(drawing, output_path)
