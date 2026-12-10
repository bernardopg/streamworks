---
id: CAT-06
title: "Índice no host com memória e carga sob controle"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S02
tags: [catalog, performance, control-room]
related_tasks: [PIPE-07]
last_updated: 2026-12-10
---
## Descrição

O Control Room carrega o índice inteiro em memória: cerca de 725 MiB de RSS e
3,6 s para carregar 132 mil cards, no host de publicação de 11 GB. Cada novo
run troca o arquivo e recarrega tudo; facetas sem filtro levam cerca de 1 s.

Medido em 2026-12-10, com o índice de 118 mil cards do run `48dc5477`: o
contêiner do Control Room estava em 1,34 GiB de RSS (limite de 4 GiB), quase
o dobro da medição anterior. Prioridade subiu para alta.

## Passos de implementação

- [ ] Medir RSS e latência por rota com o índice de produção.
- [ ] Consultas direto no SQLite (índices por categoria, país e saúde), com
      cache de facetas por run.
- [ ] Carga sem bloquear as rotas: o índice anterior responde até o novo
      ficar pronto.
- [ ] Teste de regressão de latência com índice sintético grande.

## Critérios de aceite

- [ ] RSS do Control Room com o índice abaixo de 300 MiB.
- [ ] p95 de `/api/channel-groups` abaixo de 200 ms com filtros.
