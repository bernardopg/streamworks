---
id: PIPE-02
title: "Dieta de memória do merge linear"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: Medium
milestone: M5
sprint: S07
tags: [pipeline, memory]
related_tasks: [PIPE-01, PIPE-07]
last_updated: 2026-12-09
---
## Descrição

`merge_playlists` guarda a mesma informação várias vezes: `origins` (toda
entrada, inclusive duplicatas), `seen_literal` (todas as URLs),
`query_endpoints` e `candidates`. Medido ~1,7 KB por entrada antes de
fragmentação. `Entry` já usa `slots`.

## Passos de implementação

- [ ] Não reter `origins`: 1ª passada leve calcula `ambiguous_tvg_ids`; 2ª persiste no catálogo arquivo a arquivo.
- [ ] `seen_literal` como conjunto de hashes.
- [ ] `query_endpoints` só materializa o conjunto quando há mais de uma variante.
- [ ] Medir com `tracemalloc` antes/depois na mesma fixture.

## Critérios de aceite

- [ ] Bytes por entrada no merge reduzidos e registrados na tarefa, sem mudar a saída.
- [ ] Testes de dedup e de `tvg-id` ambíguo continuam verdes.
