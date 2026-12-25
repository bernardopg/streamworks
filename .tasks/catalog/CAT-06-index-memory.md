---
id: CAT-06
title: "Índice no host com memória e carga sob controle"
status: Done
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S02
tags: [catalog, performance, control-room]
related_tasks: [PIPE-07]
last_updated: 2026-12-24
---
## Descrição

O Control Room carrega o índice inteiro em memória: cerca de 725 MiB de RSS e
3,6 s para carregar 132 mil cards, no host de publicação de 11 GB. Cada novo
run troca o arquivo e recarrega tudo; facetas sem filtro levam cerca de 1 s.

Medido em 2026-12-10, com o índice de 118 mil cards do run `48dc5477`: o
contêiner do Control Room estava em 1,34 GiB de RSS (limite de 4 GiB), quase
o dobro da medição anterior. Prioridade subiu para alta.

## Passos de implementação

- [x] Medir RSS e latência por rota com o índice de produção.
- [x] Consultas sem varrer os cards, com cache de facetas por run. O passo
      previa SQLite; ficou um índice por bits em memória (ver Notas).
- [x] Carga sem bloquear as rotas: o índice anterior responde até o novo
      ficar pronto.
- [x] Teste de regressão de latência com índice sintético grande.

## Critérios de aceite

- [x] RSS do Control Room com o índice abaixo de 300 MiB.
- [x] p95 de `/api/channel-groups` abaixo de 200 ms com filtros.
- [x] As duas metas conferidas no host de publicação, com o run no ar: 216 MiB
      de memória do contêiner (eram 592 a 669 MiB, com pico de 1,37 GB) e p95
      de 39 ms em 200 consultas com filtros, com o `main` em `7eee6d41`.

## Notas

- 2026-12-24: medição com o índice de produção (29.498 cards) num Control Room
  isolado, no mesmo roteiro de rotas. O RSS foi de cerca de 1,2 GB no pico para
  269 MiB, já com o catálogo v2 completo e o recorte BR montados. Em 200
  consultas sorteadas de `/api/channel-groups` com filtros: p50 de 21 ms, p95
  de 54 ms e máximo de 69 ms.
- 2026-12-24: por que não SQLite. O índice compacto ocupa 96 MiB (eram 187), e
  a consulta por bits devolve o mesmo que a varredura antiga em cerca de um
  quarto do tempo. O maior peso não era o índice, e sim a lista antiga
  (`ChannelStore`, 509 MiB), que agora só entra quando uma tela a usa e sai
  após 10 minutos parada. O catálogo v2 é montado num processo à parte, que
  devolve a memória ao terminar.
- 2026-12-24: na publicação, `current.json` troca minutos antes de o índice
  novo chegar. O índice anterior responde nesse intervalo, por no máximo 2 h;
  antes, as telas caíam na lista antiga.
