---
id: UX-08
title: "Player refinado: controles, legendas, troca de canal e próximo episódio"
status: To Do
assignee: bernardopg
parent: UX-00
priority: Medium
milestone: M4
sprint: S05
tags: [android, design, player]
related_tasks: [ATV-06]
last_updated: 2026-12-09
---
## Descrição

O player funciona bem, mas o visual dos controles, das legendas e da troca de
canal pode ganhar o acabamento das telas novas, sem perder gestos nem os
fallbacks de playback.

## Passos de implementação

- [ ] Controles com os tokens novos, gradientes de leitura em cima e embaixo e números tabulares.
- [ ] Legendas com estilo próprio (fundo semitransparente, tamanho ajustável).
- [ ] Ao vivo: painel lateral de canais da lista atual sem sair do player.
- [ ] VOD: "Próximo episódio" com contagem regressiva.
- [ ] Fallbacks de `docs/architecture/playback.md` preservados.

## Critérios de aceite

- [ ] Testes de UI do overlay; gravação a 60 fps mostrando e ocultando controles.
