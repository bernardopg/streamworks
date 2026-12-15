---
id: CAT-02
title: "Android consome o índice único com os mesmos filtros do Hub"
status: Done
assignee: bernardopg
parent: CAT-00
priority: High
milestone: M9
sprint: S02
tags: [catalog, android, api]
related_tasks: [ATV-11, UX-05]
last_updated: 2026-12-14
---
## Descrição

O Android ainda agrupa e classifica sozinho a partir do catálogo móvel. Com o
índice único no servidor, o app conectado deve pedir as mesmas rotas do Hub e
mostrar os mesmos filtros (país, categoria, qualidade, formato, saúde e
classificação). O modo sem servidor continua com a classificação local, que
já usa o mesmo registro de famílias.

## Passos de implementação

- [x] Cliente das rotas `/api/categories`, `/api/channel-groups` (com `facets`)
      e `/api/category-brands` no modo conectado. Camada de dados em
      `catalog/ChannelIndexClient.kt`, ainda sem tela:
      `ChannelIndexClientTest` (55 testes), entre eles
      `sportsInBrazilWithTheDefaultsSendsTheExactQuery`,
      `paginationWalksToTheEndWithFacetsOnlyOnTheFirstPage`,
      `gatewayPrefixOfTheSavedEndpointIsKeptOnTheThreeRoutes` e
      `cardBecomesTheChannelGroupTheScreenAlreadyUses`.
- [x] Filtros na tela de categoria, no celular e na TV (D-pad), com os padrões
      "Funcionando" e "Livre".
- [x] Seletor de fonte com a bandeira da edição e a saúde, como no Hub.
- [x] Sem índice no servidor (ou com servidor antigo), cair no catálogo móvel.
- [x] Testes unitários do cliente e de UI do filtro.

## Critérios de aceite

- [x] Esportes + Brasil traz o mesmo conjunto no Hub e no Android para o mesmo run.
- [x] Na caixa de TV, os filtros funcionam só com o controle remoto.
- [x] Gates do Android verdes.

## Notas

- 2026-12-13: medição na caixa em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md). O catálogo inteiro no heap custa 105 MB; as rotas paginadas desta tarefa tiram esse custo no modo conectado. A [ATV-14](../android/ATV-14-country-scope-catalog.md) entrega o recorte por país no contrato atual enquanto esta não entra.
- 2026-12-14: a análise da fase 1 parou num bloqueio. As três rotas não saíam
  pelo gateway (404) e, fora dele, não conferiam o token do aparelho. Entraram
  na lista de leituras do app: pelo gateway exigem o bearer do aparelho, só em
  GET; na LAN nada muda (`test_gateway_app_reads_require_catalog_token`,
  `test_docker_gateway_marks_app_reads_and_drops_control_credentials`).
  `/api/channel-groups/lookup` não sai pelo gateway.
- 2026-12-14: servidor sem índice não responde 404 nessas rotas: cai nos
  handlers antigos, com outro formato. O critério de capacidade do app é
  `source == "channel_index"` na resposta; `category=destaque` não traz
  `source` e não serve de sonda.
- 2026-12-14: plano em duas fases. Fase 1: cliente das rotas, critério de
  capacidade e conversão para os modelos da tela, com testes. Fase 2: ligar
  na tela, filtros no celular e na TV e seletor de fonte.
- 2026-12-14: fase 1 entregue, só dados. Desenho: `ChannelIndexClient` monta a
  URL a partir do endpoint salvo (o prefixo `/catalog` do gateway é
  preservado) e manda o bearer do aparelho, como o cliente do catálogo móvel.
  `IndexFilters` é um valor com os nomes de parâmetro do servidor e gera
  sempre a mesma query; `health=working` e `adult=0` vão explícitos. Uma
  página por pedido (`offset`, `limit` de 40, teto de 200 no app),
  `IndexPage.nextOffset` diz a próxima, e `expectedRunId` recusa página de
  outro run. Corpo em stream com teto de bytes, prazo total de 30 s,
  cancelamento pelo socket e erros tipados (`IndexError`). ETag: o cliente
  devolve o da resposta e aceita `ifNoneMatch`; não guarda nada em disco.
- 2026-12-14: critério de capacidade em `indexCapability` (função pura):
  `source == "channel_index"` usa o índice; 404 ou formato antigo levam ao
  catálogo móvel de forma definitiva; 401/403 é erro de credencial; rede,
  prazo, 5xx e corpo inválido levam ao catálogo móvel com nova sonda depois
  (`oldGatewayAnswering404FallsBackToTheMobileCatalog`,
  `serverWithoutIndexAnswering200InTheOldFormatFallsBackToTheMobileCatalog`,
  `refusedCredentialIsNotAFallback`,
  `transientFailuresUseTheMobileCatalogAndAllowAnotherProbe`). A função existe
  e é testada, mas nada a chama ainda: o passo "cair no catálogo móvel" fica
  aberto até a fase 2.
- 2026-12-14: conversão. O card da rota vira o mesmo `ChannelGroup` (chave do
  servidor, edição em `country`, variantes na ordem do servidor). Saúde,
  formato e motivo de cada fonte não cabem no `ChannelVariant` e ficam em
  `IndexCard.sources`, na mesma ordem. O que a rota manda e os modelos da tela
  não guardam: `logo_candidates`, `sports`, `genre`, `adult`, `formats` e
  `health` do card (os cinco últimos ficam em `IndexCard`). O que a tela usa e
  a rota não resolve: "Continuar assistindo" procura o canal do histórico no
  catálogo inteiro em memória, pela chave ou pela URL; com páginas isso pede
  `/api/channel-groups/lookup`, que não sai pelo gateway.
- 2026-12-14: para a fase 2: ligar a sonda e as páginas no
  `CatalogViewModel`, com o catálogo móvel como fallback; filtros na tela de
  categoria do celular e da TV por D-pad; seletor de fonte com edição e saúde
  a partir de `IndexCard.sources`; cache de página e ETag; histórico e
  favoritos sem o catálogo inteiro; busca pelo parâmetro `q`; medir na caixa
  a memória de uma página e a rolagem com paginação.
- 2026-12-14: revisão e QA da fase 1 ("aprovado com ressalvas"). O que
  acharam e o que mudou, com o teste que prova:
  - Servidor: `/api/category-brands` e `/api/catalog.m3u` não trocavam
    `country=__UNKNOWN__` por "sem país", e a vitrine `destaque` do índice não
    trazia `source`. Corrigidos em `_index_filters` e `_index_channel_groups`
    (`test_unknown_country_marker_means_no_country_on_every_index_route`,
    `test_routes_serve_from_the_index`); registrados em
    [BUGS.md](../testing/BUGS.md).
  - A vitrine do servidor sem índice era aceita como a do índice, e
    ` destaque ` com espaços caía como formato antigo. Agora `source` é
    exigido também na vitrine e a categoria é comparada já aparada
    (`featuredShelfOfTheIndexIsReadAlwaysFromOffsetZero`,
    `featuredShelfOfAServerWithoutIndexIsNotTakenForTheIndex`).
  - Formato antigo deixou de ser fallback definitivo: o servidor com índice
    responde assim entre publicar o run e regravar o índice. `NotOffered`
    leva o `run_id` da resposta e só 404/406/501 é definitivo
    (`oldFormatFallsBackToTheMobileCatalogButAllowsAnotherProbe`,
    `serverOrGatewayWithoutTheRouteFallsBackForGood`).
  - Filtros: país vazio vira `__UNKNOWN__`; valor com vírgula sumia do pedido
    e agora é `IndexError.InvalidFilter`, sem pedido
    (`emptyCountryOfTheFacetMeansChannelsWithoutCountry`,
    `valueWithACommaIsATypedErrorWithoutAnyRequest`). `/api/category-brands`
    não recebe mais `brand`, `sport` nem `sort`
    (`categoryBrandsSendsTheFiltersWithoutPagingBrandSportOrSort`).
  - Rede: 3xx era seguido, inclusive para outro host; agora é `Http(3xx)`
    (`redirectToAnotherHostIsNotFollowedAndTheBearerStaysHome`,
    `redirectOnTheSameHostIsNotFollowedEither`). ETag não ASCII lançava fora
    do `IndexResult`; agora é descartado
    (`etagThatCannotGoInAHeaderIsNeitherKeptNorSent`). URL-base com
    credencial, `?` ou `#` é `NotConfigured`
    (`standaloneOrMalformedEndpointMakesNoRequest`). Falha de TLS tem tipo
    próprio, `IndexError.Tls` (`tlsFailureHasItsOwnError`). URL e token são
    lidos fora da thread de quem chama
    (`endpointAndTokenAreReadOffTheCallerThread`).
  - Paginação: `expectedRunId` em branco vale como nulo
    (`blankExpectedRunCountsAsNoExpectation`). Teto da página de 8 MiB para
    2 MiB e página máxima de 200 para 100 cards, **provisórios até medir na
    caixa** (`bodyAboveTheLimitIsRefusedWithAndWithoutContentLength`,
    `pageSizeIsClampedOnBothEndsAndNegativeOffsetBecomesZero`).
  - Conversão: fonte sem URL sai antes de o card ser montado, e
    `IndexCard.source(id)` acha saúde e formato pelo id, não pela posição
    (`sourceWithoutUrlIsDroppedBeforeTheCardIsBuilt`,
    `cardWithManyEditionsAndQualitiesWorksWithTheSourceSelector`).
  - Os testes do parser leem respostas gravadas do servidor
    (`app/src/test/resources/channel-index/`), conferidas por
    `tests/test_android_index_fixtures.py`.
- 2026-12-14: pendências da fase 2 apontadas pela revisão:
  `/api/channel-groups/lookup` não sai pelo gateway, e "Continuar
  assistindo" precisa dele sem o catálogo inteiro; a saúde da fonte não chega
  ao `ChannelGroup` (fica em `IndexCard`), então com `health=all` o seletor
  de fonte oferece fontes que falharam; `countries` da resposta da vitrine é
  ignorado pelo cliente; ETag e 304 pelo gateway, com a compressão do Caddy,
  não foram provados; o tamanho real de uma página e o custo dela na caixa
  não foram medidos; uma falha de TLS de verdade não foi reproduzida em
  teste (só a classificação da exceção).
- 2026-12-14: fase 2a, busca de cards por chave. `/api/channel-groups/lookup`
  responde pelo índice quando ele está ativo, no formato de
  `/api/channel-groups`, com `source` e ETag, por chave do card ou por id de
  fonte, sem varrer o índice (`ChannelIndex.by_key` e `by_variant_id`); sem
  índice a resposta é a de antes. Até 500 chaves por pedido. Sai pelo gateway
  em `/catalog/api/channel-groups/lookup`
  (`test_lookup_route_answers_from_the_index`,
  `test_lookup_route_keeps_the_old_answer_without_index`,
  `test_index_looks_cards_up_by_key_and_by_source_id`,
  `test_gateway_app_reads_require_catalog_token`,
  `test_docker_gateway_marks_app_reads_and_drops_control_credentials`). O Hub
  usa a rota nos favoritos e já lê esse formato em `/api/channel-groups`.
- 2026-12-14: revisão da fase 2a. O lookup do índice devolve só as fontes
  funcionando, como a grade, e todas quando nenhuma funciona: com todas, o
  favorito do Hub contava fontes que falharam e podia mostrar a qualidade de
  uma delas. Limites que ficam: favorito antigo guardado pelo id de uma cópia
  que o índice colapsou não resolve pelo id (segue na cópia guardada); a
  fixture do formato antigo sai de um card escrito no teste, não de um
  `ChannelStore` real; o tamanho de um lote de 100 cards não foi medido
  contra o teto de 2 MiB.
- 2026-12-14: a chave do card do índice é a do app: o índice é montado por
  `_build_channel_groups`, a mesma regra de `ChannelGrouping.cardKey`,
  inclusive o prefixo das rádios, e o id de fonte é o mesmo cálculo sobre a
  URL dos dois lados. Histórico antigo e novo guardam a fonte que tocou, então
  resolvem pelo id e, quando a URL mudou, pela chave do título
  (`lookupKeyOfAHistoryEntryIsTheOneTheCatalogUses`).
- 2026-12-14: `ChannelIndexClient.lookup(keys)` manda lotes de 100 chaves,
  devolve só as achadas e recusa respostas de dois runs
  (`lookupFindsCardsByCardKeyAndBySourceId`,
  `lookupSendsBatchesBelowTheServerLimitAndJoinsTheAnswers`,
  `lookupRefusesAnswersOfTwoRuns`,
  `lookupFailuresAreTheTypedOnesOfTheOtherRoutes`). Nenhuma tela usa ainda.
  O card vem com todas as fontes, inclusive as que falharam; quem liga na
  tela decide se as mostra. O gateway do homelab precisa receber o Caddyfile
  novo antes de o app usar a rota de fora da LAN.
- 2026-12-14: plano da fase 2b, ligar o índice na tela, em 8 PRs pequenos,
  cada um conferido na caixa de TV: (1) sonda de capacidade e estado no
  painel de conexões; (2) favoritos e "Continue assistindo" por `lookup`;
  (3) tela de categoria paginada; (4) filtros no celular e na TV por D-pad,
  com os padrões "Funcionando" e "Livre"; (5) busca pelo servidor; (6) tela
  inicial e destaque por página; (7) player: zapping, relacionados e seletor
  de fonte com saúde; (8) parar de baixar o catálogo móvel quando há índice.
  Até o último, o catálogo móvel continua na memória: o heap só cai no PR 8 e
  precisa ser medido a cada passo.
- 2026-12-14: PR 1 da fase 2b. `IndexCatalog` pergunta ao servidor se ele tem
  o índice (`/api/categories`) depois de cada sincronização do app conectado,
  na troca de endereço ou token e no botão "Verificar o índice de canais" de
  "Dispositivo e servidor", que mostra a resposta em uma frase. Uma pergunta
  por vez, à parte da sincronização; servidor sem a rota não é perguntado de
  novo sozinho. Nenhuma lista mudou de origem
  (`IndexCatalogTest`, 13 testes; `IndexStatusLabelTest`, 7 testes;
  `IndexStatusFocusTest`, instrumentado, compilado e não executado em
  aparelho). Falta conferir na caixa: a frase legível a 3 m, o foco do botão
  e que a abertura do app não ficou mais lenta.
- 2026-12-14: revisão e QA do PR 1 da fase 2b ("aprovado com ressalvas"). O
  que acharam e o que mudou:
  - Exceção inesperada da sonda saía para o `viewModelScope`, que não tem
    quem a trate (o app cairia). Agora vira fallback passageiro,
    `IndexError.Unexpected`
    (`unexpectedExceptionBecomesATransientFallbackAndNeverLeavesTheCatalog`).
  - Pedido com o escopo já cancelado deixava "verificando" para sempre
    (`requestAfterTheScopeDiedDoesNotLeaveProbingStuck`).
  - Formato antigo só era perguntado de novo quando o run mudava, mas o
    índice chega minutos depois no mesmo run. A regra ficou: estado nulo,
    falha passageira e formato antigo perguntam a cada sincronização; rota
    ausente e índice disponível, não. O run sondado saiu do código
    (`oldFormatIsProbedAgainAtEverySyncOfTheSameRun`).
  - Token liberado no servidor sem redigitar no app deixava a frase de
    credencial recusada presa. Agora pergunta de novo quando a sincronização
    traz o catálogo do servidor
    (`refusedCredentialIsProbedAgainOnlyAfterASyncThatBroughtTheServerCatalog`,
    `syncedFromServerOnlyForACatalogPublishedByTheServer`).
  - Durante a troca de servidor um clique no botão mandaria o token novo ao
    endereço antigo. `onServerChanging` segura as sondas até a troca terminar
    (`noProbeLeavesWhileTheServerIsBeingChanged`).
  - 304 na sonda apagava as abas guardadas
    (`notModifiedKeepsTheIndexAndItsTabs`).
  - O cliente do índice passou a derivar do `OkHttpClient` do repositório, e
    o estado do índice é coletado só no ramo do painel de conexões.
  - Textos: "na próxima atualização do catálogo" nos dois fallbacks
    passageiros e o botão citado na frase de credencial recusada; nenhuma
    passa de 140 caracteres
    (`everySentenceIsShortAndFreeOfServerDetails`).
  - Testes: a asserção sempre verdadeira deu lugar a uma sonda falsa que
    conta cancelamentos; o escopo dos testes é próprio e sem despacho, então
    uma regressão falha em vez de travar; o gatilho do diagnóstico é
    conferido (`eachFinishedProbeLogsItsTriggerAndOutcome`).
- 2026-12-14: o que fica do PR 1. A ligação no `CatalogViewModel`
  (`syncCatalog` chamar `onCatalogSynced`, salvar e limpar servidor chamarem
  `onServerChanging`/`onServerChanged`, `connected` ler o endereço) não tem
  teste: o módulo não tem Robolectric e o view model precisa de
  `Application`; fica com a [COV-09](../testing/COV-09-android-unit.md).
  `Available` não é reconferido sozinho: o PR 2 precisa rebaixar o estado
  quando uma leitura do índice falhar. `IndexStatusFocusTest` só compila. A
  gravação do diagnóstico na thread principal segue o padrão existente. Uma
  troca de servidor recusada no meio (token inválido) apaga o estado do
  índice até a próxima sincronização ou o botão.
- 2026-12-14: PR 1 da fase 2b conferido na caixa de TV, build release: a
  sonda saiu pelo gateway com o token do aparelho e achou o índice (17
  categorias); o painel mostra a frase e o botão novo responde pelo controle.
  Sem regressão de memória nem de fluidez
  ([relatório](../../docs/platforms/android-benchmarks.md)). Foi também a
  primeira vez que as rotas do índice responderam a um aparelho pelo gateway.
- 2026-12-14: PR 2 da fase 2b. Com o índice disponível, `IndexLibrary` pede
  por `lookup` os cards do histórico e dos favoritos (id da fonte e chave do
  título) e os guarda só em memória. "Continue assistindo" aplica as mesmas
  regras sobre esses cards (`CatalogScan` passa a visitar só os achados) e
  "Favoritos" ganha o card atual do canal, um por canal (pendência da ATV-16,
  só no modo com índice). Item ainda não respondido usa o catálogo do
  aparelho; o que o índice não tem fica com a cópia guardada. A chave do
  cartão na fileira passou a ser o id do item guardado, igual antes e depois
  da resposta. Primeiro pedido na hora, chaves novas depois de 1,5 s e só as
  que faltam; run novo descarta e pede tudo (substituído na revisão: a
  resposta anterior fica na tela até a nova chegar). Uma leitura com token recusado
  ou formato antigo rebaixa o estado do índice
  (`IndexCatalog.onIndexReadFailed`); 404 só no `lookup` desliga só ele.
  Testes: `IndexLibraryTest` e `LibraryCardsTest` (contagens no fim das notas),
  `failedReadDemotesTheIndexOnlyWhenItShowsTheIndexIsGone`.
- 2026-12-14: revisão do PR 2 da fase 2b (reprovado por um defeito de dado
  do usuário) e QA. O que acharam e o que mudou:
  - Coração com card do índice: o índice só devolve as fontes funcionando,
    então o favorito guardado por uma fonte que parou (ou achado só pelo
    nome) não estava nas fontes do card. O coração abria vazio e o toque
    gravava a principal como favorito novo em vez de tirar o existente; na
    TV o canal ficava impossível de desfavoritar. Agora `cardFavorites`
    junta os favoritos de id igual ao de uma fonte do card com os que a
    fileira de favoritos resolveu para o mesmo canal; a ficha, as duas
    fileiras e o toque usam essa função
    (`heartOfAFavoriteWhoseSourceStoppedIsFullAndTheTapRemovesItWithoutAddingAnything`,
    `heartUnitesFavoritesByIdAndFavoritesResolvedToTheSameCard`,
    `heartOfAFavoriteFoundOnlyByTitleIsFullAndRemovesIt`,
    `cardWithoutFavoriteHasAnEmptyHeartAndTheTapAddsThePrimary`,
    `withoutIndexTheHeartIsExactlyTheOldRule`).
  - Favorito achado só pelo nome perdia a fonte guardada: ela agora fica no
    card, depois das fontes do servidor
    (`favoriteFoundOnlyByTitleKeepsItsSavedSourceAfterTheServerOnes`).
  - Item de id igual à chave de um canal pegava o card desse canal
    (`entryWhoseIdEqualsACardKeyDoesNotBorrowThatCard`); id repetido na
    lista repetia a chave da fileira
    (`repeatedIdsInTheListNeverRepeatAnItemKey`).
  - `IndexLibrary`: troca de servidor desliga os pedidos até a sonda nova;
    run novo mantém a resposta anterior na tela até a nova chegar; o botão
    "Verificar o índice de canais" volta a tentar a rota depois de um 404;
    saiu o trecho inalcançável do fim do pedido
    (`newCatalogRunKeepsTheOldAnswerOnScreenUntilTheNewOneArrives`,
    `newCatalogRunThatFailsKeepsTheOldAnswerOrDropsItWhenTheIndexIsGone`,
    `verifyingTheIndexAgainAsksTheLookupRouteAgain`,
    `newKeyDuringTheFirstRequestRestartsItWithEverythingMissing`,
    `lateAnswerOfTheOldServerIsIgnoredEvenIfTheLookupDoesNotCancel`).
  - `LibraryCards` com igualdade por conteúdo
    (`sameCardsMakeEqualRailsSoTheRowIsNotRebuilt`).
- 2026-12-14: o que fica do PR 2.
  - O coração do card juntado tira N favoritos de uma vez, sem desfazer.
  - Quando dois favoritos viram um card, o cartão do segundo some; para onde
    vai o foco é decisão do restaurador de foco da fileira (não conferido
    em aparelho).
  - O `lookup` ignora o recorte por país: com "Brasil", as duas fileiras
    podem mostrar canal que o catálogo do aparelho não tem.
  - A chave do cartão de "Continue assistindo" passou a ser o id do primeiro
    item também sem índice (antes era a chave do card).
  - "Favoritos" passou a vir de um `StateFlow` calculado fora da thread
    principal: o card some um instante depois do clique, não no mesmo quadro.
  - Um filme no histórico ainda faz o catálogo do aparelho ser percorrido.
  - `favorite_toggled` grava o título do canal no diagnóstico (já era assim),
    agora N vezes no toque do card juntado.
  - Os corações da grade de categorias, da busca e do destaque continuam
    pela fonte principal do card, como antes.
  - A ligação no `CatalogViewModel` (o `combine` que chama
    `IndexLibrary.update`, as fileiras, `toggleCardFavorite`) continua sem
    teste, com a [COV-09](../testing/COV-09-android-unit.md).
  - Sem índice, "Favoritos" continua com um card por fonte.
  - A saúde das fontes não é guardada (só o `ChannelGroup`). Memória no pior
    caso: 20 itens do histórico mais os favoritos, um card cada; não medido
    na caixa.
- 2026-12-14: re-revisão do PR 2 ("aprovado com ressalvas"); na caixa de TV
  o `lookup` real respondeu (35 chaves pedidas, 32 achadas, 1 lote, 156 ms).
  Ajustes: a fonte guardada do favorito achado só pelo nome passou do começo
  para o fim das fontes do card, com o país do card, e "Assistir" abre a do
  servidor (na frente, toda abertura pagaria a falha de uma fonte quase
  sempre aposentada); cópia guardada com id igual à chave de um canal
  favoritado não pega mais o coração dele
  (`savedCopyWhoseIdEqualsAFavoritedChannelKeyDoesNotTakeItsHeart`);
  favoritar e desfavoritar em seguida cancela o pedido agendado, sem evento
  de zero chaves (`favoritingAndUnfavoritingInARowCancelsTheScheduledRequest`);
  a ficha guarda na abertura os favoritos que o card junta e os usa enquanto
  está aberta, mesmo que os cards do índice saiam
  (`openSheetKeepsItsHeartWhenTheIndexCardsGoAway`; a parte de `remember` em
  `ui/Screens.kt` não tem teste). Testes: `IndexLibraryTest` 20,
  `LibraryCardsTest` 35.
- 2026-12-14: limites que ficam. Com falha passageira repetida depois de um
  run novo, os cards do run antigo ficam na tela sem prazo, até a próxima
  mudança de chaves ou sincronização. Pendência para tarefa própria: o
  destaque, a grade de categoria, a busca e os "relacionados" do player ainda
  decidem o coração só pela fonte principal do card (já era assim antes
  deste PR).
- 2026-12-14: PR 2 da fase 2b conferido na caixa de TV, build release: a busca
  respondeu pelo gateway (35 chaves, 32 achadas, cerca de 150 ms), "Continue
  assistindo" passou a mostrar os cards do servidor, e o coração da ficha
  adicionou e removeu um favorito sem deixar sobra. Sem regressão de memória
  nem de fluidez ([relatório](../../docs/platforms/android-benchmarks.md)).
  Visto na caixa e fica para depois: a busca ignora o recorte por país, então
  o mesmo canal mostra "25 fontes" na fileira do histórico e "4 fontes" na
  categoria.
- 2026-12-14: PR 3 da fase 2b, categoria em páginas. `IndexCategoryPager`
  pede `/api/channel-groups` em páginas de 40 com os padrões e o país do
  recorte quando a categoria aberta é uma aba que o índice anunciou; "Todos
  os Canais" e "Em Destaque" ficam no catálogo do aparelho. A tela vira uma
  grade só, na ordem do servidor, sem as seções por emissora (dependem da
  categoria inteira em memória; agora usam os filtros). Próxima página
  a 20 cards do fim; teto provisório de 800 cards mais a categoria anterior;
  `RunChanged` recomeça uma vez; falha passageira mantém o que carregou;
  token, rota ou formato antigo rebaixam o índice
  (`IndexCategoryPagerTest`, 19 testes; `categoryView` em `LibraryCardsTest`).
  Evento `catalog/channel_index_page` por página, com os cards em memória.
- 2026-12-14: `lookup` com `country`. O servidor aplica a regra do filtro de
  país da grade (`channel_index.matching_variants`): a edição pedida vem na
  frente e é a principal; **as fontes dos outros países continuam no card**.
  O achado da caixa ("25 fontes" no card do servidor, "4 fontes" no catálogo
  recortado) não some com isso: quem tira as fontes de fora é o recorte do
  catálogo móvel (`_scope_group_to_country`), não o filtro do índice. A
  diferença acaba quando a tela inicial também vier do índice, ou se o
  índice ganhar um modo que corte as fontes
  (`test_lookup_country_puts_the_asked_edition_first_like_the_grid`,
  `lookupSendsTheScopeCountryAndReadsTheAskedEditionFirst`,
  `anotherScopeCountryAsksEverythingAgainKeepingTheOldAnswerMeanwhile`).
- 2026-12-14: o que fica do PR 3. O foco quando a primeira página substitui
  os cards do catálogo do aparelho não foi conferido: as linhas da grade têm
  por chave o primeiro card delas, então o foco só fica no mesmo canal se a
  linha dele sobreviver à troca. Não há tamanho da resposta no evento (o
  cliente não o expõe). A classificação do índice difere da do catálogo
  móvel: a mesma aba pode ter outros canais e outra contagem que a do chip.
  A ligação no
  `CatalogViewModel` segue sem teste (COV-09).

- 2026-12-14: a mesma entrega inclui os filtros do índice e o seletor de
  fontes. `CategoryFiltersTest` confere a consulta combinada e distingue
  "Sem país" de "Tudo". `CategoryFilterUiTest` no Moto G7 (debug, via
  instrumentação) selecionou Portugal com a contagem do servidor sintético
  e preservou os outros filtros. A saúde acompanha a variante na ficha e no
  player, com código ISO nas ROMs sem glifo da bandeira. Os relacionados e
  a troca de canal seguem a lista paginada enquanto ela contém o canal.
- 2026-12-14: corrigida a nova tentativa após falha na atualização de uma lista completa (`failedRefreshOfCompleteListRetriesFirstPage`, reproduzido na JVM antes da correção).
- 2026-12-14: em `test_android_fixtures_are_what_the_index_routes_answer`,
  o servidor HTTP com índice sintético entregou as mesmas oito chaves, na
  mesma ordem e publicação, ao pedido Android de 40 e aos pedidos compactos
  do Hub de três em três (Esportes, BR, Funcionando, Livre). O teste
  `sportsInBrazilWithTheDefaultsSendsTheExactQuery` confere a URL Kotlin.
  A comparação cobre o contrato HTTP, sem executar o Hub na produção.
- 2026-12-14: controle da MXQ em release. Esportes mostrou 40 de 101,
  Formato abriu com as contagens e HLS retornou 40 de 90. O foco voltou
  para o filtro e a rolagem alcançou a página seguinte. A captura mostrou
  que o botão da categoria ainda contava os canais locais. Agora ele usa
  o total filtrado da página carregada. A gravação com espelhamento ficou
  abaixo de 60 fps, conforme o relatório de bancada.
- 2026-12-14: JDK 27, 504 testes JVM sem falhas, lintDebug sem erros,
  assembleDebug, assembleDebugAndroidTest e assembleRelease concluídos.
  O Python 3.11 passou em 3.951 testes, com 99,40% de cobertura de ramos
  e linhas combinada. A revisão foi individual a pedido do responsável.
- 2026-12-14: conferidos 101 no botão Esportes e 40 de 101 na grade.
  Instrumentação no Moto G7 com 31 testes após ajustar a asserção da
  bandeira para ROMs com e sem glifo. CI obrigatório verde em `9a0c1af`.
- 2026-12-14: descartada a comparação sem controle do modo de compilação.
  A MXQ executava o release em `interpret-only`. Em `speed` confirmado,
  p90 de 44 ms no main e 42 ms no PR, sem regressão além da margem nas
  [seis rodadas](../../docs/platforms/android-benchmarks.md).
  A bancada recusa TV física API 25 sem AOT válido. Quatro casos de
  regressão falharam antes da correção. 77 testes da bancada e 3.955
  testes Python passaram com cobertura total de 99,40%.
- 2026-12-14: concluída no [PR #186](https://github.com/bernardopg/streamworks/pull/186),
  integrado ao `main` em `e9f69ab`. Os 38 checks passaram em `ed39c6e`,
  sem discussões pendentes. A árvore do merge é idêntica à validada.
  A tela inicial e o uso offline continuam com o catálogo móvel.
