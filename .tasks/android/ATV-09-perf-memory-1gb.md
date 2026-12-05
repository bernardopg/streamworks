---
id: ATV-09
title: "Fluidez e memória em 1 GB: Baseline Profile, recomposição e imagens"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
tags: [android, tv, performance, memory]
related_tasks: [ATV-05, ATV-08, UX-10]
last_updated: 2026-12-05
---
## Descrição

Na caixa de referência a tela inicial tem 37% de quadros lentos e p50 de
~27 ms mesmo com a GPU a 400 MHz: o gargalo é CPU/recomposição, não GPU.
Metas e alavancas no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [ ] Linha de base em release na caixa: `gfxinfo framestats`, `meminfo` (PSS) e `Displayed`.
- [ ] Usar o Baseline Profile de [UX-10](UX-10-baseline-profile-perf.md) acrescentando a jornada de foco pelo D-pad.
- [ ] Cortar recomposição por tecla: chaves estáveis, lambdas lembradas, estado de foco/rolagem lido só em `graphicsLayer`.
- [ ] Coil com tamanho do cartão, cache de memória limitado e `allowRgb565` no tier `LOW`.
- [ ] Shimmer estático e gradientes pré-renderizados no `LOW`.
- [ ] Medir o PSS com 30 mil canais; se passar de 200 MB, montar as fileiras sob demanda.

## Critérios de aceite

- [ ] Na sequência de teclas do plano: ≤ 10% de quadros lentos e p90 ≤ 33 ms, em release, na caixa.
- [ ] PSS ≤ 200 MB na tela inicial com o catálogo carregado.
- [ ] Abertura a frio ≤ 1,5 s; celular sem regressão de abertura.

Medição (2026-12-05, caixa MXQ): o catálogo publicado de 42 mil canais
derrubava o app por `OutOfMemoryError` no heap padrão de 192 MB. Agora os
pedaços são decodificados em streaming e o app usa `largeHeap`. Depois da
troca, o heap ficou em 250 MB e o PSS em 300 MB. Meta desta tarefa: caber
de novo em 192 MB sem `largeHeap`.

