---
id: ATV-24
title: "Inspeção visual da candidata à 1.28.0 na TV"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S15
tags: [android, tv, qa]
related_tasks: [OPS-07, UX-01]
last_updated: 2026-12-27
---
## Descrição

Repetir a inspeção de 2026-12-27 com a candidata e cobrir o que ficou de fora: favoritar, relatar fonte ruim e instalar ou remover addon.

## Passos de implementação

- [ ] Percorrer as 12 telas da inspeção no aplicativo de teste, com servidor local e cópia dos dados.
- [ ] Cobrir favoritar, relatar fonte ruim, instalar e remover addon contra o servidor local.
- [ ] Conferir cada achado corrigido nesta release.

## Critérios de aceite

- [ ] Relatório local com uma captura por achado e o resultado de cada um.
- [ ] Nenhum defeito novo de playback ou de foco sem tarefa.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
