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
    algorithms: dict[str, tuple[str, ...]]


def build_certificate_dashboard(
    assessments: tuple[CertificateAssessment, ...], now: datetime,
) -> CertificateDashboard:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    quantum = dict.fromkeys(("QUANTUM_SAFE", "QUANTUM_HYBRID", "QUANTUM_VULNERABLE", "QUANTUM_LEGACY", "QUANTUM_UNKNOWN"), 0)
    expiration = dict.fromkeys(("Expired", "0–7 days", "8–30 days", "31–60 days", "61–90 days", "More than 90 days", "Unknown"), 0)
    by_namespace: dict[str, list[CertificateAssessment]] = {}
    algorithms: dict[str, set[str]] = {status: set() for status in quantum}
    for assessment in assessments:
        status = assessment.quantum_resistance.value
        status = status if status in quantum else "QUANTUM_UNKNOWN"
        quantum[status] += 1
        algorithms[status].update(
            algorithm.strip()
            for algorithm in (
                assessment.certificate.public_key_algorithm,
                assessment.certificate.signature_algorithm,
            )
            if algorithm and algorithm.strip()
        )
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
    return CertificateDashboard(
        len(assessments), quantum, expiration, tuple(namespaces),
        {status: tuple(sorted(values, key=lambda value: (value.casefold(), value))) for status, values in algorithms.items()},
    )


def render_certificate_dashboard(
    data: CertificateDashboard, path: Path, locale: str,
) -> None:
    import drawsvg

    from kubeoptix_core_ai.visualization.png._drawsvg import ellipsize, report_canvas, save_drawing
    from kubeoptix_core_ai.visualization.png.composition import _draw_ring

    t = lambda text: certificate_message(text, locale)
    drawing = report_canvas(640)
    drawing.append(drawsvg.Text(t("Digital Certificate Security & Quantum Readiness"), x=40, y=37, font_size=25, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Executive dashboard · Certificate classification and post-quantum readiness"), x=40, y=66, font_size=15, fill="#64748B"))

    vulnerable = data.quantum["QUANTUM_VULNERABLE"]
    expired = data.expiration["Expired"]

    def percent(count: int) -> str:
        value = count / data.total * 100 if data.total else 0
        if 0 < value < 0.1:
            return "<0.1%"
        return f"{value:.1f}".removesuffix(".0") + "%"

    for index, (label, value, color) in enumerate((
        ("Total certificates", data.total, "#2563EB"),
        ("Post-quantum vulnerability", vulnerable, "#EA580C"),
        ("Expired certificates", expired, "#DC2626" if expired else "#10B981"),
    )):
        x = 40 + index * 451
        drawing.append(drawsvg.Rectangle(x, 95, 418, 110, rx=10, fill="#F8FAFC", stroke="#E2E8F0"))
        drawing.append(drawsvg.Text(t(label).upper(), x=x + 20, y=124, font_size=14, fill="#64748B"))
        drawing.append(drawsvg.Text(str(value), x=x + 20, y=159, font_size=28, fill=color, font_weight="bold"))
        drawing.append(drawsvg.Text(percent(value), x=x + 20, y=184, font_size=13, fill=color))

    for x in (40, 716):
        drawing.append(drawsvg.Rectangle(x, 230, 644, 370, rx=10, fill="#FFFFFF", stroke="#E2E8F0"))
    drawing.append(drawsvg.Text(t("Quantum readiness"), x=64, y=264, font_size=21, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Algorithm classification"), x=64, y=288, font_size=14, fill="#64748B"))
    categories = (
        ("QUANTUM_SAFE", t("Quantum-Safe"), "#10B981"),
        ("QUANTUM_VULNERABLE", t("Quantum-Vulnerable"), "#F97316"),
        ("QUANTUM_HYBRID", t("Hybrid"), "#2563EB"),
        ("QUANTUM_LEGACY", t("Legacy"), "#A16207"),
        ("QUANTUM_UNKNOWN", t("Unknown"), "#94A3B8"),
    )
    _draw_ring(
        drawing, 180, 424, 75, 30,
        [data.quantum[key] for key, _, _ in categories],
        [color for _, _, color in categories],
    )
    drawing.append(drawsvg.Text(str(data.total), x=180, y=430, font_size=29, fill="#0F172A", font_weight="bold", text_anchor="middle"))
    drawing.append(drawsvg.Text(t("Total"), x=180, y=451, font_size=13, fill="#64748B", text_anchor="middle"))

    visible = [item for item in categories if item[0] in ("QUANTUM_SAFE", "QUANTUM_VULNERABLE") or data.quantum[item[0]]]
    for index, (key, label, color) in enumerate(visible):
        y = 326 + index * 49
        count = data.quantum[key]
        drawing.append(drawsvg.Circle(312, y - 5, 6, fill=color))
        drawing.append(drawsvg.Text(f"{label}: {count} ({percent(count)})", x=327, y=y, font_size=15, fill="#0F172A", font_weight="bold"))
        algorithm_text = ", ".join(data.algorithms[key]) or (t("Unknown") if count else "—")
        drawing.append(drawsvg.Text(
            ellipsize(f"{t('Algorithms')}: {algorithm_text}", 43),
            x=327, y=y + 19, font_size=12, fill="#64748B",
        ))

    drawing.append(drawsvg.Text(t("Expiration window"), x=740, y=264, font_size=21, fill="#0F172A", font_weight="bold"))
    drawing.append(drawsvg.Text(t("Time remaining until certificate expiration"), x=740, y=288, font_size=14, fill="#64748B"))
    windows = (
        (t("Up to 30 days"), data.expiration["0–7 days"] + data.expiration["8–30 days"], "#DC2626"),
        (t("31–60 days"), data.expiration["31–60 days"], "#F97316"),
        (t("61–90 days"), data.expiration["61–90 days"], "#F59E0B"),
        (t("Over 90 days"), data.expiration["More than 90 days"], "#10B981"),
    )
    max_count = max((count for _, count, _ in windows), default=0)
    for index, (label, count, color) in enumerate(windows):
        y = 322 + index * 57
        drawing.append(drawsvg.Text(label, x=740, y=y, font_size=14, fill="#0F172A"))
        drawing.append(drawsvg.Rectangle(740, y + 9, 490, 16, rx=5, fill="#E2E8F0"))
        if count:
            drawing.append(drawsvg.Rectangle(740, y + 9, 490 * count / max_count, 16, rx=5, fill=color))
        drawing.append(drawsvg.Text(str(count), x=1335, y=y + 23, font_size=14, fill="#0F172A", text_anchor="end"))
    drawing.append(drawsvg.Text(
        f"{t('Expired')}: {expired}  ·  {t('Unknown expiration')}: {data.expiration['Unknown']}",
        x=740, y=570, font_size=13, fill="#64748B",
    ))
    path.parent.mkdir(parents=True, exist_ok=True)
    save_drawing(drawing, path)
