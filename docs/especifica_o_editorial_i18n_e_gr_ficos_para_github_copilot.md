# Especificação Unificada de Arquitetura Editorial, i18n e Visualização — `kubeoptix-core-ai`

Você é um Engenheiro de Software Sênior responsável por refatorar o motor de geração de relatórios Markdown e os renderizadores de imagens PNG do `kubeoptix-core-ai`. Aplique **todas** as regras estruturais, de ordem editorial, internacionalização e design visual abaixo sem exceções.

---

## 1. Restrições Globais Inegociáveis

1. **Markdown 100% Puro (Zero HTML):**
   - É estritamente proibido emitir qualquer tag HTML (`<span>`, `<div>`, `<details>`, `<summary>`, `<br>`, `<table>`, `<a id="...">`, `<img ...>`).
   - Utilize exclusivamente sintaxe CommonMark / GitHub Flavored Markdown (GFM) compatível com Pandoc/LaTeX.
2. **Internacionalização Estrita em 4 Idiomas (`en`, `pt`, `es`, `it`):**
   - Nenhum texto, título, cabeçalho de tabela, nota de rodapé, valor categórico ou rótulo interno de imagem PNG pode ficar hardcoded no código.
   - Suporte completo para `en` (`en-US`), `pt` (`pt-BR`), `es` (`es-ES`) e `it` (`it-IT`).
   - **Proibido concatenar plurais em prosa** (ex.: `grupo(s)`) ou injetar listas dinâmicas longas separadas por ponto-e-vírgula no meio de parágrafos. Utilize estruturas `**Chave:** Valor` e subtabelas.
3. **Tabelas Modulares (Máximo 7 Colunas) e Alinhamento:**
   - Nenhuma tabela pode exceder **7 colunas** (garantindo margem para a expansão de texto de ~30% em `it`, `pt` e `es` sem quebrar PDF/A4).
   - Toda tabela deve declarar alinhamento explícito no separador:
     - `:---` (esquerda) para nomes, recursos, hosts, listas de ConfigMaps/Secrets e descrições.
     - `:---:` (centro) para status, severidade, QoS, booleanos e políticas TLS.
     - `---:` (direita) para contagens numéricas, réplicas, CPU, memória e percentuais.
4. **Auto-numeração Segura em Listas Ordenadas:**
   - Emita sempre `1.` em todos os itens de listas numeradas no código gerador para numeração sequencial automática do parser Markdown (`1, 2, 3...`), eliminando IDs internos fora de ordem (como `4., 8., 7.`).
5. **Imagens Base64 por Referência no Rodapé (EOF):**
   - Nunca insira strings `data:image/png;base64,...` inline no meio das seções.
   - No corpo do relatório, use sintaxe de referência: `![{{i18n.charts.arch_alt}}][fig-arch]`.
   - Agrupe e emita todas as definições `[fig-id]: data:image/png;base64,...` exclusivamente nas últimas linhas do arquivo `.md`.

---

## 2. Nova Ordem Editorial das Seções (Pirâmide Invertida)

Reestruture o pipeline de montagem do relatório para seguir exatamente esta sequência lógica:

| Ordem | Seção / Bloco | Conteúdo e Responsabilidade |
| :---: | :--- | :--- |
| **0** | **Frontmatter + Header + TOC** | YAML Frontmatter (`lang`, `babel-lang`) -> `# H1` -> Tabela Horizontal de Metadados (6 col.) -> Blockquote de Escopo -> **Sumário de Navegação (`Report Navigation`)**. |
| **1** | **`1. Executive Summary`** | Tabela horizontal de KPIs de severidade (`Total`, `🔴`, `🟠`, `🟡`, `🔵`) + Lista `Key Findings` ordenada por severidade decrescente (`🟠` -> `🟡` -> `🔵`). *(Sem tabela bruta de workloads e sem TOC aqui dentro).* |
| **2** | **`2. Action Plan`** | *(Antiga Seção 7)* Plano de ação priorizado por criticidade/impacto logo após o resumo executivo para tomada imediata de decisão. |
| **3** | **`3. Reverse Architecture & Redistribution`** | Resumo numérico do diagrama -> Imagem `[fig-arch]` -> Fluxo textual de ingresso -> Tabela `Suggested namespace redistribution` (100% traduzida) -> Cards de achados arquiteturais (`RES-ARCH-001`) + Link para Apêndice Técnico 3. |
| **4** | **`4. Namespace & Workload Inventory`** | *(Antiga Seção 2)* Tabela horizontal de métricas de ingestão de arquivos (5 col.) -> Subtabela 4.1 (*Compute, Replicas & Probes*) -> Subtabela 4.2 (*Strategy, Config & Placement*) -> `Services` -> `Routes` -> `Pod logs (sample)` + Link para Apêndice Técnico 4. |
| **5** | **`5. CPU & Memory Resources`** | *(Antiga Seção 4)* Tabela de Capacidade do Pool vs. Namespace -> Comparativo Snapshot (`Request / Limit / Usage`) -> **Perfis Consolidados de Containers (`Declared Container Profiles` deduplicados)** -> Status de HPA -> Gráficos `[fig-capacity]` e `[fig-qos]` + Link para Apêndice Técnico 5. |
| **6** | **`6. ConfigMaps & Sensitive Data`** | Análise de ConfigMaps, Secrets, chaves, certificados digitais e Quantum Readiness. |
| **7** | **`7. Observability (Metrics, Logs, Monitoring)`** | *(Antiga Seção 5)* Contagem de eventos (`Normal`/`Warning`), razões agregadas e cards de findings de eventos (`RES-EVENT-*`) + Link para Apêndice Técnico 7. |
| **8** | **`8. References`** | Documentação técnica oficial (Red Hat / Upstream), bibliografia e métodos analíticos. |
| **9** | **`9. Appendices` + Base64 Definitions (EOF)** | Subseções `Technical details` espelhando a nova numeração (`3`, `4`, `5`, `7`) seguidas pelas definições `[fig-*]: data:image/png;base64,...` no fim do arquivo. |

---

## 3. Locale, Frontmatter, Slugs Dinâmicos e Correções de i18n

### 3.1 Mapeamento de Frontmatter e Formatação por Idioma

| Locale | `lang` | `babel-lang` | Formato Data Padrão | Exemplo Numérico |
| :---: | :--- | :--- | :--- | :--- |
| `en` | `en-US` | `american` | `YYYY-MM-DD HH:mm UTC` | `23,571.95 Mi` (`1.15%`) |
| `pt` | `pt-BR` | `brazil` | `YYYY-MM-DD HH:mm UTC` | `23.571,95 Mi` (`1,15%`) |
| `es` | `es-ES` | `spanish` | `YYYY-MM-DD HH:mm UTC` | `23.571,95 Mi` (`1,15%`) |
| `it` | `it-IT` | `italian` | `YYYY-MM-DD HH:mm UTC` | `23.571,95 Mi` (`1,15%`) |

### 3.2 Gerador de Âncoras (Slugs) sem HTML
- Implemente `generate_markdown_slug(translated_heading: str) -> str` seguindo o padrão GFM/Pandoc utilizado pelo projeto.
- Gere todos os links do `Report Navigation` (Bloco 0) e os links cruzados `[View technical details...]` / `[Back to...]` dinamicamente a partir das strings já traduzidas e renumeradas.

### 3.3 Correção Obrigatória de Vazamentos de i18n Existentes
Localize e substitua por chaves de tradução todos os trechos hardcoded em português identificados no gerador:
- **Executive Summary (`Key findings`):** Item *Events Warning* emitindo `"1 grupo(s) de eventos de alta severidade..."`.
- **Tabela `Routes`:** 4ª coluna hardcoded como `"Porta"`.
- **Seção `Suggested namespace redistribution`:** Parágrafo introdutório, cabeçalhos da tabela, células (`"exposição HTTP"`, `"nenhuma evidenciada"`) e `blockquote` de aviso.
- **Findings (`RES-ARCH-001` e `RES-EVENT-*`):** Strings hardcoded nos campos `Evidence`, `Analysis`, `Potential impact`, `Recommendation` e `Limitation`.

---

## 4. Sistema Semântico de Cores em Markdown Puro (Unicode Fixo + i18n)

Mantenha o token Unicode fixo no código e concatene o rótulo traduzido:

| Semântica | Token Fixo | `en` | `pt` | `es` | `it` |
| :--- | :---: | :--- | :--- | :--- | :--- |
| Critical | `🔴` | **`CRITICAL`** | **`CRÍTICO`** | **`CRÍTICO`** | **`CRITICO`** |
| High | `🟠` | **`HIGH`** | **`ALTO`** | **`ALTO`** | **`ALTO`** |
| Medium | `🟡` | **`MEDIUM`** | **`MÉDIO`** | **`MEDIO`** | **`MEDIO`** |
| Low / Info / ML | `🔵` | **`LOW`** / `INFO` | **`BAIXO`** / `INFO` | **`BAJO`** / `INFO` | **`BASSO`** / `INFO` |
| Healthy / Enabled | `🟢` | `Enabled` / `Ready` | `Ativo` / `Pronto` | `Activo` / `Listo` | `Attivo` / `Pronto` |
| Missing / None | `⚪` | *Unavailable* | *Indisponível* | *No disponible* | *Non disponibile* |

---

## 5. Templates Modulares Obrigatórios

### 5.1 Bloco 0 + Seção 1 (Topo, Navegação e Resumo Executivo)

```markdown
---
title: "{{i18n.report.title}} — {{i18n.common.namespace}} {{namespace}}"
lang: {{locale.bcp47}}
babel-lang: {{locale.babel}}
dir: ltr
---

# {{i18n.report.title}} — {{i18n.common.namespace}} `{{namespace}}`

| {{i18n.meta.namespace}} | {{i18n.meta.generated_at}} | {{i18n.meta.agent}} | {{i18n.meta.workloads}} | {{i18n.meta.nodes}} | {{i18n.meta.local_ml}} |
| :--- | :--- | :--- | ---: | ---: | :---: |
| `{{namespace}}` | `{{timestamp_utc}}` | `{{agent_name}}` | {{workload_count}} | {{node_count}} | 🟢 `{{i18n.status.enabled}}` |

> **ℹ️ {{i18n.meta.scope_title}}:** {{i18n.meta.scope_body}}

### {{i18n.nav.title}}
- [1. {{i18n.sections.s1}}](#{{slug_s1}})
- [2. {{i18n.sections.s2}}](#{{slug_s2}})
- [3. {{i18n.sections.s3}}](#{{slug_s3}})
- [4. {{i18n.sections.s4}}](#{{slug_s4}})
- [5. {{i18n.sections.s5}}](#{{slug_s5}})
- [6. {{i18n.sections.s6}}](#{{slug_s6}})
- [7. {{i18n.sections.s7}}](#{{slug_s7}})
- [8. {{i18n.sections.s8}}](#{{slug_s8}})
- [9. {{i18n.sections.s9}}](#{{slug_s9}})

---

## 1. {{i18n.sections.s1}}

| {{i18n.summary.total}} | 🔴 {{i18n.sev.critical}} | 🟠 {{i18n.sev.high}} | 🟡 {{i18n.sev.medium}} | 🔵 {{i18n.summary.info_ml}} |
| ---: | ---: | ---: | ---: | ---: |
| **{{total}}** | **{{crit}}** | **{{high}}** | **{{med}}** | **{{low_ml}}** |

**{{i18n.summary.key_findings}}:**
1. 🟠 **{{finding.title}}:** {{finding.summary}}
1. 🟡 **{{finding.title}}:** {{finding.summary}}
1. 🔵 **{{finding.title}}:** {{finding.summary}}
```

### 5.2 Card Padronizado de Finding (Seções 3, 5 e 7)

```markdown
### {{finding.id}} — {{finding.title}}

| {{i18n.finding.category}} | {{i18n.finding.severity}} | {{i18n.finding.confidence}} | {{i18n.finding.affected}} |
| :---: | :---: | :---: | ---: |
| `{{cat}}` | {{sev_icon}} **`{{sev_label}}`** | `{{conf_label}}` | {{affected_count}} |

> **⚠️ {{i18n.finding.impact}}:** {{finding.impact_text}}

* **{{i18n.finding.analysis}}:** {{finding.analysis_text}}
* **{{i18n.finding.recommendation}}:** {{finding.recommendation_text}}
* **{{i18n.finding.limitation}}:** {{finding.limitation_text}}
```

### 5.3 Desmembramento de `Workload Details` na Seção 4 (Substitui as 16 colunas)
- **Subtabela 4.1 — Compute, Replicas & Probes (7 colunas):**
  `| Workload | Kind | Ready | QoS | CPU (Req / Lim) | Mem (Req / Lim) | Probes |`
  `| :--- | :---: | :---: | :---: | ---: | ---: | :--- |`
  *(Exibir status de réplicas como `🟢 1/1` quando saudável ou `🔴 0/1` quando indisponível).*
- **Subtabela 4.2 — Strategy, Scaling, Config & Placement (6 colunas):**
  `| Workload | Strategy | HPA / PDB | ConfigMaps | Secrets | Node / Affinity |`
  `| :--- | :---: | :---: | :--- | :--- | :---: |`
  *(Exibir itens não configurados com `⚪`, ex.: `⚪ / ⚪`).*

### 5.4 Deduplicação de Perfis de Container na Seção 5 (`Declared Container Profiles`)
Agrupe containers com a mesma assinatura `(container_name, cpu_req, cpu_lim, mem_req, mem_lim)` em perfis únicos (`P-01`, `P-02`...) em vez de repetir a mesma tabela e bloco YAML `N` vezes:

```markdown
#### {{i18n.resources.profile}} `P-01` — Container `httpd` (9 {{i18n.meta.workloads}})
* **{{i18n.resources.applied_to}}:** `app1`, `app2`, `app3`, `app4`, `app5`, `app6`, `app7`, `app8`, `app9`

| {{i18n.resources.metric}} | {{i18n.resources.request}} | {{i18n.resources.limit}} | {{i18n.resources.ratio}} |
| :--- | ---: | ---: | ---: |
| **CPU** | `10m` | `250m` | `25.0x` |
| **{{i18n.resources.memory}}** | `32Mi` | `128Mi` | `4.0x` |

```yaml
resources:
  requests:
    cpu: 10m
    memory: 32Mi
  limits:
    cpu: 250m
    memory: 128Mi
```
```

---

## 6. Stack Python e Design System para Imagens PNG (`drawsvg` + `resvg-py`)

Substitua gráficos legados em `matplotlib`/`graphviz` por geração vetorial SVG em Python com **`drawsvg>=2.3.0`** rasterizada para PNG via **`resvg-py>=0.2.3`**.

### 6.1 Regras Técnicas e Paleta Oficial
- **Dependências:** `drawsvg` e `resvg-py`. Configure `font_dirs` apontando para os arquivos `.ttf` de **`Inter`** e **`JetBrains Mono`** no projeto para garantir renderização idêntica em containers Docker Linux mínimos.
- **Canvas:** Fundo sólido Branco Puro `#FFFFFF` (nunca transparente, garantindo contraste em visualizadores Dark Mode e PDFs), largura de exportação `1600px`, zero sombras 3D.
- **i18n nos PNGs:** Todos os títulos, subtítulos e legendas dentro dos SVGs/PNGs devem ser resolvidos pelo dicionário ativo (`en`, `pt`, `es`, `it`), aplicando formatação numérica localizada (`1.15%` em `en` vs `1,15%` em `pt`/`es`/`it`).

```python
THEME = {
    "bg": "#FFFFFF",
    "cluster_bg": "#F8FAFC",
    "cluster_border": "#CBD5E1",
    "track_bg": "#F1F5F9",
    "grid": "#E2E8F0",
    "text_primary": "#0F172A",
    "text_secondary": "#334155",
    "text_muted": "#64748B",
    "cpu": "#2563EB",
    "memory": "#0D9488",
    "guaranteed": "#16A34A",
    "burstable": "#F59E0B",
    "best_effort": "#EA580C",
    "route_fill": "#F5F3FF",    "route_border": "#7C3AED",
    "svc_fill": "#F0FDFA",      "svc_border": "#0D9488",
    "deploy_fill": "#EFF6FF",   "deploy_border": "#2563EB",
    "config_fill": "#F8FAFC",   "config_border": "#64748B",
    "edge": "#64748B",
}
```

### 6.2 Especificação dos 3 Ativos Visuais
1. **`[fig-arch]` — Diagrama `Namespace Architecture`:**
   - Fluxo horizontal `LR` com linhas ortogonais (`#64748B`, `1.6px`) e cards com cantos arredondados (`rx=10`).
   - Agrupe fluxos com topologia equivalente em raias horizontais limpas sem cruzamento de arestas.
   - Colunas da esquerda para a direita: `External Client` -> `Routes` (`#F5F3FF` / `#7C3AED`) -> `Services` (`#F0FDFA` / `#0D9488`) -> Container tracejado do Namespace (`#F8FAFC` com badge superior `Namespace` + `Worker Node`) contendo `Deployments` (`#EFF6FF` / `#2563EB`) ligados por linhas tracejadas a `ConfigMaps & Secrets` (`#F8FAFC` / `#64748B`).
   - Legenda horizontal centralizada no rodapé com as 4 categorias.
2. **`[fig-capacity]` — Gráfico `Namespace Requests vs. Allocatable Pool Capacity`:**
   - Barras de progresso horizontais normalizadas de `0%` a `100%` (grades verticais tracejadas a cada `20%`).
   - Trilho completo `100%` em `#F1F5F9` (`rx=12`) com `ClipPath` para manter bordas arredondadas perfeitas mesmo em alocações `< 2%` (largura mínima visível de `14px`).
   - Série **CPU** em `#2563EB` e **Memória** em `#0D9488`, exibindo capacidade total do pool alinhada à direita acima da barra e rótulo inline em negrito (`90m / 7,800m (1.15%)`).
3. **`[fig-qos]` — Gráfico `QoS Distribution`:**
   - Donut Chart minimalista à esquerda (`r=155`, `stroke_width=56`), com o total de workloads centralizado em destaque (`64pt Bold`) acima do subtítulo `Workloads`.
   - Legenda vertical fixa à direita listando sempre as 3 classes (`Guaranteed` `#16A34A`, `Burstable` `#F59E0B`, `BestEffort` `#EA580C`), destacando em negrito as classes com contagem `> 0`.

---

## 7. Plano de Execução Faseado (Checklist de Implementação)

Para evitar regressões ou truncamento de contexto, execute e valide em 3 fases:

- [ ] **Fase 1 — i18n e Helpers Core:**
  - Completar dicionários `en`, `pt`, `es`, `it` (incluindo textos de gráficos, redistribuição de namespaces e findings).
  - Implementar formatadores numéricos/datas por locale, mapeador de tokens Unicode (`🔴`, `🟠`, `🟡`, `🔵`, `🟢`, `⚪`), `generate_markdown_slug()` e coletor de referências Base64 para emissão no EOF.
- [ ] **Fase 2 — Reordenação Editorial e Templates Markdown:**
  - Reordenar o relatório para a sequência de seções `0` a `9` (Pirâmide Invertida) e sincronizar numeração/links dos Apêndices.
  - Substituir a tabela de 16 colunas pelas Subtabelas 4.1 e 4.2 (<= 7 colunas com alinhamento explícito).
  - Implementar deduplicação de `Declared Container Profiles` na Seção 5 e cards padronizados de Findings.
- [ ] **Fase 3 — Motor Gráfico SVG/PNG e Testes Automatizados:**
  - Integrar `drawsvg` + `resvg-py` gerando `[fig-arch]`, `[fig-capacity]` e `[fig-qos]` localizados nos 4 idiomas.
  - Criar testes automatizados validando: (a) ausência total de tags HTML fora de code fences, (b) máximo de 7 colunas em todas as tabelas, (c) zero strings residuais fora do idioma selecionado nos 4 locales e (d) definições Base64 posicionadas exclusivamente no final do arquivo.