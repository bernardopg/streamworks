---
id: CAT-06
title: "Índice no host com memória e carga sob controle"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: Medium
milestone: M9
sprint: S07
tags: [catalog, performance, control-room]
related_tasks: [PIPE-07]
last_updated: 2026-12-09
---
## Descrição

O Control Room carrega o índice inteiro em memória: cerca de 725 MiB de RSS e
3,6 s para carregar 132 mil cards, no host de publicação de 11 GB. Cada novo
run troca o arquivo e recarrega tudo; facetas sem filtro levam cerca de 1 s.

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
