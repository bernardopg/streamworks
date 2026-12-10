---
id: OPS-05
title: "Latência do proxy de logo e das rotas do índice no log e no painel"
status: Done
assignee: bernardopg
parent: OPS-00
priority: Low
milestone: M10
sprint: S01
tags: [ops, observability, performance]
related_tasks: [CAT-06]
last_updated: 2026-12-10
---
## Descrição

A demora de 150 s do proxy de logo no primeiro acesso só apareceu porque o
log de requisições estava ligado à mão. As rotas do catálogo e do proxy não
têm métrica de latência.

## Passos de implementação

- [x] Histograma de latência por rota (p50, p95) no Control Room:
      `src/route_latency.py` guarda as últimas 512 durações por rota (parte
      variável do caminho fora, até 64 rotas) a partir da mesma medição que
      já gerava o evento `api request`; `latency` em
      `/api/operations/overview`.
- [x] Alerta quando o p95 do proxy de logo ou de `/api/channel-groups` passa
      de um limite: 2 s e 1,5 s, com pelo menos 20 pedidos na janela;
      `STREAMWORKS_LATENCY_LIMITS` troca os limites.

## Critérios de aceite

- [x] O painel mostra p95 por rota, e um teste cobre o alerta: card
      "Latência das rotas" na aba Operações (`OperationsOverview.test.tsx`);
      `tests/test_route_latency.py` cobre percentis, alerta com e sem amostras
      suficientes, limites por ambiente e a rota HTTP (`route_latency.py` em
      100%).

## Notas

- O `status: Done` entra no `main` com o merge do PR que a fecha, com o
  `CI ok` verde.
