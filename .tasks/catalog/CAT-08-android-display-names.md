---
id: CAT-08
title: "Nomes de card no Android iguais aos do Hub"
status: Done
assignee: bernardopg
parent: CAT-00
priority: Low
milestone: M9
sprint: S01
tags: [catalog, android, parity]
related_tasks: [CAT-02]
last_updated: 2026-12-10
---
## Descrição

O servidor limpa o nome exibido do card: tira enfeite das pontas ("☆ Drive
Channel 🇧🇷"), plataforma FAST e link depois da barra ("XFC TV | Distro TV |
link 2") e número FAST (Stingray, FIFA). A chave de agrupamento é igual nos
dois lados (fixture de paridade), mas a escolha do nome exibido do grupo no
Android não passa pela mesma limpeza das pontas.

## Passos de implementação

- [x] Mesma limpeza de enfeite nas pontas do nome do grupo no Android:
      `ChannelGrouping.pickDisplayName` (menos enfeite, depois o mais curto,
      apelido perde para o nome oficial) e `tidyDisplayName`, usados em
      `buildChannelGroups` como `_pick_display_name` no servidor.
- [x] Nome exibido do grupo na fixture de paridade: `card_name` em cada caso e
      a seção `groups` (22 grupos com mais de uma grafia), gerados por
      `tools/gen_grouping_parity_fixture.py`, com os casos de 2026-12-09
      ("☆ Drive Channel 🇧🇷", "Cazetv 🇧🇷⚽️🎾🏐", "Pfc", "⭐ Canal+ ⭐").

## Critérios de aceite

- [x] Fixture de paridade com os casos de 2026-12-09 verde nos dois lados:
      `test_grouping_parity_fixture_card_names_match_the_producer` (Python) e
      `agrupamento concorda com o backend em todo o catalogo de amostra`
      (Kotlin, 34 testes do `ChannelGroupingTest` verdes). Com o comportamento
      antigo o teste Kotlin reprova: "119 Caze TV", "BAND TV SPORTS", "ESPN."
      e "ESPN 3 *" onde o Hub mostra CazeTV, BandSports, ESPN e ESPN 3.

## Notas

- O `status: Done` entra no `main` com o merge do PR que a fecha, com o
  `CI ok` verde.
