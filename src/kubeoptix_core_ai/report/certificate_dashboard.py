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

    from kubeoptix_core_ai.visualization.png._drawsvg import report_canvas, save_drawing

    t = lambda text: certificate_message(text, locale)
    drawing = report_canvas()
    drawing.append(drawsvg.Text(t("Digital Certificate Security"), x=50, y=65, font_size=36, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Certificate assessment overview"), x=50, y=110, font_size=22, fill="#64748B"))
    for x, label, value, color in (
        (50, "Certificates identified", data.total, "#0F172A"),
        (550, "Quantum vulnerable", data.quantum["QUANTUM_VULNERABLE"], "#DC2626"),
        (1050, "Expired", data.expiration["Expired"], "#EA580C"),
    ):
        drawing.append(drawsvg.Text(t(label), x=x, y=170, font_size=22, fill="#64748B"))
        drawing.append(drawsvg.Text(str(value), x=x, y=230, font_size=44, fill=color, font_weight="bold"))
    drawing.append(drawsvg.Text(t("Quantum readiness distribution"), x=50, y=320, font_size=28, fill="#0F172A", font_weight="bold"))
    labels = ("Quantum safe", "Hybrid", "Quantum vulnerable", "Legacy", "Unknown")
    left = 50
    for count, color in zip(data.quantum.values(), (QUANTUM_COLORS[key] for key in data.quantum), strict=True):
        width = 1500 * count / data.total if data.total else 0
        if width:
            drawing.append(drawsvg.Rectangle(left, 350, width, 40, fill=color))
        left += width
    for index, (label, count, color) in enumerate(zip(labels, data.quantum.values(), (QUANTUM_COLORS[key] for key in data.quantum), strict=True)):
        x = 50 + (index % 3) * 500
        y = 450 + (index // 3) * 60
        drawing.append(drawsvg.Rectangle(x, y - 15, 20, 20, fill=color))
        drawing.append(drawsvg.Text(f"{t(label)} · {count}", x=x + 30, y=y, font_size=20, fill="#0F172A"))
    drawing.append(drawsvg.Text(t("Namespace risk"), x=50, y=600, font_size=28, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text("Namespace", x=50, y=650, font_size=20, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Quantum vulnerable"), x=650, y=650, font_size=20, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Expired"), x=1050, y=650, font_size=20, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Risk"), x=1300, y=650, font_size=20, fill="#0F172A", font_weight="bold"))
    for index, (name, vulnerable, expired, risk) in enumerate(data.namespaces[:4]):
        y = 700 + index * 45
        display_name = name if len(name) <= 34 else name[:31] + "..."
        drawing.append(drawsvg.Text(display_name, x=50, y=y, font_size=18, fill="#0F172A"))
        drawing.append(drawsvg.Text(str(vulnerable), x=650, y=y, font_size=18, fill="#0F172A"))
        drawing.append(drawsvg.Text(str(expired), x=1050, y=y, font_size=18, fill="#0F172A"))
        drawing.append(drawsvg.Text(t(risk.title()), x=1300, y=y, font_size=18, fill="#DC2626" if risk in ("HIGH", "CRITICAL") else "#0F172A"))
    drawing.append(drawsvg.Text(t("Risk is the highest certificate risk in this namespace."), x=50, y=870, font_size=16, fill="#64748B"))
    path.parent.mkdir(parents=True, exist_ok=True)
    save_drawing(drawing, path)
