---
id: ATV-06
title: "Player com controle remoto: zapping, busca, ajustes e teclas de mídia"
status: In Progress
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

- [x] OK/Play-Pause: OK mostra os controles com o foco no play/pausa; a tecla Play-Pause pausa e mostra; controles somem após 4 s sem tecla (`TV_CONTROLS_AUTO_HIDE_MS`).
- [x] Ao vivo: cima/baixo e `CHANNEL_UP`/`CHANNEL_DOWN` trocam de canal na categoria mais específica do canal, com banner de número, logo e posição por 3 s. O programa (EPG) fica para quando houver EPG no cliente.
- [x] VOD: esquerda/direita buscam ±10 s, segurar acelera até 60 s (`seekStepMs`). Testado na JVM; na caixa só houve canal ao vivo.
- [ ] Menu abre os ajustes (fonte, legenda, áudio, qualidade); `INFO`/`GUIDE` abre o painel do canal com EPG. Feito: `MENU` abre os ajustes. Falta: `INFO`/`GUIDE`, que dependem do EPG.
- [x] Voltar oculta controles; sem controles, sai do player e devolve o foco ao cartão. Na tela de erro, voltar fecha. Conferido na caixa MXQ em 2026-12-04.
- [x] Esconder na TV o que não faz sentido (girar tela, sliders de brilho e volume, PiP no 7.x).
- [x] Testes do mapa de teclas com códigos sintéticos (`PlayerKeysTest`, 12 casos): `playerKeyAction`, aceleração da busca e lista de zapping.

## Critérios de aceite

- [ ] Zapping, pausa, busca e troca de fonte feitos só com o controle no emulador TV. Na caixa MXQ (2026-12-04): zapping por cima e por CH+, pausa, troca de fonte pela tela de erro e voltar em dois níveis. Falta a busca em VOD num aparelho.
- [ ] Teclas de mídia do controle (play/pause, próximo, anterior) funcionam com o app em primeiro plano.
- [ ] Celular sem mudança de comportamento.

Andamento (2026-12-04): o teste na caixa achou o voltar preso no player. O
`BackHandler` de rotação ficava sempre ligado na TV, que é sempre paisagem.
Achou também que o D-pad não chegava ao player, porque o foco ficava no
catálogo atrás dele. As duas coisas foram corrigidas, e a correção está
registrada em [BUGS.md](../testing/BUGS.md). Na TV, o BACK vai direto ao
`OnBackPressedDispatcher`, porque o Compose o tratava como "sair do foco".

