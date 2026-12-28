---
id: ATV-25
title: "App de depuração fecha num canal que a versão de publicação toca"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Low
milestone: M4
sprint: S15
tags: [android, player, debug]
related_tasks: [ATV-08]
last_updated: 2026-12-27
---
## Descrição

Na conferência de 2026-12-27, o build de depuração fechou ao abrir um canal esportivo na caixa. A versão de publicação do mesmo código toca o canal. Pode ser só lentidão da depuração ou um defeito escondido.

## Passos de implementação

- [ ] Reproduzir na caixa e guardar a pilha do erro.
- [ ] Se for defeito nosso, corrigir com teste; se for do modo de depuração, registrar o motivo aqui.

## Critérios de aceite

- [ ] Causa registrada com a pilha.
- [ ] Correção com teste de regressão, se houver defeito no app.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
