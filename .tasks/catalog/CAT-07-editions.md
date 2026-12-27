---
id: CAT-07
title: "Edições do mesmo canal: card por país ou card global"
status: Done
assignee: bernardopg
parent: CAT-00
priority: Low
milestone: M9
sprint: S08
tags: [catalog, ux, decision]
related_tasks: [CAT-02]
last_updated: 2026-12-27
---
## Descrição

O card ESPN junta ESPN Brasil, ESPN Latin America e ESPN Sur como edições do
mesmo canal; o seletor mostra a bandeira de cada fonte e abre na brasileira.
Falta decidir se canais com programação diferente por país devem virar cards
separados quando o filtro de país não está ativo.

## Passos de implementação

- [x] Levantar as famílias com edições de programação diferente: ESPN, Fox Sports e TNT Sports.
- [x] Decidir e registrar (card global com edições, ou card por edição): card por edição, decisão do dono em 2026-12-22.
- [x] Implementar a decisão no índice e no Android (`_country_card_key`, `ChannelGrouping`).

## Critérios de aceite

- [x] Decisão registrada em `docs/operations/catalog.md` e aplicada (`tests/test_channel_country_cards.py`).
