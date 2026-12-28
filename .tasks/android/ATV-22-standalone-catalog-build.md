---
id: ATV-22
title: "Montagem do catálogo no aparelho em segundos, não em meia hora"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S15
tags: [android, desempenho, standalone]
related_tasks: [AUD-15, ATV-09]
last_updated: 2026-12-28
---
## Descrição

Sem servidor, a caixa passou de 30 minutos em "Agrupando canais". O gasto está em rodar uma expressão regular por palavra-chave em cada canal. A correção está começada no ramo local `perf/catalogo-standalone`.

## Passos de implementação

- [x] Levar o commit do ramo para o `main` atual, com os testes de equivalência do agrupamento. — a referência de 1.007 títulos foi gravada com o código antigo (`GroupingGuardsTest`).
- [x] Medir na caixa, sem servidor, antes e depois, com a mesma lista. — ver Notas.
- [x] Se passar de 2 minutos, medir por etapa e cortar a maior. — a maior etapa era o agrupamento; ver Notas.

## Critérios de aceite

- [x] Grupos iguais aos da versão anterior em lista sintética grande. — 28.581 canais de 85 listas, saída idêntica byte a byte.
- [x] Tempo antes e depois na caixa registrado em `docs/platforms/android-benchmarks.md`.
- [x] Montagem em até 2 minutos na caixa. — 71 a 75 s da abertura à tela inicial, em três rodadas.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #309, CI verde.

## Notas

- 2026-12-28: no Android 7 cada `Matcher` e cada `MessageDigest` registra memória nativa e força uma coleta de lixo de ~640 ms. Montar a lista criava milhões deles. Agora uma condição de texto barata decide se a regex precisa rodar, e só vale para texto comum; Unicode raro segue pela regex original. O primeiro número registrado, 82 s, parava no fim do agrupamento: a tela inicial ainda esperava ~70 s de gravação do cache, em pedaços de 512 bytes. Com tampão de 64 KB e a tela aberta antes da gravação, a espera inteira ficou em 71 a 75 s. Medição em [android-benchmarks.md](../../docs/platforms/android-benchmarks.md).
