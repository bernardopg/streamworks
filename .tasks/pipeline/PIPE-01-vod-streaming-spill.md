---
id: PIPE-01
title: "VOD do merge em streaming para disco, com dedup por hash"
status: Done
assignee: bernardopg
parent: PIPE-00
priority: High
milestone: M5
sprint: S07
tags: [pipeline, memory, vod]
related_tasks: [PIPE-02, PIPE-03]
last_updated: 2026-12-27
---
## Descrição

O merge já separa o VOD por entrada (`_VodMergeSpill`, flag
`IPTV_MERGE_SPLIT_VOD`), mas o normalize ainda acumula o VOD como `Entry` para
ordenar e gravar `vod-normalized.m3u` (~1 KB por entrada). Com listas de filmes
e séries grandes, merge+normalize passam de uma hora e o pico de memória
derruba o run por OOM.

## Passos de implementação

- [x] Entradas VOD gravadas em streaming em `vod-merged.m3u`, com dedup por hash de 8 bytes da URL canônica; fora de `candidates`/`origins`.
- [x] Normalize e job semanal de VOD leem esse arquivo em streaming; ordenação por chave em disco ou só `(chave, bloco renderizado)` em memória.
- [x] Contrato de `vod-normalized.m3u` preservado (`iptv-group-raw`, `iptv-content-kind`, `iptv-vod-kind`).
- [x] Rever a persistência de `origins` VOD no catálogo quando `IPTV_CATALOG_PERSIST_VOD` é falso.
- [x] Teste de escala sintético (COV-13) com limite de memória do contêiner.

## Critérios de aceite

- [x] Pico de memória do pipeline linear < 1 GB com fixture sintética de 4 M entradas VOD.
- [x] Saídas byte a byte equivalentes às atuais numa fixture pequena.
- [x] Cobertura de `src/` ≥ 93% e testes novos para o spill e a leitura em streaming.

## Notas

- 2026-12-26, inventário real (1.240.060 entradas, 485 MB), normalize de VOD
  do `main` e desta tarefa lado a lado na mesma máquina:

  | | Antes | Depois |
  | --- | --- | --- |
  | Pico de RSS | 3.228 MB | 207 MB |
  | Tempo | 693 s | 845 s |

  As 3.719.591 linhas de `vod-normalized.m3u` são iguais; só muda a data de
  geração no cabeçalho. O tempo a mais é a ordenação em disco.
- Os hashes do snapshot e do exportador passaram a ler o arquivo em fluxo; o
  inventário publicado passa de 600 MB.
- 2026-12-27, teste em contêiner
  ([COV-13](../testing/COV-13-pipeline-container-scale.md)), run
  `52088208333` do `pipeline-scale.yml`: 4 milhões de itens de VOD e mil canais,
  com teto rígido de 1 GiB por etapa e sem swap. Todas as etapas terminaram, sem
  OOM.

  | Etapa | Tempo | Pico do cgroup | Maior RSS de processo |
  | --- | --- | --- | --- |
  | fetch | 4 s | 558 MiB | 79 MiB |
  | merge | 226 s | 1.024 MiB | 80 MiB |
  | normalize linear | 1 s | 83 MiB | 81 MiB |
  | normalize VOD | 591 s | 1.024 MiB | 185 MiB |
  | validação | 1 s | 105 MiB | 79 MiB |

  O pico do cgroup inclui o cache de páginas dos arquivos, que o kernel
  recupera ao chegar ao teto; por isso encosta em 1 GiB no merge e no VOD.
