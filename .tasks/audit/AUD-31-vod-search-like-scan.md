---
id: AUD-31
title: "Busca VOD com LIKE varre 469 MB a cada tecla"
status: To Do
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, medio, vod, fase-2]
related_tasks: [AUD-18, AUD-32]
last_updated: 2026-12-10
---
## Descrição

**Nível: Médio.** A busca do Cinema pesa no host de 2 núcleos e fica lenta.

`iptv_vod_catalog.py` busca com `LIKE '%x%'`, que faz varredura completa do `vod.db`. `titles_matching` usa `LIMIT 400` e perde correspondências.

### Evidência

Auditoria de 2026-12-10 no SHA `7490c22`. [M] é medido e [I] é inferido.

- `src/iptv_vod_catalog.py:245` usa `LIKE '%x%'` [M].
- `vod.db` com 469 MB [M].

### Impacto

Latência de busca proporcional ao catálogo, no host mais fraco [I].

### Abordagem correta

FTS5 no `vod.db` do servidor, construída no cálculo junto com o banco.

## Passos de implementação

- [ ] Tabela FTS5 com título dobrado (`fold`), título original e ano, gerada no `build_vod_database`.
- [ ] `/api/vod/*?q=` e `titles_matching` sobre a FTS5.

## Critérios de aceite

### Testes

Fixtures sintéticas, sem fonte, URL ou dado do host real. Cada teste de regressão falha sem a correção.

- [ ] Teste: busca por prefixo e por palavra no meio do título acha os mesmos itens que o LIKE, sem o teto de 400.
- [ ] Teste: acentos e caixa não importam.

### Benchmark

| Métrica | Linha de base | Meta | Como medir |
|---|---|---|---|
| Latência de `/api/vod/movies?q=` no host | não medida | p95 < 100 ms | `route_latency` da OPS-05 |

- [ ] Linha de base e resultado medidos no mesmo método, com o run de produção citado aqui.
- [ ] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto.
- [ ] Merge no `main` com o `CI ok` verde.

## Notas

- Fase 2 do [S00](../sprints/S00.md). Raciocínio completo em [pipeline-audit-2026-12-10.md](../../docs/architecture/pipeline-audit-2026-12-10.md).
