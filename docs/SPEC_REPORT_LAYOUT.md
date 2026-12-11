# Instruções para o GitHub Copilot — Relatórios e Gráficos (`kubeoptix-core-ai`)

Refatore a geração dos relatórios Markdown e dos gráficos/diagramas PNG para seguirem as regras abaixo. O relatório deve ser gerado em **4 idiomas (`en`, `pt`, `es`, `it`)** usando tradução nativa do código/Copilot para os textos e rótulos.

---

## 0. Bibliotecas Python Recomendadas e Limpeza de Código Morto (Obrigatório)
- **Bibliotecas recomendadas para visualização:** Utilize **`drawsvg>=2.3.0`** para construir os vetores (SVG) e **`resvg-py>=0.2.3`** para renderizá-los em PNG de alta resolução com fundo sólido e suporte a fontes locais (`Inter` / `JetBrains Mono` / `DejaVu Sans`).
- **Remoção do que não está sendo utilizado:**
  - Remova importações, funções auxiliares e trechos legados de `matplotlib`, `graphviz` ou qualquer outra biblioteca gráfica substituída por `drawsvg` + `resvg-py` (caso não sejam usados em outras partes do projeto).
  - Atualize dependências (`requirements.txt` / `pyproject.toml`) conforme necessário, removendo pacotes não utilizados.
  - Elimine templates antigos, tabelas de 16 colunas, blocos YAML repetidos por workload, tags HTML embutidas e strings Base64 no meio do corpo do texto que forem substituídos pela nova arquitetura.

---

## 1. Regras de Markdown Puro e Formatação
- **Markdown 100% puro:** Nunca use tags HTML (`<span>`, `<div>`, `<details>`, `<summary>`, `<br>`, `<table>`, `<a id>`, `<img>`). Use apenas sintaxe Markdown padrão.
- **4 idiomas (`en`, `pt`, `es`, `it`):** Todo texto visível no Markdown e nos gráficos deve estar no idioma solicitado (`en-US`, `pt-BR`, `es-ES`, `it-IT`), ajustando `lang` e `babel-lang` (`american`, `brazil`, `spanish`, `italian`) no frontmatter YAML. Evite plurais concatenados em prosa (como `grupo(s)`) ou listas longas dentro de parágrafos; prefira tabelas ou linhas `**Chave:** Valor`.
- **Máximo de 7 colunas por tabela:** Como textos em `pt`, `es` e `it` são maiores que em `en`, nenhuma tabela pode passar de 7 colunas.
- **Alinhamento explícito nas tabelas:**
  - `:---` (esquerda) para nomes, hosts, recursos e textos.
  - `:---:` (centro) para status, QoS, severidade e políticas.
  - `---:` (direita) para números, réplicas, CPU, memória e percentuais.
- **Listas numeradas:** Use sempre `1.` no código para que o Markdown numere automaticamente (`1, 2, 3...`).
- **Imagens Base64 no final do arquivo:** No texto, use referências (`![alt][fig-arch]`). Coloque todas as definições `[fig-id]: data:image/png;base64,...` apenas nas últimas linhas do `.md`.

---

## 2. Reestruturação da Ordem das Seções (Pirâmide Invertida)
Organize o relatório nesta ordem:
0. **Topo:** Frontmatter YAML + `# H1` + Tabela de Metadados (6 col.) + Aviso de escopo (`>`) + **Sumário (`Report Navigation`)** com links dinâmicos gerados a partir dos títulos traduzidos.
1. **`1. Executive Summary`:** Tabela de totais por severidade + `Key Findings` ordenados da maior para a menor severidade (`🟠` → `🟡` → `🔵`).
2. **`2. Action Plan`:** *(antiga Seção 7)* Plano de ação logo no início para facilitar a decisão.
3. **`3. Reverse Architecture & Redistribution`:** Resumo do diagrama + `[fig-arch]` + fluxo de ingresso + tabela de redistribuição de namespaces + cards dos achados arquiteturais (`RES-ARCH-001`) + link para Apêndice Técnico 3.
4. **`4. Namespace & Workload Inventory`:** *(antiga Seção 2)* Métricas de ingestão em tabela (5 col.) + `Workload details` dividida em **duas subtabelas de ≤ 7 colunas** (1ª: *Compute, Replicas & Probes*; 2ª: *Strategy, Scaling, Config & Placement*) + `Services`, `Routes` e `Pod logs` + link para Apêndice Técnico 4.
5. **`5. CPU & Memory Resources`:** *(antiga Seção 4)* Capacidade do pool + comparativo de snapshot + **Perfis consolidados de containers** (agrupe workloads com mesmos requests/limits/YAML para não repetir o mesmo bloco várias vezes) + HPA + `[fig-capacity]` e `[fig-qos]` + link para Apêndice Técnico 5.
6. **`6. ConfigMaps & Sensitive Data`**
7. **`7. Observability (Metrics, Logs, Monitoring)`** *(antiga Seção 5)*
8. **`8. References`**
9. **`9. Appendices` + Definições Base64 (EOF):** Detalhes técnicos espelhando a nova numeração (`3` a `7`) e, ao final de tudo, as linhas `[fig-*]: data:image/png;base64,...`.

---

## 3. Cores em Markdown Puro e Padronização dos Gráficos PNG

### Cores no texto (Markdown puro)
Use estes ícones fixos antes do rótulo traduzido:
- `🔴` Crítico (`CRITICAL` / `CRÍTICO` / `CRÍTICO` / `CRITICO`)
- `🟠` Alto (`HIGH` / `ALTO` / `ALTO` / `ALTO`)
- `🟡` Médio (`MEDIUM` / `MÉDIO` / `MEDIO` / `MEDIO`)
- `🔵` Baixo / Sinal ML (`LOW` / `BAIXO` / `BAJO` / `BASSO`)
- `🟢` Pronto / Ativo (`Ready`/`Enabled`, `Pronto`/`Ativo`, `Listo`/`Activo`, `Pronto`/`Attivo`)
- `⚪` Indisponível / Vazio (`Unavailable`, `Indisponível`, `No disponible`, `Non disponibile`)

### Estilo e cores das imagens PNG (`drawsvg` + `resvg-py`)
- **Fundo e visual:** Fundo sólido **Branco Puro (`#FFFFFF`)** em todas as imagens (nunca transparente, para manter leitura em Dark Mode e PDF), proporção `16:9`, fontes limpas (`Inter` / `DejaVu Sans` e monospace para nomes técnicos), sem 3D ou sombras.
- **Paleta base:**
  - Neutros: container `#F8FAFC` (borda `#CBD5E1`), trilho `#F1F5F9`, grade `#E2E8F0`, texto principal `#0F172A`, secundário `#475569` / `#64748B`.
  - Recursos: CPU `#2563EB`, Memória `#0D9488`.
  - QoS: `Guaranteed` `#16A34A`, `Burstable` `#F59E0B`, `BestEffort` `#EA580C`.
  - Arquitetura: `Route` (`#F5F3FF` / borda `#7C3AED`), `Service` (`#F0FDFA` / borda `#0D9488`), `Deployment` (`#EFF6FF` / borda `#2563EB`), `ConfigMap/Secret` (`#F8FAFC` / borda `#64748B`, linhas tracejadas).
- **Formato dos 3 gráficos:**
  1. **Arquitetura (`[fig-arch]`):** Fluxo horizontal da esquerda para a direita (`Client` → `Route` → `Service` → `Deployment` → `ConfigMap/Secret`), agrupando fluxos iguais em cards limpos dentro do container do namespace e legenda no rodapé.
  2. **Capacidade do Pool (`[fig-capacity]`):** Barras horizontais normalizadas (`0%` a `100%`) para CPU e Memória sobre trilho `0–100%`, mostrando capacidade total no topo à direita e valor/percentual (`90m / 7,800m (1.15%)`) destacado na barra.
  3. **QoS (`[fig-qos]`):** Gráfico de rosca (*Donut*) à esquerda com o total de workloads no centro e legenda vertical à direita listando as 3 classes (`Guaranteed`, `Burstable`, `BestEffort`), destacando em negrito as que têm contagem `> 0`.