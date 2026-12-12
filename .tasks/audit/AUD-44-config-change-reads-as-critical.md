---
id: AUD-44
title: "Mudança deliberada de fontes vira degradação crítica"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, ops, observabilidade]
related_tasks: [AUD-41, AUD-43, AUD-46]
last_updated: 2026-12-12
---
## Descrição

**Nível: Alto.** Os dois dailies de 2026-12-11 saíram no Telegram como "Pipeline publicado com degradação crítica", e o watchdog das 09h05 mandou 🔴 com 11 pontos. A queda era a decisão do AUD-41 (só fontes brasileiras), não degradação.

`_select_comparison_history` aceita um escopo só com 3 runs. A configuração nova tinha 2, então a comparação caiu para `compatible_kind` (tipo e preset), que mistura os dailies com fontes estrangeiras. O watchdog ainda soma o aviso de queda do `functional_count.history`, que sempre alarma acima de 30%.

### Evidência

Medição de 2026-12-11, `data/dashboard/latest.json` e `data/performance_history.json` da máquina de cálculo. [M] é medido e [I] é inferido.

- Daily `d58fad7c`: 54.871 válidos contra a mediana de 134.024; `valid_delta_pct` -59,06, `checked_delta_pct` -73,95 e taxa +13,66 pp [M].
- `baseline.scope` = `compatible_kind`, com 7 runs de `config_hash` anterior. `config_hash` novo em 2 runs (`22af809b`, `d58fad7c`) [M].
- `functional_count.history`: 136.603 em 2026-12-10 e 55.018 em 2026-12-11; o watchdog marcou queda crítica de 59% [M].
- Sem mudança, o alarme repete até o terceiro daily da configuração nova [I].

### Impacto

Alarme falso no canal que o dono lê todo dia ensina a ignorar o "crítico".

### Abordagem correta

Quando a comparação cai para `compatible_kind` porque a configuração mudou, e o pool mudou junto com os válidos sem piora da taxa, o run está em formação de baseline (`warming_up`), com o motivo explícito. Queda com pool estável ou taxa pior continua alarmando, como no caso do egress de 2026-10.

## Passos de implementação

- [x] `_performance_summary` recebe o escopo e a contagem de runs da configuração atual. Com escopo `compatible_kind`, configuração atual abaixo de `min_runs`, `|checked_delta_pct|` ≥ `IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT` (padrão 30) no mesmo sentido dos válidos e taxa sem queda além de `IPTV_HEALTH_RATE_WARN_PP`, a queda de válidos vira contexto (`config_changed`, nível `info`) e o status é `warming_up`. Evidência: `comparison_scope`/`current_config_runs` em `src/iptv_pipeline.py`, contagem em `_current_config_runs`; `info` fora do status e do `quality_score`.
- [x] `performance.baseline` passa a ter `scope`, `reason` (`config_changed` ou ausente) e `current_config_runs`. Evidência: `test_new_source_config_forms_a_baseline_instead_of_critical` e `test_build_stats_marks_new_source_config_as_warming_up`; `check_performance.py` e o `/status` do bot deixam o `info` fora dos motivos.
- [x] A mensagem de conclusão do daily (`run_pipeline_remote.sh`) explica a baseline nova, com o tamanho da mudança do pool e quantos runs faltam. Evidência: linha `🧭 Fontes mudaram: pool … vs mediana; baseline nova em formação (n/3 runs).` no lugar de `📉 Vs. anterior`, `test_config_change_explains_the_new_baseline`.
- [x] O watchdog rebaixa a queda do `functional_count.history` a contexto quando `baseline.reason` é `config_changed`. Evidência: `add_info` na seção 3 de `tools/ci/watchdog.sh`, lendo `data/dashboard/latest.json`.
- [x] Hub (`StatsPanel`, tipos em `api/client.ts`) mostra o motivo da baseline em formação. Evidência: "Baseline nova em formação: as fontes mudaram (2/3 runs)".
- [x] `docs/reference/configuration.md` e `docs/operations/observability.md` descrevem a regra e a variável nova (`IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT`); `docs/operations/docker-local.md` passou a descrever os escopos.

## Critérios de aceite

### Testes

Fixtures sintéticas. Cada teste de regressão falha sem a correção.

- [x] Teste: configuração nova com pool -74%, válidos -59% e taxa melhor dá `warming_up` com `config_changed`. `tests/test_performance_stats.py::test_new_source_config_forms_a_baseline_instead_of_critical` (falha sem a correção).
- [x] Teste: mesma queda de válidos com pool estável continua `critical`. `test_same_drop_with_stable_pool_stays_critical`.
- [x] Teste: configuração nova com taxa caindo além do aviso continua alarmando. `test_new_config_with_falling_rate_keeps_alarming`.
- [x] Teste: watchdog com `baseline.reason = config_changed` não conta a queda do histórico como ponto acionável. `tests/test_watchdog_alerts.py::test_drop_after_deliberate_source_change_is_context` (falha sem a correção); sem o motivo a queda de 59% segue crítica.
- [x] Teste do Hub para o texto da baseline em formação. `StatsPanel.test.tsx` (falha sem a correção).

### Verificação em produção

- [x] O daily seguinte ao deploy não sai como degradação crítica pela queda do AUD-41, e o watchdog não repete o 🔴. Daily `5dccabcf` de 2026-12-12 conferido: `performance.status` `degraded` (score 90) só pelo aviso `source_fetch_failures` (12/172 fontes, 7,0%, acima do piso de 3%); a queda virou `config_changed` nível `info` (escopo `compatible_kind`, fontes 1.751 → 172, pool -73,9%, válidos -59,9% vs mediana, `current_config_runs` 1 de 3) e a mensagem traz a linha 🧭 no lugar de "📉 Vs. anterior". Watchdog de 2026-12-12 09:04: 🟡 aviso com 3 pontos, nenhum 🔴 e nenhum ponto pela queda do AUD-41; o histórico compara com a véspera (55.018 → 53.974, -1,9%, abaixo do limiar), então a queda de 2026-12-11 não se repete nem como contexto ℹ️.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. Lista no PR #140: `ruff check`, `ruff format --check`, `mypy src`, ShellCheck 0.12.0, `tasks_check`, `check_agent_instructions`, `check_release_metadata`, pytest 3.11 com cobertura (3.666 passed, TOTAL 99%), Hub `lint`/`typecheck`/`test:coverage` (652 passed)/`build`, Playwright (30 passed), site `npm test`/`build` e gitleaks sem vazamento.
- [x] Merge no `main` com o `CI ok` verde. PR #140, merge `ea1df62` em 2026-12-12; `CI ok` verde no PR e no `main`.

## Notas

- Achado na revisão dos runs e das mensagens do Telegram de 2026-12-11.
- O aviso "12/175 fontes falharam no fetch" é real e continua; ele sozinho deixa o run "degradado", não crítico.
- Revisão do branch (2026-12-12): quarentena e revive automáticos também mudam o `config_hash` (51 de 99 dailies com até 3 runs da configuração atual em `compatible_kind`), então a regra passou a exigir que o número de fontes mude de verdade: `fetch_total` do run contra a mediana do `sources_total` do histórico, com |Δ| ≥ `IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT` (padrão 10). Sem o campo, não dispara. Evidência: `test_automatic_config_change_without_source_change_stays_critical` (pool -40%, válidos -40%, taxa estável, mesmas fontes continua `critical`; falha sem a correção) e `test_config_change_requires_a_real_source_count_change`. O `info` cita "fontes 1.751 → 175".
- `current_config_runs` inclui o run atual ("2/3 runs" no 2º daily) e `baseline.config_min_runs` expõe o mínimo; mensagem do daily, watchdog e Hub usam esse valor em vez de "/3" fixo, e variação ou contagem ausentes saem do texto (`test_config_change_line_uses_the_min_runs_from_the_baseline`, `test_config_change_line_omits_missing_numbers`, `test_config_change_context_uses_the_min_runs_from_the_baseline`, teste do Hub "2/4 runs").
