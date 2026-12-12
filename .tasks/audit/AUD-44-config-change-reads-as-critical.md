---
id: AUD-44
title: "Mudança deliberada de fontes vira degradação crítica"
status: To Do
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

- [ ] `_performance_summary` recebe o escopo e a contagem de runs da configuração atual. Com escopo `compatible_kind`, configuração atual abaixo de `min_runs`, `|checked_delta_pct|` ≥ `IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT` (padrão 30) no mesmo sentido dos válidos e taxa sem queda além de `IPTV_HEALTH_RATE_WARN_PP`, a queda de válidos vira contexto (`config_changed`, nível `info`) e o status é `warming_up`.
- [ ] `performance.baseline` passa a ter `scope`, `reason` (`config_changed` ou ausente) e `current_config_runs`.
- [ ] A mensagem de conclusão do daily (`run_pipeline_remote.sh`) explica a baseline nova, com o tamanho da mudança do pool e quantos runs faltam.
- [ ] O watchdog rebaixa a queda do `functional_count.history` a contexto quando `baseline.reason` é `config_changed`.
- [ ] Hub (`StatsPanel`, tipos em `api/client.ts`) mostra o motivo da baseline em formação.
- [ ] `docs/reference/configuration.md` e `docs/operations/observability.md` descrevem a regra e a variável nova.

## Critérios de aceite

### Testes

Fixtures sintéticas. Cada teste de regressão falha sem a correção.

- [ ] Teste: configuração nova com pool -74%, válidos -59% e taxa melhor dá `warming_up` com `config_changed`.
- [ ] Teste: mesma queda de válidos com pool estável continua `critical`.
- [ ] Teste: configuração nova com taxa caindo além do aviso continua alarmando.
- [ ] Teste: watchdog com `baseline.reason = config_changed` não conta a queda do histórico como ponto acionável.
- [ ] Teste do Hub para o texto da baseline em formação.

### Verificação em produção

- [ ] O daily seguinte ao deploy não sai como degradação crítica pela queda do AUD-41, e o watchdog não repete o 🔴.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Achado na revisão dos runs e das mensagens do Telegram de 2026-12-11.
- O aviso "12/175 fontes falharam no fetch" é real e continua; ele sozinho deixa o run "degradado", não crítico.
