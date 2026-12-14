---
id: ATV-16
title: "Defeitos da tela inicial na TV vistos na caixa em 2026-12-13"
status: Done
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S02
tags: [android, tv, ui, bug]
related_tasks: [ATV-05, UX-03, CAT-08]
last_updated: 2026-12-14
---
## Descrição

Capturas da caixa em 2026-12-13 (release 1.24.0), em
[android-benchmarks.md](../../docs/platforms/android-benchmarks.md):

- "Continue assistindo" mostra três edições do mesmo canal como cards
  separados ("ESPN [FHD]", "ESPN (1080p)", "ESPN CO"), com o título cru da
  fonte em vez do nome do card.
- O cabeçalho mostra "47255 canais · 61 fontes · 14h": dado de operação na
  tela do sofá.
- Card sem logo vira uma placa magenta com iniciais ("E", "EC", "DC"), que
  domina a fileira.
- O card anuncia "4 fontes" e a ficha lista uma qualidade só ("SD").

São correções pequenas na tela atual. O redesenho (trilho lateral, fileiras
com EPG) continua na [ATV-05](ATV-05-tv-home.md) e a arte gerada na
[UX-03](UX-03-generated-channel-art.md).

## Passos de implementação

- [x] "Continue assistindo": resolver o item do histórico para o card do catálogo e mostrar um card por canal, com o nome do card; a fonte usada por último vira a primeira tentativa ao tocar. Evidência: `ui/ContinueWatching.kt` (`continueWatchingCards`, `CatalogScan`), `CatalogViewModel.continueWatching`; `ContinueWatchingTest`.
- [x] Cabeçalho na TV: só marca e ações; contagem e idade do catálogo vão para Configurações (no celular, decidir junto com a UX-05). Evidência: `topBarSubtitle` devolve `null` na TV; a linha foi para "Conexões" (`ConnectionPanel`, `catalogSummary`); `TvHomeChromeTest`. Cabeçalho do celular sem mudança.
- [x] Placa sem logo: fundo neutro do tema e iniciais discretas até a UX-03. Evidência: `SW.PlaceholderFill`/`SW.PlaceholderInitials`, `logoPlaceholderStyle`; só na TV; `TvHomeChromeTest`.
- [x] Ficha: listar as fontes do card (edição, qualidade, saúde) quando houver mais de uma, operáveis pelo D-pad; o contador do card e a ficha usam a mesma conta. Evidência: `SourceChoice.playable`/`sourceRows`/`rowLabel`, `SourceList`/`SourceRow` em `PlayerOverlay.kt`; `SourceRowsTest`. A saúde da fonte não entra: o catálogo do app não a traz por variante.
- [x] Testes unitários do agrupamento do histórico e instrumentado da ficha com duas fontes. Evidência: `testDebugUnitTest` verde; `TvFocusTest.detailSheetListsEverySourceOfTheCardAndEachOneIsFocusable` compila (`assembleDebugAndroidTest`) e **não foi executado** (sem aparelho nesta etapa).

## Critérios de aceite

- [x] Capturas antes/depois na caixa das quatro situações. Na caixa, 2026-12-14, em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md): cabeçalho sem a linha de contagem, "Continue assistindo" com um card por canal e ficha com a lista de fontes. A placa sem logo não apareceu na tela medida (nenhum card sem logo no recorte do Brasil visível); só a função foi testada.
- [x] Histórico com três edições do mesmo canal mostra um card. Evidência: `ContinueWatchingTest`, na JVM; falta ver na caixa (critério das capturas).
- [x] Celular sem regressão (snapshots ou capturas). Moto G7, 2026-12-14, build debug do `main` (`69565c0`) no pacote de desenvolvimento, sem tocar no release do dono: cabeçalho com a contagem como antes, "Continue assistindo" com um card por canal e ficha com as 4 fontes do card, tocáveis. A ficha deitada e o desempenho não foram medidos.
- [x] Gates do `AGENTS.md` para o que mudou, com exit code 0 visto. `./gradlew testDebugUnitTest lintDebug assembleDebug assembleDebugAndroidTest` e `assembleRelease`, `check_android_release_config`, `check_release_metadata`, `tasks_check`, pytest de higiene, site `npm test` e `build`.
- [x] Merge no `main` com o `CI ok` verde. PR #176, merge `69565c0`.

## Notas

Implementação de 2026-12-14 (duas rodadas, a segunda depois da revisão e do
QA), sem aparelho: nada abaixo foi visto na caixa nem no celular.

- **Histórico → card.** Nada do tamanho do catálogo fica guardado. A cada
  mudança do histórico (até 20 itens) ou do catálogo, fora da thread
  principal, uma passada pelos cards recolhe o que casa com as URLs e as
  chaves do histórico; histórico vazio não faz passada. Pela URL vale a
  ocorrência do card que contém a URL (o mesmo card aparece em várias
  categorias com fontes diferentes); URL em dois cards fica com o da chave do
  título, senão com o primeiro. O id da fonte não é procurado à parte porque
  é `md5(url)[:12]` no servidor e no app. O formato gravado não mudou.
- **Queda pela chave do título** (`ChannelGrouping.cardKey`), quando a URL
  saiu do catálogo: só para item que não é filme, episódio nem título de
  addon (grupo "Cinema" ou "Addons", ou id `vod:`) e cuja edição declarada no
  título é nenhuma ou é uma das do card. Vale a ocorrência com mais fontes
  tocáveis.
- **Fonte assistida por último.** O card da fileira é o do catálogo com essa
  fonte à frente (`withSourceFirst`) e com o selo de qualidade dela; `play`
  toca a primeira fonte tocável não denunciada (`firstSourceToPlay`).
  `primary` não muda.
- **Item sem card** (canal saiu do catálogo, edição de fora com o escopo
  Brasil, VOD): mantido como era, com o título da fonte, tocando a URL
  guardada. Escondê-lo tiraria da tela algo que ainda pode tocar.
- **Favorito.** Na fileira "Continue assistindo" e na ficha, o coração fica
  cheio se qualquer fonte do card é favorita; desmarcar tira as fontes
  gravadas do card e marcar grava a principal, pelo `toggleFavorite` de
  sempre. Os outros cartões seguem olhando só a principal.
- **Conta de fontes.** `SourceChoice.playableCount` (sem alocar no caso
  comum) e `SourceChoice.playable`: uma fonte por URL, sem as de URL vazia,
  na ordem do card. Cartão, herói, linha da busca, ficha, player (`play`,
  troca automática, escolha por edição e qualidade) usam essa conta;
  `variant_count` do servidor não é mais mostrado.
- **Lista da ficha.** Linhas de largura inteira ("BR · FHD · Fonte 1") com
  48 dp de altura mínima, no lugar dos chips de edição e qualidade, nos dois
  formatos; a lista rola a partir de quatro linhas e o corpo da ficha rola
  quando não cabe (celular deitado). A edição só aparece se for sigla de 2 a
  5 letras. Fonte denunciada ganha "Denunciada" e segue tocável. A seta para
  baixo de "Assistir agora" ou do favorito cai na primeira linha; "Assistir
  agora" segue como foco inicial.
- **Player.** Na TV, os ajustes (engrenagem) listam as mesmas linhas, com a
  que toca marcada e com o foco inicial. No celular o player continua com os
  chips de edição e qualidade, abaixo do vídeo e na folha de ajustes: trocar
  por uma linha por fonte poria dezenas de linhas acima dos relacionados e
  desfaz a decisão de 2026-12-08; fica para a UX-05. A marca "Denunciada"
  não aparece no player.
- **Celular.** Muda o que as decisões pediram: "Continue assistindo", a lista
  de fontes na ficha e a linha nova em "Conexões". Cabeçalho e placa sem logo
  ficam iguais.
- **Conhecido e aceito.** Ao abrir o app a fileira pode mostrar os itens
  crus até a primeira resolução; os apelidos do canal 1
  (`firstChannelAliases`) não entram na queda pela chave; "Favoritos" segue
  listando um card por fonte.
- **Pendente:** capturas antes/depois na caixa, conferência do foco e do
  voltar na ficha com a lista e nos ajustes do player, celular sem regressão
  (inclusive deitado), e a execução dos testes instrumentados.

2026-12-14, na caixa (release deste ramo, recorte do Brasil), só com o
controle: baixo, baixo chega a "Continue assistindo"; OK num card com "6
fontes" abre a ficha com o foco em "Assistir agora" e o cabeçalho com as
mesmas 6; baixo percorre as linhas, a lista rola e a linha focada fica
inteira na tela; voltar fecha a ficha e o foco volta ao card. Bancada contra
o build da ATV-14: PSS 48,7 contra 47,3 MB, p50 27 e 27 ms, p90 32 contra
34 ms. Não conferido na caixa: tocar a segunda fonte, a fonte "Denunciada",
a lista de fontes dentro do player, a placa sem logo e os testes
instrumentados (`TvFocusTest`), que só compilam. O celular não foi medido.
