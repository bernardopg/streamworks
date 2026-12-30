---
id: TZN-03
title: "Interface 10-foot e teclas do controle remoto da Samsung"
status: To Do
assignee: bernardopg
parent: TZN-00
priority: Medium
milestone: M12
sprint: S14
tags: [tizen, tv, ux, focus]
related_tasks: [TZN-02, ATV-05, ATV-11]
last_updated: 2026-12-30
---
## Descrição

Tela inicial, lista por categoria, busca e ajustes operáveis só com as setas,
OK e Voltar do controle da Samsung, no mesmo desenho 10-foot da TV Android
([ATV-05](../android/ATV-05-tv-home.md)).

## Passos de implementação

- [x] Navegação espacial por setas com foco sempre visível e sem armadilha de foco.
- [x] Registrar as teclas de mídia com `tizen.tvinputdevice.registerKey` (play/pause, stop, avançar, voltar, canal +/-).
- [x] Tecla Voltar (`keyCode` 10009) fecha o painel aberto e, na tela inicial, sai do app com `tizen.application.getCurrentApplication().exit()`.
- [ ] Busca com o teclado da TV (IME) e com dígitos do controle.
- [x] Testes de navegação por teclado no navegador (Playwright), simulando as teclas da TV.

## Critérios de aceite

- [ ] Todas as telas operáveis só com setas, OK e Voltar na Q80AA.
- [x] Teste automatizado cobre ida e volta entre tela inicial, categoria, ficha e player.

## Notas

- Interface a 1920×1080 lógicos; a Q80AA renderiza a UI web em 1080p mesmo
  com painel 4K.

2026-12-30. Playwright percorreu a interface em 1920×1080. Busca numérica, acentos, favoritos, paginação, edição nacional e restauração de foco cobertos. O primeiro dígito se repetia ao abrir a busca. O keydown agora consome o evento. Falta o IME físico.
