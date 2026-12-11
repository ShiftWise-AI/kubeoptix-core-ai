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
    from kubeoptix_core_ai.visualization.png._mpl import save_figure
    from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
    from matplotlib import pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    t = lambda text: certificate_message(text, locale)
    theme = KUBEOPTIX_THEME
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=200, facecolor=theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.set_position((0, 0, 1, 1))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((1, 1), 98, 98, boxstyle="round,pad=0.1,rounding_size=2",
                                edgecolor=theme["grid"], facecolor=theme["bg"], linewidth=1))

    def text(x: float, y: float, value: str, *, size: int = 9, color: str = theme["text_primary"], weight: str = "normal", align: str = "left") -> None:
        ax.text(x, y, value, color=color, fontsize=size, weight=weight, va="center", ha=align)

    text(3, 96, t("Digital Certificate Security"), size=12, weight="bold")
    text(3, 93, t("Certificate assessment overview"), size=8, color=theme["text_secondary"])
    for x, label, value, color in (
        (4, "Certificates identified", data.total, theme["text_primary"]),
        (38, "Quantum vulnerable", data.quantum["QUANTUM_VULNERABLE"], theme["critical"]),
        (72, "Expired", data.expiration["Expired"], theme["best_effort"]),
    ):
        text(x, 88, t(label), size=8, color=theme["text_secondary"])
        text(x, 84, str(value), size=16, color=color, weight="bold")
    ax.plot([3, 97], [80, 80], color=theme["grid"], linewidth=.6)
    text(3, 77, t("Quantum readiness distribution"), size=10, weight="bold")
    colors = tuple(QUANTUM_COLORS[key] for key in data.quantum)
    labels = ("Quantum safe", "Hybrid", "Quantum vulnerable", "Legacy", "Unknown")
    left = 3.0
    for count, color in zip(data.quantum.values(), colors, strict=True):
        width = 94 * count / data.total if data.total else 0
        if width:
            ax.barh(73, width, left=left, height=1.5, color=color)
        left += width
    for index, (label, count, color) in enumerate(zip(labels, data.quantum.values(), colors, strict=True)):
        x, y = (3 if index % 2 == 0 else 51), 69 - (index // 2) * 3
        ax.scatter([x + .6], [y], color=color, s=35, marker="s")
        text(x + 2, y, f"{t(label)} · {count}", size=8)
    ax.plot([3, 97], [60, 60], color=theme["grid"], linewidth=.6)
    text(3, 57, t("Certificate expiration"), size=10, weight="bold")
    max_count = max(data.expiration.values(), default=0)
    for index, ((label, count), color) in enumerate(zip(
        data.expiration.items(),
        ("#dc2929", "#ed5e1b", "#dd8100", "#e7b800", "#72829b", "#557264", "#777777"),
        strict=True,
    )):
        y = 53 - index * 3.5
        text(3, y, t(label), size=8)
        text(97, y, str(count), size=8, align="right")
        ax.barh(y - 1.4, 94, left=3, height=.65, color=theme["track_bg"])
        if max_count:
            ax.barh(y - 1.4, 94 * count / max_count, left=3, height=.65, color=color)
    ax.plot([3, 97], [28, 28], color=theme["grid"], linewidth=.6)
    text(3, 25.5, t("Namespace risk"), size=10, weight="bold")
    text(3, 22, "Namespace", size=8, weight="bold")
    text(53, 22, t("Quantum vulnerable"), size=8, align="right", weight="bold")
    text(75, 22, t("Expired"), size=8, align="right", weight="bold")
    text(80, 22, t("Risk"), size=8, weight="bold")
    for index, (name, vulnerable, expired, risk) in enumerate(data.namespaces[:4]):
        y = 19 - index * 3
        text(3, y, name if len(name) <= 34 else name[:31] + "...", size=8)
        text(53, y, str(vulnerable), size=8, align="right")
        text(75, y, str(expired), size=8, align="right")
        text(80, y, t(risk.title()), size=8, color=theme["critical"] if risk in ("HIGH", "CRITICAL") else theme["text_primary"])
        ax.plot([3, 97], [y - 1.5, y - 1.5], color=theme["grid"], linewidth=.5)
    text(3, 4, t("Risk is the highest certificate risk in this namespace."), size=7, color=theme["text_secondary"])
    path.parent.mkdir(parents=True, exist_ok=True)
    save_figure(fig, path)
    plt.close(fig)
