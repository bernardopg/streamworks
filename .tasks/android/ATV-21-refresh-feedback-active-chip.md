---
id: ATV-21
title: "Atualizar dá retorno e o chip da categoria ativa fica visível"
status: Done
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S15
tags: [android, tv, ui]
related_tasks: [ATV-05]
last_updated: 2026-12-28
---
## Descrição

O botão Atualizar não mostra que começou nem que terminou. Em categorias do fim da lista, como Rádio, o chip ativo fica fora da tela. (Achado 12.)

## Passos de implementação

- [x] Mostrar "Atualizando…" e depois o resultado (atualizado agora, nada mudou ou o motivo da falha). — `CatalogRefresh` e `RefreshNotice`; uma consulta automática não mostra aviso.
- [x] Rolar a fileira de chips até o ativo ao abrir a categoria e ao voltar para ela. — `CategoryChips`.

## Critérios de aceite

- [x] Teste Compose dos três resultados do Atualizar. — `CatalogFeedbackTest`.
- [x] Teste Compose: com a última categoria ativa, o chip dela está na tela. — `CatalogFeedbackTest`.
- [x] Celular sem regressão. — 2026-12-28, Moto G7: Início, Ao vivo, Cinema, Minha lista, Buscar e Configurações.
- [x] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`. — PR #307, CI verde.
