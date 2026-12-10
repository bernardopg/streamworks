---
id: CAT-05
title: "Filtro de emissoras só com emissoras de verdade"
status: Done
assignee: bernardopg
parent: CAT-00
priority: Low
milestone: M9
sprint: S01
tags: [catalog, hub, ux]
last_updated: 2026-12-10
---
## Descrição

A lista "Emissoras" da barra lateral e do filtro mistura marcas reais (ESPN,
Premiere, DAZN) com nomes de evento, campeonato ou plataforma (NHRA
Championship Drag Racing, Campeonato Paranaense, Apple TV), porque toda marca
com mais de um card entra.

## Passos de implementação

- [x] Critério de emissora: família do registro, ou marca com cards em mais de
      uma edição ou com logo próprio, ou presente na referência como rede.
      `channel_index.network_brands`; o builder grava as marcas da referência
      em `meta.reference_brands`; o caminho sem índice (`_brand_facets`) usa
      o mesmo critério.
- [x] Eventos e campeonatos viram filtro de modalidade ou ficam só na busca.
      Nome de evento, campeonato, pacote ou palavra genérica sai da lista
      (`is_event_brand`); o card segue na modalidade, na busca e no `brand=`.
- [x] Teste do critério no índice. `tests/test_channel_index.py`
      (`test_is_event_brand`, `test_network_brands_criteria`,
      `test_sports_brand_facet_lists_only_networks`,
      `test_build_records_brands_that_matched_the_reference`).

## Critérios de aceite

- [x] Em Esportes, as 12 primeiras emissoras são redes de TV. Índice montado
      do run publicado em 2026-12-10 (133.914 URLs funcionais): ESPN,
      Premiere, Motorvision, Fox Sports, Sportynet, beIN Sports, CazéTV, DAZN,
      Digi Sport, Max Sport, Prima Sport e Setanta Sports. Antes, NBA League
      Pass, NHRA Championship, Campeonato Paranaense, Conmebol TV e Nordeste
      FC estavam entre as 15 primeiras. No host, com a base de referência
      carregada (run `48dc5477`, `/api/category-brands?category=esportes`), as
      12 primeiras são ESPN, Premiere, Motorvision, Fox Sports, beIN Sports,
      CazéTV, Conmebol TV, DAZN, Digi Sport, Max Sport, Prima Sport e Setanta
      Sports: a Conmebol TV, canal de TV da confederação, entrou pela
      referência.

## Notas

- O Android monta a própria lista de marcas a partir do snapshot; este
  critério vale para o Hub (índice e caminho sem índice).
