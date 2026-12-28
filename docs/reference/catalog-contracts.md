# Contratos do catálogo — compatibilidade, depreciação e matriz de testes

Este documento define o que é uma mudança compatível nos payloads do catálogo,
como um contrato é depreciado e onde a regra é verificada automaticamente.
Complementa `docs/catalog-auth-v2.md`, que descreve autenticação e transporte.

## Contratos versionados

| Identificador | Endpoint | Produtor | Consumidores |
| --- | --- | --- | --- |
| `streamworks_catalog_snapshot_v1` | `GET /api/catalog-snapshot` | `control_room_server.py` | Hub, Android |
| `streamworks_catalog_manifest_v2` | `GET /api/catalog-v2/manifest` | `control_room_server.py` | Hub, Android |
| `streamworks_catalog_chunk_v2` | `GET /api/catalog-v2/chunks/<run_id>/<chunk_id>` | `control_room_server.py` | Hub, Android |
| `streamworks_catalog_manifest_v2` (recorte) | `GET /api/catalog-v2/manifest?country=XX` | `control_room_server.py` | Android |
| `streamworks_catalog_v3` | `GET /api/catalog-v3/manifest` e `GET /api/catalog-v3/parts/<sha256>` (`?country=XX` opcional) | `catalog_v3.py` | nenhum ainda ([ADR](../architecture/catalog-v3.md)) |
| `streamworks_vod_snapshot_v1` | `playlists/vod-current.json` | `streamworks vod` | Control Room |

O recorte por país usa os mesmos dois contratos: o manifesto ganha o campo
opcional `country` e os chunks têm o id prefixado pelo país (`BR.<hash>`).
Código malformado responde 400; código bem formado sem nenhum card responde
404 com `{"ok": false, "error": "country_not_available", "country": "XX"}`, e
o consumidor deve pedir o manifesto sem `country`. Sem o parâmetro nada muda;
regras em
[Catálogo v2](../catalog-auth-v2.md#recorte-por-país).

O catálogo VOD tem namespace próprio no Control Room: `GET /api/vod/summary`,
`/api/vod/movies`, `/api/vod/recordings`, `/api/vod/series` e
`/api/vod/series/<id>/episodes`. Ele nunca entra nos chunks do catálogo linear;
o Hub navega nele pela rota `#/cinema` e entrega a URL escolhida ao mesmo player.
O resumo traz `sections`, as seções do Cinema com títulos (`id`, `label`,
`description`, `movies`, `series`), e as listas de filmes e de séries aceitam
`section=<id>`. A regra está em
[Seções do Cinema](../architecture/addons.md#seções-do-cinema).

As três listas (`movies`, `series` e `recordings`) chegam na ordem padrão,
gravada no snapshot por `vod_order.py`: títulos com capa antes dos sem capa e,
entre eles, a nota ponderada pelos votos menos um desconto pela idade. Em
Programas, os comerciais ficam por último. `sort=title` pede A–Z. O campo
`sort` da resposta diz a ordem entregue (`featured` ou `title`); snapshot
anterior à ordem padrão responde sempre `title`. A posição é única em cada
geração, então as páginas não repetem nem pulam título.

### Um título, várias fontes (`view=titles`)

A mesma obra chega por várias listas. A partir do schema 3 do `vod.db`, o
servidor agrupa as cópias e responde por título quando o pedido traz
`view=titles`:

- `/api/vod/movies?view=titles` devolve um item por filme, com `sources`
  (`id`, `title`, `url`, `headers`, `quality`, `audio`, `language`, `source`)
  na ordem em que o player deve tentar, `source_count` e `genres`. Os campos de
  sempre (`id`, `url`, `source`) são os da primeira fonte.
- `/api/vod/series?view=titles` junta as grafias e as marcas de áudio da mesma
  série, e `/api/vod/series/<id>/episodes?view=titles` devolve um item por
  episódio, também com `sources`. O id de uma série absorvida continua abrindo
  a série unificada.
- `/api/vod/summary?view=titles` conta títulos e traz os gêneros canônicos em
  português, no máximo 25. A ficha do TMDB manda; o nome da estante da fonte só
  completa o que ela não tem.
- `GET /api/vod/sources?id=<id>` devolve as fontes atuais do título de um item
  salvo pelo cliente, ou 404 quando ele saiu do catálogo. O id do título é o
  da melhor fonte e muda com ela: o cliente guarda também o de outras fontes
  (`source_ids`, até seis) e os usa quando o primeiro responde 404.

Partes de uma obra são títulos separados ("Duna (Parte 1)" e "Duna (Parte 2)"),
mesmo quando a ficha do TMDB é uma só. Nesse caso só a primeira usa a ficha; a
parte que tem ficha própria no TMDB mostra a dela. O episódio
que uma fonte põe em estante adulta fica numa série própria, sem se misturar à
homônima comum. Gravação não tem cópia: `sources` dela é só ela.

### Página da série

`/api/vod/series/<id>/episodes` traz tudo o que a página precisa (exemplos em
`tests/fixtures/contracts/vod-series-episodes.json` e
`vod-series-episodes-unnamed.json`):

- **Capa:** `series.meta.poster_path` é o caminho no TMDB
  (`https://image.tmdb.org/t/p/w342<poster_path>`), e `backdrop_path` é o fundo.
  `meta` é `null` sem ficha, e os caminhos podem vir vazios. Depois vale
  `series.logo`, a capa que a fonte declarou, ou `""`. Sem nenhuma, o cliente
  usa a arte gerada. Os mesmos campos vêm em cada item de `/api/vod/series`.
- **Nome do episódio:** `items[].episode_title`, sem o nome da série, o código
  "S01E02" nem marcas de áudio e qualidade. É `null` quando nem a fonte nem o
  TMDB têm o nome, e o cliente escreve "Episódio N" com `items[].episode`. O
  servidor nunca inventa esse texto. O campo ausente indica servidor anterior:
  o cliente continua lendo `title`.

A resposta em visão de títulos traz `"view": "titles"`. Sem esse campo, o
servidor ou o snapshot é anterior ao agrupamento e a lista vem no formato
antigo, uma linha por URL: o cliente trata cada item como título de uma fonte.
Sem `view`, o formato antigo continua valendo para os clientes já instalados.
As regras de agrupamento estão em `src/vod_titles.py`.

O campo `contract` viaja em todo payload e é verificado antes de qualquer uso.
Um consumidor que receba identificador desconhecido recusa o payload e preserva
o último catálogo válido em cache; nunca degrada silenciosamente.

## Política de compatibilidade

Compatível dentro da mesma versão — não exige release coordenada de clientes:

- acrescentar campo opcional em qualquer objeto (todos os consumidores ignoram
  chaves desconhecidas por decisão explícita de contrato, coberta por teste);
- acrescentar categoria, grupo, variante, marca ou chunk;
- alterar valores, ordem de chunks ou granularidade de paginação, desde que
  `id`, `bytes`, `sha256` e `path` continuem coerentes entre si;
- passar a comprimir a resposta, já que o SHA-256 sempre cobre o corpo
  descomprimido.

Incompatível — exige nova versão de contrato:

- remover ou renomear campo existente;
- mudar tipo, unidade ou semântica de um campo (por exemplo, `categories` de
  lista de objetos para lista de strings);
- tornar obrigatório um campo até então ausente;
- mudar o significado de `run_id`, do hash ou do formato de `path`.

Os metadados de `snapshot` no manifesto v2 são um subconjunto dos campos do
snapshot v1. v2 não pode introduzir campo de metadados que v1 desconheça: as
três suítes de contrato falham se isso acontecer.

## Depreciação

1. A versão nova é publicada e os clientes tentam-na primeiro, com fallback
   registrado para a anterior. `401/403` nunca provoca fallback.
2. A versão antiga permanece servida por, no mínimo, duas releases de cliente
   após a nova estar em produção no host de publicação.
3. A remoção só ocorre quando a telemetria de fallback mostrar uso residual
   zero e as três suítes de contrato já cobrirem apenas a versão nova.
4. Fixtures da versão removida ficam no repositório até o fim do período de
   suporte da última release que a consumia.

## Matriz de testes

Fixtures versionados e compartilhados, sem dados privados:

- `tests/fixtures/catalog_v1_baseline.json`
- `tests/fixtures/catalog_v2_baseline.json`

Cada fixture cobre os casos `minimal`, `typical`, `maximum`, `unknown_fields` e
payload inválido. As mesmas expectativas são executadas em três suítes:

| Lado | Suíte | Comando |
| --- | --- | --- |
| Produtor Python | `tests/test_catalog_contracts.py` | `pytest tests/test_catalog_contracts.py -q` |
| Consumidor Hub | `apps/hub/src/renderer/src/api/catalog-contracts.test.ts` | `cd apps/hub && npm run test:unit` |
| Consumidor Android | `apps/android/app/src/test/java/com/streamworks/android/CatalogContractsTest.kt` | `cd apps/android && ./gradlew testDebugUnitTest` |

Uma mudança incompatível no produtor quebra as três suítes no mesmo MR, que é o
objetivo: o custo aparece antes do deploy, não no cliente em campo. Ao alterar
um contrato, atualize os fixtures e as três suítes na mesma mudança.

A suíte Android assere contra as constantes reais de `CatalogRepository`
(`PUBLISHED_SNAPSHOT_CONTRACT`, `V2_MANIFEST_CONTRACT`, `V2_CHUNK_CONTRACT`,
`V2_MAX_CHUNKS`, `V2_CHUNK_MAX_BYTES`, `PUBLISHED_SNAPSHOT_MAX_BYTES`), de modo
que um limite afrouxado no app sem revisão do contrato também é detectado.
