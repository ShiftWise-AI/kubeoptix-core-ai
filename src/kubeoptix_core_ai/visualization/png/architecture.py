"""Namespace architecture diagrams shared by current and proposed views."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from textwrap import wrap

import drawsvg

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.models import DiagramNode, FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import WHITE, ellipsize, save_drawing

WIDTH = 1400
_ZONE_X = {"client": 40, "route": 230, "service": 470, "workload": 720, "config": 1075}
_ZONE_WIDTH = {"client": 150, "route": 200, "service": 210, "workload": 310, "config": 280}
_CARD_TOP = 158
_NAMESPACE_TOP = 145
_CARD_GAP = 16
_TEXT = "#0F172A"
_MUTED = "#475569"
_STYLES = {
    "route": ("#F5F3FF", "#8B5CF6", None),
    "service": ("#F0FDFA", "#0D9488", None),
    "external_service": ("#F0FDFA", "#0D9488", "6,4"),
    "workload": ("#EFF6FF", "#2563EB", None),
    "config": ("#F8FAFC", "#64748B", None),
    "unmatched": ("#FFF7ED", "#EA580C", "6,4"),
}
_ZONE_FOR_TYPE = {
    "route": "route",
    "service": "service",
    "external_service": "service",
    "workload": "workload",
    "config": "config",
}


@dataclass(frozen=True)
class _Card:
    node: DiagramNode
    zone: str
    x: int
    top: int
    width: int
    height: int
    title_lines: tuple[str, ...]
    detail_lines: tuple[str, ...]

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def style(self) -> str:
        if self.node.node_type == "config" and "unmatched" in self.node.details:
            return "unmatched"
        return self.node.node_type


def _zone_order(node: DiagramNode) -> int:
    return ("route", "service", "workload", "config").index(_ZONE_FOR_TYPE[node.node_type])


def _ordered_columns(
    nodes: dict[str, DiagramNode], links: tuple[tuple[str, str, str], ...],
) -> list[list[str]]:
    columns: list[list[str]] = [[] for _ in range(4)]
    neighbors: dict[str, set[str]] = defaultdict(set)
    for left, right, _ in links:
        if abs(_zone_order(nodes[left]) - _zone_order(nodes[right])) == 1:
            neighbors[left].add(right)
            neighbors[right].add(left)
    for node in sorted(nodes.values(), key=lambda item: (not neighbors[item.id], item.label, item.id)):
        columns[_zone_order(node)].append(node.id)
    for sweep in ((1, 2, 3), (2, 1, 0), (1, 2, 3)):
        for column in sweep:
            ranks = {
                node_id: (index + 0.5) / len(ids)
                for ids in columns for index, node_id in enumerate(ids)
            }
            columns[column].sort(key=lambda node_id: (
                sum(ranks[peer] for peer in neighbors[node_id]) / len(neighbors[node_id])
                if neighbors[node_id] else 2,
                ranks[node_id],
            ))
    return columns


def _ordered_workloads(
    nodes: dict[str, DiagramNode], links: tuple[tuple[str, str, str], ...],
) -> list[str]:
    workloads = {node_id for node_id, node in nodes.items() if node.node_type == "workload"}
    selected_by_service: dict[str, set[str]] = defaultdict(set)
    for source, target, relation in links:
        if relation == "selects" and nodes[source].node_type == "service":
            selected_by_service[source].add(target)
    outgoing: dict[str, set[str]] = defaultdict(set)
    indegree = {node_id: 0 for node_id in workloads}
    for source, service, relation in links:
        if relation != "calls" or source not in workloads:
            continue
        for target in selected_by_service.get(service, ()):
            if target != source and target not in outgoing[source]:
                outgoing[source].add(target)
                indegree[target] += 1

    ready = sorted(
        (node_id for node_id, degree in indegree.items() if degree == 0),
        key=lambda node_id: nodes[node_id].label,
    )
    ordered: list[str] = []
    while ready:
        node_id = ready.pop(0)
        ordered.append(node_id)
        for target in sorted(outgoing[node_id], key=lambda item: nodes[item].label):
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
                ready.sort(key=lambda item: nodes[item].label)
    ordered.extend(sorted(workloads - set(ordered), key=lambda node_id: nodes[node_id].label))
    return ordered


def _wrap(value: str, width: int) -> tuple[str, ...]:
    return tuple(wrap(value, width, break_long_words=True, break_on_hyphens=False)) or ("",)


def _card_text(node: DiagramNode, width: int) -> tuple[tuple[str, ...], tuple[str, ...]]:
    kind, _, name = node.label.partition("/")
    title_lines = (f"{kind}:", *_wrap(name or kind, max(15, (width - 26) // 8)))
    detail_width = max(18, (width - 26) // 7)
    details = (detail for detail in node.details if detail != "unmatched")
    detail_lines = tuple(
        line for detail in details for line in _wrap(detail, detail_width)
    )
    return title_lines, detail_lines


def _make_card(node: DiagramNode, zone: str, top: int) -> _Card:
    x, width = _ZONE_X[zone], _ZONE_WIDTH[zone]
    if zone == "workload":
        x += 20
        width -= 40
    title_lines, detail_lines = _card_text(node, width)
    height = 16 + len(title_lines) * 18 + (6 + len(detail_lines) * 16 if detail_lines else 4) + 10
    return _Card(node, zone, x, top, width, height, title_lines, detail_lines)


def _draw_card(drawing: drawsvg.Drawing, card: _Card) -> None:
    fill, stroke, dash = _STYLES[card.style]
    drawing.append(drawsvg.Rectangle(
        card.x, card.top, card.width, card.height, rx=10,
        fill=fill, stroke=stroke, stroke_width=2, stroke_dasharray=dash,
    ))
    for index, line in enumerate(card.title_lines):
        drawing.append(drawsvg.Text(
            line, 14, card.x + 13, card.top + 22 + 17 * index,
            fill=_TEXT, font_family="DejaVu Sans", font_weight="bold",
        ))
    for index, line in enumerate(card.detail_lines):
        drawing.append(drawsvg.Text(
            line, 12, card.x + 13, card.top + 43 + 17 * len(card.title_lines) + 16 * index,
            fill=_MUTED, font_family="DejaVu Sans",
        ))


def _draw_arrow(drawing: drawsvg.Drawing, points: tuple[float, ...], color: str) -> None:
    x1, y1, x2, y2 = points[-4:]
    dx = 0 if x1 == x2 else (1 if x2 > x1 else -1)
    dy = 0 if y1 == y2 else (1 if y2 > y1 else -1)
    base_x, base_y = x2 - dx * 8, y2 - dy * 8
    drawing.append(drawsvg.Lines(
        x2, y2, base_x - dy * 4, base_y + dx * 4, base_x + dy * 4, base_y - dx * 4,
        close=True, fill=color,
    ))


def _draw_connector(
    drawing: drawsvg.Drawing,
    points: tuple[float, ...],
    *,
    color: str = "#64748B",
    dashed: bool = False,
    endpoint: str = "arrow",
) -> None:
    drawing.append(drawsvg.Lines(
        *points, fill="none", stroke=color, stroke_width=1.8,
        stroke_dasharray="5,4" if dashed else None,
    ))
    if endpoint == "arrow":
        _draw_arrow(drawing, points, color)
    elif endpoint == "dot":
        drawing.append(drawsvg.Circle(points[-2], points[-1], 4, fill=color))


def _port_positions(
    cards: dict[str, _Card], links: tuple[tuple[str, str, str], ...], *, source: bool,
) -> dict[tuple[str, int], float]:
    ports: dict[str, list[int]] = defaultdict(list)
    for index, (left, right, _) in enumerate(links):
        ports[left if source else right].append(index)
    return {
        (node_id, index): cards[node_id].top + cards[node_id].height * (rank + 1) / (len(indices) + 1)
        for node_id, indices in ports.items()
        for rank, index in enumerate(indices)
    }


def _draw_client_and_routes(
    drawing: drawsvg.Drawing, cards: dict[str, _Card], route_ids: list[str], locale: str,
) -> None:
    if not route_ids:
        return
    route_cards = [cards[node_id] for node_id in route_ids]
    middle = (route_cards[0].top + route_cards[-1].bottom) / 2
    client_y = middle - 48
    x, width = _ZONE_X["client"], _ZONE_WIDTH["client"]
    drawing.append(drawsvg.Rectangle(
        x, client_y, width, 96, rx=10, fill="#F8FAFC", stroke="#94A3B8", stroke_width=2,
    ))
    drawing.append(drawsvg.Text(
        translate_report("Cliente Externo", locale).upper(), 13, x + width / 2, client_y + 27,
        text_anchor="middle", fill=_TEXT, font_family="DejaVu Sans", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        translate_report("Tráfego Web (HTTPS)", locale), 11, x + width / 2, client_y + 69,
        text_anchor="middle", fill=_MUTED, font_family="DejaVu Sans",
    ))
    bus_x = x + width + 20
    route_ys = [card.top + card.height / 2 for card in route_cards]
    client_ys = [
        client_y + 96 * (index + 1) / (len(route_cards) + 1)
        for index in range(len(route_cards))
    ]
    for card, client_port, route_y in zip(route_cards, client_ys, route_ys, strict=True):
        _draw_connector(drawing, (
            x + width, client_port, bus_x, client_port,
            bus_x, route_y, card.x, route_y,
        ))


def _draw_network_links(
    drawing: drawsvg.Drawing,
    cards: dict[str, _Card],
    nodes: dict[str, DiagramNode],
    links: tuple[tuple[str, str, str], ...],
) -> None:
    selected_by_service: dict[str, list[str]] = defaultdict(list)
    for source, target, relation in links:
        if relation == "selects" and nodes[source].node_type == "service":
            selected_by_service[source].append(target)

    network = tuple(
        (source, target, relation)
        for source, target, relation in links
        if relation in {"routes_to", "selects", "calls"}
        and source in cards and target in cards
    )
    starts = _port_positions(cards, network, source=True)
    ends = _port_positions(cards, network, source=False)
    call_index = 0
    for index, (source, target, relation) in enumerate(network):
        source_card, target_card = cards[source], cards[target]
        source_type, target_type = nodes[source].node_type, nodes[target].node_type
        if relation == "calls" and source_type == "workload" and target_type == "service":
            selected = selected_by_service.get(target, [])
            if selected:
                for target_workload in selected:
                    if target_workload not in cards or target_workload == source:
                        continue
                    target_card = cards[target_workload]
                    lane_x = _ZONE_X["workload"] + 7 + (call_index % 3) * 5
                    call_index += 1
                    source_y = source_card.top + source_card.height / 2
                    target_y = target_card.top + target_card.height / 2
                    _draw_connector(drawing, (
                        source_card.x, source_y, lane_x, source_y,
                        lane_x, target_y, target_card.x, target_y,
                    ))
                continue
            source_y, target_y = starts[source, index], ends[target, index]
            lane_x = _ZONE_X["service"] + _ZONE_WIDTH["service"] + 30
            _draw_connector(drawing, (
                source_card.x, source_y, lane_x, source_y,
                lane_x, target_y, target_card.right, target_y,
            ))
            continue
        if relation == "calls" and target_type == "service":
            source_y, target_y = starts[source, index], ends[target, index]
            lane_x = _ZONE_X["service"] + _ZONE_WIDTH["service"] + 30
            _draw_connector(drawing, (
                source_card.x, source_y, lane_x, source_y,
                lane_x, target_y, target_card.right, target_y,
            ))
            continue
        source_y, target_y = starts[source, index], ends[target, index]
        if source_card.right <= target_card.x:
            bend_x = (source_card.right + target_card.x) / 2
            points = (
                source_card.right, source_y, bend_x, source_y,
                bend_x, target_y, target_card.x, target_y,
            )
        else:
            lane_x = _ZONE_X["service"] + _ZONE_WIDTH["service"] + 30
            points = (
                source_card.x, source_y, lane_x, source_y,
                lane_x, target_y, target_card.right, target_y,
            )
        _draw_connector(drawing, points)


def _draw_reference_links(
    drawing: drawsvg.Drawing,
    cards: dict[str, _Card],
    links: tuple[tuple[str, str, str], ...],
) -> list[tuple[float, float]]:
    references = tuple(
        (source, target) for source, target, relation in links
        if relation == "references" and source in cards and target in cards
    )
    starts = _port_positions(cards, tuple((source, target, "references") for source, target in references), source=True)
    ends = _port_positions(cards, tuple((source, target, "references") for source, target in references), source=False)
    long_refs = 0
    endpoints = []
    for index, (source, target) in enumerate(references):
        source_card, target_card = cards[source], cards[target]
        source_y, target_y = starts[source, index], ends[target, index]
        endpoint_x = target_card.x - 5
        if source_card.zone == "route":
            lane_y = _CARD_TOP - 12 - (long_refs % 4) * 6
            long_refs += 1
            points = (
                source_card.right, source_y, source_card.right + 12, source_y,
                source_card.right + 12, lane_y, endpoint_x - 7, lane_y,
                endpoint_x - 7, target_y, endpoint_x, target_y,
            )
        else:
            bend_x = (source_card.right + endpoint_x) / 2
            points = (
                source_card.right, source_y, bend_x, source_y,
                bend_x, target_y, endpoint_x, target_y,
            )
        _draw_connector(drawing, points, dashed=True, endpoint="none")
        endpoints.append((endpoint_x, target_y))
    return endpoints


def _draw_legend(drawing: drawsvg.Drawing, y: int, locale: str) -> None:
    x, width = 40, 1285
    drawing.append(drawsvg.Rectangle(
        x, y, width, 52, rx=8, fill="#F8FAFC", stroke="#CBD5E1", stroke_width=1,
    ))
    drawing.append(drawsvg.Text(
        translate_report("LEGENDA:", locale), 12, x + 17, y + 31,
        fill=_TEXT, font_family="DejaVu Sans", font_weight="bold",
    ))
    items = (
        ("route", "Route", 120),
        ("service", "Service", 120),
        ("workload", "Workload", 130),
        ("config", "Config & Storage", 170),
        ("namespace", "Namespace", 145),
        ("traffic", "Fluxo de Tráfego", 185),
        ("dependency", "Dependência / Montagem", 0),
    )
    cursor = x + 105
    for style, label, advance in items:
        if style in _STYLES:
            fill, stroke, dash = _STYLES[style]
            drawing.append(drawsvg.Rectangle(
                cursor, y + 15, 20, 20, rx=4, fill=fill, stroke=stroke,
                stroke_width=1.5, stroke_dasharray=dash,
            ))
        elif style == "namespace":
            drawing.append(drawsvg.Rectangle(
                cursor, y + 15, 20, 20, rx=4, fill="#F8FAFC", stroke="#94A3B8",
                stroke_width=1.5, stroke_dasharray="5,4",
            ))
        elif style == "traffic":
            _draw_connector(drawing, (cursor, y + 25, cursor + 25, y + 25))
        else:
            _draw_connector(
                drawing, (cursor, y + 25, cursor + 25, y + 25),
                dashed=True, endpoint="dot",
            )
        text_x = cursor + (31 if style in {"traffic", "dependency"} else 27)
        drawing.append(drawsvg.Text(
            translate_report(label, locale), 11, text_x, y + 29,
            fill=_TEXT, font_family="DejaVu Sans",
        ))
        cursor += advance


def render_architecture_png(dataset: FlowchartDataset, output_path: Path, locale: str) -> None:
    nodes = {
        node.id: node for node in dataset.nodes
        if node.node_type in _ZONE_FOR_TYPE
    }
    if not nodes:
        raise ValueError("Architecture diagram contains no displayable resources")
    links = tuple(dict.fromkeys(
        (edge.source_id, edge.target_id, edge.edge_type)
        for edge in dataset.edges
        if edge.source_id in nodes and edge.target_id in nodes
    ))
    columns = _ordered_columns(nodes, links)
    columns[2] = _ordered_workloads(nodes, links)

    cards: dict[str, _Card] = {}
    column_bottoms: dict[str, int] = {}
    for zone, ids in zip(("route", "service", "workload", "config"), columns, strict=True):
        top = _NAMESPACE_TOP + 45 if zone == "workload" else _CARD_TOP
        for node_id in ids:
            card = _make_card(nodes[node_id], zone, top)
            cards[node_id] = card
            top = card.bottom + _CARD_GAP
        column_bottoms[zone] = top - _CARD_GAP if ids else _CARD_TOP

    content_bottom = max(column_bottoms.values())
    namespace_bottom = max(_NAMESPACE_TOP + 112, column_bottoms["workload"] + 18)
    content_bottom = max(content_bottom, namespace_bottom)
    legend_y = content_bottom + 30
    height = legend_y + 52 + 24
    drawing = drawsvg.Drawing(WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, height, fill=WHITE))
    drawing.append(drawsvg.Text(
        ellipsize(dataset.title.upper(), 82), 26, WIDTH / 2, 48,
        text_anchor="middle", fill=_TEXT, font_family="DejaVu Sans", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        dataset.question, 15, WIDTH / 2, 76, text_anchor="middle",
        fill=_MUTED, font_family="DejaVu Sans",
    ))
    for zone, label in (
        ("route", "Routes"), ("service", "Services"),
        ("workload", "Workloads"), ("config", "Config & Storage"),
    ):
        drawing.append(drawsvg.Text(
            translate_report(label, locale), 14,
            _ZONE_X[zone] + _ZONE_WIDTH[zone] / 2, 132,
            text_anchor="middle", fill=_TEXT, font_family="DejaVu Sans", font_weight="bold",
        ))
    drawing.append(drawsvg.Rectangle(
        _ZONE_X["workload"], _NAMESPACE_TOP, _ZONE_WIDTH["workload"],
        namespace_bottom - _NAMESPACE_TOP, rx=12, fill="#F8FAFC",
        stroke="#94A3B8", stroke_width=1.8, stroke_dasharray="7,5",
    ))
    namespace = dataset.subgraphs[0].title if dataset.subgraphs else "Namespace"
    namespace = namespace.splitlines()[0]
    for prefix in ("Namespace proposto:", "Namespace:"):
        namespace = namespace.removeprefix(prefix).strip()
    drawing.append(drawsvg.Text(
        f"NAMESPACE: {ellipsize(namespace, 32)}", 14,
        _ZONE_X["workload"] + 18, _NAMESPACE_TOP + 27,
        fill=_TEXT, font_family="DejaVu Sans", font_weight="bold",
    ))

    _draw_client_and_routes(
        drawing, cards, [node_id for node_id in columns[0] if nodes[node_id].node_type == "route"],
        locale,
    )
    _draw_network_links(drawing, cards, nodes, links)
    reference_endpoints = _draw_reference_links(drawing, cards, links)
    for card in cards.values():
        _draw_card(drawing, card)
    for x, y in reference_endpoints:
        drawing.append(drawsvg.Circle(x, y, 4, fill="#64748B"))
    _draw_legend(drawing, legend_y, locale)
    save_drawing(drawing, output_path)
