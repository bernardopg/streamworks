---
id: AUD-03
title: "Pulo do circuit breaker gravado como falha testada"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, critico, pipeline, fase-0]
related_tasks: [AUD-02, AUD-08, AUD-23]
last_updated: 2026-12-15
---
## Descrição

**Nível: Crítico.** Uma URL que ninguém testou vira falha no catálogo e envenena cofre, blocklist e gate da full ao mesmo tempo.

Na 2ª passagem, o detalhe de uma URL pulada pelo breaker recebe o prefixo `[transient]` antes de `[circuit-breaker]`. Com isso `_is_untested_skip` não reconhece o pulo, e o catálogo grava `failed`. O cofre conta essa falha, o auto-block do host usa a contagem e o gate da full lê `transient_unresolved`, que não inclui esses casos.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_pipeline.py:9520-9525` prefixa `[transient]`; `:8084` (`_is_untested_skip`) dá falso; `src/iptv_catalog.py:2276` grava `failed` [M].
- Run `2057cb55`: 2.503 falhas `failed` de um único host com esse detalhe; o motivo real era só `preflight_http=000` [M].
- O auto-block gravou o host com "2526 streams 0% ok", quando houve 62 testes reais: evidência inflada ~40× [M].
- Gate da full mede 2.966 transitórios não resolvidos (1,2%), enquanto `failure_classes.transient` é 21.774 (13,4%) [M].

### Impacto

Falhas falsas em milhares de URLs por run, bloqueio de host com evidência falsa e um gate cego ao próprio problema.

### Abordagem correta

Pulo é ausência de teste, nunca falha. O marcador do pulo tem de ser estrutural (campo), não texto prefixado, e o gate lê as classes de falha.

## Passos de implementação

- [x] Marcador do pulo no início do detalhe: na 2ª passagem, o pulo do breaker mantém
      `[circuit-breaker]` na frente em vez de `[transient] [circuit-breaker]`
      (`src/iptv_pipeline.py`, segunda passagem). O campo estrutural próprio fica
      para a AUD-20, que cria o módulo único de classificação de resultado; hoje o
      detalhe é o contrato lido por cache, catálogo, cofre e relatórios.
- [x] `_is_untested_skip` reconhece o pulo e o catálogo grava `skipped`
      (`record_validation(tested=not _is_untested_skip(detail))`). O motivo ganhou
      nome próprio, `retry_circuit`, separado do `host_circuit` da 1ª passagem.
- [x] O auto-block conta só testes reais: `suggest_blocked_hosts` e
      `suggest_collapsed_hosts` já filtram `status IN ('ok','failed')`; o defeito
      era o pulo chegar como `failed`.
- [x] O gate da full usa `max(transient_unresolved, failure_classes.transient +
      retry_circuit)` e aceita `retry_circuit` como cobertura (teve teste fresco),
      no `full_quality_gate` e no `full_candidate_gate` (`src/iptv_quality.py`).
- [x] Script de reparo descartado: as sugestões de bloqueio leem só os últimos
      runs, então as falhas falsas antigas saem da janela sozinhas em poucos
      runs; reescrever `validation_results` de 15,8 GB não compensa.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste de regressão: `test_breaker_skip_in_second_pass_stays_untested`
      (`tests/test_validation_request_context.py`). Sem a correção: 6 inválidas e 6
      suspeitas no cofre; com ela: 2 inválidas, 4 `retry_circuit`. Falha sem a
      correção (controle negativo rodado).
- [x] `suggest_collapsed_hosts` e `suggest_blocked_hosts` ignoram pulos:
      `test_blocked_and_collapsed_hosts_ignore_untested_skips`
      (`tests/test_ops_hardening.py`), que já existia.
- [x] Teste do gate: `test_full_gates_count_retry_breaker_skips_as_unresolved_not_gap`
      e `test_full_candidate_gate_accepts_retry_breaker_skips`
      (`tests/test_transient_retry_and_gate.py`): 25% de transitórios por
      `failure_classes` reprova no teto de 20%; pulo do breaker principal segue
      sendo buraco de cobertura.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Falhas `failed` com detalhe de breaker | 2.503 num host (full `2057cb55`) | 0 | consulta ao `catalog.db` do run |
| Hosts auto-bloqueados com evidência de pulo | ≥ 1 | 0 | `blocked_hosts.txt` + relatório do host-block |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Consulta ao `catalog.db` de produção em 2026-12-15 (`validation_results` por
      run, `status='failed'` com `detail_sanitized` contendo `circuit-breaker`).
      Linha de base, full `2057cb55` (2026-12-09): 17.815 falhas `failed` com
      detalhe de breaker, todas com o prefixo `[transient] [circuit-breaker]`
      (os 2.503 de um host citados na evidência são parte delas). Resultado nos 9
      runs depois do merge do #101 (7 dailies e 2 VOD, de `22af809b` a
      `c208589e`): **0** em todos; os pulos da 2ª passagem agora saem como
      `skipped` (de 157 a 1.826 por run).
- [x] Hosts auto-bloqueados com evidência de pulo: **0**. A única entrada por
      "0% ok" depois do merge (2026-12-11, "118 streams") tem 61 falhas testadas
      por run e nenhuma com detalhe de breaker; os 895 `skipped` do host não
      entraram na conta. As demais entradas do período são por colapso, que
      não lê o detalhe da falha. O host-block de 2026-12-14 e de 2026-12-15 não
      aplicou nenhum host.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. No PR #101.
- [x] Merge no `main` com o `CI ok` verde. PR #101 (`c018165`, 2026-12-10).

## Notas

- 2026-12-10: o `fresh_tested` passa a excluir as URLs que terminam como
  `retry_circuit`, porque o único teste delas foi um transitório inconclusivo.
  O teste `test_deferred_retry_gives_up_on_host_that_keeps_timing_out` fixava
  o valor antigo (7) e foi atualizado para 3, com a explicação.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
- 2026-12-15: ainda não houve full depois do merge (a seguinte é a de
  2026-12-16). O gate da full com `retry_circuit` está coberto pelos testes;
  a full só confirma o número de produção.
