---
id: ATV-20
title: "Conexões: foco visível nos botões e textos sem termo técnico"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: Medium
milestone: M4
sprint: S15
tags: [android, tv, textos]
related_tasks: [ATV-11, UX-11]
last_updated: 2026-12-28
---
## Descrição

Na tela Conexões o botão focado quase não se distingue dos outros, e os textos falam a língua do código. (Achado 9.)

## Passos de implementação

- [x] Usar nos botões da tela o mesmo contorno de foco do resto do app na TV.
- [x] Reescrever títulos, estados e erros: o que está acontecendo e o que fazer. O detalhe técnico fica no Diagnóstico. — `ConnectionPanel.kt`, `ServerReachability.kt` e `DeviceConnection.kt`.

## Critérios de aceite

- [x] Teste Compose confere os textos novos dos estados conectado, sem servidor e com erro. — `ConnectionsCopyTest`.
- [ ] Captura na caixa com o foco em cada botão, visível a 3 metros.
- [ ] Gates do `AGENTS.md` verdes e merge no `main` com o `CI ok`.
