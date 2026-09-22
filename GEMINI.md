@AGENTS.md

# StreamWorks — instruções (Gemini CLI / Antigravity / Qwen Code)

`AGENTS.md` é a fonte única de regras do repositório e é importado acima. Não
duplique regras aqui.

Ferramentas que leem apenas nomes próprios de arquivo (Gemini CLI, Qwen Code)
encontram este arquivo; ferramentas que leem `AGENTS.md` (Codex, Cursor,
Copilot, opencode, Claude Code, Aider) usam o arquivo canônico diretamente.

Os dois gates que mais reprovam o pipeline e que valem mesmo sem ler o resto:

```bash
pytest tests -q --tb=short -W error --ignore=tests/test_benchmarks.py \
  --cov=src --cov-branch --cov-fail-under=93
ruff format --check src tests tools
```

- `--cov-fail-under=93`: cobertura de `src/` inteiro com branch coverage. Código
  novo em `src/` exige teste no mesmo commit.
- `ruff format --check`: `ruff check` limpo não garante formatação; o CI roda o
  format e reprova qualquer arquivo fora do padrão.
- Sempre confira o **exit code** do pytest: a suíte pode passar e o job falhar
  pela cobertura.
