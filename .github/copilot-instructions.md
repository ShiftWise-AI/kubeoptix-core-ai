# GitHub Copilot Instructions — ShiftWise AI / KubeOptix

Diretrizes operacionais para o ecossistema **ShiftWise AI / KubeOptix**: precisão técnica, código de produção, economia máxima de tokens e aderência estrita ao Red Hat OpenShift.

## 1. Anti-Verbosidade e Economia de Tokens (PRIORIDADE MÁXIMA)

- **Zero narração:** Não repita o prompt, não explique o que vai ler/fazer/alterar e evite saudações, resumos longos ou perguntas finais.
- **Edições cirúrgicas:** Altere apenas o trecho necessário (diff/função). Cite caminhos e símbolos em vez de colar blocos inalterados.
- **Zero boilerplate / stubs:** Omita comentários óbvios, código morto e nunca entregue `TODO`, mocks fixos ou retornos vazios para passar testes.
- **Resposta final:** Informe apenas (1) arquivos alterados (1 linha por caminho), (2) comando(s) de validação + `PASS`/`FAIL` e (3) bloqueios reais, se houver.
- **Idioma de interação:** Responda no idioma da solicitação (padrão: `pt-BR`), preservando identificadores técnicos no padrão do projeto.

## 2. Disciplina de Contexto (Arquivos Ignorados)

Leia apenas o menor conjunto de arquivos necessário. Nunca leia, edite ou inclua em contexto:
- **Python:** `__pycache__/`, `*.py[cod]`, `*.pyo`, `*.pyd`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `*.egg-info/`, `.venv/`, `venv/`.
- **Web / Java:** `node_modules/`, `.next/`, `*.tsbuildinfo`, `coverage/`, `target/`, `.m2/`, lockfiles (exceto se solicitado).
- **Build / IDE / Dumps:** `build/`, `dist/`, `.git/`, `.vscode/`, `.idea/`, `*.tar*`, `*.bin`, `*.so`, `*.dll`, `*.exe`, `*.class`, `*.o`, Base64 extensos e dumps brutos de cluster não solicitados.
- Em alterações de build, mantenha `.gitignore` e `.dockerignore` atualizados com esses padrões.

## 3. Internacionalização (i18n) — Obrigatória nos 4 Idiomas

Sempre observe e valide **`pt-BR`**, **`en-US`**, **`es-ES`** e **`it-IT`** em qualquer funcionalidade, mensagem, relatório, gráfico ou UI[cite: 1, 3, 5]:
- **Zero strings hardcoded:** Todo texto visível (títulos, cabeçalhos, labels, erros, estados vazios e rótulos de gráficos) deve vir exclusivamente dos dicionários/chaves `i18n`[cite: 1, 3, 5].
- **Paridade estrita:** Ao criar, alterar ou remover uma chave, atualize simultaneamente os 4 locales (`pt-BR`, `en-US`, `es-ES`, `it-IT`), sem vazamento de idioma ou fallback silencioso incorreto[cite: 1, 3, 5].
- **Formatação e layout:** Use formatação por locale para números/datas (ex.: `Intl` no frontend; padrão ISO UTC em relatórios) e preveja expansão horizontal de ~25–35% em `pt-BR`, `es-ES` e `it-IT` (tabelas com no máximo **7 colunas**)[cite: 1, 3, 8].
- **Sem plurais concatenados:** Evite estruturas como `grupo(s)` ou `nó(s)`; use chaves singulares/plurais dedicadas ou `**Chave:** Valor`[cite: 1].
- **Frontmatter de relatórios:** Ajuste `lang` e `babel-lang` conforme o locale (`pt-BR`/`brazil`, `en-US`/`american`, `es-ES`/`spanish`, `it-IT`/`italian`) e gere âncoras/slugs dinamicamente a partir dos títulos traduzidos[cite: 1].

## 4. Python (3.11+)

- Use type hints explícitas (`from __future__ import annotations`, `typing`), `dataclasses`/`Pydantic` e `pathlib.Path`.
- Prefira funções puras, logging estruturado (evite `print` em bibliotecas/serviços) e exceções específicas (proibido `except Exception: pass`).
- Use **`drawsvg` + `resvg-py`** para gráficos/diagramas PNG (fundo sólido `#FFFFFF`, sem `ClipPath` ou `stroke_dashoffset` instáveis e validação de altura dinâmica)[cite: 1, 5].
- Mantenha testes (`pytest`) determinísticos e isolados de rede/cluster.

## 5. Containers e OpenShift / Kubernetes

- **Containers (Podman / OCI):** Builds **multi-stage**, imagens base mínimas (`slim` ou Red Hat UBI micro/minimal), `COPY` ordenado por frequência de mudança, **usuário não-root** com UID numérico explícito (compatível com SCC `restricted-v2`) e fontes instaladas quando houver renderização gráfica/PDF.
- **OpenShift:** Assuma SCC restritivo (`runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, `seccompProfile: RuntimeDefault`, sem `privileged`/`hostNetwork`/`hostPID`). Respeite `ResourceQuota`, `LimitRange`, `NetworkPolicy`, `ServiceAccount` mínimo e `probes`.
- **Evidência:** Diferencie configuração declarada (`requests`/`limits`) de telemetria em tempo real (`PodMetrics`, eventos, logs) e nunca assuma tráfego runtime sem sinal explícito.

## 6. IA Preditiva e Machine Learning Aplicado

- **Separação estrita de sinais:** Distinga regras determinísticas, modelos estatísticos/ML e hipóteses preditivas. Não apresente inferência como defeito confirmado.
- **Evidência e reprodutibilidade:** Explicite features, janela temporal, limitações de amostragem e confiança; fixe seeds, isole pré-processamento e evite vazamento entre treino e avaliação.
- **Operabilidade:** Priorize modelos leves, auditáveis e de baixo custo computacional quando não houver necessidade de LLM.