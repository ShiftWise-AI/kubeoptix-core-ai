"""Editorial report charts rendered with a fixed 1400px canvas."""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any

import drawsvg

from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.report.i18n import translate_report, validate_locale
from kubeoptix_core_ai.report.i18n_report_messages import REPORT_MESSAGES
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


def _t(text: str, locale: str) -> str:
    """Exact catalog lookup first, so substring patterns cannot split a phrase."""
    locale = validate_locale(locale)
    if locale != "pt-BR" and text in REPORT_MESSAGES:
        return REPORT_MESSAGES[text][("en-US", "es-ES", "it-IT").index(locale)]
    return translate_report(text, locale)


def _canvas(title: str, height: int, locale: str, subtitle: str | None = None) -> drawsvg.Drawing:
    drawing = drawsvg.Drawing(WIDTH, max(height, 260), origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, max(height, 260), fill="#FFFFFF"))
    drawing.append(drawsvg.Text(
        ellipsize(_t(title, locale), 74), 30, OUTER_PADDING, 38,
        fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
    ))
    if subtitle:
        drawing.append(drawsvg.Text(
            wrap_text_lines(_t(subtitle, locale), 118, max_lines=2),
            15, OUTER_PADDING, 66, fill=_THEME["text_secondary"],
            font_family="DejaVu Sans", line_offset=1.35,
        ))
    return drawing


def _footer(drawing: drawsvg.Drawing, text: str, locale: str) -> None:
    drawing.append(drawsvg.Text(
        ellipsize(_t(text, locale), 120), 14, OUTER_PADDING,
        float(drawing.height) - 24, fill=_THEME["text_muted"], font_family="DejaVu Sans",
    ))


def _bundle_findings(bundle: AssessmentBundle | None) -> tuple[Any, ...]:
    return tuple(bundle.analysis.findings) if bundle is not None else ()


def _bundle_workloads(bundle: AssessmentBundle | None) -> tuple[Workload, ...]:
    return tuple(bundle.context.workloads) if bundle is not None else ()


_SEVERITY_WEIGHTS = {
    Severity.CRITICAL: 8,
    Severity.HIGH: 4,
    Severity.MEDIUM: 2,
    Severity.LOW: 1,
    Severity.INFO: 0.5,
}
PARETO_MAX_BARS = 10
PARETO_MAX_HEIGHT = 560


def pareto_rows(findings: tuple[Any, ...], locale: str) -> list[tuple[str, Counter[Severity]]]:
    """Top categories by severity weight; the tail is merged into one bar."""
    counts: dict[str, Counter[Severity]] = {}
    for finding in findings:
        counts.setdefault(finding.category, Counter())[finding.severity] += 1

    def weight(item: tuple[str, Counter[Severity]]) -> tuple[float, int, str]:
        category, severities = item
        score = sum(_SEVERITY_WEIGHTS[severity] * count for severity, count in severities.items())
        return (-score, -sum(severities.values()), category)

    ranked = sorted(counts.items(), key=weight)
    if len(ranked) <= PARETO_MAX_BARS:
        return ranked
    head, tail = ranked[: PARETO_MAX_BARS - 1], ranked[PARETO_MAX_BARS - 1:]
    merged: Counter[Severity] = Counter()
    for _, severities in tail:
        merged.update(severities)
    label = _t("Outras ({count})", locale).format(count=len(tail))
    return [*head, (label, merged)]


def render_findings_pareto_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    rows = pareto_rows(_bundle_findings(bundle), locale)
    if not rows:
        rows = [(category, Counter()) for category in ("NETPOL", "PROBE", "SECRET", "RBAC", "SCC", "CERT")]
    totals = [sum(counts.values()) for _, counts in rows]
    max_total = max(totals, default=1) or 1
    top, row_h, bar_h = 104, 38, 26
    height = top + len(rows) * row_h + 56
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
    for index, (category, counts) in enumerate(rows):
        y = top + index * row_h
        total = totals[index]
        total_width = bar_max_w * total / max_total
        drawing.append(drawsvg.Text(
            ellipsize(category, 18), 13, 196, centered_text_y(y, bar_h, 13),
            fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
            font_weight="bold", text_anchor="end",
        ))
        drawing.append(drawsvg.Rectangle(bar_x, y, bar_max_w, bar_h, rx=13, fill=_THEME["track_bg"]))
        current_x = bar_x
        for severity in Severity:
            count = counts[severity]
            if not count:
                continue
            segment_w = total_width * count / total if total else 0
            drawing.append(drawsvg.Rectangle(
                current_x, y, segment_w, bar_h, rx=4, fill=_SEVERITY_COLORS[severity],
            ))
            if segment_w >= 34:
                drawing.append(drawsvg.Text(
                    str(count), 12, current_x + segment_w / 2,
                    centered_text_y(y, bar_h, 12), fill="#FFFFFF",
                    font_family="DejaVu Sans", font_weight="bold", text_anchor="middle",
                ))
            current_x += segment_w
        drawing.append(drawsvg.Text(
            str(total), 13, min(bar_x + total_width + 12, WIDTH - OUTER_PADDING - 30),
            centered_text_y(y, bar_h, 13), fill=_THEME["text_primary"],
            font_family="DejaVu Sans", font_weight="bold", text_anchor="start",
        ))
    _footer(drawing, "Dados registrados no assessment", locale)
    save_drawing(drawing, output_path)


def _workload_status(
    workload: Workload,
    findings: tuple[Any, ...],
    category: str,
    locale: str,
) -> str:
    matching = [
        finding for finding in findings
        if finding.workload == workload.name and finding.category == category
    ]
    if not matching:
        if category == "REPLICA" and workload.is_job_completed:
            return f"🟢 {_t('Concluído', locale)}"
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
            ellipsize(_t(label, locale), 18), 13,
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
                value = _workload_status(workloads[row], findings, category, locale)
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
            ellipsize(_t(heading, locale), 38), 17, x + 18, y + 30,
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


_EVENT_CAUSES = {
    "oom": "Memória esgotada (OOM)",
    "hpa:metrics-api": "Resource Metrics API indisponível para o HPA",
    "hpa:missing-request": "HPA sem request declarado no container",
    "hpa": "Falha de métrica do HPA",
    "volume": "Falha de anexação ou montagem de volume",
    "probe": "Falha de probe de saúde",
    "scheduling": "Falha de agendamento do pod",
    "restart": "Reinício em loop do container (BackOff)",
    "image": "Falha ao obter a imagem do container",
}
_RESTART_REASONS = {"BackOff", "CrashLoopBackOff"}
_IMAGE_REASONS = {"ErrImagePull", "ImagePullBackOff", "InspectFailed", "ErrImageNeverPull"}
_MONO_CHAR_W = 0.61  # DejaVu Sans Mono advance width per font-size unit.


def _event_cause(event: Any) -> str:
    from kubeoptix_core_ai.analysis.events import _hpa_failure_cause, _signal_for_event

    signal = _signal_for_event(event)
    if signal == "hpa":
        cause = _hpa_failure_cause(event)
        return _EVENT_CAUSES.get(f"hpa:{cause}", _EVENT_CAUSES["hpa"])
    if signal in _EVENT_CAUSES:
        return _EVENT_CAUSES[signal]
    message_lower = (event.message or "").lower()
    if event.reason in _IMAGE_REASONS or "pulling image" in message_lower:
        return _EVENT_CAUSES["image"]
    if event.reason in _RESTART_REASONS or "back-off restarting" in message_lower:
        return _EVENT_CAUSES["restart"]
    message = re.split(r"(?<=[.;])\s", (event.message or "").strip(), maxsplit=1)[0]
    message = re.sub(r"\d+", "N", message).rstrip(".;")
    return ellipsize(message, 90) if message else f"Warning {event.reason}"


def _event_impact(bundle: AssessmentBundle, event: Any) -> str | None:
    if not event.involved_name:
        return None
    resolver = getattr(bundle.context, "event_workload_name", None)
    name = resolver(event) if resolver is not None else None
    if name is not None:
        kind = next((w.kind for w in bundle.context.workloads if w.name == name), None)
        if kind:
            return f"{kind}/{name}"
    return f"{event.involved_kind or '?'}/{event.involved_name}"


def event_chain_rows(
    bundle: AssessmentBundle | None, *, limit: int = 6,
) -> list[tuple[str, str, int, list[str]]]:
    """Warning events grouped by ``(reason, summarized cause)``."""
    if bundle is None:
        return []
    groups: dict[tuple[str, str], tuple[int, set[str]]] = {}
    for event in bundle.context.events:
        if (event.event_type or "").lower() != "warning" or not event.reason:
            continue
        key = (event.reason, _event_cause(event))
        count, impacts = groups.get(key, (0, set()))
        impact = _event_impact(bundle, event)
        groups[key] = (count + (event.count or 1), impacts | ({impact} if impact else set()))
    ranked = sorted(groups.items(), key=lambda item: (-item[1][0], item[0]))
    return [(reason, cause, count, sorted(impacts)) for (reason, cause), (count, impacts) in ranked[:limit]]


def render_event_chain_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    rows = event_chain_rows(bundle)
    headings = ("Causa Detectada", "Evento Warning + Count", "Impacto Operacional / Workload")
    gap, arrow_w = 16, 44
    col_w = (WIDTH - OUTER_PADDING * 2 - 2 * arrow_w) / 3
    xs = [OUTER_PADDING + index * (col_w + arrow_w) for index in range(3)]
    font, line_h, pad = 13, 19, 14
    max_chars = int((col_w - pad * 2) / (font * _MONO_CHAR_W))

    table: list[list[list[str]]] = []
    for reason, cause, count, impacts in rows or [("", "", 0, [])]:
        if not reason:
            cells = [[_t("Nenhum Warning agregado", locale)], [], []]
        else:
            cells = [
                [_t(cause, locale)],
                [f"{reason}: {count}"],
                impacts or [_t("Impacto operacional a validar", locale)],
            ]
        table.append([
            [line for item in cell for line in wrap_text_lines(item, max_chars, max_lines=3)]
            for cell in cells
        ])
    row_heights = [max(max(len(cell), 1) for cell in row) * line_h + pad * 2 - 6 for row in table]
    header_top, header_h = 90, 40
    body_top = header_top + header_h + gap
    height = int(body_top + sum(row_heights) + gap * (len(row_heights) - 1) + 60)
    drawing = _canvas("Cadeia causal de eventos", height, locale)
    for x, heading in zip(xs, headings, strict=True):
        drawing.append(drawsvg.Rectangle(x, header_top, col_w, header_h, rx=10, fill=_THEME["surface"], stroke=_THEME["border"], stroke_width=1.5))
        drawing.append(drawsvg.Text(
            ellipsize(_t(heading, locale), int((col_w - pad * 2) / (16 * 0.6))), 16, x + pad,
            centered_text_y(header_top, header_h, 16), fill=_THEME["text_primary"],
            font_family="DejaVu Sans", font_weight="bold",
        ))
    y = body_top
    for row, row_h in zip(table, row_heights, strict=True):
        for column, (x, lines) in enumerate(zip(xs, row, strict=True)):
            drawing.append(drawsvg.Rectangle(x, y, col_w, row_h, rx=10, fill="#FFFFFF", stroke=_THEME["border"], stroke_width=1.2))
            for index, line in enumerate(lines):
                drawing.append(drawsvg.Text(
                    line, font, x + pad, y + pad + font + index * line_h - 4,
                    fill=_THEME["text_primary"] if column == 1 else _THEME["text_secondary"],
                    font_family="DejaVu Sans Mono", font_weight="bold" if column == 1 else "normal",
                ))
        if any(row[1]):
            arrow_y = y + row_h / 2
            for x in (xs[0] + col_w, xs[1] + col_w):
                x1, x2 = x + 8, x + arrow_w - 8
                drawing.append(drawsvg.Line(x1, arrow_y, x2 - 6, arrow_y, stroke=_THEME["high"], stroke_width=3))
                drawing.append(drawsvg.Lines(x2 - 9, arrow_y - 6, x2, arrow_y, x2 - 9, arrow_y + 6, close=True, fill=_THEME["high"]))
        y += row_h + gap
    _footer(drawing, "Eventos agregados por (Reason, causa resumida)", locale)
    save_drawing(drawing, output_path)


def _ml_clusters(findings: tuple[Any, ...]) -> list[list[str]]:
    groups: list[list[str]] = []
    for finding in findings:
        if finding.category != "MLCLUST":
            continue
        for evidence in finding.evidence:
            if evidence.description != "Composição dos grupos" or not evidence.value:
                continue
            for group in evidence.value.strip("[]").split("]; ["):
                names = [name.strip() for name in group.split(",") if name.strip()]
                if names:
                    groups.append(names)
    return groups


def _fleet_marker(findings: tuple[Any, ...]) -> tuple[str, str, dict[str, float], dict[str, str]] | None:
    pattern = re.compile(r"(valor|P10|P50|P90)=(-?\d+(?:\.\d+)?)([A-Za-z]*)")
    for finding in findings:
        if finding.category != "MLFLEET":
            continue
        for evidence in finding.evidence:
            if not evidence.description.startswith("Feature:") or not evidence.value:
                continue
            matches = {key: (float(number), f"{number}{unit}") for key, number, unit in pattern.findall(evidence.value)}
            if len(matches) == 4:
                feature = evidence.description.split(":", 1)[1].strip()
                return (
                    finding.workload or "", feature,
                    {key: value for key, (value, _) in matches.items()},
                    {key: text for key, (_, text) in matches.items()},
                )
    return None


def _spread_labels(positions: list[float], min_gap: float, low: float, high: float) -> list[float]:
    """Shift label centres apart so neighbouring labels never overlap."""
    order = sorted(range(len(positions)), key=positions.__getitem__)
    placed = list(positions)
    for previous, current in zip(order, order[1:]):
        placed[current] = max(placed[current], placed[previous] + min_gap)
    overflow = placed[order[-1]] - high if order else 0
    if overflow > 0:
        for index in order:
            placed[index] -= overflow
    for previous, current in zip(order, order[1:]):
        placed[current] = max(placed[current], placed[previous] + min_gap)
    return [max(low, value) for value in placed]


def render_ml_insights_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    from kubeoptix_core_ai.ml.features import (
        has_numeric_resource_profile,
        infer_workload_role,
    )

    findings = _bundle_findings(bundle)
    workloads = _bundle_workloads(bundle)
    by_name = {workload.name: workload for workload in workloads}
    groups = _ml_clusters(findings)
    clustered = {name for names in groups for name in names}
    cards: list[tuple[str, list[str]]] = []
    for index, names in enumerate(groups):
        roles = sorted({infer_workload_role(by_name[name]) for name in names if name in by_name})
        label = _t("Grupo {index}", locale).format(index=index + 1)
        cards.append((f"{label} · {'/'.join(roles)}" if roles else label, names))
    unclustered = [workload for workload in workloads if workload.name not in clustered]
    batch = [workload for workload in unclustered if workload.kind in {"Job", "CronJob"}]
    without_profile = [
        workload
        for workload in unclustered
        if workload.kind not in {"Job", "CronJob"}
        and not has_numeric_resource_profile(workload)
    ]
    excluded_names = {workload.name for workload in (*batch, *without_profile)}
    others = [workload for workload in unclustered if workload.name not in excluded_names]
    if others:
        cards.append((_t("Sem cluster (amostra insuficiente)", locale), [w.name for w in others]))
    if batch:
        cards.append((_t("Jobs/CronJobs (fora do K-Means)", locale), [w.name for w in batch]))
    if without_profile:
        cards.append((
            _t("Sem requests/limits numéricos (fora do K-Means)", locale),
            [workload.name for workload in without_profile],
        ))
    if not cards:
        cards.append((_t("Clusters", locale), [
            finding.workload for finding in findings if finding.category == "MLSIM" and finding.workload
        ] or ["—"]))

    subtitle = _t(
        "Grupos K-Means e sinais estatísticos; hipóteses para investigação, não defeitos confirmados.", locale,
    )
    if batch:
        subtitle += " " + _t(
            "Jobs/CronJobs excluídos das features numéricas do K-Means: {count}.", locale,
        ).format(count=len(batch))
    if without_profile:
        subtitle += " " + _t(
            "Workloads sem requests/limits numéricos excluídos do K-Means: {count}.",
            locale,
        ).format(count=len(without_profile))

    per_row, card_gap, font, line_h = 4, 18, 13, 20
    card_w = (WIDTH - OUTER_PADDING * 2 - card_gap * (per_row - 1)) / per_row
    max_chars = int((card_w - 32) / (font * _MONO_CHAR_W)) - 2
    wrapped = [
        (label, [line for name in names for line in wrap_text_lines(f"• {name}", max_chars, max_lines=3)])
        for label, names in cards
    ]
    card_rows = [wrapped[index:index + per_row] for index in range(0, len(wrapped), per_row)]
    anomalous = {f.workload for f in findings if f.category == "MLANOM"}
    label_lines = {
        label: wrap_text_lines(
            label, int((card_w - 32 - (92 if anomalous & set(names) else 0)) / (15 * 0.62)), max_lines=2,
        )
        for label, names in cards
    }
    row_offsets = [20 * (max(len(label_lines[label]) for label, _ in row) - 1) for row in card_rows]
    row_heights = [
        64 + offset + max(len(lines) for _, lines in row) * line_h
        for row, offset in zip(card_rows, row_offsets, strict=True)
    ]
    marker = _fleet_marker(findings)
    cards_top = 104 + 20 * (len(wrap_text_lines(subtitle, 118, max_lines=2)) - 1)
    fleet_top = cards_top + sum(row_heights) + card_gap * len(row_heights) + 8
    height = fleet_top + (150 if marker else 0) + 44
    drawing = _canvas("Insights estatísticos e ML", height, locale, subtitle)
    drawing.append(drawsvg.Text(
        "🔵 K-Means  ·  🟠 Isolation Forest", 13, WIDTH - OUTER_PADDING, 36,
        fill=_THEME["text_secondary"], font_family="DejaVu Sans", text_anchor="end",
    ))
    y = cards_top
    for row, row_h, offset in zip(card_rows, row_heights, row_offsets, strict=True):
        for column, (label, lines) in enumerate(row):
            x = OUTER_PADDING + column * (card_w + card_gap)
            names = next(names for card_label, names in cards if card_label == label)
            drawing.append(drawsvg.Rectangle(
                x, y, card_w, row_h, rx=16, fill=_THEME["surface"],
                stroke=_THEME["border"], stroke_width=2,
            ))
            anomalies = [f for f in findings if f.workload in names and f.category == "MLANOM"]
            badge_w = 92 if anomalies else 0
            for label_index, label_line in enumerate(label_lines[label]):
                drawing.append(drawsvg.Text(
                    label_line, 15, x + 16, y + 30 + label_index * 20,
                    fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
                ))
            for line_index, line in enumerate(lines):
                drawing.append(drawsvg.Text(
                    line, font, x + 16, y + 56 + offset + line_index * line_h,
                    fill=_THEME["text_secondary"], font_family="DejaVu Sans Mono",
                ))
            if anomalies:
                score = next(
                    (item.value.split(",")[0] for item in anomalies[0].evidence if item.value),
                    "anomalia",
                )
                drawing.append(drawsvg.Rectangle(
                    x + card_w - badge_w - 12, y + 12, badge_w, 24, rx=12, fill="#FFF7ED", stroke="#EA580C",
                ))
                drawing.append(drawsvg.Text(
                    ellipsize(score or "anomalia", 12), 10, x + card_w - 12 - badge_w / 2,
                    centered_text_y(y + 12, 24, 10), fill="#9A3412",
                    font_family="DejaVu Sans Mono", text_anchor="middle",
                ))
        y += row_h + card_gap
    if marker:
        _draw_fleet_panel(drawing, fleet_top, marker, locale)
    _footer(drawing, "Análise estatística local", locale)
    save_drawing(drawing, output_path)


def _draw_fleet_panel(
    drawing: drawsvg.Drawing,
    top: float,
    marker: tuple[str, str, dict[str, float], dict[str, str]],
    locale: str,
) -> None:
    workload, feature, values, texts = marker
    left, right = 120, WIDTH - 120
    drawing.append(drawsvg.Text(
        ellipsize(f"MLFLEET · {workload} · {feature}", 110), 15, OUTER_PADDING, top + 4,
        fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
    ))
    low = min(values.values())
    high = max(values.values())
    span = high - low or 1.0

    def scale(value: float) -> float:
        return left + (right - left) * (value - low) / span

    line_y = top + 76
    drawing.append(drawsvg.Line(left, line_y, right, line_y, stroke=_THEME["track_bg"], stroke_width=12, stroke_linecap="round"))
    drawing.append(drawsvg.Line(
        scale(values["P10"]), line_y, scale(values["P90"]), line_y,
        stroke="#BFDBFE", stroke_width=12,
    ))
    keys = ("P10", "P50", "P90")
    positions = [scale(values[key]) for key in keys]
    label_x = _spread_labels(positions, 96, OUTER_PADDING + 40, WIDTH - OUTER_PADDING - 40)
    for key, x, text_x in zip(keys, positions, label_x, strict=True):
        drawing.append(drawsvg.Lines(x - 7, line_y - 14, x + 7, line_y - 14, x, line_y - 4, close=True, fill=_THEME["cpu_fill"]))
        drawing.append(drawsvg.Text(
            f"{key} {texts[key]}", 12, text_x, line_y - 24, fill=_THEME["text_primary"],
            font_family="DejaVu Sans Mono", font_weight="bold", text_anchor="middle",
        ))
    value_x = scale(values["valor"])
    drawing.append(drawsvg.Circle(value_x, line_y, 11, fill="#EA580C", stroke="#FFFFFF", stroke_width=3))
    drawing.append(drawsvg.Line(value_x, line_y + 12, value_x, line_y + 24, stroke="#EA580C", stroke_width=2))
    label = f"{_t('Workload avaliado', locale)}: {texts['valor']}"
    half = len(label) * 12 * _MONO_CHAR_W / 2
    drawing.append(drawsvg.Text(
        label, 12, min(max(value_x, OUTER_PADDING + half), WIDTH - OUTER_PADDING - half), line_y + 40,
        fill="#9A3412", font_family="DejaVu Sans Mono", font_weight="bold", text_anchor="middle",
    ))
