---
id: ATV-09
title: "Fluidez e memória em 1 GB: Baseline Profile, recomposição e imagens"
status: In Progress
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S06
tags: [android, tv, performance, memory]
related_tasks: [ATV-05, ATV-08, UX-10]
last_updated: 2026-12-26
---
## Descrição

Na caixa de referência a tela inicial tem 37% de quadros lentos e p50 de
~27 ms mesmo com a GPU a 400 MHz: o gargalo é CPU/recomposição, não GPU.
Metas e alavancas no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [x] Linha de base em release na caixa: `gfxinfo framestats`, `meminfo` (PSS) e `Displayed`. Rolagem pelo D-pad, PSS e abertura a frio (`Displayed` e `Fully drawn`) medidos; ver Notas.
- [ ] Usar o Baseline Profile de [UX-10](UX-10-baseline-profile-perf.md) acrescentando a jornada de foco pelo D-pad.
- [ ] Cortar recomposição por tecla: chaves estáveis, lambdas lembradas, estado de foco/rolagem lido só em `graphicsLayer`. Feito em parte: o cartão da TV não compõe mais escala e brilho de toque, e o logo que chega é lido só no desenho.
- [x] Coil com tamanho do cartão, cache de memória limitado e `allowRgb565` no tier `LOW`. O Coil 3 já decodifica no tamanho do layout; no `LOW` o loader usa RGB_565 e 15% do heap.
- [ ] Shimmer estático e gradientes pré-renderizados no `LOW`. Feito: no `LOW` o fundo do app, o véu do pôster e o fundo do herói viram cor sólida. Em 2026-12-06 o shimmer do `LOW` virou cor sólida (`Shimmer.kt`); falta medir na caixa.
- [x] Medir o PSS com 30 mil canais; se passar de 200 MB, montar as fileiras sob demanda. Com o catálogo publicado de 46 mil canais (orçamento de 40 MiB), o PSS da tela inicial ficou em 157 MB.

## Critérios de aceite

- [ ] Na sequência de teclas do plano: ≤ 10% de quadros lentos e p90 ≤ 33 ms, em release, na caixa. p90 atingido (31–32 ms no `gfxinfo`); quadros lentos em 37–40%.
- [x] PSS ≤ 200 MB na tela inicial com o catálogo carregado. 157 MB com 46 mil canais (2026-12-05).
- [ ] Abertura a frio ≤ 1,5 s; celular sem regressão de abertura. Na caixa: ~17 s → 1,8 s (`Fully drawn`). O celular não foi medido.

Medição (2026-12-05, caixa MXQ): o catálogo publicado de 42 mil canais
derrubava o app por `OutOfMemoryError` no heap padrão de 192 MB. Agora os
pedaços são decodificados em streaming e o app usa `largeHeap`. Depois da
troca, o heap ficou em 250 MB e o PSS em 300 MB. Meta desta tarefa: caber
de novo em 192 MB sem `largeHeap`.

Medição da rolagem pelo D-pad (2026-12-05, caixa MXQ, release com AOT,
`gfxinfo framestats`). O gargalo era a GPU Mali-400, não a recomposição: a
fase de emissão de comandos levava 22 ms no p50. O custo vinha do número
de desenhos e dos recortes arredondados, não do preenchimento.

| Etapa | Quadros lentos | GPU p50 | Total p50 / p90 |
| --- | --- | --- | --- |
| Linha de base | 100% | 22,4 ms | 34,5 / 73 ms |
| Fundo e véus sólidos no `LOW` | — | 19,0 ms | — |
| Cartão da TV sem recorte, sem botão de favorito | 73% | 15,5 ms | — |
| Cartão da TV sem a linha de subtítulo | 68% | 14,2 ms | — |
| Cartões de 180 dp (6 por linha em vez de 8) | 48% | 11,1 ms | 18,3 / 48 ms |

O critério de aceite (≤ 10% e p90 ≤ 33 ms) ainda não foi atingido. O que
resta é o p90: picos de 46 a 56 ms quando uma fileira nova entra na tela e
carrega imagens. Próximas alavancas: Coil com o tamanho do cartão e
`allowRgb565` no `LOW`, e Baseline Profile com a jornada do D-pad.

Achados de 2026-12-05 (trace `atrace` na caixa, rolagem pelo D-pad): os
quadros acima de 33 ms são de dois tipos. No primeiro, a thread principal
começa o quadro 30 a 50 ms atrasada porque compõe a fileira seguinte como
prefetch "urgente" (`compose:lazy:prefetch:execute:urgent`, até 23 ms cada).
No segundo, a fileira nova custa ~10 ms de composição, ~13 ms de gravação e
~16 ms de GPU. Compor antes com `LazyLayoutCacheWindow` (520 dp à frente)
piorou: 55% a 70% de quadros lentos contra 45% a 57% sem ele, porque no
Android 7 o prefetch fora do quadro também estoura o prazo. RGB_565 não
mudou o p90 de forma mensurável. A medição varia ~10 pontos entre corridas.
O caminho que resta é baratear a composição do cartão (menos nós e textos
por `PosterCard`) e medir com o Baseline Profile.

Rodada de 2026-12-05 à noite (caixa MXQ, release com AOT `speed`, três
corridas por medição somadas, mesma jornada do D-pad). Linha de base do
`main` no mesmo estado da caixa: p90 de 51,6 ms e 17% dos quadros acima de
33 ms.

| Mudança | p90 | > 33 ms | GPU p50 |
| --- | --- | --- | --- |
| `main` | 51,6 ms | 17% | 11,2 ms |
| Coil no `LOW` com 1 thread de decodificação e 2 de download | 47,5 ms | 22% | 11,6 ms |
| Cartões de 216 dp na TV (5 por fileira em vez de 6) | 36–41 ms | 14–15% | 9,1 ms |
| Sem regravar o cache de 41 MiB quando o servidor responde 304 | 33,1–33,5 ms | 11% | 7,6–8,0 ms |

No `gfxinfo`, o p90 ficou em 31–32 ms nas seis corridas finais.

Abertura a frio, medida pelo `Fully drawn` (o app chama `reportFullyDrawn`
quando a tela inicial tem canais): ~17 s → 1,8 s. A abertura lia os 41 MiB
do `catalog.json` antes de mostrar qualquer coisa. Agora o app abre com
`catalog-home.json`, um recorte de 30 canais por categoria, e troca para o
completo em segundo plano. A leitura do cache roda em paralelo com o
Keystore. A activity aparece em 1,1 s; o resto é a primeira composição da
tela inicial. Com 12 canais por categoria a abertura não mudou.

Testado e descartado: camada própria por cartão (`graphicsLayer`), sem
efeito na gravação; adiar o `AsyncImage` um quadro; iniciais e cadeia de
interceptadores do Coil fora da thread principal, ambos sem efeito
mensurável no p90 (as iniciais ficaram, porque evitam medir texto à toa).
Sem o logo, o p90 caía para 35 ms: o custo restante está no desenho e no
envio dos bitmaps à Mali-400.

Armadilhas de medição: o `cmd package compile -m speed` pode falhar
calado, e o app interpretado mede 4 vezes pior; confira
`dumpsys package dexopt`. O UniTV aberto em segundo plano consumia 24% de
CPU e 254 MB. A caixa grava só avisos (`persist.log.tag=W`); para ler
`Displayed`/`Fully drawn`, use `setprop log.tag.ActivityManager I` e
desfaça depois.

Falta para fechar: quadros lentos ≤ 10% (hoje 37–40%, com a GPU da Mali-400
em ~8 ms por quadro e a gravação de ~11 ms quando uma fileira nova entra),
abertura de 1,8 s para 1,5 s e a abertura no celular.

## Notas

- 2026-12-13, caixa, release 1.24.0, três aberturas: PSS de 142–144 MB na tela inicial (heap Java de 105 MB), abertura a frio de 1,86–1,92 s (`am start -W`), p50 de 19–20 ms e p90 de 24–25 ms na sequência de teclas. O `gfxinfo` marcou 61–80% de quadros lentos, mas com ~40 quadros por rodada; o número só vale para comparar. Com o catálogo recortado para o Brasil a fluidez não mudou, então o gargalo é o desenho da tela, não o tamanho do catálogo. Tabela em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). `androidx.leanback` continua nas dependências sem uso.

- 2026-12-26: o que mais pesava por quadro em "Ao vivo" na caixa: recorte arredondado do cartão focado, montagem da próxima fileira na hora da tecla (~86 ms) e do próximo cartão (~20 ms), barra de progresso do Material e fundo pintado duas vezes. Sem recorte e com as vizinhas prontas (`cacheWindow`), os quadros lentos caíram de 55–70% para 36%. Tabela em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md).
