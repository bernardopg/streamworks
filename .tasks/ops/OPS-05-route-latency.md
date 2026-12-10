---
id: OPS-05
title: "Latência do proxy de logo e das rotas do índice no log e no painel"
status: To Do
assignee: bernardopg
parent: OPS-00
priority: Low
milestone: M10
sprint: S05
tags: [ops, observability, performance]
related_tasks: [CAT-06]
last_updated: 2026-12-09
---
## Descrição

A demora de 150 s do proxy de logo no primeiro acesso só apareceu porque o
log de requisições estava ligado à mão. As rotas do catálogo e do proxy não
têm métrica de latência.

## Passos de implementação

- [ ] Histograma de latência por rota (p50, p95) no Control Room.
- [ ] Alerta quando o p95 do proxy de logo ou de `/api/channel-groups` passa
      de um limite.

## Critérios de aceite

- [ ] O painel mostra p95 por rota, e um teste cobre o alerta.
