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
last_updated: 2026-12-26
---
## Descrição

`merge_playlists` guarda a mesma informação várias vezes: `origins` (toda
entrada, inclusive duplicatas), `seen_literal` (todas as URLs),
`query_endpoints` e `candidates`. Medido ~1,7 KB por entrada antes de
fragmentação. `Entry` já usa `slots`.

## Passos de implementação

- [x] Não reter `origins`: 1ª passada leve calcula `ambiguous_tvg_ids`; 2ª persiste no catálogo arquivo a arquivo.
- [x] `seen_literal` como conjunto de hashes.
- [x] `query_endpoints` só materializa o conjunto quando há mais de uma variante.
- [x] Medir com `tracemalloc` antes/depois na mesma fixture.

## Critérios de aceite

- [x] Bytes por entrada no merge reduzidos e registrados na tarefa, sem mudar a saída.
- [x] Testes de dedup e de `tvg-id` ambíguo continuam verdes.

## Notas

- 2026-12-26, fixture sintética de 1.210 entradas em dez arquivos com o
  catálogo ligado, medianas no mesmo núcleo: pico do merge de 2.536 para
  1.877 bytes por entrada (−26%), merge frio de 1,34 s para 0,70 s. Playlists,
  relatórios e linhas do catálogo saem com o mesmo SHA-256, fora as datas.
- As fontes são lidas duas vezes: a primeira acha os `tvg-id` ambíguos e a
  segunda grava no catálogo, arquivo a arquivo. Se um arquivo mudar entre as
  duas, a ingestão falha em vez de misturar versões.
