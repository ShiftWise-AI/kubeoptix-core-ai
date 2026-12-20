# Especificação Técnica: Alinhamento de Gráficos SVG/PNG, Legendas e Isolamento em Lote (`kubeoptix-core-ai`)

Refatore os geradores de gráficos (`drawsvg` + `resvg-py`) e o montador de relatórios Markdown nos 4 idiomas (`pt`, `en`, `es`, `it`) aplicando estritamente as regras abaixo.

## 1. Regras Globais Inegociáveis
1. **Markdown 100% Puro:** Proibido usar `<figure>`, `<figcaption>`, `<img>`, `<span>`, `<div>`, `<br>` ou qualquer HTML.
2. **Stack Vetorial Segura:** Manter `drawsvg` + `resvg-py` com fundo sólido `#FFFFFF` (nunca transparente), `font_family="DejaVu Sans"` para textos e `"DejaVu Sans Mono"` para nomes técnicos de recursos, sem `ClipPath` nem `font_dirs` inválidos na assinatura de `resvg_py.svg_to_bytes`.
3. **Isolamento Total por Namespace:**
   - Proibido usar cache global sem chave composta `(namespace, cluster_id, locale, figure_id, payload_hash)` ou reutilizar instâncias de `draw.Drawing` / buffers Base64 entre namespaces.
   - Emitir no EOF **apenas** as definições `[fig-id]: data:image/png;base64,...` que foram referenciadas no corpo do relatório atual.
4. **Padrão de Emissão de Imagem + Legenda Editorial no Markdown:**
   Sempre utilize um helper único para inserir figuras no relatório:
   ```python
   def emit_markdown_figure(alt_text: str, ref_id: str, caption_label: str, caption_body: str) -> str:
       return f"![{alt_text}][{ref_id}]\n\n_*{caption_label}:* {caption_body}_\n"
   ```
   *(Alternativa simples aceita: `_{caption_label} — {caption_body}_`).*

---

## 2. Geometria Exata — Seção 5 (`fig-workload-sizing`)

- **Canvas:** `W = 1400`, `H = 190 + (num_rows * 52) + 36`, fundo `#FFFFFF`.
- **Cabeçalho Geral da Figura:**
  - Título principal: `x = 40, y = 42`, `22px bold #0F172A`.
  - Subtítulo: `x = 40, y = 68`, `13px normal #64748B`.
- **Dois Cards Simétricos:**
  - Card Esquerdo (CPU): `x = 40, y = 92, w = 640, h = H - 112`, `rx = 12`, `fill = "#FFFFFF"`, `stroke = "#E2E8F0"`.
  - Card Direito (Memória): `x = 720, y = 92, w = 640, h = H - 112`, `rx = 12`, `fill = "#FFFFFF"`, `stroke = "#E2E8F0"`.
- **Alinhamento Vertical Estrito no Card Esquerdo (CPU):**
  - Coluna de nomes dos workloads: `x_label_right = 222` (`text_anchor="end"`, `12px DejaVu Sans Mono #334155`, truncar acima de 23 chars com `…`).
  - Coordenada base única `bar_x0_left = 236`:
    - Título `CPU (millicores)`: `x = 236, y = 124` (`15px bold #0F172A`).
    - Legenda inline: quadrado `12x12` `Request` (`#2563EB`) em `x = 236, y = 138` + texto em `x = 254, y = 149`; quadrado `12x12` `Limit` (`#93C5FD`) em `x = 346, y = 138` + texto em `x = 364, y = 149`.
    - Linha vertical do eixo `0`: `x = 236`, de `y = 166` até `H - 36` (`stroke = "#CBD5E1"`).
    - Área útil das barras: `x = 236` até `x = 576` (`bar_max_w_left = 340`). Rótulo de valor (`req / lim`) em `x = bar_end_x + 10` (`11px #475569`).
- **Alinhamento Vertical Estrito no Card Direito (Memória — SEM recuo vazio):**
  - Como os nomes dos workloads não se repetem no card direito, defina `bar_x0_right = 748`:
    - Título `Memória (MiB)`: `x = 748, y = 124` (`15px bold #0F172A`).
    - Legenda inline: quadrado `12x12` `Request` (`#0D9488`) em `x = 748, y = 138` + texto em `x = 766, y = 149`; quadrado `12x12` `Limit` (`#99F6E4`) em `x = 858, y = 138` + texto em `x = 876, y = 149`.
    - Linha vertical do eixo `0`: `x = 748`, de `y = 166` até `H - 36` (`stroke = "#CBD5E1"`).
    - Área útil das barras: `x = 748` até `x = 1238` (`bar_max_w_right = 490`). Rótulo de valor (`req / lim`) em `x = bar_end_x + 10` (`11px #475569`).
- **Geometria de Cada Linha (`row_idx` de `0` a `N-1`):**
  - `row_center_y = 192 + row_idx * 52`.
  - Linha guia horizontal de fundo em ambos os cards: `y = row_center_y + 26`, `stroke = "#F1F5F9"`.
  - Se o workload possui `limit > 0` ou `request > 0`:
    - Barra de `Limit` (fundo): `x = bar_x0, y = row_center_y - 10, w = w_lim, h = 20, rx = 5`.
    - Barra de `Request` (sobreposta): `x = bar_x0, y = row_center_y - 10, w = w_req, h = 20, rx = 5`.
  - Se `request == 0` e `limit == 0` (`BestEffort`):
    - Desenhar badge retangular arredondado (`rx = 5`, `h = 22`, `w = 138`, `fill = "#FEF3C7"`, `stroke = "#F59E0B"`) ancorado **exatamente em `x = bar_x0`** (`236` na CPU e `748` na Memória), com texto traduzido (`no_req_lim_badge`) em `#92400E` (`11px bold`).

---

## 3. Geometria Exata — Seção 5 (`fig-quota-saturation`)

- **Canvas:** `W = 1400`, `H = 195 + (num_metrics * 54) + 45`, fundo `#FFFFFF`.
- **Card Externo Único:** `x = 40, y = 92, w = 1320, h = H - 108`, `rx = 12`, `stroke = "#E2E8F0"`.
- **Faixa de Legenda no Topo do Card (alinhada em `x = 236, y = 122`):**
  - `[■ #2563EB]` `< 60% (Normal)`
  - `[■ #D97706]` `60%–79% (Atenção)`
  - `[■ #DC2626]` `>= 80% (Crítico)`
  - `[┊ #DC2626 tracejado]` `Limiar 80%`
- **Eixo Y e Trilhos das Barras:**
  - Nome do recurso da `ResourceQuota` à esquerda: `x = 222` (`text_anchor="end"`, `12px DejaVu Sans Mono #334155`).
  - Trilho `0%–100%`: `bar_x0 = 236`, `bar_w = 960` (`x = 236..1196`), `h = 22`, `rx = 6`, `fill = "#F1F5F9"`.
  - Grades verticais em `0%, 20%, 40%, 60%, 80%, 100%` (`stroke = "#E2E8F0"`), destacando `80%` (`x = 236 + 0.8 * 960 = 1004`) com linha tracejada `#DC2626` (`stroke_dasharray="6,4"`, `stroke_width=1.8`).
  - Rótulo numérico consolidado à direita do trilho: `x = 1212` (`text_anchor="start"`, `12px bold #0F172A`, formato `used / hard (pct%)`).

---

## 4. Geometria, Legendas e Anti-Colisão — Seção 14 (`fig-ml-insights`)

- **Reestruturação do Markdown da Seção 14:**
  - `## 14. {{s14_title}}`
  - `### 14.1 {{s14_ml_sub}}` -> parágrafo introdutório curto (`s14_ml_intro`) -> `emit_markdown_figure(...)` para `fig-ml-insights`.
  - `### 14.2 {{s14_findings_sub}}` -> callout `>` de validação -> cards `RES-*` e `ML-*`.
- **Painel 1 — K-Means (`MLCLUST`, Card `x = 40..1360`):**
  - Abaixo do subtítulo do card, renderizar barra de legenda horizontal (`y_leg`) mostrando um chip colorido para cada cluster gerado (`Cluster 1 (n)`, `Cluster 2 (n)`, e cor cinza-azulada `#F1F5F9`/borda `#64748B` quando `n == 1` — `Singleton`).
  - No rodapé interno do card, exibir nota em `11px #64748B` informando as features usadas no agrupamento.
- **Painel 2 — Percentis da Frota (`MLFLEET`, Card `x = 40..1360`):**
  - Renderizar barra de legenda visual explícita no topo do painel (`x = 64`) com 4 amostras gráficas:
    1. Caixa `#DBEAFE` (borda `#93C5FD`): `Faixa P10–P90`
    2. Linha vertical `#1D4ED8` (`2.5px`): `Mediana (P50)`
    3. Marcador circular `#EA580C` (`r = 5`): `Workload avaliado (outlier)`
    4. Barra `#F97316` (`h = 6`): `Desvio frente à mediana`
  - **Algoritmo obrigatório de anti-colisão para rótulos `P10`, `P50`, `P90`:**
    - Se `val_p10 == val_p50 == val_p90`: renderizar um **único** rótulo centralizado `P10/P50/P90 = {val}` acima do marcador (`track_y - 10`).
    - Caso contrário, se `abs(x_p50 - x_p10) < 52`: posicionar `P10` acima (`track_y - 10`, `text_anchor="end"`), `P50` abaixo (`track_y + track_h + 16`, `text_anchor="middle"`) e, se `abs(x_p90 - x_p50) < 52`, `P90` acima (`track_y - 10`, `text_anchor="start"`).