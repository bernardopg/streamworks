---
id: PIPE-01
title: "VOD do merge em streaming para disco, com dedup por hash"
status: To Do
assignee: bernardopg
parent: PIPE-00
priority: High
milestone: M5
sprint: S07
tags: [pipeline, memory, vod]
related_tasks: [PIPE-02, PIPE-03]
last_updated: 2026-12-09
---
## Descrição

O merge já separa o VOD por entrada (`_VodMergeSpill`, flag
`IPTV_MERGE_SPLIT_VOD`), mas o normalize ainda acumula o VOD como `Entry` para
ordenar e gravar `vod-normalized.m3u` (~1 KB por entrada). Com listas de filmes
e séries grandes, merge+normalize passam de uma hora e o pico de memória
derruba o run por OOM.

## Passos de implementação

- [ ] Entradas VOD gravadas em streaming em `vod-merged.m3u`, com dedup por hash de 8 bytes da URL canônica; fora de `candidates`/`origins`.
- [ ] Normalize e job semanal de VOD leem esse arquivo em streaming; ordenação por chave em disco ou só `(chave, bloco renderizado)` em memória.
- [ ] Contrato de `vod-normalized.m3u` preservado (`iptv-group-raw`, `iptv-content-kind`, `iptv-vod-kind`).
- [ ] Rever a persistência de `origins` VOD no catálogo quando `IPTV_CATALOG_PERSIST_VOD` é falso.
- [ ] Teste de escala sintético (COV-13) com limite de memória do contêiner.

## Critérios de aceite

- [ ] Pico de memória do pipeline linear < 1 GB com fixture sintética de 4 M entradas VOD.
- [ ] Saídas byte a byte equivalentes às atuais numa fixture pequena.
- [ ] Cobertura de `src/` ≥ 93% e testes novos para o spill e a leitura em streaming.
