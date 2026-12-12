---
id: AUD-46
title: "Watchdog manda linha de progresso no lugar do alerta"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, ops, observabilidade]
related_tasks: [AUD-44]
last_updated: 2026-12-12
---
## Descrição

**Nível: Médio.** O watchdog de 2026-12-10 (09h04) mandou um único ponto de atenção: `⚠️ [info] parse: functional.m3u — 100,000 entradas lidas...`.

O filtro de progresso existe em `add_classified` desde 2026-12-07, mas a checagem do orçamento do snapshot chama `add_alert` com a saída inteira de `tools/check_snapshot_budget.py`, juntando stdout e stderr. Com o catálogo acima de 100 mil entradas, a primeira linha era o progresso do parse e a mensagem real ("zona de aviso") vinha depois, numa linha sem marcador. Os caminhos "Vigia ... falhou" usam `tail -n 1`, que pode ser a mesma linha de progresso.

### Evidência

- Telegram de 2026-12-10 09h04: 1 ponto, só a linha de progresso [M].
- Naquele dia o snapshot tinha mais de 100 mil entradas e o orçamento estava na zona de aviso [I].

### Impacto

O aviso real (snapshot perto do limite que o Android recusa) chega ilegível.

### Abordagem correta

Uma função filtra progresso (`[info]`, `[debug]` e prefixo de prioridade do journal) antes de qualquer saída de vigia virar alerta; o orçamento usa só a linha do veredito.

## Passos de implementação

- [x] Função de filtro no `watchdog.sh` usada pelo orçamento e por todos os caminhos `tail -n 1`. `is_progress_line` (o mesmo `case` que o `add_classified` já usava, agora compartilhado), `useful_lines` e `last_useful_line`; trocados os `tail -n 1` de comparativo, hosts, fontes, orçamento e auxiliares. A saída de sucesso do vigia de fontes também passa por `useful_lines`, para a contagem de transições omitidas não contar progresso.
- [x] O orçamento manda só a linha "zona de aviso", como um ponto.

## Critérios de aceite

### Testes

- [x] Teste: orçamento na zona de aviso com progresso antes da linha gera um ponto com o texto do veredito (falha sem a correção). `test_snapshot_budget_warning_sends_only_the_verdict` em `tests/test_watchdog_alerts.py`.
- [x] Teste: vigia que falha com progresso no fim mostra a última linha útil. `test_failed_vigia_shows_the_last_useful_line`, para os cinco vigias e com progresso `[info]` e com prefixo do journal; os dez casos falham sem a correção.

### Verificação em produção

- [x] O watchdog seguinte ao deploy não traz linha de progresso (`[info]`, `[stage]`) como ponto de alerta. Watchdog de 2026-12-12 09:04 (imagem `ea1df62`): 3 pontos, todos alertas reais (fetch de fontes, queda de um host, fonte em quarentena); nenhum começa com `[info]`, `[debug]` ou `<N>[`, e o orçamento do snapshot não gerou ponto.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Lista no PR #140: `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, `tasks_check`, `check_agent_instructions`, `check_release_metadata`, pytest 3.11 com cobertura (3.666 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage` (652 passed)/`build`, Playwright (30 passed), site `npm test`/`build` e gitleaks sem vazamento.
- [x] Merge no `main` com o `CI ok` verde. PR #140, merge `ea1df62` em 2026-12-12; `CI ok` verde no PR e no `main`.

## Notas

- Achado na revisão das mensagens do Telegram de 2026-12-10 e 2026-12-11.
- Revisão do branch (2026-12-12): vigia que falhava só com progresso na saída gerava "Vigia comparativo falhou: ." (e o mesmo nos vigias de hosts e de jobs auxiliares), porque `last_useful_line` fica vazia. Os três passaram a usar `${…:-sem detalhe}`, como o vigia de fontes. Evidência: `tests/test_watchdog_alerts.py::test_failed_vigia_with_only_progress_says_no_detail` (comparativo, hosts, auxiliares, fontes; os três primeiros falham sem a correção).
