---
id: ATV-06
title: "Player com controle remoto: zapping, busca, ajustes e teclas de mídia"
status: To Do
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
tags: [android, tv, player]
related_tasks: [ATV-04, ATV-08, UX-08]
last_updated: 2026-12-04
---
## Descrição

O overlay do player foi desenhado para toque (toques duplos, sliders verticais
de brilho e volume). Na TV, cada tecla precisa de um papel claro. Mapa de
teclas no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [ ] OK/Play-Pause: mostra controles e pausa; controles somem após 4 s sem tecla.
- [ ] Ao vivo: cima/baixo e `CHANNEL_UP`/`CHANNEL_DOWN` trocam de canal na lista atual, com banner de número, logo e programa por 3 s.
- [ ] VOD: esquerda/direita buscam ±10 s, segurar acelera.
- [ ] Menu abre os ajustes (fonte, legenda, áudio, qualidade); `INFO`/`GUIDE` abre o painel do canal com EPG.
- [ ] Voltar oculta controles; sem controles, sai do player e devolve o foco ao cartão.
- [ ] Esconder na TV o que não faz sentido (girar tela, sliders de brilho e volume, PiP no 7.x).
- [ ] Testes de `onKeyEvent` no `PlaybackController`/overlay com eventos sintéticos.

## Critérios de aceite

- [ ] Zapping, pausa, busca e troca de fonte feitos só com o controle no emulador TV.
- [ ] Teclas de mídia do controle (play/pause, próximo, anterior) funcionam com o app em primeiro plano.
- [ ] Celular sem mudança de comportamento.
