---
id: ATV-21
title: "Atualizar dá retorno e o chip da categoria ativa fica visível"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S15
tags: [android, tv, ui]
related_tasks: [ATV-05]
last_updated: 2026-12-27
---
## Descrição

O botão Atualizar não mostra que começou nem que terminou. Em categorias do fim da lista, como Rádio, o chip ativo fica fora da tela. (Achado 12.)

## Passos de implementação

- [ ] Mostrar "Atualizando…" e depois o resultado (atualizado agora, nada mudou ou o motivo da falha).
- [ ] Rolar a fileira de chips até o ativo ao abrir a categoria e ao voltar para ela.

## Critérios de aceite

- [ ] Teste Compose dos três resultados do Atualizar.
- [ ] Teste Compose: com a última categoria ativa, o chip dela está na tela.
- [ ] Celular sem regressão.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
