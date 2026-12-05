---
id: ATV-07
title: "Sincronização com prazo: sem spinner eterno quando o servidor não responde"
status: In Progress
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, sync, bug]
related_tasks: [ATV-09, ATV-10]
last_updated: 2026-12-04
---
## Descrição

Com o servidor configurado fora do ar, o indicador circular do topo gira sem
parar. O catálogo local funciona, mas o app nunca diz que o servidor falhou, e
a animação infinita impede o `uiautomator dump` e gasta quadros na caixa
fraca. O indicador parado no topo também aparece no emulador API 24.

## Passos de implementação

- [x] Teste que falha sem a correção: servidor que aceita a conexão e não responde dá erro em menos de 5 s, com o motivo e sem tentar o v1 (`PublishedCatalogClientTest.silentServerFailsFastWithReasonAndSkipsV1`).
- [x] Prazo na sincronização remota: conexão de 8 s, leitura de 12 s e teto total de 180 s, este para downloads que se arrastam. Tudo é cancelável (`withTimeoutOrNull` mais o cancelamento da chamada).
- [x] Estado "Sem servidor · catálogo local de <data>" com o motivo e "Tentar de novo" focável (`SyncErrorBanner`). Com o servidor fora do ar e um catálogo em cache, o app não reconstrói mais o catálogo das fontes embarcadas, o que levava minutos numa caixa de 1 GB.
- [x] Animação contínua só enquanto há trabalho real: o giro do botão e o shimmer só existem durante a sincronização, e o indicador para no erro.

## Critérios de aceite

- [x] Servidor parado: na caixa MXQ (2026-12-04), o aviso apareceu em cerca de 16 s depois de abrir o app, e o indicador parou.
- [x] `uiautomator dump` termina com a tela inicial aberta (caixa MXQ, 2026-12-04, exit 0).
