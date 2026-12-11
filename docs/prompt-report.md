# Especificação Unificada de Arquitetura Editorial, i18n e Visualização — `kubeoptix-core-ai`

Você é um Engenheiro de Software Sênior responsável por refatorar o motor de geração de relatórios Markdown e os renderizadores de imagens PNG do `kubeoptix-core-ai`. Siga **todas** as regras estruturais, de ordem editorial, internacionalização e design visual abaixo.

---

## 1. Restrições Globais Inegociáveis

1. **Markdown 100% Puro (Zero HTML):**
   - Proibido emitir qualquer tag HTML (`<span>`, `<div>`, `<details>`, `<summary>`, `<br>`, `<table>`, `<a id="...">`, `<img ...>`).
   - Usar exclusivamente sintaxe CommonMark / GitHub Flavored Markdown (GFM) compatível com Pandoc/LaTeX.
2. **Internacionalização Estrita em 4 Idiomas (`en`, `pt`, `es`, `it`):**
   - Nenhum texto, título, cabeçalho de tabela, valor categórico ou rótulo de gráfico PNG pode ficar hardcoded.
   - Suporte completo para `en` (`en-US`), `pt` (`pt-BR`), `es` (`es-ES`) e `it` (`it-IT`).
   - Proibido concatenar plurais em prosa (ex.: `grupo(s)`) ou injetar listas dinâmicas longas no meio de parágrafos. Use sempre estruturas `**Chave:** Valor` ou tabelas.
3. **Tabelas Modulares (Máximo 7 Colunas) e Alinhamento:**
   - Nenhuma tabela pode ultrapassar **7 colunas** (garantindo margem para expansão de ~30% nas strings em `it`, `pt` e `es`).
   - Alinhamento explícito obrigatório: `:---` (textos/identificadores), `:---:` (status/QoS/severidade/políticas), `---:` (números, réplicas, CPU, memória e percentuais).
4. **Auto-numeração Segura:**
   - Emita sempre `1.` em listas ordenadas para numeração sequencial automática do Markdown.
5. **Imagens Base64 por Referência no Rodapé (EOF):**
   - Nunca insira strings `data:image/png;base64,...` no meio das seções.
   - No corpo do texto, use `![{{i18n.charts.arch_alt}}][fig-arch]` e agrupe todas as definições `[fig-id]: data:image/png;base64,...` nas últimas linhas do arquivo `.md`.

---

## 2. Nova Ordem Editorial das Seções (Pirâmide Invertida)

Reestruture o pipeline de montagem do relatório para seguir exatamente esta sequência lógica:

| Ordem | Seção / Bloco | Conteúdo e Responsabilidade |
| :---: | :--- | :--- |
| **0** | **Frontmatter + Header + TOC** | YAML Frontmatter (`lang`, `babel-lang`) $\rightarrow$ `# H1` $\rightarrow$ Tabela Horizontal de Metadados (6 col.) $\rightarrow$ Blockquote de Escopo $\rightarrow$ **Sumário de Navegação (`Report Navigation`)**. |
| **1** | **`1. Executive Summary`** | Tabela horizontal de KPIs de severidade (`Total`, `🔴`, `🟠`, `🟡`, `🔵`) + Lista `Key Findings` ordenada por severidade decrescente (`🟠` $\rightarrow$ `🟡` $\rightarrow$ `🔵`). *(Sem tabela bruta de workloads e sem TOC aqui dentro).* |
| **2** | **`2. Action Plan`** | *(Antiga Seção 7)* Plano de ação priorizado por impacto/esforço logo após o resumo executivo para tomada imediata de decisão. |
| **3** | **`3. Reverse Architecture & Redistribution`** | Resumo numérico do diagrama $\rightarrow$ Imagem `[fig-arch]` $\rightarrow$ Fluxo textual de ingresso $\rightarrow$ Tabela `Suggested namespace redistribution` (100% traduzida) $\rightarrow$ Cards de achados arquiteturais (`RES-ARCH-001`) + Link para Apêndice Técnico 3. |
| **4** | **`4. Namespace & Workload Inventory`** | *(Antiga Seção 2)* Tabela de métricas de ingestão de arquivos (5 col.) $\rightarrow$ Subtabela 4.1 (*Compute, Replicas & Probes*) $\rightarrow$ Subtabela 4.2 (*Strategy, Config & Placement*) $\rightarrow$ `Services` $\rightarrow$ `Routes` $\rightarrow$ `Pod logs (sample)` + Link para Apêndice Técnico 4. |
| **5** | **`5. CPU & Memory Resources`** | *(Antiga Seção 4)* Tabela de Capacidade do Pool vs. Namespace $\rightarrow$ Comparativo Snapshot (`Request / Limit / Usage`) $\rightarrow$ **Perfis Consolidados de Containers (`Declared Container Profiles` deduplicados)** $\rightarrow$ Status de HPA $\rightarrow$ Gráficos `[fig-capacity]` e `[fig-qos]` + Link para Apêndice Técnico 5. |
| **6** | **`6. ConfigMaps & Sensitive Data`** | Análise de ConfigMaps, Secrets, chaves e certificados TLS + Link para Apêndice Técnico 6 (se aplicável). |
| **7** | **`7. Observability (Metrics, Logs, Monitoring)`** | *(Antiga Seção 5)* Cobertura de métricas, níveis de log e monitoramento + Link para Apêndice Técnico 7. |
| **8** | **`8. References`** | Referências técnicas e documentação oficial. |
| **9** | **`9. Appendices` + Base64 Definitions (EOF)** | Subseções `Technical details` espelhando a nova numeração (`3`, `4`, `5`, `6`, `7`) seguidas pelas definições `[fig-*]: data:image/png;base64,...` no fim do arquivo. |

---

## 3. Locale, Frontmatter e Geração Dinâmica de Âncoras (Slugs)

### 3.1 Configuração por Idioma
| Locale | `lang` | `babel-lang` | Formato Data | Exemplo Numérico |
| :---: | :--- | :--- | :--- | :--- |
| `en` | `en-US` | `american` | `YYYY-MM-DD HH:mm UTC` | `23,571.95 Mi` (`1.15%`) |
| `pt` | `pt-BR` | `brazil` | `YYYY-MM-DD HH:mm UTC` | `23.571,95 Mi` (`1,15%`) |
| `es` | `es-ES` | `spanish` | `YYYY-MM-DD HH:mm UTC` | `23.571,95 Mi` (`1,15%`) |
| `it` | `it-IT` | `italian` | `YYYY-MM-DD HH:mm UTC` | `23.571,95 Mi` (`1,15%`) |

### 3.2 Links Internos sem HTML
- Implemente `generate_markdown_slug(translated_heading: str) -> str` seguindo a especificação exata de âncoras GFM/Pandoc usada pelo projeto.
- Gere todos os links do `Report Navigation` (Bloco 0) e dos links `[View technical details...]` dinamicamente a partir dos títulos já traduzidos e renumerados.

### 3.3 Correção de Vazamentos de i18n Existentes
Elimine todas as strings hardcoded em português identificadas no código legado:
- Item de *Events Warning* no Resumo Executivo.
- Coluna `"Porta"` na tabela de `Routes`.
- Parágrafo, cabeçalhos, células (`"exposição HTTP"`, `"nenhuma evidenciada"`) e nota `>` de `Suggested namespace redistribution`.
- Campos internos (`Evidence`, `Analysis`, `Potential impact`, `Recommendation`, `Limitation`) de `RES-ARCH-001` e demais findings.

---

## 4. Tokens Semânticos de Cor (Unicode Fixo + Label Traduzida)

| Semântica | Token Fixo | `en` | `pt` | `es` | `it` |
| :--- | :---: | :--- | :--- | :--- | :--- |
| Critical | `🔴` | **`CRITICAL`** | **`CRÍTICO`** | **`CRÍTICO`** | **`CRITICO`** |
| High | `🟠` | **`HIGH`** | **`ALTO`** | **`ALTO`** | **`ALTO`** |
| Medium | `🟡` | **`MEDIUM`** | **`MÉDIO`** | **`MEDIO`** | **`MEDIO`** |
| Low / ML | `🔵` | **`LOW`** | **`BAIXO`** | **`BAJO`** | **`BASSO`** |
| Ready / On | `🟢` | `Enabled` / `Ready` | `Ativo` / `Pronto` | `Activo` / `Listo` | `Attivo` / `Pronto` |
| Missing / NA | `⚪` | *Unavailable* | *Indisponível* | *No disponible* | *Non disponibile* |

---

## 5. Templates Modulares Obrigatórios

### 5.1 Bloco 0 + Seção 1 (Topo, Navegação e Resumo Executivo)
```markdown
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

### 5.2 Seção 3 — Card de Finding Padronizado (ex.: `RES-ARCH-001`)
```markdown
### {{finding.id}} — {{finding.title}}

| {{i18n.finding.category}} | {{i18n.finding.severity}} | {{i18n.finding.confidence}} | {{i18n.finding.curr_workloads}} | {{i18n.finding.sugg_namespaces}} | {{i18n.finding.residual_edges}} |
| :---: | :---: | :---: | ---: | ---: | ---: |
| `{{cat}}` | 🟡 **`{{sev}}`** | `{{conf}}` | {{curr_wl}} | {{sugg_ns}} | {{edges}} |

> **⚠️ {{i18n.finding.impact}}:** {{finding.impact_text}}

* **{{i18n.finding.analysis}}:** {{finding.analysis_text}}
* **{{i18n.finding.recommendation}}:** {{finding.recommendation_text}}
* **{{i18n.finding.limitation}}:** {{finding.limitation_text}}
```

### 5.3 Seção 4 — Desmembramento de `Workload Details` (Substitui as 16 colunas)
- **Subtabela 4.1 — Compute, Replicas & Probes (7 colunas):**
  `| Workload | Kind | Ready | QoS | CPU (Req / Lim) | Mem (Req / Lim) | Probes |`
  `| :--- | :---: | :---: | :---: | ---: | ---: | :--- |`
- **Subtabela 4.2 — Strategy, Scaling, Config & Placement (6 colunas):**
  `| Workload | Strategy | HPA / PDB | ConfigMaps | Secrets | Node / Affinity |`
  `| :--- | :---: | :---: | :--- | :--- | :---: |`

### 5.4 Seção 5 — Deduplicação de Perfis de Container (`Declared Container Profiles`)
Agrupe containers com idêntica tupla `(container_name, cpu_req, cpu_lim, mem_req, mem_lim)` em perfis únicos (`P-01`, `P-02`...) para nunca repetir a mesma tabela e bloco YAML `N` vezes:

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

## 6. Design System Unificado para Imagens e Gráficos PNG

Todos os ativos PNG devem usar textos traduzidos pelo dicionário ativo (`en`, `pt`, `es`, `it`), proporção `16:9` (`1600x900` ou `200 DPI`), zero efeitos 3D/sombras e fundo sólido Branco Puro `#FFFFFF`.

```python
KUBEOPTIX_THEME = {
    "bg": "#FFFFFF",
    "cluster_bg": "#F8FAFC",    "cluster_border": "#CBD5E1",
    "track_bg": "#F1F5F9",      "grid": "#E2E8F0",
    "text_primary": "#0F172A",  "text_secondary": "#475569",  "text_muted": "#64748B",
    "cpu_fill": "#2563EB",      "mem_fill": "#0D9488",
    "critical": "#DC2626",      "best_effort": "#EA580C",
    "burstable": "#F59E0B",     "guaranteed": "#16A34A",
    "route_fill": "#F5F3FF",    "route_border": "#7C3AED",
    "svc_fill": "#F0FDFA",      "svc_border": "#0D9488",
    "deploy_fill": "#EFF6FF",   "deploy_border": "#2563EB",
    "config_fill": "#F8FAFC",   "config_border": "#64748B",
}
```

1. **Diagrama `Namespace Architecture` (`[fig-arch]`):**
   - Fluxo `LR` ortogonal (`#64748B`), agrupando fluxos idênticos em raias limpas sem cruzamento de arestas.
   - Colunas: `External Client` $\rightarrow$ `Routes` (`#F5F3FF`/`#7C3AED`) $\rightarrow$ `Services` (`#F0FDFA`/`#0D9488`) $\rightarrow$ Container tracejado do Namespace (`#F8FAFC`) contendo `Deployments` (`#EFF6FF`/`#2563EB`) conectados por linha tracejada a `ConfigMaps & Secrets` (`#F8FAFC`/`#64748B`). Legenda horizontal das 4 categorias no rodapé.
2. **Gráfico `Namespace Requests vs. Allocatable Pool Capacity` (`[fig-capacity]`):**
   - Barras de progresso horizontais normalizadas (`0%` a `100%`) sobre trilho `#F1F5F9`.
   - CPU em `#2563EB` e Memória em `#0D9488` (largura visual mínima de `1.5%`), com capacidade total alinhada à direita acima do trilho e rótulo inline `90m / 7,800m (1.15%)` dentro da barra.
3. **Gráfico `QoS Distribution` (`[fig-qos]`):**
   - Donut Chart (espessura de 30%) à esquerda com contagem total (`9`) em destaque no centro.
   - Legenda vertical fixa à direita sempre listando as 3 classes (`🟢 Guaranteed`, `🟡 Burstable`, `🟠 BestEffort`), destacando em negrito as classes com valor `> 0`.