---
id: AUD-55
title: "Caixa de TV mostra menos canais com o catálogo cheio do que com o reduzido"
status: Done
assignee: bernardopg
parent: AUD-00
priority: Medium
milestone: M13
sprint: S00
tags: [audit, médio, android-tv, catalogo-v2]
related_tasks: [AUD-06, AUD-52, CAT-07]
last_updated: 2026-12-24
---
## Descrição

**Nível: Médio.** No mesmo dia, o catálogo publicado foi de 8.261 streams (run reduzido pela fonte vazia) para 54.486 (run com a fonte recuperada). Na caixa de TV, o número de canais foi no sentido contrário: 3.063 no run reduzido e 2.204 no run cheio. Na véspera, com 54.761 publicados, a caixa tinha 2.454.

Pode ser esperado (o recorte BR conta só canais lineares agrupados, e a fonte que voltou é quase toda VOD ou de outros países) ou pode ser perda de canal no agrupamento ou no recorte por país. Ainda não foi investigado.

### Evidência

Contagem `channels` do evento `published_snapshot_loaded` nos diagnósticos do app release da caixa [M]:

| Run | Publicados no pipeline | Canais na caixa |
|---|---|---|
| `fd50a00d` (2026-12-14) | 54.761 | 2.454 |
| `909aa9a5` (2026-12-15 04:00, fonte vazia) | 8.261 | 3.063 |
| `c208589e` (2026-12-15 17:15, fonte recuperada) | 54.486 | 2.204 |

### Impacto

Se for perda, canais brasileiros válidos somem da TV justamente nos dias bons, sem aviso.

### Abordagem correta

Comparar, para os três runs, o recorte BR do v2 servido pelo control-room com o conjunto linear BR do pipeline: quais canais existem no run reduzido e somem no cheio, e por quê (agrupamento, país herdado da fonte, dedup).

## Passos de implementação

- [x] Medir o recorte BR e o que falta nele. Os snapshots de `909aa9a5` e `c208589e` já saíram da retenção; a medição usou o run publicado em 2026-12-24, com a mesma forma (55.110 canais, 26.637 grupos).
- [x] Explicar cada grupo da diferença: os 502 cards ausentes foram todos cortados pelo orçamento de bytes; nenhum por agrupamento, país, dedup ou classificação.
- [x] Se for perda, abrir a correção com teste; se for esperado, registrar aqui o motivo.

## Critérios de aceite

- [x] A diferença de canais está explicada por grupo, com contagens.
- [x] Correção (se houver) com teste de regressão sintético e gates do `AGENTS.md` com exit code 0.
- [x] Merge no `main` com o `CI ok` verde (PR #249).

## Notas

- 2026-12-15: achado ao abrir o app na caixa para a medição da ronda (AUD-54).
- 2026-12-24: causa provada. O orçamento do catálogo móvel cortava a prateleira
  "todos" do mundo inteiro (26.477 grupos, 19.199 publicados) e só depois saía
  o recorte por país. Quanto mais canal estrangeiro o run publicava, menos
  canal brasileiro sobrava. No run de 24/12 o Brasil tinha 2.204 cards e o
  recorte entregava 1.702: faltavam 502. Com o orçamento aplicado ao recorte
  saem os 2.204, em 4,6 MiB, e os cards cortados do catálogo inteiro custam
  924 KiB comprimidos de memória no servidor.
- 2026-12-24: a contagem da tabela é de canais, não de cards. O novo recorte
  tem 2.718 canais.
