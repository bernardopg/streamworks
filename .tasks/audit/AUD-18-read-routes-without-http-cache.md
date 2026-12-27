---
id: AUD-18
title: "Rotas de leitura sem cache HTTP, com gzip por pedido e varredura linear"
status: Done
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [CAT-06, AUD-39, AUD-31]
last_updated: 2026-12-27
---
## Descrição

**Nível: Alto.** Cada troca de aba refaz trabalho caro no host mais fraco do sistema.

`/api/channel-groups`, `/api/categories` e `/api/category-brands` não mandam ETag nem Cache-Control. `ChannelIndex.query` varre os 118 mil cards a cada página; Destaque faz 6 varreduras; as facetas vêm em toda página 0. O gzip é refeito a cada resposta, inclusive de chunk imutável. `ThreadingHTTPServer` com GIL em 2 núcleos faz uma montagem travar o resto da API.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `control_room_server.py:6990-7040` sem ETag; `:5003` e `:5042` gzip por pedido [M].
- `channel_index.py:364` varre todos os cards [M].
- `query({})` 0,65 s nesta máquina (~2–2,5 s no host [I]); facetas 0,23 s [M].
- Montagem do v1 já medida em 5–9 s por pedido no host (comentário em `:3255`) [M].

### Impacto

Segundos por página no host e API travada durante montagens [I].

### Abordagem correta

A auditoria propôs ETag com 304, facetas sob pedido, LRU por filtros, listas pré-computadas, índice invertido, cursor e gzip calculado uma vez.

A medição de 2026-12-11 no host, com o contêiner aquecido e o índice do daily `d58fad7c` (29.498 cards), mudou as prioridades:

| Rota | Medido | Inferido na auditoria |
|---|---|---|
| `/api/channel-groups`, página de 60 | 21 a 150 ms; `destaque` 145 ms | 2 a 2,5 s |
| `/api/categories` | ~100 ms | — |
| `/api/state` | ~400 ms em todo pedido | — |

Os problemas reais:

- Picos de exatamente +1 s em ~1 de cada 6 pedidos das rotas que alocam muito; rota barata não tinha pico. Causa: a coleta da geração mais velha do GC percorria o índice inteiro. No laptop, `gc.freeze()` levou o máximo de 60 consultas de 175 para 34 ms [M].
- `/api/state` gastava 391 dos 407 ms contando o `vod_metadata.db`. É regressão da AUD-07 (PR #127), e o Hub consulta essa rota em polling [M].

Feito: ETag com 304 antes de montar, memo por geração do índice, `gc.freeze()` ao carregar o índice e resumo das fichas guardado até o arquivo mudar.

Fora, porque as páginas já cabem na meta: índice invertido, cursor, facetas sob pedido e gzip pré-calculado.

## Passos de implementação

- [x] ETag = `run_id` + geração do arquivo + rota + filtros, com 304 antes de montar, em `/api/categories`, `/api/channel-groups` e `/api/category-brands`; `Cache-Control: no-cache`.
- [ ] Facetas só com `facets=1`. Fora: elas já têm cache por filtro no índice.
- [x] Resposta guardada por (geração do índice, rota, filtros), até 128 por índice (`ChannelIndex.memo`).
- [ ] Listas pré-computadas, índice invertido, paginação por cursor. Fora: páginas de 21 a 150 ms.
- [ ] Gzip dos chunks v2 calculado uma vez. Fora: não medido como gargalo.
- [x] `gc.freeze()` depois de carregar o índice (`IndexHolder(on_load=...)`).
- [x] Resumo do Cinema (`/api/vod/summary`) gravado pronto no `vod.db` pelo pipeline, e geração nova conferida fora do pedido (`test_summary_of_titles_is_ready_in_the_database`, `test_new_generation_is_verified_outside_the_request`).
- [x] Resumo das fichas do Cinema guardado até o `vod_metadata.db` mudar (regressão da AUD-07).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [x] Teste: segundo pedido com `If-None-Match` recebe 304 sem recalcular, o terceiro vem do memo, e o run novo troca o ETag (`test_index_routes_answer_304_without_rebuilding`, falha sem a correção).
- [x] Teste: o holder marca a geração e chama `on_load` uma vez por carga (`test_index_holder_tags_generation_and_calls_on_load`).
- [x] Teste: o resumo das fichas é contado uma vez por versão do arquivo (`test_vod_metadata_summary_is_counted_once_per_file_version`, falha sem a correção).
- [ ] Teste: página com cursor. Fora, junto com o cursor.
- [ ] Teste de desempenho com 118 mil cards. Fora: o índice real tem 29.498 cards, e a página medida no host já cabe na meta.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Latência de `/api/channel-groups` página 1 no host | ~2–2,5 s [I] | p95 < 150 ms | `route_latency` da OPS-05 |
| Taxa de 304 em leituras repetidas | 0% | > 80% | `route_latency` |
| `/api/channel-groups` no host, 6 pedidos com curl | 21 a 150 ms, picos de ~1,1 s | sem picos | curl no host, contêiner aquecido |
| `/api/state` no host | ~400 ms | < 50 ms | curl no host |

- [x] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.

Resultado de 2026-12-11 no host, com o `main` em `a80ebf5`, o índice do daily `d58fad7c` e a carga em 0,74. São 12 pedidos com curl por rota:

| Rota | Antes | Depois |
|---|---|---|
| `/api/state` | ~400 ms | 3 a 8 ms |
| `/api/categories` | ~100 ms | 2 a 4 ms |
| `/api/channel-groups?category=destaque` | ~145 ms | 4 a 9 ms |
| Página repetida de `channel-groups` | 21 a 150 ms, picos de ~1,1 s | ~7 ms |
| Consulta nova, sem memo | — | 78 a 90 ms em 8 consultas, sem pico |
| Pedido com `If-None-Match` | 200 | 304 |

A taxa de 304 do Hub ainda não foi medida: `route_latency` não separa o status.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [x] Merge no `main` com o `CI ok` verde. PR #262, `6541f0ca`.

Resumo do Cinema: 7.635 ms no primeiro pedido no host em 2026-12-24, antes da mudança. Depois, no mesmo host e com o `main` em `7eee6d41`: 3 ms no primeiro pedido do run `7b85ae41`. A tarefa segue aberta só pela taxa de 304, ainda sem medida.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).

- 2026-12-27: `route_latency` conta os 304 por rota (`count_304`), então a taxa sai da mesma medida. Falta ler o resultado depois de um dia de uso.
