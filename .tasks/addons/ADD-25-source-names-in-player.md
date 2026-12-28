---
id: ADD-25
title: "Ajustes do player mostram idioma e qualidade de cada fonte"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S15
tags: [addons, android, player]
related_tasks: [ADD-06, HUB-09]
last_updated: 2026-12-28
---
## Descrição

A lista de fontes do player mostra só "Fonte 1", "Fonte 2"… Não dá para escolher por idioma ou qualidade. (Achado 14.)

## Passos de implementação

- [x] Montar o rótulo com qualidade, idioma e nome do addon, quando existirem (`PlayerOverlay.kt`, `PlayerPanels.kt`, `SourceChoice.kt`). — `playerLabel` em `AddonTitles.kt`; campo com endereço é descartado inteiro.
- [x] Manter "Fonte N" só quando não houver nenhum dado. Nunca mostrar URL.

## Critérios de aceite

- [x] Teste unitário dos rótulos com todos, alguns e nenhum dado. — `AddonSourceLabelTest`.
- [ ] Conferido na caixa com um título de addon.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
