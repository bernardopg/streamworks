---
id: AUD-18
title: "Rotas de leitura sem cache HTTP, com gzip por pedido e varredura linear"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: High
milestone: M13
sprint: S00
tags: [audit, alto, delivery, fase-2]
related_tasks: [CAT-06, AUD-39, AUD-31]
last_updated: 2026-12-10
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

ETag pelo `run_id` com 304, facetas sob pedido, cache LRU por (run_id, filtros), listas pré-computadas e índice invertido para busca, gzip calculado uma vez.

## Passos de implementação

- [ ] ETag = `run_id` + hash da query, com 304 nas rotas de leitura.
- [ ] Facetas só com `facets=1`.
- [ ] LRU por (run_id, filtros, sort).
- [ ] Listas pré-computadas por gênero e saúde, índice invertido de tokens dobrados, paginação por cursor.
- [ ] Gzip dos chunks v2 calculado uma vez e guardado (até o v2 sair).

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: segundo pedido com `If-None-Match` recebe 304 sem recalcular (mock contando chamadas).
- [ ] Teste: página com cursor devolve os mesmos itens que o offset atual.
- [ ] Teste de desempenho com índice sintético de 118 mil cards: página < 50 ms nesta máquina.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Latência de `/api/channel-groups` página 1 no host | ~2–2,5 s [I] | p95 < 150 ms | `route_latency` da OPS-05 |
| Taxa de 304 em leituras repetidas | 0% | > 80% | `route_latency` |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
