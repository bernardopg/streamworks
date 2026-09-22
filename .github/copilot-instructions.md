# StreamWorks — instruções para agentes

Este repositório usa [`AGENTS.md`](AGENTS.md) na raiz como fonte única de
instruções para agentes de código. Leia o arquivo completo antes de propor
qualquer mudança.

Resumo do que ele fixa (o detalhe está lá):

- Rode `ruff check`, `ruff format --check`, `mypy src` e `pytest` com
  `--cov-fail-under=93` antes de declarar concluído.
- Código novo em `src/` exige teste no mesmo commit: a cobertura de 93% é gate
  bloqueante do pipeline.
- `ruff format` roda no CI; formatação descuidada reprova mesmo com o lint limpo.
- `shellcheck` local deve ser 0.11.x, igual ao do runner.
- Não versione artefatos gerados.

A tabela de gates por tipo de mudança, as armadilhas que já quebraram o pipeline
e as convenções do projeto ficam em `AGENTS.md`.
