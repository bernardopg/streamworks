---
id: CAT-05
title: "Filtro de emissoras só com emissoras de verdade"
status: To Do
assignee: bernardopg
parent: CAT-00
priority: Low
milestone: M9
sprint: S05
tags: [catalog, hub, ux]
last_updated: 2026-12-09
---
## Descrição

A lista "Emissoras" da barra lateral e do filtro mistura marcas reais (ESPN,
Premiere, DAZN) com nomes de evento, campeonato ou plataforma (NHRA
Championship Drag Racing, Campeonato Paranaense, Apple TV), porque toda marca
com mais de um card entra.

## Passos de implementação

- [ ] Critério de emissora: família do registro, ou marca com cards em mais de
      uma edição ou com logo próprio, ou presente na referência como rede.
- [ ] Eventos e campeonatos viram filtro de modalidade ou ficam só na busca.
- [ ] Teste do critério no índice.

## Critérios de aceite

- [ ] Em Esportes, as 12 primeiras emissoras são redes de TV.
