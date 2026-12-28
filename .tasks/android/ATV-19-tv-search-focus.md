---
id: ATV-19
title: "Busca na TV: foco vai para os resultados e teclado físico digita"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S15
tags: [android, tv, busca]
related_tasks: [ATV-11, ATV-18]
last_updated: 2026-12-28
---
## Descrição

Na caixa de TV, escolher uma sugestão devolve o foco ao teclado na tela. São 8 toques até o primeiro resultado. Um teclado físico conectado não escreve no campo. (Inspeção visual de 2026-12-27, achado 8.)

## Passos de implementação

- [x] Ao escolher uma sugestão ou confirmar a busca, levar o foco ao primeiro resultado (`TvKeyboard.kt`, `TopSearchBars.kt`). — `SearchScreenFocus.kt`, também na busca do Cinema.
- [x] Sem resultado, manter o foco no teclado e dizer que nada foi encontrado.
- [x] Aceitar letras, números, espaço e apagar de um teclado físico, sem perder as setas do controle. — `tvSearchKeys` em `TvKeyboard.kt`.

## Critérios de aceite

- [x] Da sugestão ao primeiro resultado: no máximo 1 tecla, em teste Compose. — `TvSearchInputTest`.
- [x] Teste de tecla física escrevendo e apagando no campo. — `TvSearchInputTest`.
- [x] Conferido na caixa só com teclas. — 2026-12-28, candidata 1.28.0 na caixa, só com teclas: busca com teclado físico, foco no primeiro resultado e título aberto. O corte do cartão sob o campo foi corrigido na #311.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #307, CI verde.
