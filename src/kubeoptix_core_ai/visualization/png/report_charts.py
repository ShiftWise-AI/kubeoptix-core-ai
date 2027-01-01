"""Report charts rendered with a fixed 1400px canvas."""

from __future__ import annotations

import colorsys
import logging
import math
import re
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from textwrap import wrap
from typing import TYPE_CHECKING, Any

import drawsvg
from lucide.icons.boxes import Boxes
from lucide.icons.circle_check import CircleCheck
from lucide.icons.cloud_cog import CloudCog
from lucide.icons.lock_keyhole import LockKeyhole
from lucide.icons.network import Network
from lucide.icons.triangle_alert import TriangleAlert
from PIL import ImageFont
from tagflow import document

from kubeoptix_core_ai.i18n_messages import message
from kubeoptix_core_ai.models.finding import Severity
from kubeoptix_core_ai.models.security import (
    LabelSelectorSpec,
    NetworkPolicyPeerSpec,
    NetworkPolicyRuleSpec,
    NetworkPolicySpec,
)
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.datasets.quotas import parse_quota_quantity
from kubeoptix_core_ai.visualization.datasets.workload_maturity import (
    maturity_score as _maturity_score,
)
from kubeoptix_core_ai.visualization.datasets.workload_maturity import (
    workload_maturity_statuses as _workload_maturity_statuses,
)
from kubeoptix_core_ai.visualization.png._drawsvg import (
    OUTER_PADDING,
    centered_text_y,
    ellipsize,
    save_drawing,
    wrap_text_lines,
)
from kubeoptix_core_ai.visualization.topology.matcher import workloads_for_service

if TYPE_CHECKING:
    from kubeoptix_core_ai.models.workload import Workload
    from kubeoptix_core_ai.report.pipeline import AssessmentBundle

WIDTH = 1400
logger = logging.getLogger(__name__)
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
    from kubeoptix_core_ai.report.i18n import translate_report, validate_locale

    locale = validate_locale(locale)
    if locale != "pt-BR":
        from kubeoptix_core_ai.report.i18n_report_messages import REPORT_MESSAGES

        if text in REPORT_MESSAGES:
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
    from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS, validate_locale

    severity_labels = CHARTS_AND_CAPTIONS[validate_locale(locale)]["severity_legend"]
    rows = pareto_rows(_bundle_findings(bundle), locale)
    if not rows:
        rows = [(category, Counter()) for category in ("NETPOL", "PROBE", "SECRET", "RBAC", "SCC", "CERT")]
    totals = [sum(counts.values()) for _, counts in rows]
    max_total = max(totals, default=1) or 1
    top, row_h, bar_h = 104, 38, 26
    height = top + len(rows) * row_h + 56
    drawing = _canvas(_t("Distribuição de findings por categoria e severidade", locale), height, locale)
    legend_x, legend_y = 900, 78
    for index, severity in enumerate(Severity):
        x = legend_x + index * 86
        drawing.append(drawsvg.Rectangle(x, legend_y - 13, 14, 14, rx=3, fill=_SEVERITY_COLORS[severity]))
        drawing.append(drawsvg.Text(
            severity_labels[severity.name.lower()], 12, x + 20, legend_y,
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
    if any(finding.severity in (Severity.CRITICAL, Severity.HIGH) for finding in matching):
        return "🔴"
    return "🟠"


_MATURITY_COLORS = {
    "OK": ("#DCFCE7", "#15803D"),
    "Parcial": ("#FEF3C7", "#B45309"),
    "Ausente": ("#FFEDD5", "#C2410C"),
    "N/A": ("#F1F5F9", "#64748B"),
}


def render_workload_scorecard_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    workloads = _bundle_workloads(bundle)
    names = [workload.name for workload in workloads]
    if not names:
        names = ["Sem workloads"]

    findings = _bundle_findings(bundle)
    statuses = [
        _workload_maturity_statuses(workload, findings, bundle)
        for workload in workloads
    ] if workloads else [("N/A",) * 6]
    scores = [_maturity_score(row) for row in statuses]
    applicable_scores = [score for score in scores if score is not None]
    average = (
        f"{round(sum(applicable_scores) / len(applicable_scores))}%"
        if applicable_scores else "N/A"
    )

    table_x, table_y = 36, 146
    table_w = 1328
    header_h = 48
    row_h = 78
    table_h = header_h + len(names) * row_h
    height = table_y + table_h + 106

    drawing = _canvas("Matriz de maturidade dos workloads", height, locale)
    subtitle = _t("Análise de conformidade e boas práticas de Kubernetes", locale)
    subtitle_y = 66
    drawing.append(drawsvg.Text(
        ellipsize(_t(subtitle, locale), 118), 15, OUTER_PADDING, subtitle_y,
        fill=_THEME["text_secondary"], font_family="DejaVu Sans",
    ))

    badges = (
        (f"{len(workloads)} {_t('Workloads', locale)}", 104),
        ("6 " + _t("Critérios", locale), 104),
        (f"{_t('Média Global', locale)}: {average}", 154),
    )
    badge_right = WIDTH - 36
    for label, badge_w in reversed(badges):
        badge_x = badge_right - badge_w
        drawing.append(drawsvg.Rectangle(
            badge_x, 59, badge_w, 38, rx=19, fill="#F8FAFC",
            stroke="#E2E8F0", stroke_width=1,
        ))
        drawing.append(drawsvg.Text(
            label, 13, badge_x + badge_w / 2, 84,
            fill="#0F172A", font_family="DejaVu Sans", font_weight="bold",
            text_anchor="middle",
        ))
        badge_right = badge_x - 8

    drawing.append(drawsvg.Rectangle(
        table_x, table_y, table_w, table_h, rx=10,
        fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1.5,
    ))
    drawing.append(drawsvg.Rectangle(
        table_x, table_y, table_w, header_h, rx=10, fill="#F8FAFC",
    ))
    drawing.append(drawsvg.Rectangle(
        table_x, table_y + header_h - 10, table_w, 10, fill="#F8FAFC",
    ))
    drawing.append(drawsvg.Line(
        table_x, table_y + header_h, table_x + table_w, table_y + header_h,
        stroke="#E2E8F0", stroke_width=1,
    ))

    workload_w = 280
    score_w = 145
    criteria_w = (table_w - workload_w - score_w) / 6
    columns = ("Workload", "QoS", "Readiness", "Liveness", "NetworkPolicy", "SecurityContext", "AntiAffinity", "Score")
    column_xs = [
        table_x + 26,
        *(table_x + workload_w + criteria_w * (index + 0.5) for index in range(6)),
        table_x + workload_w + criteria_w * 6 + score_w / 2,
    ]
    for index, label in enumerate(columns):
        text_anchor = "start" if index == 0 else "middle"
        drawing.append(drawsvg.Text(
            _t(label, locale), 13,
            column_xs[index], table_y + centered_text_y(0, header_h, 13) - 2,
            fill="#334155", font_family="DejaVu Sans", font_weight="bold",
            text_anchor=text_anchor,
        ))

    for row, name in enumerate(names):
        y = table_y + header_h + row * row_h
        if row:
            drawing.append(drawsvg.Line(
                table_x, y, table_x + table_w, y,
                stroke="#E2E8F0", stroke_width=1,
            ))
        drawing.append(drawsvg.Rectangle(
            table_x + 24, y + row_h / 2 - 8, 16, 16, rx=4,
            fill="#FFFFFF", stroke="#94A3B8", stroke_width=1,
        ))
        batch = bool(workloads) and workloads[row].kind in {"Job", "CronJob"}
        drawing.append(drawsvg.Text(
            ellipsize(name, 28), 14, table_x + 58,
            centered_text_y(y, row_h, 14) - (9 if batch else 0),
            fill="#0F172A", font_family="DejaVu Sans Mono",
        ))
        if batch:
            drawing.append(drawsvg.Text(
                message("batch_ha_na", locale), 11, table_x + 58, y + row_h / 2 + 16,
                fill=_MATURITY_COLORS["N/A"][1], font_family="DejaVu Sans",
            ))

        row_statuses = statuses[row]
        for column, status in enumerate(row_statuses):
            pill_w, pill_h = 86, 24
            x = table_x + workload_w + criteria_w * (column + 0.5) - pill_w / 2
            fill, text_fill = _MATURITY_COLORS[status]
            drawing.append(drawsvg.Rectangle(
                x, y + (row_h - pill_h) / 2, pill_w, pill_h, rx=12, fill=fill,
            ))
            translated_status = _t(status, locale)
            drawing.append(drawsvg.Text(
                translated_status, 12, x + pill_w / 2,
                centered_text_y(y + (row_h - pill_h) / 2, pill_h, 12),
                fill=text_fill, font_family="DejaVu Sans", font_weight="bold",
                text_anchor="middle",
            ))

        score = scores[row]
        score_x = table_x + workload_w + criteria_w * 6
        drawing.append(drawsvg.Text(
            "N/A" if score is None else f"{score}%", 16, score_x + 28,
            y + row_h / 2 - 3, fill=_MATURITY_COLORS["N/A"][1] if score is None else "#0F172A",
            font_family="DejaVu Sans", font_weight="bold", text_anchor="start",
        ))
        if score is None:
            continue
        points = sum(
            1.0 if status == "OK" else 0.5 if status == "Parcial" else 0.0
            for status in row_statuses
        )
        applicable_count = sum(status != "N/A" for status in row_statuses)
        points_text = str(int(points)) if points.is_integer() else f"{points:.1f}"
        fraction_text = f"{points_text}/{applicable_count}"
        drawing.append(drawsvg.Text(
            fraction_text, 12, score_x + score_w - 16,
            y + row_h / 2 - 3, fill="#64748B",
            font_family="DejaVu Sans", text_anchor="end",
        ))
        progress_x = score_x + 28
        progress_y = y + row_h / 2 + 12
        drawing.append(drawsvg.Rectangle(
            progress_x, progress_y, 80, 6, rx=3, fill="#E2E8F0",
        ))
        if score:
            progress_fill = "#10B981" if score >= 67 else "#F59E0B" if score >= 34 else "#EF4444"
            drawing.append(drawsvg.Rectangle(
                progress_x, progress_y, 80 * score / 100, 6, rx=3, fill=progress_fill,
            ))

    legend_y = table_y + table_h + 54
    legend_items = (
        ("OK", _t("Conforme", locale)),
        ("Parcial", _t("Atenção", locale)),
        ("Ausente", _t("Crítico", locale)),
        ("N/A", "N/A"),
    )
    legend_x = table_x + 24
    for status, label in legend_items:
        fill, text_fill = _MATURITY_COLORS[status]
        drawing.append(drawsvg.Rectangle(
            legend_x, legend_y - 18, 86, 24, rx=12, fill=fill,
        ))
        drawing.append(drawsvg.Text(
            _t(status, locale), 12, legend_x + 43, legend_y - 2,
            fill=text_fill, font_family="DejaVu Sans", font_weight="bold",
            text_anchor="middle",
        ))
        label_width = 72 if status != "Ausente" else 86
        drawing.append(drawsvg.Text(
            ellipsize(_t(label, locale), 16), 12,
            legend_x + 94, legend_y - 2,
            fill="#334155", font_family="DejaVu Sans",
        ))
        legend_x += 86 + 94 + label_width

    drawing.append(drawsvg.Text(
        f"{_t('Dados registrados no assessment', locale)}",
        12, WIDTH - 36, legend_y - 2,
        fill="#64748B", font_family="DejaVu Sans", text_anchor="end",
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
    limit_color = "#93C5FD" if resource == "cpu" else "#5EEAD4"
    request_color = "#1D4ED8" if resource == "cpu" else "#0F766E"
    drawing.append(drawsvg.Rectangle(
        x, track_y, width, track_h, rx=5, fill=limit_color,
    ))
    if request is not None:
        maximum = max(request, limit or 0, 1)
        drawing.append(drawsvg.Rectangle(
            x, track_y, width * request / maximum, track_h,
            rx=5, fill=request_color,
        ))

    if request is None and limit is None:
        label = "BestEffort"
    elif limit is None:
        label = "Sem Limit"
    else:
        request_label = _workload_resource_label(request, resource)
        limit_label = _workload_resource_label(limit, resource)
        label = f"{request_label} / {limit_label}"
        if resource == "memory":
            label = f"{label} MiB"

    text_x = x + width + 10
    if label in ("BestEffort", "Sem Limit"):
        pill_w = 82
        drawing.append(drawsvg.Rectangle(
            text_x, track_y, pill_w, track_h, rx=12,
            fill="#FEF3C7", stroke="#F59E0B", stroke_width=1,
        ))
        drawing.append(drawsvg.Text(
            label, 11, text_x + pill_w / 2,
            centered_text_y(track_y, track_h, 11),
            fill="#92400E", font_family="DejaVu Sans",
            text_anchor="middle",
        ))
    else:
        drawing.append(drawsvg.Text(
            label, 12, text_x,
            centered_text_y(track_y, track_h, 12),
            fill="#334155", font_family="DejaVu Sans",
        ))


def _workload_resource_label(value: float | None, resource: str) -> str:
    if value is None:
        return "—"
    if resource == "cpu":
        return f"{value:g}m"
    mib = value / 1024**2
    if mib.is_integer():
        return f"{int(mib)}"
    return f"{mib:.1f}"


def _nice_resource_max(values: list[float], resource: str) -> float:
    maximum = max(values, default=1)
    if resource == "cpu":
        increment = 250
        return float(max(increment, ((int(maximum) + increment - 1) // increment) * increment))
    increment = 512
    maximum_mib = maximum / 1024**2
    rounded_mib = max(increment, ((int(maximum_mib) + increment - 1) // increment) * increment)
    return float(rounded_mib * 1024**2)


def _section5_svg_labels(locale: str) -> dict[str, str]:
    from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS, validate_locale

    return CHARTS_AND_CAPTIONS[validate_locale(locale)]["section5_svg"]


def render_workload_sizing_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    labels = _section5_svg_labels(locale)
    workloads = _bundle_workloads(bundle)
    rows = [(workload.name, _workload_resources(workload)) for workload in workloads]
    if not rows:
        rows = [("—", {"cpu": (None, None), "memory": (None, None)})]
    height = 190 + len(rows) * 52 + 36
    drawing = drawsvg.Drawing(WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, height, fill="#FFFFFF"))
    drawing.append(drawsvg.Text(
        labels["sizing_title"], 22, 40, 42,
        fill="#0F172A", font_family="DejaVu Sans", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        labels["sizing_subtitle"], 13, 40, 68,
        fill="#64748B", font_family="DejaVu Sans",
    ))

    cards = (
        {
            "x": 40, "title": labels["cpu_panel_title"], "resource": "cpu",
            "bar_x": 236, "bar_width": 340, "request_color": "#2563EB",
            "limit_color": "#93C5FD",
        },
        {
            "x": 720, "title": labels["mem_panel_title"], "resource": "memory",
            "bar_x": 748, "bar_width": 490, "request_color": "#0D9488",
            "limit_color": "#99F6E4",
        },
    )
    for card in cards:
        bar_x = card["bar_x"]
        limit_x = bar_x + max(
            175, int(len(labels["legend_request"]) * 7.6) + 32,
        )
        drawing.append(drawsvg.Rectangle(
            card["x"], 92, 640, height - 112, rx=12,
            fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1.2,
        ))
        drawing.append(drawsvg.Text(
            card["title"], 15, card["bar_x"], 124,
            fill="#0F172A", font_family="DejaVu Sans", font_weight="bold",
        ))
        drawing.append(drawsvg.Rectangle(
            card["bar_x"], 138, 12, 12, fill=card["request_color"],
        ))
        drawing.append(drawsvg.Text(
            labels["legend_request"], 12, bar_x + 18, 149,
            fill="#334155", font_family="DejaVu Sans",
        ))
        drawing.append(drawsvg.Rectangle(
            limit_x, 138, 12, 12, fill=card["limit_color"],
        ))
        drawing.append(drawsvg.Text(
            labels["legend_limit"], 12, limit_x + 18, 149,
            fill="#334155", font_family="DejaVu Sans",
        ))
    for index, (name, resources) in enumerate(rows):
        row_center_y = 192 + index * 52
        guide_y = row_center_y + 26
        for card in cards:
            drawing.append(drawsvg.Line(
                card["x"], guide_y, card["x"] + 640, guide_y,
                stroke="#F1F5F9", stroke_width=1,
            ))
        drawing.append(drawsvg.Text(
            ellipsize(name, 23), 12, 222,
            centered_text_y(row_center_y - 10, 20, 12),
            fill="#334155", font_family="DejaVu Sans Mono",
            text_anchor="end",
        ))
        for card in cards:
            resource = card["resource"]
            bar_x = card["bar_x"]
            bar_width = card["bar_width"]
            request, limit = resources[resource]
            scale_values = [
                max(candidate_request or 0, candidate_limit or 0)
                for _candidate_name, candidate_resources in rows
                for candidate_request, candidate_limit in (candidate_resources[resource],)
            ]
            maximum = _nice_resource_max(scale_values, resource)
            request_width = bar_width * min((request or 0) / maximum, 1)
            limit_width = bar_width * min((limit or 0) / maximum, 1)
            if limit_width > 0:
                drawing.append(drawsvg.Rectangle(
                    bar_x, row_center_y - 10,
                    limit_width, 20, rx=5, fill=card["limit_color"],
                ))
            if request_width > 0:
                drawing.append(drawsvg.Rectangle(
                    bar_x, row_center_y - 10,
                    request_width, 20, rx=5, fill=card["request_color"],
                ))

            no_resources = request in (None, 0) and limit in (None, 0)
            if no_resources:
                badge_y = row_center_y - 10
                badge_text = labels["no_req_lim_badge"]
                badge_w = max(184, int(len(badge_text) * 7.2) + 22)
                drawing.append(drawsvg.Rectangle(
                    bar_x, badge_y, badge_w, 22, rx=5,
                    fill="#FEF3C7", stroke="#F59E0B", stroke_width=1,
                ))
                drawing.append(drawsvg.Text(
                    badge_text, 11, bar_x + badge_w / 2,
                    centered_text_y(badge_y, 22, 11),
                    fill="#92400E", font_family="DejaVu Sans", font_weight="bold",
                    text_anchor="middle",
                ))
            else:
                text = f"{_workload_resource_label(request, resource)} / {_workload_resource_label(limit, resource)}"
                if resource == "memory":
                    text = f"{text} MiB"
                drawing.append(drawsvg.Text(
                    text, 11, bar_x + max(request_width, limit_width) + 10,
                    centered_text_y(row_center_y - 10, 20, 11),
                    fill="#475569", font_family="DejaVu Sans",
                ))
    for card in cards:
        drawing.append(drawsvg.Line(
            card["bar_x"], 166, card["bar_x"], height - 36,
            stroke="#CBD5E1", stroke_width=1,
        ))
    save_drawing(drawing, output_path)


def render_quota_saturation_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    labels = _section5_svg_labels(locale)
    rows: list[tuple[str, float, str]] = []
    for quota in bundle.context.resource_quotas if bundle is not None else ():
        for resource, hard_raw in quota.hard.items():
            hard_value = parse_quota_quantity(hard_raw)
            used_value = parse_quota_quantity(quota.used.get(resource, "0"))
            hard = float(hard_value) if hard_value is not None else None
            used = float(used_value) if used_value is not None else None
            if hard is None or used is None:
                continue
            pct = 0.0 if hard == 0 else min(100, used / hard * 100)
            rows.append((resource, pct, f"{quota.used.get(resource, '0')} / {hard_raw} ({pct:.0f}%)"))
    if not rows:
        rows = [("secrets", 0, "0 / 0 (0%)"), ("pods", 0, "0 / 0 (0%)"), ("pvcs", 0, "0 / 0 (0%)")]
    height = 195 + len(rows) * 54 + 45
    drawing = drawsvg.Drawing(WIDTH, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, WIDTH, height, fill="#FFFFFF"))
    drawing.append(drawsvg.Text(
        labels["quota_title"], 22, 40, 42,
        fill="#0F172A", font_family="DejaVu Sans", font_weight="bold",
    ))
    drawing.append(drawsvg.Text(
        labels["quota_subtitle"], 13, 40, 68,
        fill="#64748B", font_family="DejaVu Sans",
    ))
    drawing.append(drawsvg.Rectangle(
        40, 92, 1320, height - 108, rx=12,
        fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1.2,
    ))

    legend_items = (
        (236, "quota_leg_normal", "#2563EB", "square"),
        (440, "quota_leg_warn", "#D97706", "square"),
        (660, "quota_leg_crit", "#DC2626", "square"),
        (880, "quota_leg_threshold", "#DC2626", "line"),
    )
    for legend_x, label_key, color, sample_type in legend_items:
        if sample_type == "line":
            drawing.append(drawsvg.Line(
                legend_x + 6, 116, legend_x + 6, 128,
                stroke=color, stroke_width=1.8, stroke_dasharray="6,4",
            ))
        else:
            drawing.append(drawsvg.Rectangle(
                legend_x, 116, 12, 12, rx=2, fill=color,
            ))
        drawing.append(drawsvg.Text(
            labels[label_key], 12, legend_x + 18, 122,
            fill="#334155", font_family="DejaVu Sans",
        ))

    track_x = 236
    track_w = 960
    track_h = 22
    track_y_start = 176
    row_spacing = 54
    for index, (resource, value, display) in enumerate(rows):
        y = track_y_start + index * row_spacing
        clamped = max(0.0, min(100.0, value))
        drawing.append(drawsvg.Text(
            resource, 12, 222, centered_text_y(y, track_h, 12),
            fill="#334155", font_family="DejaVu Sans Mono",
            text_anchor="end",
        ))
        drawing.append(drawsvg.Rectangle(
            track_x, y, track_w, track_h,
            rx=6, fill="#F1F5F9",
        ))
        drawing.append(drawsvg.Text(
            display, 12, 1212, centered_text_y(y, track_h, 12),
            fill="#0F172A", font_family="DejaVu Sans",
            font_weight="bold", text_anchor="start",
        ))
        if value > 0:
            color = "#DC2626" if clamped >= 80 else "#D97706" if clamped >= 60 else "#2563EB"
            drawing.append(drawsvg.Rectangle(
                track_x, y, track_w * clamped / 100, track_h,
                rx=6, fill=color,
            ))

    alert_x = track_x + 0.8 * track_w
    for pct in range(0, 101, 20):
        tick_x = track_x + track_w * pct / 100
        if pct != 80:
            drawing.append(drawsvg.Line(
                tick_x, track_y_start - 8, tick_x, height - 30,
                stroke="#E2E8F0", stroke_width=1,
            ))
        drawing.append(drawsvg.Text(
            f"{pct}%", 11, tick_x, height - 24,
            fill="#475569", font_family="DejaVu Sans",
            text_anchor="middle",
        ))
    drawing.append(drawsvg.Line(
        alert_x, track_y_start - 8, alert_x, height - 30,
        stroke="#DC2626", stroke_width=1.8, stroke_dasharray="6,4",
    ))
    save_drawing(drawing, output_path)


def _network_policy_selector_matches(
    selector: LabelSelectorSpec,
    labels: dict[str, str],
) -> bool:
    if any(labels.get(key) != value for key, value in selector.match_labels.items()):
        return False
    for expression in selector.match_expressions:
        key = str(expression.get("key", ""))
        operator = str(expression.get("operator", ""))
        values = tuple(str(value) for value in expression.get("values") or [])
        if operator == "In" and labels.get(key) not in values:
            return False
        if operator == "NotIn" and key in labels and labels[key] in values:
            return False
        if operator == "Exists" and key not in labels:
            return False
        if operator == "DoesNotExist" and key in labels:
            return False
        if operator not in {"In", "NotIn", "Exists", "DoesNotExist"}:
            return False
    return True


def _network_policy_labels(workload: Workload) -> dict[str, str]:
    labels = dict(workload.pod_template_labels)
    for placement in workload.placements:
        if placement.pod_labels:
            labels.update(placement.pod_labels)
            break
    return labels


def _policy_allows_all_peers(peer: NetworkPolicyPeerSpec) -> bool:
    if peer.ip_block in {"0.0.0.0/0", "::/0"}:
        return True
    if peer.pod_selector is None and peer.namespace_selector is None and peer.ip_block is None:
        return True
    if peer.namespace_selector is None and peer.pod_selector is not None:
        return (
            not peer.pod_selector.match_labels
            and not peer.pod_selector.match_expressions
        )
    return (
        peer.namespace_selector is not None
        and not peer.namespace_selector.match_labels
        and not peer.namespace_selector.match_expressions
        and (
            peer.pod_selector is None
            or (
                not peer.pod_selector.match_labels
                and not peer.pod_selector.match_expressions
            )
        )
    )


def _policy_rule_is_open(rule: NetworkPolicyRuleSpec) -> bool:
    return not rule.peers or any(_policy_allows_all_peers(peer) for peer in rule.peers)


def _workload_policy_status(
    workload: Workload,
    policies: tuple[NetworkPolicySpec, ...],
    direction: str,
) -> str:
    labels = _network_policy_labels(workload)
    selected = tuple(
        policy
        for policy in policies
        if policy.namespace in {"", workload.namespace}
        and direction in policy.policy_types
        and _network_policy_selector_matches(policy.pod_selector, labels)
    )
    if not selected:
        return "none"
    rules = (
        rule
        for policy in selected
        for rule in (policy.ingress if direction == "Ingress" else policy.egress)
    )
    if any(_policy_rule_is_open(rule) for rule in rules):
        return "permissive"
    return "restricted"


def _network_text_font(font_size: int, bold: bool) -> ImageFont.FreeTypeFont:
    filename = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(filename, font_size)


def _network_text_width(text: str, font_size: int, *, bold: bool = False) -> float:
    return _network_text_font(font_size, bold).getlength(text)


def _fit_network_text(
    text: str,
    max_width: float,
    font_size: int,
    *,
    bold: bool = False,
) -> str:
    font = _network_text_font(font_size, bold)
    if font.getlength(text) <= max_width:
        return text
    ellipsis = "…"
    ellipsis_width = font.getlength(ellipsis)
    if ellipsis_width > max_width:
        return ""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if font.getlength(text[:middle] + ellipsis) <= max_width:
            low = middle
        else:
            high = middle - 1
    return text[:low] + ellipsis


def _draw_lucide_icon(
    drawing: drawsvg.Drawing,
    icon: Callable[..., AbstractContextManager[None]],
    x: float,
    y: float,
    size: float,
    color: str,
) -> None:
    with document() as markup:
        with icon(
            width=str(size),
            height=str(size),
            stroke=color,
            stroke_width="1.8",
        ):
            pass
    svg = markup.to_html().replace(
        "<svg ",
        f'<svg x="{x}" y="{y}" ',
        1,
    )
    drawing.append(drawsvg.Raw(svg))


def _draw_network_badge(
    drawing: drawsvg.Drawing,
    label: str,
    x: float,
    y: float,
    *,
    fill: str,
    color: str,
    icon: Callable[..., AbstractContextManager[None]] = CircleCheck,
    width: float | None = None,
) -> float:
    label_width = _network_text_width(label, 11, bold=True)
    badge_width = max(width or 0, label_width + 32)
    drawing.append(drawsvg.Rectangle(
        x, y, badge_width, 22, rx=6, fill=fill, stroke=color, stroke_width=1,
    ))
    _draw_lucide_icon(drawing, icon, x + 5, y + 5, 12, color)
    drawing.append(drawsvg.Text(
        label, 11, x + 22, y + 15, fill="#0F172A",
        font_family="DejaVu Sans", font_weight="bold",
    ))
    return badge_width


def _draw_network_connection(
    drawing: drawsvg.Drawing,
    source_x: float,
    source_y: float,
    target_x: float,
    target_y: float,
    lane_x: float,
    color: str,
) -> None:
    path = drawsvg.Path(
        fill="none", stroke=color, stroke_width=2.2,
        stroke_linecap="round", stroke_linejoin="round",
    ).M(source_x, source_y).H(lane_x).V(target_y).H(target_x - 8)
    drawing.append(path)
    drawing.append(drawsvg.Lines(
        target_x - 9, target_y - 5, target_x, target_y,
        target_x - 9, target_y + 5, close=True, fill=color,
    ))


def render_network_exposure_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    ctx = bundle.context if bundle is not None else None
    namespace = getattr(ctx, "namespace", "") if ctx else ""
    routes = tuple(
        sorted(
            (
                route for route in getattr(ctx, "routes", ())
                if not namespace or route.namespace in {"", namespace}
            ),
            key=lambda route: route.name,
        )
    )
    services = tuple(
        sorted(
            (
                service for service in getattr(ctx, "services", ())
                if not namespace or service.namespace in {"", namespace}
            ),
            key=lambda service: service.name,
        )
    )
    workloads = tuple(
        sorted(
            (
                workload for workload in getattr(ctx, "workloads", ())
                if not namespace or workload.namespace in {"", namespace}
            ),
            key=lambda workload: (workload.kind, workload.name),
        )
    )
    policies = tuple(getattr(ctx, "network_policies", ())) if ctx else ()

    route_x, route_w = 45, 320
    service_x, service_w = 435, 300
    namespace_x, namespace_w = 805, 550
    workload_x, workload_w = 817, 526
    header_y, header_h = 108, 34
    cards_y, row_pitch = 180, 116
    route_h, service_h, workload_h = 100, 100, 76
    row_count = max(len(routes), len(services), len(workloads), 1)
    cards_bottom = cards_y + (row_count - 1) * row_pitch + max(
        route_h, service_h, workload_h,
    )
    footer_y = cards_bottom + 16
    footer_h = 70
    height = footer_y + footer_h + 20
    drawing = _canvas(
        _t("Superfície de exposição e isolamento de rede", locale),
        height,
        locale,
        _t("Análise de Exposição Externa, Roteamento Interno e Network Policies por Workload", locale),
    )

    namespace_bottom = cards_y + (max(len(workloads), 1) - 1) * row_pitch + workload_h + 16
    drawing.append(drawsvg.Rectangle(
        namespace_x, 98, namespace_w, namespace_bottom - 98,
        rx=14, fill="none", stroke="#CBD5E1", stroke_width=2,
        stroke_dasharray="8 6",
    ))
    for x, width, title, color, icon in (
        (route_x, route_w, "ROTAS EXTERNAS & TLS", "#1E40AF", CloudCog),
        (service_x, service_w, "SERVIÇOS CLUSTERIP", "#6B21A8", Network),
        (workload_x, 180, "WORKLOADS", "#475569", Boxes),
    ):
        drawing.append(drawsvg.Rectangle(
            x, header_y, width, header_h, rx=9, fill=color,
        ))
        _draw_lucide_icon(drawing, icon, x + 10, header_y + 8, 18, "#FFFFFF")
        drawing.append(drawsvg.Text(
            _fit_network_text(_t(title, locale), width - 46, 15, bold=True),
            15, x + 36, header_y + 22,
            fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
    namespace_label = _t("Namespace: {namespace} [K8s]", locale).format(
        namespace=namespace or "—",
    )
    drawing.append(drawsvg.Rectangle(
        1020, header_y, 322, header_h, rx=8, fill="#94A3B8",
    ))
    drawing.append(drawsvg.Text(
        _fit_network_text(namespace_label, 290, 13), 13, 1031, header_y + 22,
        fill="#FFFFFF", font_family="DejaVu Sans",
    ))

    service_by_name = {service.name: service for service in services}
    service_positions = {
        service.name: cards_y + index * row_pitch + service_h / 2
        for index, service in enumerate(services)
    }
    workload_positions = {
        workload.name: cards_y + index * row_pitch + workload_h / 2
        for index, workload in enumerate(workloads)
    }
    route_positions = {
        route.name: cards_y + index * row_pitch + route_h / 2
        for index, route in enumerate(routes)
    }

    route_edges: list[tuple[str, str]] = []
    for route in routes:
        for service_name in dict.fromkeys(
            ((route.target_service,) if route.target_service else ())
            + route.alternate_services
        ):
            if service_name in service_by_name:
                route_edges.append((route.name, service_name))
    service_edges: list[tuple[str, str]] = []
    for service in services:
        for workload in workloads_for_service(service, workloads):
            service_edges.append((service.name, workload.name))

    def lane(index: int, count: int, left: float, right: float) -> float:
        if count <= 1:
            return (left + right) / 2
        return left + 8 + (right - left - 16) * index / (count - 1)

    for index, (route_name, service_name) in enumerate(route_edges):
        _draw_network_connection(
            drawing, route_x + route_w, route_positions[route_name],
            service_x, service_positions[service_name],
            lane(index, len(route_edges), route_x + route_w, service_x),
            "#2563EB",
        )
    for index, (service_name, workload_name) in enumerate(service_edges):
        _draw_network_connection(
            drawing, service_x + service_w, service_positions[service_name],
            workload_x, workload_positions[workload_name],
            lane(index, len(service_edges), service_x + service_w, workload_x),
            "#7C3AED",
        )

    if routes:
        for index, route in enumerate(routes):
            y = cards_y + index * row_pitch
            tls_mode = (route.tls_termination or "").strip()
            has_tls = tls_mode.lower() not in {"", "none"}
            drawing.append(drawsvg.Rectangle(
                route_x, y, route_w, route_h, rx=12, fill="#FFFFFF",
                stroke="#2563EB", stroke_width=1.6,
            ))
            drawing.append(drawsvg.Text(
                _fit_network_text(
                    _t("Route: {host}", locale).format(host=route.host or route.name),
                    route_w - 28, 16, bold=True,
                ),
                16, route_x + 14, y + 25, fill="#0F172A",
                font_family="DejaVu Sans", font_weight="bold",
            ))
            protocol = "HTTPS" if has_tls else "HTTP"
            protocol_width = _draw_network_badge(
                drawing, protocol, route_x + 14, y + 38,
                fill="#DBEAFE", color="#1D4ED8", icon=LockKeyhole,
            )
            tls_label = _t("TLS: {mode}", locale).format(
                mode=tls_mode or _t("Sem TLS", locale),
            )
            _draw_network_badge(
                drawing, tls_label,
                route_x + 14 + protocol_width + 8, y + 38,
                fill="#DBEAFE", color="#1D4ED8",
                icon=LockKeyhole,
            )
            port = 443 if has_tls else 80
            drawing.append(drawsvg.Text(
                _t("Porta: {port}", locale).format(port=port),
                13, route_x + 14, y + 82, fill="#334155",
                font_family="DejaVu Sans",
            ))
    else:
        drawing.append(drawsvg.Text(
            _t("Nenhuma Route coletada", locale), 14, route_x + 14, cards_y + 28,
            fill="#64748B", font_family="DejaVu Sans",
        ))

    if services:
        for index, service in enumerate(services):
            y = cards_y + index * row_pitch
            drawing.append(drawsvg.Rectangle(
                service_x, y, service_w, service_h, rx=12, fill="#FFFFFF",
                stroke="#7C3AED", stroke_width=1.6,
            ))
            drawing.append(drawsvg.Text(
                _fit_network_text(f"svc/{service.name}", service_w - 28, 16, bold=True),
                16,
                service_x + 14, y + 25, fill="#0F172A",
                font_family="DejaVu Sans", font_weight="bold",
            ))
            _draw_network_badge(
                drawing, service.service_type or "ClusterIP",
                service_x + 14, y + 38,
                fill="#F3E8FF", color="#7C3AED", icon=Network,
            )
            ports = ", ".join(
                f"{port.port if port.port is not None else '—'}/{port.protocol or 'TCP'}"
                for port in service.ports
            ) or "—"
            port_label = _t("Porta: {port}", locale).format(port=ports)
            drawing.append(drawsvg.Text(
                _fit_network_text(port_label, service_w - 28, 13),
                13, service_x + 14, y + 82, fill="#334155",
                font_family="DejaVu Sans",
            ))
    else:
        drawing.append(drawsvg.Text(
            _t("Nenhum Service coletado", locale), 14, service_x + 14, cards_y + 28,
            fill="#64748B", font_family="DejaVu Sans",
        ))

    if workloads:
        for index, workload in enumerate(workloads):
            y = cards_y + index * row_pitch
            drawing.append(drawsvg.Rectangle(
                workload_x, y, workload_w, workload_h, rx=11, fill="#FFFFFF",
                stroke="#94A3B8", stroke_width=1.4,
            ))
            desired = str(workload.replicas_desired) if workload.replicas_desired is not None else "—"
            ready = str(workload.replicas_ready) if workload.replicas_ready is not None else "—"
            pods_label = _t("Pods: {ready}/{desired}", locale).format(
                ready=ready, desired=desired,
            )
            pods_label = _fit_network_text(pods_label, 112, 13)
            pods_width = _network_text_width(pods_label, 13)
            title_width = workload_w - 28 - pods_width - 12
            workload_label = _fit_network_text(
                f"{workload.kind}: {workload.name}", title_width, 15, bold=True,
            )
            drawing.append(drawsvg.Text(
                workload_label, 15, workload_x + 14, y + 22, fill="#0F172A",
                font_family="DejaVu Sans", font_weight="bold",
            ))
            drawing.append(drawsvg.Text(
                pods_label,
                13, workload_x + workload_w - 14, y + 22,
                fill="#0F172A", font_family="DejaVu Sans", text_anchor="end",
            ))
            ingress_status = _workload_policy_status(
                workload, policies, "Ingress",
            )
            egress_status = _workload_policy_status(
                workload, policies, "Egress",
            ) == "restricted"
            ingress_label = _t({
                "restricted": "Ingress Policy: Restrito",
                "permissive": "Ingress: Permissivo",
                "none": "Ingress: Sem Policy",
            }[ingress_status], locale)
            egress_label = _t(
                "Egress Policy: Restrito" if egress_status
                else "Egress Policy: Desprotegido",
                locale,
            )
            ingress_fill, ingress_color = {
                "restricted": ("#DCFCE7", "#15803D"),
                "permissive": ("#FEF3C7", "#B45309"),
                "none": ("#FFEDD5", "#C2410C"),
            }[ingress_status]
            egress_fill, egress_color = (
                ("#DCFCE7", "#15803D") if egress_status
                else ("#FFEDD5", "#C2410C")
            )
            ingress_width = _draw_network_badge(
                drawing, ingress_label, workload_x + 14, y + 34,
                fill=ingress_fill, color=ingress_color,
                icon=CircleCheck if ingress_status == "restricted" else TriangleAlert,
            )
            _draw_network_badge(
                drawing, egress_label,
                workload_x + 14 + ingress_width + 8, y + 34,
                fill=egress_fill, color=egress_color,
                icon=CircleCheck if egress_status else TriangleAlert,
            )
    else:
        drawing.append(drawsvg.Text(
            _t("Nenhum Workload coletado", locale), 14,
            workload_x + 14, cards_y + 28,
            fill="#64748B", font_family="DejaVu Sans",
        ))

    drawing.append(drawsvg.Rectangle(
        45, footer_y, 1310, footer_h, rx=10,
        fill="#F8FAFC", stroke="#CBD5E1", stroke_width=1,
    ))
    drawing.append(drawsvg.Text(
        _t("LEGENDA DE SEGURANÇA:", locale), 12, 60, footer_y + 20,
        fill="#0F172A", font_family="DejaVu Sans", font_weight="bold",
    ))
    _draw_network_badge(
        drawing, _t("Restrito", locale), 60, footer_y + 31,
        fill="#DCFCE7", color="#15803D", width=92,
    )
    _draw_network_badge(
        drawing, _t("Desprotegido/Aberto", locale), 164, footer_y + 31,
        fill="#FFEDD5", color="#C2410C", icon=TriangleAlert,
    )
    drawing.append(drawsvg.Line(
        346, footer_y + 42, 368, footer_y + 42,
        stroke="#2563EB", stroke_width=2.5,
    ))
    drawing.append(drawsvg.Lines(
        362, footer_y + 37, 370, footer_y + 42, 362, footer_y + 47,
        close=True, fill="#2563EB",
    ))
    drawing.append(drawsvg.Text(
        _t("Tráfego Externo / Edge TLS", locale), 11, 376, footer_y + 46,
        fill="#0F172A", font_family="DejaVu Sans",
    ))
    drawing.append(drawsvg.Line(
        575, footer_y + 42, 597, footer_y + 42,
        stroke="#7C3AED", stroke_width=2.5,
    ))
    drawing.append(drawsvg.Lines(
        591, footer_y + 37, 599, footer_y + 42, 591, footer_y + 47,
        close=True, fill="#7C3AED",
    ))
    drawing.append(drawsvg.Text(
        _t("Roteamento ClusterIP", locale), 11, 605, footer_y + 46,
        fill="#0F172A", font_family="DejaVu Sans",
    ))
    drawing.append(drawsvg.Rectangle(
        790, footer_y + 34, 16, 16, rx=3, fill="none",
        stroke="#CBD5E1", stroke_width=1.4, stroke_dasharray="4 3",
    ))
    drawing.append(drawsvg.Text(
        _t("Limite do Namespace Kubernetes", locale), 11, 814, footer_y + 46,
        fill="#0F172A", font_family="DejaVu Sans",
    ))
    save_drawing(drawing, output_path)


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


def _event_subsystem(reason: str, cause: str) -> tuple[str, str, str]:
    text = f"{reason} {cause}".lower()
    if "metric" in text or "hpa" in text:
        return "Metrics API", "CRITICAL", "metrics.k8s.io"
    if "volume" in text or "mount" in text or "csi" in text:
        return "CSI Volume / Storage", "CRITICAL", "storage.csi.io"
    if "image" in text or "pull" in text or "container" in text or "backoff" in text:
        return "Container Runtime / Registry", "CRITICAL", "runtime/registry"
    if "probe" in text:
        return "Probe Endpoint", "WARNING", "probe"
    if "schedul" in text:
        return "Kubernetes Scheduler", "WARNING", "scheduler"
    return "Kubernetes API / Workload", "WARNING", "workloads"


def _event_message(bundle: AssessmentBundle, reason: str, cause: str) -> str:
    for event in bundle.context.events:
        if (event.event_type or "").lower() == "warning" and event.reason == reason:
            if _event_cause(event) == cause:
                message = re.sub(r"\s+", " ", (event.message or "").strip())
                if message:
                    return ellipsize(message, 180)
    return f"Warning agregado: {reason}"


def _impact_condition(reason: str, kind: str) -> tuple[str, str]:
    reason_lower = reason.lower()
    kind_lower = kind.lower()
    if "hpa" in reason_lower or "metric" in reason_lower:
        return "ScalingActive=False", "Auto-scaling bloqueado"
    if "probe" in reason_lower:
        return "Healthy=False", "Roteamento ao Pod interrompido"
    if "mount" in reason_lower or "volume" in reason_lower:
        return "VolumeNotMounted=True", "Pod pendente ou sem inicializacao"
    if "image" in reason_lower or "pull" in reason_lower:
        return "ContainerWaiting=True", "Inicializacao do container impedida"
    if "schedul" in reason_lower:
        return "Unschedulable=True", "Pod aguardando node elegivel"
    if "restart" in reason_lower or "backoff" in reason_lower:
        return "CrashLoop=True", "Disponibilidade degradada"
    if kind_lower == "hpa":
        return "ScalingActive=False", "Auto-scaling bloqueado"
    if kind_lower in {"deployment", "statefulset", "daemonset"}:
        return "Available=False", "Capacidade operacional reduzida"
    return "Degraded=True", "Operacao do recurso degradada"


def render_event_chain_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS, validate_locale

    labels = CHARTS_AND_CAPTIONS[validate_locale(locale)]["event_chain_svg"]
    rows = event_chain_rows(bundle)
    cols = ((55, 340), (495, 360), (955, 390))
    headers = (
        ("Causa Raiz / Subsistema", "01 - SUBSISTEMA AFETADO"),
        ("Eventos Warning Agregados", "02 - EVENTOS DO PLANO DE CONTROLE"),
        ("Impacto no Recurso", "03 - IMPACTO FINAL"),
    )
    row_count = max(len(rows), 1)
    row_h, row_gap = 190, 20
    body_top = 288
    height = max(260, body_top + row_count * row_h + (row_count - 1) * row_gap + 70)
    drawing = _canvas("", height, locale)

    drawing.append(drawsvg.Text(
        _t("Cadeia causal de eventos", locale), 30, WIDTH / 2, 66,
        text_anchor="middle", fill=_THEME["text_primary"],
        font_family="DejaVu Sans", font_weight="bold",
    ))
    subtitle = labels["subtitle"]
    subtitle_w = max(470, int(len(subtitle) * 6.5) + 40)
    drawing.append(drawsvg.Rectangle(
        WIDTH / 2 - subtitle_w / 2, 82, subtitle_w, 34, rx=17,
        fill="#FFFFFF", stroke="#CBD5E1", stroke_width=1.2,
    ))
    drawing.append(drawsvg.Text(
        subtitle,
        12, WIDTH / 2, centered_text_y(82, 34, 12),
        text_anchor="middle", fill="#475569", font_family="DejaVu Sans",
    ))

    for (x, col_w), (heading, pill) in zip(cols, headers, strict=True):
        drawing.append(drawsvg.Text(
            heading, 18, x + col_w / 2, 218, text_anchor="middle",
            fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
        ))
        pill_w = min(col_w - 40, len(pill) * 8.2 + 32)
        drawing.append(drawsvg.Rectangle(
            x + col_w / 2 - pill_w / 2, 232, pill_w, 32, rx=16,
            fill="#FFFFFF", stroke="#CBD5E1", stroke_width=1.2,
        ))
        drawing.append(drawsvg.Text(
            pill, 11, x + col_w / 2, centered_text_y(232, 32, 11),
            text_anchor="middle", fill="#475569", font_family="DejaVu Sans",
        ))

    y = body_top
    display_rows = rows or [("", "", 0, [])]
    for reason, cause, count, impacts in display_rows:
        center_y = y + row_h / 2

        if reason:
            subsystem, severity, api_tag = _event_subsystem(reason, cause)
            impact_text = impacts[0] if impacts else _t("Recurso/indisponivel", locale)
            kind, _, resource_name = impact_text.partition("/")
        else:
            subsystem = _t("Nenhum Warning agregado", locale)
            severity = "INFO"
            api_tag = "cluster-events"
            kind, resource_name = "Recurso", "Sem recurso associado"

        # Cause card
        x, col_w = cols[0]
        drawing.append(drawsvg.Rectangle(
            x, y, col_w, row_h, rx=12, fill="#FEF2F2",
            stroke="#FECACA", stroke_width=1.5,
        ))
        badge_w = 72 if severity == "CRITICAL" else 62
        drawing.append(drawsvg.Rectangle(
            x + 18, y + 18, badge_w, 24, rx=6,
            fill="#DC2626" if severity == "CRITICAL" else "#F59E0B",
        ))
        drawing.append(drawsvg.Text(
            labels[{
                "CRITICAL": "critical_badge",
                "WARNING": "warning_badge",
            }.get(severity, "info_badge")], 11, x + 18 + badge_w / 2, y + 35,
            text_anchor="middle", fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
        drawing.append(drawsvg.Rectangle(
            x + 18 + badge_w + 8, y + 18, 82, 24, rx=6, fill="#475569",
        ))
        api_badge = "K8S API" if "API" in subsystem or "Metrics" in subsystem else "K8S"
        drawing.append(drawsvg.Text(
            api_badge, 10, x + 18 + badge_w + 49, y + 35,
            text_anchor="middle", fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
        drawing.append(drawsvg.Rectangle(
            x + col_w - 42, y + 24, 24, 18, rx=3,
            fill="none", stroke="#475569", stroke_width=1.5,
        ))
        drawing.append(drawsvg.Line(
            x + col_w - 39, y + 39, x + col_w - 21, y + 39,
            stroke="#475569", stroke_width=1.5,
        ))
        drawing.append(drawsvg.Text(
            ellipsize(subsystem, 34), 16, x + 18, y + 68,
            fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
        ))
        cause_lines = wrap_text_lines(_t(cause, locale), 43, max_lines=3) if reason else [
            _t("Nenhum Warning agregado", locale),
        ]
        for index, line in enumerate(cause_lines):
            drawing.append(drawsvg.Text(
                line, 13, x + 18, y + 94 + index * 18,
                fill=_THEME["text_secondary"], font_family="DejaVu Sans",
            ))
        tags = (
            f"[ API: {api_tag} ]",
            f"[ Status: {labels['critical_badge'] if severity == 'CRITICAL' else labels['warning_badge']} ]",
            f"[ Subsistema: {subsystem.lower()} ]",
        )
        for index, tag in enumerate(tags if reason else tags[:1]):
            drawing.append(drawsvg.Rectangle(
                x + 18, y + 132 + index * 22, 214 if index == 2 else 188, 20, rx=5,
                fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1,
            ))
            drawing.append(drawsvg.Text(
                tag, 11, x + 27, y + 146 + index * 22,
                fill="#334155", font_family="DejaVu Sans Mono",
            ))

        # Warning card
        x, col_w = cols[1]
        drawing.append(drawsvg.Rectangle(
            x, y, col_w, row_h, rx=12, fill="#FFF7ED",
            stroke="#FDBA74", stroke_width=1.5,
        ))
        drawing.append(drawsvg.Rectangle(x + 18, y + 18, 74, 24, rx=6, fill="#DC2626"))
        drawing.append(drawsvg.Text(
            labels["warning_badge"], 10, x + 55, y + 35, text_anchor="middle",
            fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
        count_text = f"[ x{count} ]"
        count_w = max(56, len(count_text) * 9 + 10)
        drawing.append(drawsvg.Rectangle(
            x + col_w - 18 - count_w, y + 18, count_w, 24, rx=6, fill="#EA580C",
        ))
        drawing.append(drawsvg.Text(
            count_text, 11, x + col_w - 18 - count_w / 2, y + 35,
            text_anchor="middle", fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
        if reason:
            drawing.append(drawsvg.Text(
                ellipsize(reason, 34), 16, x + 18, y + 68,
                fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
            ))
            message_lines = wrap_text_lines(
                _event_message(bundle, reason, cause), 44, max_lines=2,
            )
            for index, line in enumerate(message_lines):
                drawing.append(drawsvg.Text(
                    line, 12, x + 18, y + 94 + index * 17,
                    fill=_THEME["text_secondary"], font_family="DejaVu Sans",
                ))
            tags = (f"[ count: {count} ]", f"[ event: {reason} ]")
            for index, tag in enumerate(tags):
                tag_w = min(col_w - 36, max(150, len(tag) * 7.2 + 14))
                drawing.append(drawsvg.Rectangle(
                    x + 18, y + 132 + index * 23, tag_w, 20, rx=5,
                    fill="#FFFFFF", stroke="#FECACA", stroke_width=1,
                ))
                drawing.append(drawsvg.Text(
                    tag, 11, x + 27, y + 146 + index * 23,
                    fill="#334155", font_family="DejaVu Sans Mono",
                ))
        else:
            drawing.append(drawsvg.Text(
                _t("Nenhum Warning agregado", locale), 16, x + 18, y + 68,
                fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
            ))

        # Impact card
        x, col_w = cols[2]
        drawing.append(drawsvg.Rectangle(
            x, y, col_w, row_h, rx=12, fill="#FEFCE8",
            stroke="#FDE047", stroke_width=1.5,
        ))
        drawing.append(drawsvg.Rectangle(
            x + 18, y + 18, 92, 24, rx=6,
            fill="#F59E0B" if reason else "#94A3B8",
        ))
        drawing.append(drawsvg.Text(
            "DEGRADADO" if reason else "SEM IMPACTO", 10,
            x + 64, y + 35, text_anchor="middle",
            fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
        kind_badge = kind.upper() if reason else "N/A"
        kind_badge_w = max(92, int(len(kind_badge) * 8.2) + 20)
        drawing.append(drawsvg.Rectangle(
            x + 18 + 92 + 10, y + 18, kind_badge_w, 24, rx=6, fill="#475569",
        ))
        drawing.append(drawsvg.Text(
            kind_badge, 10, x + 18 + 92 + 10 + kind_badge_w / 2, y + 35,
            text_anchor="middle",
            fill="#FFFFFF", font_family="DejaVu Sans", font_weight="bold",
        ))
        name_lines = wrap_text_lines(resource_name, 48, max_lines=2)
        for index, name_line in enumerate(name_lines):
            drawing.append(drawsvg.Text(
                name_line, 13, x + 18, y + 68 + index * 18,
                fill=_THEME["text_primary"], font_family="DejaVu Sans Mono", font_weight="bold",
            ))
        condition, effect = _impact_condition(reason, kind)
        drawing.append(drawsvg.Rectangle(
            x + 18, y + 102, col_w - 36, 28, rx=5,
            fill="#FEF9C3", stroke="#E0C96A", stroke_width=1,
        ))
        drawing.append(drawsvg.Text(
            condition, 12, x + 28, y + 121,
            fill="#334155", font_family="DejaVu Sans Mono",
        ))
        effect_lines = wrap_text_lines(effect, 44, max_lines=2)
        for index, line in enumerate(effect_lines):
            drawing.append(drawsvg.Text(
                line, 12, x + 18, y + 146 + index * 17,
                fill=_THEME["text_secondary"], font_family="DejaVu Sans",
            ))
        # Orthogonal arrows in the fixed corridors.
        drawing.append(drawsvg.Line(395, center_y, 477, center_y, stroke="#475569", stroke_width=2.5))
        drawing.append(drawsvg.Lines(
            477, center_y - 6, 495, center_y, 477, center_y + 6, close=True, fill="#475569",
        ))
        drawing.append(drawsvg.Line(855, center_y, 937, center_y, stroke="#475569", stroke_width=2.5))
        drawing.append(drawsvg.Lines(
            937, center_y - 6, 955, center_y, 937, center_y + 6, close=True, fill="#475569",
        ))

        y += row_h + row_gap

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


def _fleet_markers(
    findings: tuple[Any, ...],
    *,
    warn_invalid: bool = True,
) -> list[tuple[str, str, dict[str, float], dict[str, str]]]:
    pattern = re.compile(r"(?:^|,\s*)(valor|P10|P50|P90)=(-?\d+(?:\.\d+)?)([A-Za-z]*)(?=\s*(?:,|$))")
    markers = []
    for finding in findings:
        if finding.category != "MLFLEET":
            continue
        for evidence in finding.evidence:
            if not evidence.description.startswith("Feature:"):
                continue
            feature = evidence.description.split(":", 1)[1].strip()
            matches = pattern.findall(evidence.value or "")
            values = {key: float(number) for key, number, _ in matches}
            if (
                len(matches) != 4
                or len(values) != 4
                or len({unit for _, _, unit in matches}) != 1
                or not all(map(math.isfinite, values.values()))
                or not values["P10"] <= values["P50"] <= values["P90"]
            ):
                if warn_invalid:
                    logger.warning("Evidência MLFLEET inválida para %s (%s)", finding.workload, feature)
                continue
            markers.append((
                finding.workload or "", feature, values,
                {key: f"{number}{unit}" for key, number, unit in matches},
            ))
    return markers


def render_ml_insights_png(
    bundle: AssessmentBundle | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    from kubeoptix_core_ai.ml.features import (
        FEATURE_NAMES,
        infer_workload_role,
        is_clustering_eligible,
    )
    from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS, validate_locale

    chart_text = CHARTS_AND_CAPTIONS[validate_locale(locale)]["section14"]
    findings = _bundle_findings(bundle)
    workloads = _bundle_workloads(bundle)
    by_name = {workload.name: workload for workload in workloads}
    groups = _ml_clusters(findings)
    clustered = {name for names in groups for name in names}
    continuous_count = sum(is_clustering_eligible(workload) for workload in workloads)
    other_names = [workload.name for workload in workloads if workload.name not in clustered]
    anomaly_scores = {
        finding.workload: next(
            (match.group(1) for item in finding.evidence if item.value
             if (match := re.search(r"decision_function=(-?\d+(?:\.\d+)?)", item.value))),
            "n/d",
        )
        for finding in findings
        if finding.category == "MLANOM" and finding.workload
    }

    subtitle = _t(
        "Grupos K-Means e sinais estatísticos; hipóteses para investigação, não defeitos confirmados.",
        locale,
    )
    subtitle_lines = wrap_text_lines(_t(subtitle, locale), 118, max_lines=2)
    upper_top = 104 + 20 * (len(subtitle_lines) - 1)
    upper_x, panel_w, panel_pad = 40, 1320, 20
    cluster_gap = 16
    cluster_rows = [groups[index:index + 3] for index in range(0, len(groups), 3)]
    if len(cluster_rows) > 1 and len(cluster_rows[-1]) == 1:
        cluster_rows[-1].insert(0, cluster_rows[-2].pop())
    content_w = panel_w - panel_pad * 2
    cluster_colors = [
        "#{:02X}{:02X}{:02X}".format(
            *(round(component * 255) for component in colorsys.hls_to_rgb(index / len(groups), 0.88, 0.65))
        )
        for index in range(len(groups))
    ]
    if groups:
        legend_items = [
            (chart_text["kmeans_leg_group"].format(n=index) + f" ({len(names)})",
             cluster_colors[index - 1], "#94A3B8")
            for index, names in enumerate(groups, 1) if len(names) > 1
        ]
        legend_items.append((chart_text["kmeans_leg_singleton"], "#F1F5F9", "#64748B"))
    else:
        legend_items = [(chart_text["kmeans_leg_outside"], "#EFF6FF", "none")]
    legend_rows: list[list[tuple[str, str, str]]] = [[]]
    legend_width = 0.0
    for item in legend_items:
        item_width = 34 + len(item[0]) * 7.5
        if legend_rows[-1] and legend_width + item_width > content_w:
            legend_rows.append([])
            legend_width = 0
        legend_rows[-1].append(item)
        legend_width += item_width
    legend_height = len(legend_rows) * 28

    def pills(names: list[str], width: float) -> list[tuple[list[str], str]]:
        result = []
        for name in names:
            score = anomaly_scores.get(name)
            badge = _t("Anomalia ({score})", locale).format(score=score) if score else ""
            chip_space = width - (_anomaly_badge_width(badge) + 8 if badge else 0)
            chars = int((chip_space - 18) / (12 * _MONO_CHAR_W))
            result.append((wrap(f"• {name}", chars, break_on_hyphens=False), badge))
        return result

    rows = []
    for row in cluster_rows:
        card_w = (content_w - cluster_gap * (len(row) - 1)) / len(row)
        cards = [(names, pills(names, card_w - 28)) for names in row]
        row_height = 48 + max(_ml_pills_height(items) for _, items in cards)
        rows.append((card_w, row_height, cards))
    other_pills = pills(other_names, content_w)
    upper_height = max(
        124,
        52 + legend_height + sum(row_height + 14 for _, row_height, _ in rows)
        + (28 + _ml_pills_height(other_pills) if other_pills else 0)
        + (28 if not groups and not other_names else 0) + 92,
    )
    fleet_markers = _fleet_markers(findings)
    fleet_top = upper_top + upper_height + 18
    fleet_height = 86 + 145 * len(fleet_markers) + 20 if fleet_markers else 0
    height = (fleet_top + fleet_height if fleet_markers else upper_top + upper_height) + 44
    drawing = _canvas(_t("Insights estatísticos e ML", locale), height, locale, subtitle)

    drawing.append(drawsvg.Rectangle(
        upper_x, upper_top, panel_w, upper_height, rx=10,
        fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1.5,
    ))
    drawing.append(drawsvg.Text(
        _t("Clusters de Perfil de Recursos (K-Means & Isolation Forest)", locale),
        19, upper_x + panel_pad, upper_top + 34, fill=_THEME["text_primary"],
        font_family="DejaVu Sans", font_weight="bold",
    ))
    y = upper_top + 52
    for legend_row in legend_rows:
        x = upper_x + panel_pad
        for label, fill, stroke in legend_row:
            drawing.append(drawsvg.Rectangle(x, y, 14, 14, rx=3, fill=fill, stroke=stroke))
            drawing.append(drawsvg.Text(
                label, 12, x + 20, y + 12,
                fill=_THEME["text_secondary"], font_family="DejaVu Sans",
            ))
            x += 34 + len(label) * 7.5
        y += 28
    cluster_index = 0
    for card_w, row_height, cards in rows:
        for column, (names, items) in enumerate(cards):
            cluster_index += 1
            x = upper_x + panel_pad + column * (card_w + cluster_gap)
            drawing.append(drawsvg.Rectangle(
                x, y, card_w, row_height, rx=10,
                fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1.2,
            ))
            roles = sorted({infer_workload_role(by_name[name]) for name in names if name in by_name})
            cluster_label = _t("Cluster {index}", locale).format(index=cluster_index)
            if roles:
                cluster_label += f" · {'/'.join(roles)}"
            drawing.append(drawsvg.Text(
                ellipsize(cluster_label, 42), 15, x + 14, y + 27,
                fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
            ))
            fill = "#F1F5F9" if len(names) == 1 else cluster_colors[cluster_index - 1]
            stroke = "#64748B" if len(names) == 1 else "#94A3B8"
            _draw_ml_pills(drawing, x + 14, y + 39, items, fill=fill, stroke=stroke)
        y += row_height + 14

    if not groups and not other_names:
        drawing.append(drawsvg.Text(
            _t("Nenhum workload agrupado por K-Means.", locale), 14,
            upper_x + panel_pad, y + 20, fill=_THEME["text_secondary"],
            font_family="DejaVu Sans",
        ))
    if other_pills:
        other_y = y + 4
        drawing.append(drawsvg.Text(
            _t("Workloads fora dos clusters:", locale), 13, upper_x + panel_pad, other_y,
            fill=_THEME["text_secondary"], font_family="DejaVu Sans", font_weight="bold",
        ))
        _draw_ml_pills(drawing, upper_x + panel_pad, other_y + 12, other_pills)
    note_y = upper_top + upper_height - 72
    drawing.append(drawsvg.Text(
        _t("Workloads contínuos avaliados: {count}.", locale).format(count=continuous_count),
        12, upper_x + panel_pad, note_y, fill=_THEME["text_muted"], font_family="DejaVu Sans",
    ))
    drawing.append(drawsvg.Text(
        chart_text["kmeans_features_note"], 11, upper_x + panel_pad, note_y + 18,
        fill="#64748B", font_family="DejaVu Sans",
    ))
    for index, line in enumerate(wrap(", ".join(FEATURE_NAMES), 175, break_long_words=False)):
        drawing.append(drawsvg.Text(
            line, 10, upper_x + panel_pad, note_y + 34 + index * 14,
            fill="#64748B", font_family="DejaVu Sans Mono",
        ))
    if fleet_markers:
        _draw_fleet_panel(drawing, fleet_top, fleet_height, fleet_markers, locale)
    _footer(drawing, "Análise estatística local", locale)
    save_drawing(drawing, output_path)


def _ml_pills_height(items: list[tuple[list[str], str]]) -> int:
    return sum(34 + 16 * (len(lines) - 1) for lines, _ in items)


def _anomaly_badge_width(label: str) -> float:
    return len(label) * 6.7 + 18


def _draw_ml_pills(
    drawing: drawsvg.Drawing, x: float, y: float, items: list[tuple[list[str], str]],
    *, fill: str = "#EFF6FF", stroke: str = "none",
) -> None:
    for lines, badge in items:
        height = 25 + 16 * (len(lines) - 1)
        width = max(92, max(map(len, lines)) * 12 * _MONO_CHAR_W + 18)
        drawing.append(drawsvg.Rectangle(x, y, width, height, rx=12, fill=fill, stroke=stroke))
        for index, line in enumerate(lines):
            drawing.append(drawsvg.Text(
                line, 12, x + 9, centered_text_y(y + 16 * index, 25, 12),
                fill="#1D4ED8", font_family="DejaVu Sans Mono",
            ))
        if badge:
            badge_x, badge_y = x + width + 8, y + (height - 25) / 2
            badge_w = _anomaly_badge_width(badge)
            drawing.append(drawsvg.Rectangle(
                badge_x, badge_y, badge_w, 25, rx=12, fill="#FFF7ED",
                stroke="#EA580C", stroke_width=1,
            ))
            drawing.append(drawsvg.Text(
                badge, 11, badge_x + badge_w / 2, centered_text_y(badge_y, 25, 11),
                fill="#9A3412", font_family="DejaVu Sans", text_anchor="middle",
            ))
        y += height + 9


def _draw_fleet_panel(
    drawing: drawsvg.Drawing,
    top: float,
    height: float,
    markers: list[tuple[str, str, dict[str, float], dict[str, str]]],
    locale: str,
) -> None:
    from kubeoptix_core_ai.report.i18n import CHARTS_AND_CAPTIONS, validate_locale

    chart_text = CHARTS_AND_CAPTIONS[validate_locale(locale)]["section14"]
    panel_x, panel_w, panel_pad = 40, 1320, 20
    drawing.append(drawsvg.Rectangle(
        panel_x, top, panel_w, height, rx=10,
        fill="#FFFFFF", stroke="#E2E8F0", stroke_width=1.5,
    ))
    drawing.append(drawsvg.Text(
        _t("Posicionamento na Frota (Percentis P10 / P50 / P90)", locale),
        19, panel_x + panel_pad, top + 34,
        fill=_THEME["text_primary"], font_family="DejaVu Sans", font_weight="bold",
    ))
    legend_y = top + 50
    legend_x = 64
    for kind, key in (
        ("band", "fleet_leg_band"), ("median", "fleet_leg_median"),
        ("outlier", "fleet_leg_outlier"), ("deviation", "fleet_leg_deviation"),
    ):
        if kind == "band":
            drawing.append(drawsvg.Rectangle(legend_x, legend_y, 18, 14, fill="#DBEAFE", stroke="#93C5FD"))
        elif kind == "median":
            drawing.append(drawsvg.Line(legend_x + 9, legend_y, legend_x + 9, legend_y + 14, stroke="#1D4ED8", stroke_width=2.5))
        elif kind == "outlier":
            drawing.append(drawsvg.Circle(legend_x + 9, legend_y + 7, 5, fill="#EA580C"))
        else:
            drawing.append(drawsvg.Rectangle(legend_x, legend_y + 4, 18, 6, fill="#F97316"))
        label = chart_text[key]
        drawing.append(drawsvg.Text(label, 12, legend_x + 25, legend_y + 12, fill="#475569", font_family="DejaVu Sans"))
        legend_x += 45 + len(label) * 7.5
    axis_left, axis_right = panel_x + 300, panel_x + panel_w - 150
    for index, (workload, feature, values, texts) in enumerate(markers):
        row_top = top + 82 + index * 145
        metric = feature
        if feature.startswith("cpu_"):
            metric = "CPU"
        elif feature.startswith("mem_"):
            metric = _t("Memória", locale)
        drawing.append(drawsvg.Text(
            ellipsize(f"{metric} · {workload}", 80), 14,
            panel_x + panel_pad, row_top + 20, fill=_THEME["text_primary"],
            font_family="DejaVu Sans", font_weight="bold",
        ))
        if feature.endswith("_usage_request_ratio"):
            drawing.append(drawsvg.Text(
                _t("Razão uso/request", locale), 12, panel_x + panel_pad, row_top + 42,
                fill=_THEME["text_secondary"], font_family="DejaVu Sans",
            ))
        low = min(values.values())
        high = max(values.values())

        def scale(value: float) -> float:
            fraction = (value - low) / (high - low) if high > low else 0.5
            return axis_left + (axis_right - axis_left) * fraction

        line_y = row_top + 61
        drawing.append(drawsvg.Line(
            axis_left, line_y, axis_right, line_y, stroke="#E2E8F0",
            stroke_width=2, stroke_linecap="round",
        ))
        keys = ("P10", "P50", "P90")
        positions = [scale(values[key]) for key in keys]
        p10_x, _, p90_x = positions
        if p90_x > p10_x:
            drawing.append(drawsvg.Rectangle(p10_x, line_y - 10, p90_x - p10_x, 20, fill="#DBEAFE"))
        if values["P10"] == values["P50"] == values["P90"]:
            drawing.append(drawsvg.Text(
                f"P10/P50/P90 = {texts['P50']}", 11, positions[1], line_y - 20,
                fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
                font_weight="bold", text_anchor="middle",
            ))
        else:
            labels = [f"{key} {texts[key]}" for key in keys]
            close_left = abs(positions[1] - positions[0]) < 52
            close_right = abs(positions[2] - positions[1]) < 52
            for index_label, (label, x) in enumerate(zip(labels, positions, strict=True)):
                below = index_label == 1 and close_left
                anchor = "end" if index_label == 0 and close_left else (
                    "start" if index_label == 2 and close_right else "middle"
                )
                drawing.append(drawsvg.Text(
                    label, 11, x, line_y + 26 if below else line_y - 20,
                    fill=_THEME["text_primary"], font_family="DejaVu Sans Mono",
                    font_weight="bold", text_anchor=anchor,
                ))
        # Draw P50 last so it stays visible when two or more percentiles coincide.
        for x, color in ((p10_x, "#94A3B8"), (p90_x, "#94A3B8"), (positions[1], "#1D4ED8")):
            drawing.append(drawsvg.Line(
                x, line_y - 13, x, line_y + 13, stroke=color, stroke_width=2,
            ))
        value_x = scale(values["valor"])
        drawing.append(drawsvg.Rectangle(
            min(value_x, positions[1]), line_y + 11, abs(value_x - positions[1]), 6,
            fill="#F97316",
        ))
        drawing.append(drawsvg.Line(
            value_x, line_y - 18, value_x, line_y + 18,
            stroke="#EA580C", stroke_width=2,
        ))
        drawing.append(drawsvg.Circle(value_x, line_y, 8, fill="#EA580C", stroke="#FFFFFF", stroke_width=2))
        value_label = f"Workload: {ellipsize(workload, 52)} · {texts['valor']}"
        half_label = len(value_label) * 11 * _MONO_CHAR_W / 2
        label_value_x = min(max(value_x, axis_left + half_label), axis_right - half_label)
        if abs(value_x - label_value_x) > 2:
            drawing.append(drawsvg.Line(
                value_x, line_y + 18, label_value_x, line_y + 39,
                stroke="#EA580C", stroke_width=1,
            ))
        drawing.append(drawsvg.Text(
            value_label, 11, label_value_x, line_y + 51, fill="#9A3412",
            font_family="DejaVu Sans Mono", font_weight="bold", text_anchor="middle",
        ))
