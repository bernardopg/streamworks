# Regras do catálogo ao vivo nos clientes

Auditoria AUD-16 de 27/12/2026, base `cc449069`. A referência da montagem
local é `ChannelStore.refresh()`. O índice publicado tem também curadoria,
metadados e ordenações que o aparelho não consegue reconstruir.

No Android, `CatalogViewModel` chama `CatalogRepository.sync`. Se
`syncPublished` entrega um snapshot, o método retorna antes de carregar
fontes, perfis ou playlists. **Local** abaixo significa a alternativa
standalone quando esse caminho falha ou está desativado. **Ambos** inclui
catálogo recebido do servidor. O Hub usa servidor também no desktop.
O Hub não executa os perfis nem recria a taxonomia.

## Inventário

Os números entre parênteses são linhas do arquivo inteiro após as mudanças.
Caminhos relativos a `src/`, a
`apps/android/app/src/main/java/com/streamworks/android/catalog/` e a
`apps/hub/src/renderer/src/lib/`. Os nomes curtos dos vetores estão na seção seguinte.

| Regra | Python | Android e chamador | Hub e chamador | Vetor e limite |
| --- | --- | --- | --- | --- |
| Linhas de fontes, comentários, nome e grupo padrão | iptv_pipeline.py (18137), `parse_source_line` | SourcesLoader.kt (47), `sync → loadSources`, local | — | M. Só os quatro campos do aparelho. Modo de coleta e espelho pertencem ao pipeline. |
| Perfis, tema por slug, ordem, rótulo e número de cards | control_room_server.py (10745), `_CATEGORY_MAP`, `_load_profiles`, `refresh` | SourcesLoader.kt (47) e Categorizer.kt (486), `sync → loadProfiles/build`, local | — | C. Perfis válidos do JSON embarcado. O servidor pode receber perfis diferentes no disco. |
| EXTINF, aspas, título, atributos de origem e URL seguinte | iptv_pipeline.py (18137), `parse_extinf`, `_parse_m3u_file` | M3uParser.kt (176), `fetchAndParse → parseM3u(BufferedReader,…)`, local | — | M. O pipeline também guarda diretivas brutas e notas. |
| Cabeçalhos de reprodução | iptv_playback_headers.py (92) | M3uParser.kt (176) chama ../player/StreamHeaders.kt (32) na leitura local | — | M, diretiva e cabeçalho na URL. |
| Bloqueios e filtros personalizados | iptv_pipeline.py (18137), `load_filters`, `_filtered_origin` | SourcesLoader.kt (47) e M3uParser.kt (176), `sync → loadFilters/normalize`, local | — | M, subconjunto comum das regexes. Android só toca HTTP(S) e conserva a primeira URL aceita. O pipeline resolve colisões por origem e contexto, consulta bloqueios e separa VOD. |
| ID, título inválido e qualidade | control_room_server.py (10745), `_channel_id`, `_detect_quality`; iptv_pipeline.py (18137), `is_garbage_title` | ChannelGrouping.kt (833), `sync`, local | — | M. O reparo antes da publicação só existe no pipeline. |
| Limpeza, apelidos, chave, nome-base, grafia do card e marca | control_room_server.py (10745), `_clean_title`, `_channel_group_key`, `_channel_brand`, `_pick_display_name` | ChannelGrouping.kt (833), `sync` e `Categorizer.build`, local; `ContinueWatching` usa chaves salvas em ambos | display.ts (105), `ChannelCard`, `LivePanel`, `VideoPlayer` | G e C. O Hub tira bandeiras e o sufixo de opção para exibição, preservando o título original e a chave publicada. |
| Família, rádio, conteúdo adulto, inclusão e exclusão | channel_families.py (181) e control_room_server.py (10745), `_profile_matches_channel`, `_pin_family_shelves` | ChannelFamilies.kt (158), chamado por Categorizer.kt (486) e ChannelGrouping.kt (833), local | — | G para família, C para rádio, exclusão, limite de palavra e conteúdo adulto. Registro comum em `src/channel_families.json`. A base externa, `group_raw`, exceções de gênero e curadoria não acompanham a playlist local. |
| Teto, deduplicação, Todos, repescagem e Destaque | control_room_server.py (10745), `refresh`, `_thematic_keyword_profiles`, `_fallback_category` | Categorizer.kt (486), `sync → build`, local | — | C. Compara categorias na ordem e IDs por card. O servidor também aceita logos candidatas ausentes no modelo local. |
| País declarado, sigla e nome | control_room_server.py (10745), `_catalog_country`; iptv_catalog.py (2513), `COUNTRY_LABELS` | ChannelGrouping.kt (833), `sync → entryCountry`, local; ../ui/SourceChoice.kt (216), seletor em ambos | country.ts (46), `CountryBadge`, `CategoryGrid`, `SearchOverlay`, `CinemaPanel` | M, G e P. O Hub recebe siglas, aceita duas letras e usa Intl fora da tabela. O Python também interpreta nomes e listas. `preferredCountry` usa o idioma do navegador. A TV abrevia EUA. |
| Edição por card, chave sem sufixo, @ZZ, qualidades e variantes | control_room_server.py (10745), `_build_channel_groups`, `_release_unknown_keys` | ChannelGrouping.kt (833), `Categorizer.build`, local; ../ui/SourceChoice.kt (216), ambos | — | C e E. O Hub mostra os cards e a paginação do servidor como vieram. O Android ordena variantes locais por qualidade, fonte e título. |
| Recuperação de favoritos e histórico | control_room_server.py (10745), `lookup_groups` | ChannelGrouping.kt (833), `savedCardKeys/savedEdition` usados por ../ui/ContinueWatching.kt (407), ambos | groups.ts (81), `useFavoriteGroups → favoriteLookupKeys/resolveFavorite` | E cobre a chave publicada. A procura depende do estado antigo salvo, que pode ter ID de fonte ou chave de card. Testes locais em `groups.test.ts` e `LibraryCardsTest.kt`. |
| Nome de fonte e rótulo de variante | control_room_server.py (10745), `_friendly_source_name`, `_variant_label` | ChannelGrouping.kt (833), `buildChannelGroups → variantLabel`, local | display.ts (105), `ChannelCard` e `VideoPlayer` | F e M. O Hub acrescenta posição, país, áudio e saúde da lista exibida. `resolutionLabel` usa a altura medida pelo player. |
| Facetas de marca e limite do menu | control_room_server.py (10745), `_brand_facets`; channel_index.py (958), `network_brands` | Categorizer.kt (486), `build → brandsByCategory`, local | brandList.ts (28), `Sidebar → visibleBrands` | G cobre a marca. O aparelho conta todas as marcas locais. O servidor filtra redes e acrescenta modalidades. O Hub recorta por tipo e mantém a seleção. Não há uma lista final comum. |

**Sem chamador de produção** na árvore examinada, a sobrecarga
`M3uParser.parseM3u(String, SourceSpec)` atende aos testes, e
`ChannelGrouping.cardKey` ficou usado só por testes após corrigir a contagem
da repescagem. A menção em `ChannelIndexClient` é documentação. Mantivemos
ambas e seus testes. Nenhum dos nove arquivos da métrica está inativo.

## Vetores e reprodução

Em `tests/fixtures/`, os vetores **C, M, P e E** são seções ou casos de
`catalog_parity.json`. Rode `python tools/gen_catalog_parity_fixture.py`,
revise o diff e execute `python -m pytest tests/test_catalog_parity.py -q -W error`.
O teste regenera em memória a partir do Python, com uma playlist temporária e
entradas sintéticas já limpas para o catálogo. Não usa o snapshot de produção.

| Vetor | Leitores além do teste Python indicado |
| --- | --- |
| C · `catalogs`, todos os slugs do mapa em ordem inversa e casos de fronteira | `CategorizerTest.kt` |
| M · `playlist`, fontes, parser, filtros e atributos derivados | `M3uParserTest.kt` |
| P · `countries`, siglas e nomes comuns | `country.test.ts` |
| E · `catalogs`, caso `edições` | `groups.test.ts` e `CategorizerTest.kt` |
| G · `channel_grouping_parity.json` | `test_channel_groups.py` e `ChannelGroupingTest.kt` |
| F · `source_names.json` | `test_source_names.py`, `ChannelGroupingTest.kt` e `display.test.ts` |

## Medição

Com `wc -l` nos mesmos nove arquivos de produção, sem testes, gerador ou
fixtures, o Android passou de 1680 para 1700 linhas e o Hub manteve 333.
Total de 2013 para 2033. A soma mede o tamanho dos arquivos, inclusive
comentários e apresentação. Não mede quantas linhas o contrato v3 poderá
eliminar. Não houve execução de produção nem migração para v3 nesta etapa.

| Arquivo | Base | Atual |
| --- | ---: | ---: |
| Categorizer.kt | 490 | 486 |
| ChannelGrouping.kt | 832 | 833 |
| ChannelFamilies.kt | 158 | 158 |
| M3uParser.kt | 159 | 176 |
| SourcesLoader.kt | 41 | 47 |
| groups.ts | 154 | 154 |
| country.ts | 46 | 46 |
| brandList.ts | 28 | 28 |
| display.ts | 105 | 105 |

## Contrato v3 em uso

Em 27/12/2026 o run publicado `aa2266cb-b983-42e9-b224-01a059ab54d6` foi lido
inteiro por `GET /api/channel-groups`, numa cópia local servida por um servidor
isolado: 5.646 cards, nenhum com fontes de dois países, nenhuma chave vazia ou
repetida. A separação por país do Hub só existia para servidor ou índice
anterior a 22/12/2026, então saiu, com a contagem de paginação que dependia dela.

| Onde a regra roda | Antes | Agora |
| --- | ---: | ---: |
| Hub, `groups.ts` | 154 | 81 |
| Hub, os quatro arquivos | 333 | 260 |
| Android com servidor, montagem do catálogo | 0 | 0 |
| Android sem servidor | 1.700 | 1.700 |

O que continua no Hub não repete o catálogo: tradução de favorito gravado antes
da separação, nome de país no idioma da pessoa, recorte do menu de marcas e
rótulo da fonte com a saúde do momento. No Android com servidor, `syncPublished`
devolve o snapshot antes de carregar fontes, perfis ou playlists; restam
`savedCardKeys`, `savedEdition` e `editionRank`, que traduzem favorito salvo e
ordenam as edições na tela. As 1.700
linhas do modo sem servidor ficam, porque ali não há quem entregue o catálogo
pronto, e são conferidas pelos vetores acima.

Limite: este Hub ligado a um servidor anterior a 22/12/2026 mostra o card misto
como veio. A PWA não corre esse risco, porque o servidor a entrega junto.

## Diferenças

O levantamento achou um defeito no servidor: com dois canais de mesmo título,
o que trazia logo tomava o lugar do outro na prateleira e no Destaque mesmo
vindo de uma fonte que o perfil não lista. A troca agora confere o perfil,
como o Android já fazia, e o caso `logo de fonte excluída` cobre os dois lados.

Uma diferença de apresentação é intencional. Quando falta título e o
caminho da URL termina em barra, o Python usa a URL inteira. O Android
omite a consulta, o fragmento e os dados de autenticação da autoridade ao
derivar um título ou o nome ausente de uma fonte.
