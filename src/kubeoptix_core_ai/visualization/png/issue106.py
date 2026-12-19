"""Editorial report charts rendered with a fixed 1400px canvas."""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any

import drawsvg

from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.png._drawsvg import (
    OUTER_PADDING,
    centered_text_y,
    ellipsize,
    save_drawing,
    wrap_text_lines,
)

if TYPE_CHECKING:
    from kubeoptix_core_ai.models.workload import Workload
    from kubeoptix_core_ai.report.pipeline import AssessmentBundle

WIDTH = 1400
_THEME = KUBEOPTIX_THEME
_SEVERITY_COLORS = {
    Severity.CRITICAL: "#DC2626",
    Severity.HIGH: "#EA580C",
    Severity.MEDIUM: "#F59E0B",
    Severity.LOW: "#2563EB",
    Severity.INFO: "#94A3B8",
}


def _canvas(title: str, height: int, locale: str, subtitle: str | None = None) -> drawsvg.Drawing:
    drawing = drawsvg.Drawing(WIDTH, max(height, 260), origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, max(height, 260), fill="#FFFFFF"))
    drawing.append(drawsvg.Text(
        ellipsize(translate_report(title, locale), 74), 30, OUTER_PADDING, 38,
        fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
    ))
    if subtitle:
        drawing.append(drawsvg.Text(
            wrap_text_lines(translate_report(subtitle, locale), 118, max_lines=2),
            15, OUTER_PADDING, 66, fill=_THEME["text_secondary"],
            font_family="DejaVu Sans", line_offset=1.35,
        ))
    return drawing


def _footer(drawing: drawsvg.Drawing, text: str, locale: str) -> None:
    drawing.append(drawsvg.Text(
        ellipsize(translate_report(text, locale), 120), 14, OUTER_PADDING,
        float(drawing.height) - 24, fill=_THEME["text_muted"], font_family="DejaVu Sans",
    ))


def _bundle_findings(bundle: AssessmentBundle | None) -> tuple[Any, ...]:
    return tuple(bundle.analysis.findings) if bundle is not None else ()


def _bundle_workloads(bundle: AssessmentBundle | None) -> tuple[Workload, ...]:
    return tuple(bundle.context.workloads) if bundle is not None else ()


def render_findings_pareto_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    findings = _bundle_findings(bundle)
    categories = sorted({finding.category for finding in findings})
    if not categories:
        categories = ["NETPOL", "PROBE", "SECRET", "RBAC", "SCC", "CERT"]
    counts = {
        category: Counter(f.severity for f in findings if f.category == category)
        for category in categories
    }
    totals = [sum(counts[category].values()) for category in categories]
    max_total = max(totals, default=1) or 1
    row_h = 44
    height = 130 + len(categories) * row_h + 72
    drawing = _canvas("Distribuição de findings por categoria e severidade", height, locale)
    legend_x, legend_y = 900, 78
    for index, severity in enumerate(Severity):
        x = legend_x + index * 86
        drawing.append(drawsvg.Rectangle(x, legend_y - 13, 14, 14, rx=3, fill=_SEVERITY_COLORS[severity]))
        drawing.append(drawsvg.Text(
            severity.value.title(), 12, x + 20, legend_y,
            fill=_THEME["text_secondary"], font_family="DejaVu Sans",
        ))
    bar_x, bar_max_w = 212, 1080
    for index, category in enumerate(categories):
        y = 115 + index * row_h
        total = totals[index]
        total_width = bar_max_w * total / max_total
        drawing.append(drawsvg.Text(
            ellipsize(category, 18), 13, 196, y + 14 + 4.55,
            fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
            font_weight="bold", text_anchor="end",
        ))
        drawing.append(drawsvg.Rectangle(bar_x, y, bar_max_w, 28, rx=14, fill=_THEME["track_bg"]))
        current_x = bar_x
        for severity in Severity:
            count = counts[category][severity]
            if not count:
                continue
            segment_w = total_width * count / total if total else 0
            drawing.append(drawsvg.Rectangle(
                current_x, y, segment_w, 28, rx=4, fill=_SEVERITY_COLORS[severity],
            ))
            if segment_w >= 34:
                drawing.append(drawsvg.Text(
                    str(count), 12, current_x + segment_w / 2,
                    centered_text_y(y, 28, 12), fill="#FFFFFF",
                    font_family="DejaVu Sans", font_weight="bold", text_anchor="middle",
                ))
            current_x += segment_w
        drawing.append(drawsvg.Text(
            str(total), 13, bar_x + total_width + 12,
            centered_text_y(y, 28, 13), fill=_THEME["text_primary"],
            font_family="DejaVu Sans", font_weight="bold", text_anchor="start",
        ))
    _footer(drawing, "Dados registrados no assessment", locale)
    save_drawing(drawing, output_path)


def _workload_status(workload: Workload, findings: tuple[Any, ...], category: str) -> str:
    matching = [
        finding for finding in findings
        if finding.workload == workload.name and finding.category == category
    ]
    if not matching:
        return "🟢"
    if any(f.severity in (Severity.CRITICAL, Severity.HIGH) for f in matching):
        return "🔴"
    return "🟠"


def render_workload_scorecard_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    workloads = _bundle_workloads(bundle)
    names = [workload.name for workload in workloads] if workloads else ["Sem workloads"]
    height = 130 + len(names) * 46 + 56
    drawing = _canvas("Matriz de maturidade dos workloads", height, locale)
    findings = _bundle_findings(bundle)
    columns = ("Réplicas", "Sizing", "Probes", "PDB/HPA", "NetPolicy", "Segurança", "Deps")
    categories = ("REPLICA", "CPU", "PROBE", "REPLICA", "NETPOL", "SCC", "DEP")
    start_x = 330
    width = 148
    for index, label in enumerate(columns):
        drawing.append(drawsvg.Text(
            ellipsize(translate_report(label, locale), 18), 13,
            start_x + width * index + width / 2, 112,
            fill=_THEME["text_muted"], font_family="DejaVu Sans", text_anchor="middle",
        ))
    for row, name in enumerate(names):
        y = 130 + row * 46
        drawing.append(drawsvg.Text(
            ellipsize(name, 30), 13, 32, centered_text_y(y, 32, 13),
            fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
        ))
        for column, category in enumerate(categories):
            x = start_x + width * column + 8
            drawing.append(drawsvg.Rectangle(
                x, y, 132, 28, rx=14, fill="#FFFFFF", stroke=_THEME["border"], stroke_width=1.5,
            ))
            value = "🟠"
            if workloads:
                value = _workload_status(workloads[row], findings, category)
            drawing.append(drawsvg.Text(
                value, 14, x + 66, centered_text_y(y, 28, 14),
                fill=_THEME["text_primary"], font_family="DejaVu Sans",
                text_anchor="middle",
            ))
    drawing.append(drawsvg.Text(
        "🟢 sem finding relacionado  ·  🟠 atenção  ·  🔴 alto/crítico",
        13, OUTER_PADDING, height - 38, fill=_THEME["text_muted"], font_family="DejaVu Sans",
    ))
    save_drawing(drawing, output_path)


def _workload_resources(workload: Workload) -> dict[str, tuple[float | None, float | None]]:
    values: dict[str, tuple[float | None, float | None]] = {}
    for resource in ("cpu", "memory"):
        request = sum(
            float(getattr(container, f"{resource}_request").normalized_value)
            for container in workload.containers
            if getattr(container, f"{resource}_request") is not None
        )
        limit = sum(
            float(getattr(container, f"{resource}_limit").normalized_value)
            for container in workload.containers
            if getattr(container, f"{resource}_limit") is not None
        )
        values[resource] = (
            request if any(getattr(c, f"{resource}_request") is not None for c in workload.containers) else None,
            limit if any(getattr(c, f"{resource}_limit") is not None for c in workload.containers) else None,
        )
    return values


def has_declared_workload_resources(bundle: AssessmentBundle | None) -> bool:
    return any(
        any(
            quantity is not None
            for container in workload.containers
            for quantity in (
                container.cpu_request, container.cpu_limit,
                container.memory_request, container.memory_limit,
            )
        )
        for workload in _bundle_workloads(bundle)
    )


def _resource_label(value: float | None, resource: str) -> str:
    if value is None:
        return "—"
    if resource == "cpu":
        return f"{value:g}m"
    gib = value / 1024**3
    if gib >= 1:
        return f"{gib:.1f}Gi"
    return f"{value / 1024**2:.0f}Mi"


def _resource_panel(
    drawing: drawsvg.Drawing,
    *,
    x: int,
    y: int,
    width: int,
    request: float | None,
    limit: float | None,
    resource: str,
) -> None:
    track_y, track_h = y, 24
    drawing.append(drawsvg.Rectangle(x, track_y, width, track_h, rx=12, fill=_THEME["track_bg"]))
    if request is None and limit is None:
        pill_w = 110
        drawing.append(drawsvg.Rectangle(
            x + (width - pill_w) / 2, track_y, pill_w, track_h, rx=12,
            fill="#FFF7ED", stroke="#EA580C", stroke_width=1.2,
        ))
        drawing.append(drawsvg.Text(
            "Sem Req/Lim", 11, x + width / 2, centered_text_y(track_y, track_h, 11),
            fill="#9A3412", font_family="DejaVu Sans", text_anchor="middle",
        ))
        return
    maximum = max(request or 0, limit or 0, 1)
    if limit is not None:
        drawing.append(drawsvg.Rectangle(
            x, track_y, width * limit / maximum, track_h, rx=12, fill="#FED7AA",
        ))
    if request is not None:
        drawing.append(drawsvg.Rectangle(
            x, track_y, width * request / maximum, track_h, rx=12,
            fill=_THEME["cpu_fill"] if resource == "cpu" else _THEME["mem_fill"],
        ))
    ratio = limit / request if request and limit is not None else None
    ratio_text = f"{ratio:.1f}×" if ratio is not None else "—"
    drawing.append(drawsvg.Text(
        f"{_resource_label(request, resource)} / {_resource_label(limit, resource)} ({ratio_text})",
        12, x + width + 16, centered_text_y(track_y, track_h, 12),
        fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
    ))


def render_workload_sizing_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    workloads = _bundle_workloads(bundle)
    rows = [(workload.name, _workload_resources(workload)) for workload in workloads]
    if not rows:
        rows = [("Sem workloads", {"cpu": (None, None), "memory": (None, None)})]
    height = 150 + len(rows) * 58 + 55
    drawing = _canvas("Sizing por workload", height, locale)
    drawing.append(drawsvg.Text("Workload", 14, 32, 122, fill=_THEME["text_muted"], font_family="DejaVu Sans"))
    drawing.append(drawsvg.Text("CPU", 16, 295, 122, fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold"))
    drawing.append(drawsvg.Text("Memória", 16, 835, 122, fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold"))
    for index, (name, resources) in enumerate(rows):
        y = 145 + index * 58
        drawing.append(drawsvg.Text(
            ellipsize(name, 26), 13, 32, centered_text_y(y, 24, 13),
            fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
        ))
        _resource_panel(drawing, x=295, y=y, width=410, request=resources["cpu"][0], limit=resources["cpu"][1], resource="cpu")
        _resource_panel(drawing, x=835, y=y, width=410, request=resources["memory"][0], limit=resources["memory"][1], resource="memory")
    _footer(drawing, "Request → Limit", locale)
    save_drawing(drawing, output_path)


def _quota_number(raw: str) -> float | None:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([A-Za-z]*)", raw.strip())
    if match is None:
        return None
    factors = {
        "": Decimal(1),
        "m": Decimal("0.001"),
        "k": Decimal(1_000),
        "M": Decimal(1_000_000),
        "G": Decimal(1_000_000_000),
        "T": Decimal(1_000_000_000_000),
        "P": Decimal(1_000_000_000_000_000),
        "E": Decimal(1_000_000_000_000_000_000),
        "Ki": Decimal(1024),
        "Mi": Decimal(1024**2),
        "Gi": Decimal(1024**3),
        "Ti": Decimal(1024**4),
        "Pi": Decimal(1024**5),
        "Ei": Decimal(1024**6),
    }
    suffix = match.group(2)
    if suffix not in factors:
        return None
    try:
        return float(Decimal(match.group(1)) * factors[suffix])
    except InvalidOperation:
        return None


def render_quota_saturation_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    rows: list[tuple[str, float, str]] = []
    for quota in bundle.context.resource_quotas if bundle is not None else ():
        for resource, hard_raw in quota.hard.items():
            hard = _quota_number(hard_raw)
            used = _quota_number(quota.used.get(resource, "0"))
            if hard is None or used is None:
                continue
            pct = 0.0 if hard == 0 else min(100, used / hard * 100)
            rows.append((resource, pct, f"{quota.used.get(resource, '0')} / {hard_raw} ({pct:.0f}%)"))
    if not rows:
        rows = [("secrets", 0, "0 / 0 (0%)"), ("pods", 0, "0 / 0 (0%)"), ("pvcs", 0, "0 / 0 (0%)")]
    height = 130 + len(rows) * 46 + 62
    drawing = _canvas("Saturação da ResourceQuota", height, locale)
    for index, (resource, value, display) in enumerate(rows):
        y = 116 + index * 46
        drawing.append(drawsvg.Text(
            ellipsize(resource, 26), 13, 32, centered_text_y(y, 28, 13),
            fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
        ))
        drawing.append(drawsvg.Rectangle(295, y, 885, 28, rx=14, fill=_THEME["track_bg"]))
        color = "#DC2626" if value >= 85 else "#F59E0B" if value >= 60 else "#16A34A"
        drawing.append(drawsvg.Rectangle(295, y, 885 * value / 100, 28, rx=14, fill=color))
        drawing.append(drawsvg.Text(
            ellipsize(display, 30), 12, 1196, centered_text_y(y, 28, 12),
            fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
        ))
    _footer(drawing, "Uso / limite", locale)
    save_drawing(drawing, output_path)


def _three_column_chart(
    title: str,
    columns: tuple[tuple[str, list[str]], tuple[str, list[str]], tuple[str, list[str]]],
    output_path: Path,
    *,
    locale: str,
    arrow_color: str,
    footer: str,
) -> None:
    positions = ((40, 380), (480, 380), (930, 430))
    card_lines = [
        [line for item in items for line in wrap_text_lines(item, 44, max_lines=2)]
        or ["Nenhum sinal registrado."]
        for _, items in columns
    ]
    card_heights = [66 + 24 * len(lines) for lines in card_lines]
    height = max(card_heights) + 190
    drawing = _canvas(title, height, locale)
    for index, ((heading, _), (x, width), lines) in enumerate(zip(columns, positions, card_lines, strict=True)):
        y = 108
        card_h = card_heights[index]
        drawing.append(drawsvg.Rectangle(
            x, y, width, card_h, rx=18, fill=_THEME["surface"],
            stroke=_THEME["border"], stroke_width=2,
        ))
        drawing.append(drawsvg.Text(
            ellipsize(translate_report(heading, locale), 38), 17, x + 18, y + 30,
            fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
        ))
        for line_index, line in enumerate(lines[:10]):
            drawing.append(drawsvg.Text(
                line, 13, x + 18, y + 60 + line_index * 24,
                fill=_THEME["text_secondary"], font_family="DejaVu Sans Mono",
            ))
    arrow_y = 108 + max(card_heights) / 2
    for x1, x2 in ((410, 480), (860, 930)):
        drawing.append(drawsvg.Line(x1, arrow_y, x2, arrow_y, stroke=arrow_color, stroke_width=4))
        drawing.append(drawsvg.Lines(x2 - 9, arrow_y - 6, x2, arrow_y, x2 - 9, arrow_y + 6, close=True, fill=arrow_color))
    _footer(drawing, footer, locale)
    save_drawing(drawing, output_path)


def render_network_exposure_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    ctx = bundle.context if bundle is not None else None
    external = [
        f"{route.name}: {route.host or 'host não informado'} ({route.tls_termination or 'sem TLS'})"
        for route in ctx.routes
    ] if ctx else []
    policies = [
        f"NetworkPolicies: {len(ctx.network_policies)}",
        f"ServiceAccounts: {len(ctx.service_accounts)}",
        f"SCCs: {len(ctx.security_context_constraints)}",
    ] if ctx else []
    workloads = [f"• {workload.kind}/{workload.name}" for workload in ctx.workloads[:10]] if ctx else []
    if ctx and len(ctx.workloads) > 10:
        workloads.append(f"+{len(ctx.workloads) - 10} outros")
    _three_column_chart(
        "Superfície de exposição e isolamento de rede",
        (
            ("Exposição externa", external),
            ("Políticas & TLS", policies),
            ("Pods / Workloads", workloads),
        ),
        output_path, locale=locale, arrow_color=_THEME["route_fill"], footer="Rede, rotas e políticas",
    )


def warning_reason_counts(bundle: AssessmentBundle | None) -> Counter[str]:
    counts: Counter[str] = Counter()
    if bundle is None:
        return counts
    for event in bundle.context.events:
        if (event.event_type or "").lower() == "warning" and event.reason:
            counts[event.reason] += event.count or 1
    return counts


def render_event_chain_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    reasons = warning_reason_counts(bundle)
    causes = []
    events = []
    impacts = []
    for reason, count in reasons.most_common(6):
        matching = [
            event for event in bundle.context.events
            if (event.event_type or "").lower() == "warning" and event.reason == reason
        ] if bundle is not None else []
        involved = sorted({f"{event.involved_kind}/{event.involved_name}" for event in matching if event.involved_kind and event.involved_name})
        causes.append("Eventos " + reason.lower())
        events.append(f"{reason}: {count}")
        impacts.append(", ".join(involved) if involved else "Impacto operacional a validar")
    if not events:
        events = ["Nenhum Warning agregado"]
    _three_column_chart(
        "Cadeia causal de eventos",
        (("Causa Detectada", causes), ("Evento Warning + Count", events), ("Impacto Operacional / Workload", impacts)),
        output_path, locale=locale, arrow_color=_THEME["high"], footer="Eventos agregados por domínio",
    )


def _ml_clusters(findings: tuple[Any, ...]) -> list[tuple[str, list[str]]]:
    for finding in findings:
        if finding.category != "MLCLUST":
            continue
        for evidence in finding.evidence:
            if evidence.description != "Composição dos grupos" or not evidence.value:
                continue
            return [
                (f"Grupo {index + 1}", [name.strip() for name in group.split(",") if name.strip()])
                for index, group in enumerate(evidence.value.strip("[]").split("]; ["))
            ]
    return [("Clusters", [finding.workload for finding in findings if finding.category == "MLSIM" and finding.workload])]


def render_ml_insights_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    findings = _bundle_findings(bundle)
    clusters = [(label, [name for name in names if name]) for label, names in _ml_clusters(findings)]
    clusters = [(label, names) for label, names in clusters if names]
    has_fleet = any(finding.category == "MLFLEET" for finding in findings)
    card_h = 80 + max((len(names) for _, names in clusters), default=1) * 23
    height = 120 + card_h + (145 if has_fleet else 50)
    drawing = _canvas(
        "Insights estatísticos e ML", height, locale,
        "Grupos K-Means e sinais estatísticos; hipóteses para investigação, não defeitos confirmados.",
    )
    drawing.append(drawsvg.Text(
        "🔵 K-Means  ·  🟠 Isolation Forest", 13, WIDTH - OUTER_PADDING, 36,
        fill=_THEME["text_secondary"], font_family="DejaVu Sans", text_anchor="end",
    ))
    card_gap = 18
    card_w = min(420, (WIDTH - OUTER_PADDING * 2 - card_gap * max(len(clusters) - 1, 0)) / max(len(clusters), 1))
    for index, (label, names) in enumerate(clusters):
        x = OUTER_PADDING + index * (card_w + card_gap)
        drawing.append(drawsvg.Rectangle(
            x, 118, card_w, card_h, rx=18, fill=_THEME["surface"],
            stroke=_THEME["border"], stroke_width=2,
        ))
        drawing.append(drawsvg.Text(
            ellipsize(label, 32), 16, x + 16, 148,
            fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
        ))
        for line_index, name in enumerate(names):
            drawing.append(drawsvg.Text(
                f"• {ellipsize(name, 28)}", 13, x + 16, 176 + line_index * 23,
                fill=_THEME["text_secondary"], font_family="DejaVu Sans Mono",
            ))
        anomalies = [f for f in findings if f.workload in names and f.category == "MLANOM"]
        if anomalies:
            drawing.append(drawsvg.Rectangle(
                x + card_w - 118, 132, 102, 26, rx=13, fill="#FFF7ED", stroke="#EA580C",
            ))
            score = next(
                (item.value.split(",")[0] for item in anomalies[0].evidence if item.value),
                "anomalia",
            )
            drawing.append(drawsvg.Text(
                ellipsize(score or "anomalia", 14), 10, x + card_w - 67,
                centered_text_y(132, 26, 10), fill="#9A3412",
                font_family="DejaVu Sans Mono", text_anchor="middle",
            ))
    if has_fleet:
        line_y = height - 92
        drawing.append(drawsvg.Line(90, line_y, 1310, line_y, stroke=_THEME["track_bg"], stroke_width=14))
        for label, marker in (("P10", 210), ("P50", 700), ("P90", 1190)):
            drawing.append(drawsvg.Lines(
                marker - 7, line_y - 12, marker + 7, line_y - 12, marker, line_y,
                close=True, fill=_THEME["cpu_fill"],
            ))
            drawing.append(drawsvg.Text(
                label, 13, marker, line_y - 24, fill=_THEME["text_primary"],
                font_family="DejaVu Sans Mono", font_weight="bold", text_anchor="middle",
            ))
    _footer(drawing, "Análise estatística local", locale)
    save_drawing(drawing, output_path)
