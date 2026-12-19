"""Novos gráficos editoriais do relatório, renderizados exclusivamente em PNG."""

from __future__ import annotations

from pathlib import Path

import drawsvg

from kubeoptix_core_ai.report.i18n import translate_report
from kubeoptix_core_ai.visualization.chart_theme import KUBEOPTIX_THEME
from kubeoptix_core_ai.visualization.models import ChartDataset, CompositionDataset, FlowchartDataset
from kubeoptix_core_ai.visualization.png._drawsvg import save_drawing


def _canvas(title: str, row_count: int, locale: str = "pt-BR") -> drawsvg.Drawing:
    height = max(900, 180 + row_count * 90 + 120)
    drawing = drawsvg.Drawing(1600, height, origin=(0, 0))
    drawing.append(drawsvg.Rectangle(0, 0, 1600, height, fill="#FFFFFF"))
    drawing.append(drawsvg.Text(
        translate_report(title, locale),
        x=60,
        y=75,
        font_size=36,
        font_family="DejaVu Sans",
        font_weight="bold",
        fill=KUBEOPTIX_THEME["text_primary"],
    ))
    return drawing


def _footer(drawing: drawsvg.Drawing, text: str, locale: str) -> None:
    height = getattr(drawing, "height", 900)
    drawing.append(drawsvg.Text(
        translate_report(text, locale),
        x=60,
        y=height - 45,
        font_size=18,
        font_family="DejaVu Sans",
        fill=KUBEOPTIX_THEME["text_muted"],
    ))


def render_findings_pareto_png(
    dataset: ChartDataset | CompositionDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    points = getattr(dataset, "slices", ()) if dataset is not None else ()
    rows = [(getattr(point, "label", "Other"), float(getattr(point, "value", 0))) for point in points]
    drawing = _canvas("Distribuição de findings por categoria e severidade", len(rows), locale)
    if not rows:
        rows = [("NETPOL", 0), ("PROBE", 0), ("SECRET", 0), ("RBAC", 0), ("SCC", 0), ("CERT", 0)]
    y = 150
    for label, value in rows:
        drawing.append(drawsvg.Text(label, x=60, y=y + 28, font_size=22, font_family="DejaVu Sans",
                                    fill=KUBEOPTIX_THEME["text_primary"]))
        drawing.append(drawsvg.Rectangle(280, y, 980, 44, rx=22, fill=KUBEOPTIX_THEME["track_bg"]))
        drawing.append(drawsvg.Rectangle(280, y, min(980, 980 * value / max(1, max(v for _, v in rows))),
                                         44, rx=22, fill=KUBEOPTIX_THEME["cpu_fill"]))
        drawing.append(drawsvg.Text(str(int(value)), x=1280, y=y + 28, font_size=22, font_family="DejaVu Sans",
                                    fill=KUBEOPTIX_THEME["text_primary"]))
        y += 90
    _footer(drawing, "Dados registrados no assessment", locale)
    save_drawing(drawing, output_path)


def render_workload_scorecard_png(
    dataset: ChartDataset | CompositionDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    labels = tuple(getattr(dataset, "x_labels", ("workloads",)))
    drawing = _canvas("Matriz de maturidade dos workloads", len(labels), locale)
    columns = ("Réplicas", "Sizing", "Probes", "PDB/HPA", "NetPolicy", "Segurança", "Deps")
    x0, y0 = 60, 150
    widths = (220, 140, 140, 150, 150, 150, 140)
    x = x0
    for label, width in zip(columns, widths, strict=True):
        drawing.append(drawsvg.Text(label, x=x, y=y0 - 25, font_size=18, font_family="DejaVu Sans",
                                    fill=KUBEOPTIX_THEME["text_muted"]))
        x += width
    y = y0
    for item in labels:
        drawing.append(drawsvg.Text(str(item), x=x0, y=y + 28, font_size=20, font_family="DejaVu Sans",
                                    fill=KUBEOPTIX_THEME["text_primary"]))
        x = x0 + widths[0]
        for width in widths[1:]:
            drawing.append(drawsvg.Rectangle(x, y, width - 12, 48, rx=24, fill=KUBEOPTIX_THEME["surface"],
                                             stroke=KUBEOPTIX_THEME["border"], stroke_width=2))
            x += width
        y += 90
    _footer(drawing, "Sem overposição de dados declarados e observados", locale)
    save_drawing(drawing, output_path)


def render_workload_sizing_png(
    dataset: ChartDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    drawing = _canvas("Sizing por workload", 1, locale)
    panel_y = 160
    drawing.append(drawsvg.Text("CPU", x=60, y=panel_y, font_size=28, font_family="DejaVu Sans",
                                fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Text("Memória", x=820, y=panel_y, font_size=28, font_family="DejaVu Sans",
                                fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Line(60, panel_y + 60, 740, panel_y + 60, stroke=KUBEOPTIX_THEME["track_bg"], stroke_width=18))
    drawing.append(drawsvg.Line(820, panel_y + 60, 1500, panel_y + 60, stroke=KUBEOPTIX_THEME["track_bg"], stroke_width=18))
    _footer(drawing, "Request → Limit", locale)
    save_drawing(drawing, output_path)


def render_quota_saturation_png(
    dataset: CompositionDataset | ChartDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    rows = [(getattr(s, "label", "resource"), float(getattr(s, "value", 0))) for s in getattr(dataset, "slices", ())]
    if not rows:
        rows = [("secrets", 0), ("pods", 0), ("configmaps", 0), ("pvcs", 0), ("services", 0)]
    drawing = _canvas("Saturação da ResourceQuota", len(rows), locale)
    y = 150
    for label, value in rows:
        drawing.append(drawsvg.Text(label, x=60, y=y + 28, font_size=22, font_family="DejaVu Sans",
                                    fill=KUBEOPTIX_THEME["text_primary"]))
        drawing.append(drawsvg.Rectangle(280, y, 1100, 44, rx=22, fill=KUBEOPTIX_THEME["track_bg"]))
        color = "#DC2626" if value >= 85 else "#F59E0B" if value >= 60 else "#16A34A"
        drawing.append(drawsvg.Rectangle(280, y, 1100 * min(value, 100) / 100, 44, rx=22, fill=color))
        drawing.append(drawsvg.Text(f"{value:.0f}%", x=1400, y=y + 28, font_size=22, font_family="DejaVu Sans",
                                    fill=KUBEOPTIX_THEME["text_primary"]))
        y += 90
    _footer(drawing, "Uso / limite", locale)
    save_drawing(drawing, output_path)


def render_network_exposure_png(
    dataset: FlowchartDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    drawing = _canvas("Superfície de exposição e isolamento de rede", 3, locale)
    labels = ("Exposição externa", "Barreira de políticas/TLS", "Pods do namespace")
    x_positions = (80, 590, 1100)
    for x, label in zip(x_positions, labels, strict=True):
        drawing.append(drawsvg.Rectangle(x, 260, 420, 180, rx=24, fill=KUBEOPTIX_THEME["surface"],
                                         stroke=KUBEOPTIX_THEME["border"], stroke_width=3))
        drawing.append(drawsvg.Text(label, x=x + 210, y=350, font_size=24, font_family="DejaVu Sans",
                                    text_anchor="middle", fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Line(500, 350, 590, 350, stroke=KUBEOPTIX_THEME["route_fill"], stroke_width=8))
    drawing.append(drawsvg.Line(1010, 350, 1100, 350, stroke=KUBEOPTIX_THEME["route_fill"], stroke_width=8))
    _footer(drawing, "Rede, rotas e políticas", locale)
    save_drawing(drawing, output_path)


def render_event_chain_png(
    dataset: ChartDataset | FlowchartDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    drawing = _canvas("Cadeia causal de eventos", 3, locale)
    labels = ("Causa / subsistema", "Evento Warning", "Impacto")
    x_positions = (80, 590, 1100)
    for x, label in zip(x_positions, labels, strict=True):
        drawing.append(drawsvg.Rectangle(x, 250, 420, 220, rx=24, fill=KUBEOPTIX_THEME["surface"],
                                         stroke=KUBEOPTIX_THEME["border"], stroke_width=3))
        drawing.append(drawsvg.Text(label, x=x + 210, y=365, font_size=24, font_family="DejaVu Sans",
                                    text_anchor="middle", fill=KUBEOPTIX_THEME["text_primary"], font_weight="bold"))
    drawing.append(drawsvg.Line(500, 360, 590, 360, stroke=KUBEOPTIX_THEME["high"], stroke_width=6))
    drawing.append(drawsvg.Line(1010, 360, 1100, 360, stroke=KUBEOPTIX_THEME["high"], stroke_width=6))
    _footer(drawing, "Eventos agregados por domínio", locale)
    save_drawing(drawing, output_path)


def render_ml_insights_png(
    dataset: CompositionDataset | ChartDataset | None,
    output_path: Path,
    *,
    locale: str = "pt-BR",
) -> None:
    drawing = _canvas("Insights estatísticos e ML", 4, locale)
    drawing.append(drawsvg.Text("P10", x=60, y=700, font_size=20, font_family="DejaVu Sans",
                                fill=KUBEOPTIX_THEME["text_muted"]))
    drawing.append(drawsvg.Text("P50", x=760, y=700, font_size=20, font_family="DejaVu Sans",
                                fill=KUBEOPTIX_THEME["text_muted"]))
    drawing.append(drawsvg.Text("P90", x=1460, y=700, font_size=20, font_family="DejaVu Sans",
                                fill=KUBEOPTIX_THEME["text_muted"]))
    drawing.append(drawsvg.Line(60, 650, 1500, 650, stroke=KUBEOPTIX_THEME["track_bg"], stroke_width=18))
    _footer(drawing, "Análise estatística local", locale)
    save_drawing(drawing, output_path)
