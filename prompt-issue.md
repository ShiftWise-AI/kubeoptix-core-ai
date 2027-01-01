Leia `.github/copilot-instructions.md` antes de qualquer ação e siga todas as regras (anti-verbosidade, economia de tokens, zero stubs e disciplina de contexto).

Implemente com rigor a issue #<NUMERO_DA_ISSUE>.

# Regras de Execução
1. **Contexto mínimo:** inspecione apenas os arquivos diretamente afetados pela issue. Ignore artefatos compilados, caches, lockfiles, metadados de IDE/VCS (`__pycache__/`, `.venv/`, `target/`, `.m2/`, `node_modules/`, `dist/`, `build/`, `.git/`, `.vscode/`, `.idea/`), dumps extensos e strings Base64.
2. **Escopo estrito e edições cirúrgicas:** altere somente o necessário para cumprir 100% dos critérios de aceite da issue. Não refatore código não relacionado e não quebre contratos existentes.
3. **Zero stubs / código de fachada:** proibido usar `TODO`, mocks fixos ou retornos vazios para forçar testes a passar.
4. **Validação obrigatória:** execute apenas os comandos de teste/lint/build aplicáveis ao repositório alterado e corrija qualquer falha encontrada antes de encerrar.

# Formato de Saída Final (ZERO narração, ZERO explicações, ZERO perguntas)
Responda **estritamente** com:
1. Arquivos alterados (1 linha por caminho, sem descrição).
2. Comando(s) de validação executados + `PASS`/`FAIL`.
3. Bloqueios ou erros reais (somente se existirem).