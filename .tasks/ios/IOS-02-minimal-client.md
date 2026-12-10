---
id: IOS-02
title: "Cliente iOS mínimo: pareamento, índice único, player e favoritos"
status: To Do
assignee: bernardopg
parent: IOS-00
priority: Medium
milestone: M11
sprint: S13
tags: [ios, player, catalog]
related_tasks: [IOS-01, CAT-02]
last_updated: 2026-12-10
---
## Descrição

Primeira versão utilizável do app, só com o que o PWA no iPhone já faz bem e
o que ele não faz: pareamento por token de aparelho, catálogo do índice único
(mesmas rotas que o Android usa depois da [CAT-02](../catalog/CAT-02-android-index.md)),
busca, player e favoritos locais.

## Passos de implementação

- [ ] Projeto em `apps/ios/` com a stack decidida na [IOS-01](IOS-01-stack-decision.md), sem extensões (cada extensão gasta um App ID da conta gratuita).
- [ ] Pareamento com o servidor por token de aparelho, como o Android ([catalog-auth-v2.md](../../docs/catalog-auth-v2.md)); token no Keychain.
- [ ] Endereço do servidor configurável na primeira abertura; nenhum host fixo no código.
- [ ] Lista por categoria e país, card por canal com a fonte e a qualidade escolhidas, busca.
- [ ] Player com a ordem de fallback de [playback.md](../../docs/architecture/playback.md): HLS direto, depois relay do servidor; reabertura do live que termina.
- [ ] Picture in Picture e AirPlay (`AVPictureInPictureController`, `AVRoutePickerView`).
- [ ] Favoritos e último canal guardados no aparelho.
- [ ] Testes de unidade (XCTest) do cliente HTTP e do parsing do índice contra fixtures sintéticas.

## Critérios de aceite

- [ ] No simulador, o app pareia com um backend de teste, lista o índice e toca um HLS e um TS.
- [ ] Token sobrevive a fechar e reabrir o app; perder o token leva de volta ao pareamento, sem crash.
- [ ] Testes XCTest verdes no runner macOS.

## Notas

- Testes e fixtures só com dados sintéticos: nada de URL de fonte, host do
  homelab ou token real.
