---
id: ATV-22
title: "Montagem do catálogo no aparelho em segundos, não em meia hora"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S15
tags: [android, desempenho, standalone]
related_tasks: [AUD-15, ATV-09]
last_updated: 2026-12-27
---
## Descrição

Sem servidor, a caixa passou de 30 minutos em "Agrupando canais". O gasto está em rodar uma expressão regular por palavra-chave em cada canal. A correção está começada no ramo local `perf/catalogo-standalone`.

## Passos de implementação

- [ ] Levar o commit do ramo para o `main` atual, com os testes de equivalência do agrupamento.
- [ ] Medir na caixa, sem servidor, antes e depois, com a mesma lista.
- [ ] Se passar de 2 minutos, medir por etapa e cortar a maior.

## Critérios de aceite

- [ ] Grupos iguais aos da versão anterior em lista sintética grande.
- [ ] Tempo antes e depois na caixa registrado em `docs/platforms/android-benchmarks.md`.
- [ ] Montagem em até 2 minutos na caixa.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
