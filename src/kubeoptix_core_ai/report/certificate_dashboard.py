"""Compact certificate dashboard for the Markdown report."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from kubeoptix_core_ai.models.certificate import CertificateAssessment
from kubeoptix_core_ai.report.i18n import certificate_message

QUANTUM_COLORS = {
    "QUANTUM_SAFE": "#20a15a",
    "QUANTUM_HYBRID": "#2775cf",
    "QUANTUM_VULNERABLE": "#d62727",
    "QUANTUM_LEGACY": "#c07116",
    "QUANTUM_UNKNOWN": "#818181",
}


@dataclass(frozen=True)
class CertificateDashboard:
    total: int
    quantum: dict[str, int]
    expiration: dict[str, int]
    namespaces: tuple[tuple[str, int, int, str], ...]


def build_certificate_dashboard(
    assessments: tuple[CertificateAssessment, ...], now: datetime,
) -> CertificateDashboard:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    quantum = dict.fromkeys(("QUANTUM_SAFE", "QUANTUM_HYBRID", "QUANTUM_VULNERABLE", "QUANTUM_LEGACY", "QUANTUM_UNKNOWN"), 0)
    expiration = dict.fromkeys(("Expired", "0–7 days", "8–30 days", "31–60 days", "61–90 days", "More than 90 days", "Unknown"), 0)
    by_namespace: dict[str, list[CertificateAssessment]] = {}
    for assessment in assessments:
        status = assessment.quantum_resistance.value
        quantum[status if status in quantum else "QUANTUM_UNKNOWN"] += 1
        not_after = assessment.certificate.not_after
        if not_after is None:
            window = "Unknown"
        else:
            if not_after.tzinfo is None:
                not_after = not_after.replace(tzinfo=timezone.utc)
            days = (not_after - now).total_seconds() / 86400
            window = (
                "Expired" if days < 0 else
                "0–7 days" if days <= 7 else
                "8–30 days" if days <= 30 else
                "31–60 days" if days <= 60 else
                "61–90 days" if days <= 90 else "More than 90 days"
            )
        expiration[window] += 1
        by_namespace.setdefault(assessment.certificate.namespace, []).append(assessment)

    rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNKNOWN": 4}
    namespaces = []
    for name, items in by_namespace.items():
        counts = Counter(item.risk.value for item in items)
        risk = min(counts, key=rank.__getitem__)
        namespaces.append((
            name,
            sum(item.quantum_resistance.value == "QUANTUM_VULNERABLE" for item in items),
            sum(item.lifecycle_status.value == "EXPIRED" for item in items),
            risk,
        ))
    namespaces.sort(key=lambda row: (rank[row[3]], -row[1], -row[2], row[0]))
    return CertificateDashboard(len(assessments), quantum, expiration, tuple(namespaces))


def render_certificate_dashboard(
    data: CertificateDashboard, path: Path, locale: str,
) -> None:
    import drawsvg

    from kubeoptix_core_ai.visualization.png._drawsvg import REPORT_WIDTH, report_canvas, save_drawing

    t = lambda text: certificate_message(text, locale)
    left, width = 48, REPORT_WIDTH - 96
    rows = data.namespaces[:4]
    table_top = 436
    height = table_top + max(len(rows), 1) * 30 + 34
    drawing = report_canvas(height)
    drawing.append(drawsvg.Text(t("Digital Certificate Security"), x=left, y=40, font_size=26, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Certificate assessment overview"), x=left, y=68, font_size=15, fill="#64748B"))
    tile_w = (width - 2 * 24) / 3
    for index, (label, value, color) in enumerate((
        ("Certificates identified", data.total, "#0F172A"),
        ("Quantum vulnerable", data.quantum["QUANTUM_VULNERABLE"], "#DC2626"),
        ("Expired", data.expiration["Expired"], "#EA580C"),
    )):
        x = left + index * (tile_w + 24)
        drawing.append(drawsvg.Rectangle(x, 88, tile_w, 84, rx=12, fill="#F8FAFC", stroke="#E2E8F0", stroke_width=1.5))
        drawing.append(drawsvg.Text(t(label), x=x + 18, y=116, font_size=15, fill="#64748B"))
        drawing.append(drawsvg.Text(str(value), x=x + 18, y=156, font_size=32, fill=color, font_weight="bold"))
    drawing.append(drawsvg.Text(t("Quantum readiness distribution"), x=left, y=212, font_size=20, fill="#0F172A", font_weight="bold"))
    labels = ("Quantum safe", "Hybrid", "Quantum vulnerable", "Legacy", "Unknown")
    colors = tuple(QUANTUM_COLORS[key] for key in data.quantum)
    drawing.append(drawsvg.Rectangle(left, 226, width, 28, rx=6, fill="#F1F5F9"))
    bar_x = left
    for count, color in zip(data.quantum.values(), colors, strict=True):
        segment = width * count / data.total if data.total else 0
        if segment:
            drawing.append(drawsvg.Rectangle(bar_x, 226, segment, 28, fill=color))
        bar_x += segment
    for index, (label, count, color) in enumerate(zip(labels, data.quantum.values(), colors, strict=True)):
        x = left + (index % 3) * (width / 3)
        y = 284 + (index // 3) * 28
        drawing.append(drawsvg.Rectangle(x, y - 12, 14, 14, rx=3, fill=color))
        drawing.append(drawsvg.Text(f"{t(label)} · {count}", x=x + 22, y=y, font_size=15, fill="#0F172A"))
    drawing.append(drawsvg.Text(t("Namespace risk"), x=left, y=372, font_size=20, fill="#0F172A", font_weight="bold"))
    columns = (left, 640, 960, 1200)
    for x, label in zip(columns, ("Namespace", t("Quantum vulnerable"), t("Expired"), t("Risk")), strict=True):
        drawing.append(drawsvg.Text(label, x=x, y=404, font_size=15, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Line(left, 414, left + width, 414, stroke="#E2E8F0", stroke_width=1.5))
    for index, (name, vulnerable, expired, risk) in enumerate(rows):
        y = table_top + index * 30
        display_name = name if len(name) <= 60 else name[:57] + "..."
        values = (display_name, str(vulnerable), str(expired), t(risk.title()))
        for column, (x, value) in enumerate(zip(columns, values, strict=True)):
            emphasis = column == 3 and risk in ("HIGH", "CRITICAL")
            drawing.append(drawsvg.Text(value, x=x, y=y, font_size=15, fill="#DC2626" if emphasis else "#0F172A"))
    drawing.append(drawsvg.Text(
        t("Risk is the highest certificate risk in this namespace."), x=left, y=height - 16, font_size=13, fill="#64748B",
    ))
    path.parent.mkdir(parents=True, exist_ok=True)
    save_drawing(drawing, path)
