---
id: CAT-02
title: "Android consome o índice único com os mesmos filtros do Hub"
status: In Progress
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
- [ ] Filtros na tela de categoria, no celular e na TV (D-pad), com os padrões
      "Funcionando" e "Livre".
- [ ] Seletor de fonte com a bandeira da edição e a saúde, como no Hub.
- [ ] Sem índice no servidor (ou com servidor antigo), cair no catálogo móvel.
- [ ] Testes unitários do cliente e de UI do filtro.

## Critérios de aceite

- [ ] Esportes + Brasil traz o mesmo conjunto no Hub e no Android para o mesmo run.
- [ ] Na caixa de TV, os filtros funcionam só com o controle remoto.
- [ ] Gates do Android verdes.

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
