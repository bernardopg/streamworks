---
id: HUB-09
title: "Rótulo de fonte amigável no seletor de fontes"
status: Done
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S01
tags: [hub, ux, catalog]
related_tasks: [CAT-02]
last_updated: 2026-12-10
---
## Descrição

O seletor de fontes mostra o identificador interno da lista
(`rsrch40-…-m3u`), que não diz nada a quem assiste. Já mostra a bandeira da
edição e a saúde da fonte.

## Passos de implementação

- [x] Nome legível por fonte (do registro de fontes, ou derivado do slug):
      derivado do nome do registro (`rsrch40-alice-tv-m3u` vira "Alice TV"):
      sai o prefixo de pesquisa e um código de país do começo, `m3u`, `lista`,
      `index` e número do fim, e siglas conhecidas ficam em maiúsculas. O
      registro não tem nome legível, então a derivação é a fonte. Aplicado no
      seletor do player, no menu de fontes do card, no aviso de troca de
      fonte, nas alternativas do erro, no destaque e na busca; estatísticas e
      depuração mantêm o nome técnico.
- [x] Qualidade real detectada (720p, 1080p) quando o player já a conhece: a
      fonte que toca mostra "· 1080p" no seletor.
- [x] Mesmo rótulo no Android ([CAT-02](../catalog/CAT-02-android-index.md)):
      `ChannelGrouping.friendlySourceName` no `variantLabel` local, e o
      `_variant_label` do servidor (que o Android conectado recebe) usa a
      mesma derivação.

## Critérios de aceite

- [x] Nenhum rótulo do seletor mostra o slug técnico: fixture sintética
      `tests/fixtures/source_names.json` conferida no servidor
      (`tests/test_source_names.py`), no Hub (`display.test.ts`) e no Android
      (`ChannelGroupingTest`); o teste da gaveta do player confere "Fonte A ·
      1080p" e a ausência do nome técnico.

## Notas

- O `status: Done` entra no `main` com o merge do PR que a fecha, com o
  `CI ok` verde.
