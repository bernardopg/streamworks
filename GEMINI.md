@AGENTS.md

# StreamWorks — instruções (Gemini CLI / Antigravity / Qwen Code)

`AGENTS.md` é a fonte única de regras do repositório e é importado acima. Não
duplique regras aqui.

Ferramentas que leem apenas nomes próprios de arquivo (Gemini CLI, Qwen Code)
encontram este arquivo; ferramentas que leem `AGENTS.md` (Codex, Cursor,
Copilot, opencode, Claude Code, Aider) usam o arquivo canônico diretamente.

Os dois gates que mais reprovam o pipeline e que valem mesmo sem ler o resto:

```bash
pytest tests -q --tb=short -W error -n auto --dist worksteal \
  --ignore=tests/test_benchmarks.py --cov=src --cov-branch --cov-fail-under=93
ruff format --check src tests tools
```

- `--cov-fail-under=93`: cobertura de `src/` inteiro com branch coverage. Código
  novo em `src/` exige teste no mesmo commit.
- `ruff format --check`: `ruff check` limpo não garante formatação; o CI roda o
  format e reprova qualquer arquivo fora do padrão.
- Sempre confira o **exit code** do pytest: a suíte pode passar e o job falhar
  pela cobertura.

Cobertura e tarefas: o estado real de cobertura de todos os componentes está
em `COVERAGE.md`; o processo para medir, aumentar cobertura e registrar bugs
achados por teste é a skill `.agents/skills/streamworks-test-coverage/SKILL.md`;
o planejamento (épicos, tarefas `COV-*`, sprints) vive em `.tasks/` e é
validado por `python tools/tasks_check.py check`.
