"""Five-column namespace architecture diagrams for current and proposed views."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import TypeAlias

import drawsvg

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.models import DiagramEdge, DiagramNode, FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import WHITE, save_drawing

WIDTH = 1480
RASTER_WIDTH = 1800
HEADER_HEIGHT = 115
LEGEND_ZONE_HEIGHT = 84
MIN_HEIGHT = 560
CARD_HEIGHT = 104
CARD_GAP = 20
FONT_SANS = "DejaVu Sans, Inter, Roboto, Arial, sans-serif"
FONT_MONO = "DejaVu Sans Mono, JetBrains Mono, monospace"

_COLUMN_X = (235, 505, 805, 1165)
_COLUMN_WIDTH = (215, 220, 280, 279)
_COLUMN = {"route": 0, "service": 1, "external_service": 1, "workload": 2, "config": 3}
_CARD_TOP = (HEADER_HEIGHT + 20, HEADER_HEIGHT + 20, HEADER_HEIGHT + 54, HEADER_HEIGHT + 20)
_NAMESPACE_X = 785
_NAMESPACE_WIDTH = 320
_CLIENT_X = 36
_CLIENT_WIDTH = 154
_CONTENT_X = (505, 785, 1165)
_CONTENT_RIGHT = (450, 725, 1105)
_CARD_STYLES = {
    "client": ("#F8FAFC", "#94A3B8", "#475569", "#E2E8F0", "#334155", None),
    "route": ("#F5F3FF", "#8B5CF6", "#7C3AED", "#EDE9FE", "#5B21B6", None),
    "service": ("#F0FDFA", "#0D9488", "#0F766E", "#CCFBF1", "#115E59", None),
    "external_service": ("#F0FDFA", "#0D9488", "#0F766E", "#CCFBF1", "#115E59", "6,4"),
    "namespace": ("#F8FAFC", "#94A3B8", "#2563EB", "#E2E8F0", "#0F172A", "7,5"),
    "workload": ("#EFF6FF", "#2563EB", "#1D4ED8", "#DBEAFE", "#1E40AF", None),
    "config": ("#F8FAFC", "#64748B", "#475569", "#E2E8F0", "#334155", None),
    "unmatched": ("#FFF7ED", "#EA580C", "#C2410C", "#FFEDD5", "#9A3412", "5,4"),
}
_LEGEND = (
    ("route", "Rota", "(Ponto de Entrada)"),
    ("service", "Serviço", "(Abstração de Rede)"),
    ("workload", "Carga de trabalho", "(Deployment / StatefulSet)"),
    ("config", "Config. e armazenamento", "(ConfigMap, Secret, PVC)"),
    ("namespace", "Namespace", "(Limite Lógico)"),
)

Point: TypeAlias = tuple[float, float]


@dataclass(frozen=True)
class _Card:
    node: DiagramNode
    column: int
    x: int
    y: int
    width: int
    annotations: tuple[str, ...] = ()

    @property
    def height(self) -> int:
        return CARD_HEIGHT

    @property
    def style(self) -> str:
        if "unmatched" in self.node.details:
            return "unmatched"
        return self.node.node_type

    @property
    def kind(self) -> str:
        return self.node.label.partition("/")[0]

    @property
    def name(self) -> str:
        return self.node.label.partition("/")[2] or self.node.label


def truncate_label(text: str, max_chars: int) -> str:
    """Truncate labels deterministically and reserve one character for the ellipsis."""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars == 1:
        return "…"
    return f"{text[:max_chars - 1]}…"


def _column_order(
    nodes: dict[str, DiagramNode],
    links: tuple[DiagramEdge, ...],
) -> list[list[str]]:
    columns: list[list[str]] = [[] for _ in range(4)]
    neighbors: dict[str, set[str]] = defaultdict(set)
    for edge in links:
        if abs(_COLUMN[nodes[edge.source_id].node_type] - _COLUMN[nodes[edge.target_id].node_type]) == 1:
            neighbors[edge.source_id].add(edge.target_id)
            neighbors[edge.target_id].add(edge.source_id)
    for node in sorted(nodes.values(), key=lambda item: (not neighbors[item.id], item.label, item.id)):
        columns[_COLUMN[node.node_type]].append(node.id)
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


def _visible_nodes(dataset: FlowchartDataset) -> dict[str, DiagramNode]:
    result: dict[str, DiagramNode] = {}
    for node in dataset.nodes:
        if node.node_type not in _COLUMN:
            continue
        if node.node_type == "config":
            name = node.label.partition("/")[2]
            if (
                name in {"kube-root-ca.crt", "openshift-service-ca.crt"}
                or "-dockercfg-" in name
                or "-token-" in name
            ):
                continue
        result[node.id] = node
    return result


def _namespace_labels(dataset: FlowchartDataset) -> tuple[str, str | None]:
    title = dataset.subgraphs[0].title if dataset.subgraphs else "Namespace"
    lines = title.splitlines()
    namespace = lines[0].partition(":")[2].strip() if ":" in lines[0] else lines[0]
    node_name = None
    for line in lines[1:]:
        if ":" in line:
            node_name = line.partition(":")[2].strip()
            break
    return namespace or "Namespace", node_name


def _detail_pills(card: _Card, locale: str) -> tuple[str, ...]:
    details = tuple(value for value in card.node.details if value != "unmatched")
    if card.node.node_type == "route":
        host = next((value for value in details if not value.startswith(("TLS:", "target_port="))), "")
        tls = next((value.partition(":")[2].strip() for value in details if value.startswith("TLS:")), "")
        target_port = next((value.partition("=")[2] for value in details if value.startswith("target_port=")), "")
        second = ""
        if target_port or tls:
            port = f"{translate_report('Porta', locale)} {'443' if tls else '80'}"
            if target_port:
                port += f" → {target_port}"
            if tls.lower().startswith("edge"):
                port += " • Edge TLS"
            elif tls:
                port += f" • TLS {tls}"
            else:
                port += " • HTTP"
            second = port
        elif host:
            second = "HTTP"
        return tuple(value for value in (host, second) if value)
    if card.node.node_type in {"service", "external_service"}:
        service_type = next(
            (value.partition("=")[2] for value in details if value.startswith("service_type=")),
            "ClusterIP",
        )
        port = next((value for value in details if "→" in value or value.split("/", 1)[0].isdigit()), "")
        if port:
            port_value = port.partition("→")[0].strip().partition("/")[0].strip()
            port_label = translate_report("Porta", locale)
            return (f"{service_type} | {port_label} {port_value}",)
        namespace = next((value for value in details if value.startswith("Namespace:")), "")
        return (namespace or translate_report("Chamada entre namespaces", locale),)
    if card.node.node_type == "workload":
        replica_detail = next(
            (value for value in details if "Réplicas prontas" in value or value.startswith("replicas=")),
            "",
        )
        replicas = ""
        if replica_detail.startswith("replicas="):
            replicas = replica_detail.partition("=")[2].split("/", 1)[0]
        elif "/" in replica_detail:
            replicas = replica_detail.rsplit(":", 1)[-1].strip().split("/", 1)[-1]
        containers = next((value.partition("=")[2] for value in details if value.startswith("containers=")), "")
        pills = []
        if replicas:
            pills.append(f"{replicas} {translate_report('Réplicas', locale)}")
        if containers:
            pills.append(f"{translate_report('Containers', locale)}: {containers}")
        return tuple(pills[:2])
    if card.node.node_type == "config":
        detail = next((value for value in details if value.startswith(("usage=", "type=", "storage="))), "")
        if detail:
            value = detail.partition("=")[2]
            return (value,)
        return (card.kind,)
    return ()


def _text(
    drawing: drawsvg.Drawing,
    text: str,
    size: float,
    x: float,
    y: float,
    *,
    fill: str = "#0F172A",
    weight: str = "normal",
    anchor: str = "start",
    family: str = FONT_SANS,
) -> None:
    drawing.append(drawsvg.Text(
        text, size, x, y, fill=fill, font_family=family,
        font_weight=weight, text_anchor=anchor,
    ))


def _draw_route_icon(drawing: drawsvg.Drawing, x: float, y: float, color: str) -> None:
    drawing.append(drawsvg.Lines(
        x, y + 8, x + 7, y + 8, x + 13, y + 3, x + 20, y + 3,
        fill="none", stroke=color, stroke_width=1.8,
    ))
    drawing.append(drawsvg.Lines(
        x, y + 16, x + 7, y + 16, x + 13, y + 21, x + 20, y + 21,
        fill="none", stroke=color, stroke_width=1.8,
    ))
    drawing.append(drawsvg.Lines(
        x + 17, y, x + 21, y + 3, x + 17, y + 6,
        fill="none", stroke=color, stroke_width=1.8,
    ))
    drawing.append(drawsvg.Lines(
        x + 17, y + 18, x + 21, y + 21, x + 17, y + 24,
        fill="none", stroke=color, stroke_width=1.8,
    ))


def _draw_service_icon(drawing: drawsvg.Drawing, x: float, y: float, color: str) -> None:
    drawing.append(drawsvg.Lines(
        x + 12, y + 5, x + 12, y + 13, x + 3, y + 13, x + 3, y + 20,
        x + 12, y + 13, x + 12, y + 20, x + 21, y + 13, x + 21, y + 20,
        fill="none", stroke=color, stroke_width=1.8,
    ))
    for cx, cy in ((12, 4), (3, 21), (12, 21), (21, 21)):
        drawing.append(drawsvg.Circle(x + cx, y + cy, 2.2, fill="#FFFFFF", stroke=color, stroke_width=1.6))


def _draw_workload_icon(drawing: drawsvg.Drawing, x: float, y: float, color: str) -> None:
    points = (x + 12, y + 1, x + 21, y + 6, x + 21, y + 17, x + 12, y + 23, x + 3, y + 17, x + 3, y + 6)
    drawing.append(drawsvg.Lines(*points, close=True, fill="none", stroke=color, stroke_width=1.8))
    drawing.append(drawsvg.Lines(
        x + 3, y + 6, x + 12, y + 11, x + 21, y + 6,
        x + 12, y + 11, x + 12, y + 23,
        fill="none", stroke=color, stroke_width=1.6,
    ))


def _draw_storage_icon(drawing: drawsvg.Drawing, x: float, y: float, color: str) -> None:
    drawing.append(drawsvg.Ellipse(x + 12, y + 5, 9, 3.5, fill="none", stroke=color, stroke_width=1.8))
    drawing.append(drawsvg.Lines(
        x + 3, y + 5, x + 3, y + 20, x + 21, y + 20, x + 21, y + 5,
        fill="none", stroke=color, stroke_width=1.8,
    ))
    drawing.append(drawsvg.Path(
        f"M{x + 3},{y + 12} C{x + 6},{y + 16} {x + 18},{y + 16} {x + 21},{y + 12}",
        fill="none", stroke=color, stroke_width=1.6,
    ))
    drawing.append(drawsvg.Path(
        f"M{x + 3},{y + 18} C{x + 6},{y + 22} {x + 18},{y + 22} {x + 21},{y + 18}",
        fill="none", stroke=color, stroke_width=1.6,
    ))


def _draw_config_icon(drawing: drawsvg.Drawing, x: float, y: float, color: str) -> None:
    drawing.append(drawsvg.Circle(
        x + 12, y + 12, 9, fill="none", stroke=color, stroke_width=2, stroke_dasharray="4,3",
    ))
    drawing.append(drawsvg.Circle(x + 12, y + 12, 3.5, fill="none", stroke=color, stroke_width=1.8))


def _draw_secret_icon(drawing: drawsvg.Drawing, x: float, y: float, color: str) -> None:
    drawing.append(drawsvg.Rectangle(
        x + 5, y + 11, 14, 11, rx=2, ry=2, fill="none", stroke=color, stroke_width=1.8,
    ))
    drawing.append(drawsvg.Path(
        f"M{x + 8},{y + 11} V{y + 8} "
        f"A4,4 0 0 1 {x + 16},{y + 8} V{y + 11}",
        fill="none", stroke=color, stroke_width=1.8,
    ))


def _draw_icon(drawing: drawsvg.Drawing, card: _Card, accent: str, pale: str) -> None:
    x, y = card.x + 12, card.y + 13
    drawing.append(drawsvg.Rectangle(x, y, 30, 30, rx=7, ry=7, fill=pale, stroke="none"))
    icon_x, icon_y = x + 3, y + 3
    if card.node.node_type == "route":
        _draw_route_icon(drawing, icon_x, icon_y, accent)
    elif card.node.node_type in {"service", "external_service"}:
        _draw_service_icon(drawing, icon_x, icon_y, accent)
    elif card.node.node_type == "workload":
        _draw_workload_icon(drawing, icon_x, icon_y, accent)
    elif card.kind == "Secret":
        _draw_secret_icon(drawing, icon_x, icon_y, accent)
    elif card.kind == "PVC":
        _draw_storage_icon(drawing, icon_x, icon_y, accent)
    else:
        _draw_config_icon(drawing, icon_x, icon_y, accent)


def _max_chars(width: float, font_size: float) -> int:
    return max(1, int(width / (font_size * 0.58)))


def _draw_card(drawing: drawsvg.Drawing, card: _Card, locale: str) -> None:
    fill, stroke, accent, pill_fill, pill_text, dash = _CARD_STYLES[card.style]
    drawing.append(drawsvg.Rectangle(
        card.x, card.y, card.width, card.height, rx=10, ry=10,
        fill=fill, stroke=stroke, stroke_width=1.8, stroke_dasharray=dash,
    ))
    _draw_icon(drawing, card, accent, pill_fill)
    text_x = card.x + 54
    available = card.x + card.width - 12 - text_x
    title = truncate_label(
        f"{card.kind}: {card.name}", _max_chars(available, 13.5),
    )
    _text(drawing, title, 13.5, text_x, card.y + 28, weight="bold")

    if card.annotations:
        annotation = " • ".join(card.annotations)
        _text(
            drawing, truncate_label(annotation, _max_chars(available, 10.5)),
            10.5, text_x, card.y + 43, fill="#64748B",
        )
    pills = _detail_pills(card, locale)
    first_y = card.y + (51 if card.annotations else 43)
    if len(pills) == 1:
        first_y += 8
    for index, pill in enumerate(pills[:2]):
        pill_y = first_y + index * 28
        pill_text_value = truncate_label(pill, _max_chars(available - 12, 11.5))
        pill_width = min(available, max(48, len(pill_text_value) * 6.7 + 12))
        drawing.append(drawsvg.Rectangle(
            text_x - 5, pill_y, pill_width, 20, rx=5, ry=5, fill=pill_fill,
        ))
        _text(
            drawing, pill_text_value, 11.5, text_x + 1, pill_y + 14,
            fill=pill_text, family=FONT_MONO,
        )


def _draw_client(drawing: drawsvg.Drawing, top: float, locale: str) -> None:
    fill, stroke, accent, pill_fill, pill_text, _ = _CARD_STYLES["client"]
    card_y = top
    drawing.append(drawsvg.Rectangle(
        _CLIENT_X, card_y, _CLIENT_WIDTH, 108, rx=10, ry=10,
        fill=fill, stroke=stroke, stroke_width=1.8,
    ))
    _text(
        drawing, translate_report("Cliente externo", locale).upper(),
        12, _CLIENT_X + _CLIENT_WIDTH / 2, card_y + 19,
        fill="#0F172A", weight="bold", anchor="middle",
    )
    drawing.append(drawsvg.Rectangle(
        _CLIENT_X + 48, card_y + 29, 42, 30, rx=3, ry=3,
        fill=pill_fill, stroke=accent, stroke_width=1.7,
    ))
    drawing.append(drawsvg.Lines(
        _CLIENT_X + 51, card_y + 36, _CLIENT_X + 87, card_y + 36,
        _CLIENT_X + 51, card_y + 53, _CLIENT_X + 87, card_y + 53,
        fill="none", stroke=accent, stroke_width=1.2,
    ))
    drawing.append(drawsvg.Circle(
        _CLIENT_X + 107, card_y + 42, 4, fill=accent,
    ))
    drawing.append(drawsvg.Path(
        f"M{_CLIENT_X + 99},{card_y + 55} "
        f"Q{_CLIENT_X + 107},{card_y + 47} {_CLIENT_X + 115},{card_y + 55}",
        fill="none", stroke=accent, stroke_width=1.7,
    ))
    _text(
        drawing, translate_report("Tráfego Web (HTTPS)", locale),
        9.5, _CLIENT_X + _CLIENT_WIDTH / 2, card_y + 89,
        fill=pill_text, anchor="middle",
    )


def _draw_namespace_icon(drawing: drawsvg.Drawing, x: float, y: float) -> None:
    drawing.append(drawsvg.Lines(
        x + 11, y, x + 21, y + 5, x + 21, y + 17, x + 11, y + 22,
        x + 1, y + 17, x + 1, y + 5, close=True,
        fill="#2563EB", stroke="#2563EB", stroke_width=1.5,
    ))
    drawing.append(drawsvg.Lines(
        x + 1, y + 5, x + 11, y + 11, x + 21, y + 5,
        x + 11, y + 11, x + 11, y + 22,
        fill="none", stroke="#FFFFFF", stroke_width=1.3,
    ))


def _draw_namespace(
    drawing: drawsvg.Drawing,
    namespace: str,
    workload_cards: tuple[_Card, ...],
) -> None:
    if not workload_cards:
        return
    bottom = max(card.y + card.height for card in workload_cards) + 20
    drawing.append(drawsvg.Rectangle(
        _NAMESPACE_X, HEADER_HEIGHT, _NAMESPACE_WIDTH, bottom - HEADER_HEIGHT,
        rx=14, ry=14, fill="#F8FAFC", stroke="#94A3B8",
        stroke_width=1.8, stroke_dasharray="7,5",
    ))
    _draw_namespace_icon(drawing, _NAMESPACE_X + 14, HEADER_HEIGHT + 17)
    _text(
        drawing, truncate_label(f"NAMESPACE: {namespace}", 30), 14,
        _NAMESPACE_X + 46, HEADER_HEIGHT + 43, weight="bold",
    )


def _card_anchor_y(card: _Card, rank: int, count: int) -> float:
    return card.y + 20 + (rank + 1) * (card.height - 40) / (count + 1)


def _arrow(drawing: drawsvg.Drawing, x: float, y: float, *, direction: int, color: str) -> None:
    tip_x = x
    base_x = x - direction * 8
    drawing.append(drawsvg.Lines(
        base_x, y - 3.5, tip_x, y, base_x, y + 3.5,
        close=True, fill=color, stroke=color, stroke_width=1,
    ))


def _draw_connector(
    drawing: drawsvg.Drawing,
    points: tuple[Point, ...],
    *,
    color: str,
    stroke_width: float = 1.8,
    dashed: bool = False,
    arrow_direction: int | None = None,
    dot: bool = False,
) -> None:
    coordinates = tuple(value for point in points for value in point)
    drawing.append(drawsvg.Lines(
        *coordinates, fill="none", stroke=color, stroke_width=stroke_width,
        stroke_dasharray="5,4" if dashed else None,
    ))
    x, y = points[-1]
    if arrow_direction is not None:
        _arrow(drawing, x, y, direction=arrow_direction, color=color)
    elif dot:
        drawing.append(drawsvg.Circle(x, y, 4, fill=color, stroke=color))


def _draw_links(
    drawing: drawsvg.Drawing,
    cards: dict[str, _Card],
    links: tuple[DiagramEdge, ...],
    route_ids: tuple[str, ...],
    client_top: float,
) -> None:
    node_ports: dict[tuple[str, str], list[int]] = defaultdict(list)
    lane_edges: dict[int, list[int]] = defaultdict(list)
    selected: list[tuple[DiagramEdge, int]] = []
    workload_calls: list[DiagramEdge] = []
    for index, edge in enumerate(links):
        source, target = cards[edge.source_id], cards[edge.target_id]
        if source.column == target.column == 2 and edge.edge_type == "calls":
            workload_calls.append(edge)
            continue
        if abs(source.column - target.column) != 1:
            continue
        left_column = min(source.column, target.column)
        lane_edges[left_column].append(index)
        node_ports[edge.source_id, "out"].append(index)
        node_ports[edge.target_id, "in"].append(index)
        selected.append((edge, index))

    port_y: dict[tuple[str, str, int], float] = {}
    for (node_id, side), indices in node_ports.items():
        for rank, index in enumerate(indices):
            port_y[node_id, side, index] = _card_anchor_y(cards[node_id], rank, len(indices))
    lane_x: dict[tuple[int, int], float] = {}
    for column, indices in lane_edges.items():
        left, right = _CONTENT_RIGHT[column], _CONTENT_X[column]
        low, high = left + 6, right - 6
        for rank, index in enumerate(indices):
            lane_x[column, index] = low + (rank + 1) * (high - low) / (len(indices) + 1)

    for edge, index in selected:
        source, target = cards[edge.source_id], cards[edge.target_id]
        forward = source.column < target.column
        start_x = source.x + source.width if forward else source.x
        end_x = target.x if forward else target.x + target.width
        y1 = port_y[edge.source_id, "out", index]
        y2 = port_y[edge.target_id, "in", index]
        lane = min(source.column, target.column)
        mid_x = lane_x[lane, index]
        dependency = edge.edge_type in {"references", "mounts"}
        unmatched = target.style == "unmatched"
        color = "#EA580C" if dependency and unmatched else "#64748B"
        _draw_connector(
            drawing, ((start_x, y1), (mid_x, y1), (mid_x, y2), (end_x, y2)),
            color=color, dashed=dependency,
            dot=dependency, arrow_direction=None if dependency else (1 if forward else -1),
        )

    drawn_workload_calls: set[tuple[str, str]] = set()
    for edge in workload_calls:
        key = edge.source_id, edge.target_id
        if key in drawn_workload_calls:
            continue
        drawn_workload_calls.add(key)
        source, target = cards[edge.source_id], cards[edge.target_id]
        if source.y + source.height + CARD_GAP == target.y:
            x = source.x + source.width / 2
            start_y, end_y, direction = source.y + source.height, target.y, 1
            points = ((x, start_y), (x, end_y))
            arrow_x, arrow_y = x, end_y
        elif target.y + target.height + CARD_GAP == source.y:
            x = source.x + source.width / 2
            start_y, end_y, direction = source.y, target.y + target.height, -1
            points = ((x, start_y), (x, end_y))
            arrow_x, arrow_y = x, end_y
        else:
            rail_x = _NAMESPACE_X + 10
            start_y = source.y + source.height / 2
            end_y = target.y + target.height / 2
            points = ((source.x, start_y), (rail_x, start_y), (rail_x, end_y), (target.x, end_y))
            _draw_connector(
                drawing, points, color="#64748B", stroke_width=1.6, arrow_direction=1,
            )
            continue
        drawing.append(drawsvg.Lines(
            *(coordinate for point in points for coordinate in point),
            fill="none", stroke="#64748B", stroke_width=1.6,
        ))
        base_y = arrow_y - direction * 8
        drawing.append(drawsvg.Lines(
            arrow_x - 3.5, base_y, arrow_x, arrow_y, arrow_x + 3.5, base_y,
            close=True, fill="#64748B", stroke="#64748B", stroke_width=1,
        ))

    if route_ids:
        route_cards = sorted((cards[node_id] for node_id in route_ids), key=lambda card: card.y)
        ys = tuple(card.y + card.height / 2 for card in route_cards)
        bus_x = 212
        client_center = client_top + 54
        _draw_connector(
            drawing,
            ((_CLIENT_X + _CLIENT_WIDTH, client_center), (bus_x, client_center), (bus_x, ys[0]), (bus_x, ys[-1])),
            color="#8B5CF6",
        )
        for card, center_y in zip(route_cards, ys, strict=True):
            _draw_connector(
                drawing, ((bus_x, center_y), (card.x, center_y)),
                color="#8B5CF6", arrow_direction=1,
            )


def _draw_legend(drawing: drawsvg.Drawing, height: int, locale: str) -> None:
    y = height - 64
    drawing.append(drawsvg.Rectangle(
        36, y, 1408, 46, rx=8, ry=8,
        fill="#F8FAFC", stroke="#E2E8F0", stroke_width=1.4,
    ))
    _text(
        drawing, translate_report("LEGENDA:", locale), 12, 56, y + 27,
        fill="#0F172A", weight="bold",
    )
    positions = (150, 320, 480, 680, 895)
    for (style, title, subtitle), x in zip(_LEGEND, positions, strict=True):
        fill, stroke, _, _, _, dash = _CARD_STYLES[style]
        drawing.append(drawsvg.Rectangle(
            x, y + 13, 18, 18, rx=4, ry=4, fill=fill, stroke=stroke,
            stroke_width=1.4, stroke_dasharray=dash,
        ))
        _text(
            drawing, translate_report(title, locale), 11.5, x + 25, y + 19,
            fill="#0F172A", weight="bold",
        )
        _text(
            drawing, translate_report(subtitle, locale), 9.5, x + 25, y + 33,
            fill="#64748B",
        )

    traffic_x = 1070
    _draw_connector(
        drawing, ((traffic_x, y + 23), (traffic_x + 27, y + 23)),
        color="#64748B", arrow_direction=1,
    )
    _text(
        drawing, translate_report("Fluxo de Tráfego", locale), 10.5,
        traffic_x + 34, y + 27, fill="#334155",
    )
    dependency_x = 1230
    _draw_connector(
        drawing, ((dependency_x, y + 23), (dependency_x + 27, y + 23)),
        color="#64748B", dashed=True, dot=True,
    )
    _text(
        drawing, translate_report("Dependência / Montagem", locale), 10,
        dependency_x + 34, y + 27, fill="#334155",
    )


def render_architecture_png(dataset: FlowchartDataset, output_path: Path, locale: str) -> None:
    nodes = _visible_nodes(dataset)
    if not nodes:
        raise ValueError("Architecture diagram contains no displayable resources")
    links = tuple(
        edge for edge in dataset.edges
        if edge.source_id in nodes and edge.target_id in nodes
    )
    annotations: dict[str, list[str]] = defaultdict(list)
    for edge in links:
        source, target = nodes[edge.source_id], nodes[edge.target_id]
        if abs(_COLUMN[source.node_type] - _COLUMN[target.node_type]) > 1:
            annotations[edge.source_id].append(f"→ {target.label}")
            annotations[edge.target_id].append(f"← {source.label}")

    ordered_columns = _column_order(nodes, links)
    cards: dict[str, _Card] = {}
    col_heights = [0, 0, 0, 0]
    for column, ids in enumerate(ordered_columns):
        top = _CARD_TOP[column]
        for node_id in ids:
            node = nodes[node_id]
            card = _Card(
                node=node, column=column, x=_COLUMN_X[column], y=top,
                width=_COLUMN_WIDTH[column],
                annotations=tuple(annotations[node_id]),
            )
            cards[node_id] = card
            top += card.height + CARD_GAP
        col_heights[column] = max(0, top - _CARD_TOP[column] - CARD_GAP)

    content_height = max(
        col_heights[0], col_heights[1], col_heights[2] + 76, col_heights[3],
    )
    height = max(MIN_HEIGHT, HEADER_HEIGHT + content_height + LEGEND_ZONE_HEIGHT)
    drawing = drawsvg.Drawing(WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, height, fill=WHITE))

    title = translate_report("Arquitetura declarada do namespace", locale).upper()
    namespace, node_name = _namespace_labels(dataset)
    subtitle = translate_report(
        "Fluxo de Tráfego de Entrada, Serviços e Dependências de Recursos", locale,
    )
    if node_name:
        subtitle += f" • {translate_report('Nó', locale)}: {node_name}"
    subtitle = truncate_label(subtitle, _max_chars(WIDTH - 80, 14))
    _text(drawing, title, 24, WIDTH / 2, 46, weight="bold", anchor="middle")
    _text(
        drawing, subtitle, 14, WIDTH / 2, 74,
        fill="#64748B", anchor="middle",
    )

    workload_cards = tuple(card for card in cards.values() if card.node.node_type == "workload")
    _draw_namespace(drawing, namespace, workload_cards)
    route_ids = tuple(
        node_id for node_id, card in cards.items() if card.node.node_type == "route"
    )
    if route_ids:
        route_cards = tuple(cards[node_id] for node_id in route_ids)
        route_center = (
            min(card.y for card in route_cards) + max(card.y + card.height for card in route_cards)
        ) / 2
        _draw_client(drawing, route_center - 54, locale)

    for card in cards.values():
        _draw_card(drawing, card, locale)
    if route_ids:
        _draw_links(drawing, cards, links, route_ids, route_center - 54)
    else:
        _draw_links(drawing, cards, links, route_ids, 0)
    _draw_legend(drawing, height, locale)
    save_drawing(drawing, output_path, raster_width=RASTER_WIDTH)
