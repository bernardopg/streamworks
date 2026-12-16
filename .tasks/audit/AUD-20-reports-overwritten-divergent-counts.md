---
id: AUD-20
title: "Relatórios sobrescritos e contagens divergentes entre estágios"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, pipeline, fase-0]
related_tasks: [AUD-19]
last_updated: 2026-12-16
---
## Descrição

**Nível: Alto.** O mesmo run tem três números de transitório e dois de "ok", e relatórios de um run apagam os de outro.

O diretório de relatórios é por data: uma full e um daily no mesmo dia se sobrescrevem. O `channel_index` conta "ok" com uma definição e o validate com outra. `latest-full.json` sai com campos nulos.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `data/reports/2026-12-09/`: fetch/merge/validation/daily.json são da full; os do daily `f8495fdb` se perderam [M].
- `channel_index` recebe 230.004 URLs, 199.597 em cards (30.407 sem card), 119.232 ok contra 136.603 publicadas [M].
- Run `2057cb55`: transitório = 21.774, 8.429 ou 2.966, conforme o relatório [M].
- `latest-full.json` com `connection.run_id` e `preset` nulos [M].

### Impacto

Relatórios perdidos e números que não fecham; benchmarks impossíveis [M].

### Abordagem correta

Um diretório por `run_id` e uma definição única de "ok" e de "transitório" num módulo compartilhado por validate, índice e relatórios.

## Passos de implementação

- [x] Em vez de mudar o layout (dezenas de leitores usam `reports/<dia>/`), o primeiro
      estágio de um daily ou de uma full move os relatórios soltos de outro run do dia para
      `reports/<dia>/runs/<run_id>/` (`_preserve_previous_run_reports`), por rename. Medido em
      2026-12-10: o `run-<id>.json` já guardava todos os estágios de cada run, compactados;
      o que se perdia eram os arquivos soltos (`ranking.csv`, `qos.json`, `predictions.json`,
      `validation.json` integral, `fetch.tsv`, `report.html`).
- [x] Módulo único de classificação de resultado usado por validate, `channel_index` e relatórios:
      `src/validation_outcome.py` define pulo sem teste, host fora do ar, transitório,
      inconclusivo (o que a histerese segura), classe da falha, status no catálogo, motivo
      da perda, total de transitórios e saúde "funcionando" do índice. Validate,
      histerese, catálogo, índice, funil do país, funil do run, gate da full e
      `tools/ci/validate_full_run.py` leem dele; os nomes antigos do `iptv_pipeline`
      ficam como apelidos. Os motivos do índice e do funil do país passam a ser a classe
      do validate (`dead_http`, `transient`, `not_tested`...), não `http`, `timeout`,
      `host_fora_do_ar`, `outro`; o total de transitórios é um só (`transient_total`,
      as classes `transient` mais os pulos `retry_circuit`), no funil e no gate. A
      histerese passa a segurar também `http_5xx`, `rate-limited` e `transient`, que o
      validate já tratava como transitórios e a lista própria dela não via. O índice
      grava a saúde por URL (`health_urls`) e o funil do run ganha `concordancia_ok`.
- [x] Investigar e corrigir as 30.407 URLs sem card. Com o escopo BR sobraram 7 no daily `d58fad7c`, todas com título lixo (`#EXTINF` da fonte vazado para o título, user-agent no lugar do nome, nome repetido) ou `rtp://`; 3 estavam publicadas. O normalize agora repara o título (`repair_garbage_title`) ou descarta a entrada (`titulo_invalido` no funil), com a mesma regra do índice (`is_garbage_title`, usada pelo Control Room). Os 80 "a mais" do `meta.urls` são cópias do mesmo stream (`copies`), não URLs sem card.
- [x] Preencher `connection.run_id` e `preset` no `latest-full.json`: o contexto da full era coletado antes do `export STREAMWORKS_RUN_ID`; agora recebe run_id, tipo e preset na chamada.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] `tests/test_run_reports_preserved.py` (4 testes, falham sem a correção): os arquivos do
      run anterior vão para `runs/<id>/`; os que já levam o run no nome e os do VOD ficam;
      mesmo run, VOD e job sem tipo não movem nada; dono lido do primeiro relatório com
      `run_id`.
- [x] Teste: validate e índice dão o mesmo número de ok para a mesma entrada sintética:
      `test_validate_and_index_agree_on_ok_for_the_same_input`
      (`tests/test_validation_outcome.py`): 2 válidas e 1 segurada pela histerese dão 3
      funcionando nos dois lados, o motivo de cada falha é a classe do validate e o funil
      fecha com diferença 0. Falha sem a correção (controle negativo: o índice dizia
      `http` onde o validate diz `dead_http`). Mais 26 testes das regras.
- [x] Teste: toda URL publicada pertence a um card (`test_normalize_repairs_or_drops_garbage_titles` e `test_garbage_title_rule_is_shared_with_the_hub_index`: nada que o índice recusa passa do normalize).

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Relatórios perdidos por sobrescrita | ≥ 1 run | 0 | `data/reports/` |
| Diferença de ok entre validate e índice | 17.371 | 0 | `funnel.json` |
| URLs sem card | 30.407 | 0 | `channel_index.db` |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
      Daily manual `c208589e` (2026-12-15), código do `main`: relatórios perdidos 0 (o
      daily `909aa9a5` da manhã ficou em `reports/2026-12-15/runs/909aa9a5…/`); "ok"
      por URL 54.486 no índice (54.288 ok + 198 instáveis, log do build) e 54.486
      publicadas, diferença 0; URLs sem card 0 (as 15 publicadas fora das variantes são
      cópias do mesmo stream juntadas num card, `copies`). O que seguia divergente era o
      motivo e o transitório: o índice dava `url_invalida` 959, `http` 941,
      `autenticacao` 598, `timeout` 36 contra `dead_http` 750, `transient` 657,
      `auth_required` 218 do validate; e o run tinha 657 (classes), 528 (não resolvidos) e
      699 (classes mais `retry_circuit`) transitórios. Depois do merge, o índice e o funil
      usam a classe do validate e o total é um só (699 no mesmo run).
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto: pytest 3.11 com
      cobertura (4.026 passed, TOTAL 99%, `validation_outcome.py` em 100%), ruff check,
      ruff format --check, mypy src.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Medição de 2026-12-11 no daily `d58fad7c` (índice montado às 04:40): o índice tem 54.857 variantes `ok` e 161 `instavel`, somando as 55.018 publicadas, sem diferença. Contra o `valid` do validate (54.871) sobram 14: o índice conta o publicado (histerese incluída), o validate conta o testado ok no run. A linha de base de 17.371 vinha das URLs sem card. URLs do `normalized.m3u` sem card: 30.407 → 7 com o escopo BR → 0 com o reparo (os 9 títulos lixo do `normalized.m3u` real são reparados, nenhum descartado; o VOD não tem nenhum).
- Segue aberto o módulo único de classificação: a soma fecha, mas validate e índice ainda calculam "ok" em lugares diferentes.
- 2026-12-10: preservação por run no branch `fix/aud-20-preserve-run-reports`. Seguem
  abertos o módulo único de "ok", as 30.407 URLs sem card e os campos nulos do
  `latest-full.json`: são correções de contagem, não de perda, e vão num PR próprio.
- Fase 0 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
