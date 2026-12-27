---
id: ATV-06
title: "Player com controle remoto: zapping, busca, ajustes e teclas de mídia"
status: Done
assignee: bernardopg
parent: ATV-00
priority: High
milestone: M4
sprint: S05
tags: [android, tv, player]
related_tasks: [ATV-04, ATV-08, UX-08]
last_updated: 2026-12-27
---
## Descrição

O overlay do player foi desenhado para toque (toques duplos, sliders verticais
de brilho e volume). Na TV, cada tecla precisa de um papel claro. Mapa de
teclas no [plano](../../docs/platforms/android-tv-plan.md).

## Passos de implementação

- [x] OK/Play-Pause: OK mostra os controles com o foco no play/pausa; a tecla Play-Pause pausa e mostra; controles somem após 4 s sem tecla (`TV_CONTROLS_AUTO_HIDE_MS`).
- [x] Ao vivo: cima/baixo e `CHANNEL_UP`/`CHANNEL_DOWN` trocam de canal na categoria mais específica do canal, com banner de número, logo e posição por 3 s. O programa (EPG) fica para quando houver EPG no cliente.
- [x] VOD: esquerda/direita buscam ±10 s, segurar acelera até 60 s (`seekStepMs`). Testado na JVM; na caixa só houve canal ao vivo.
- [x] Menu abre os ajustes (fonte, legenda, áudio, qualidade); `INFO`/`GUIDE` abre o painel do canal com EPG. Feito: `MENU` abre os ajustes. `INFO`/`GUIDE` implementado em 2026-12-06 (`ChannelInfoPanel`, guia por `/catalog/api/guide` com o bearer do aparelho, `GuideTest`); conferido na caixa MXQ em 2026-12-06 (build release): `INFO` abre, some em 8 s e fecha com voltar. `GUIDE` não chega ao app nessa ROM (tecla global do sistema). Guia preenchido conferido na caixa depois do deploy no homelab ("Agora 21:00 – 22:00", barra de progresso e "A seguir").
- [x] Voltar oculta controles; sem controles, sai do player e devolve o foco ao cartão. Na tela de erro, voltar fecha. Conferido na caixa MXQ em 2026-12-04.
- [x] Esconder na TV o que não faz sentido (girar tela, sliders de brilho e volume, PiP no 7.x).
- [x] Testes do mapa de teclas com códigos sintéticos (`PlayerKeysTest`, 12 casos): `playerKeyAction`, aceleração da busca e lista de zapping.

## Critérios de aceite

- [x] Zapping, pausa, busca e troca de fonte feitos só com o controle no emulador TV. Na caixa MXQ (2026-12-04): zapping por cima e por CH+, pausa, troca de fonte pela tela de erro e voltar em dois níveis. Busca em VOD no emulador TV API 24 (2026-12-27): num episódio, três setas para a direita foram de 7 para 37 s e uma para a esquerda voltou 10 s.
- [x] Teclas de mídia do controle (play/pause, próximo, anterior) funcionam com o app em primeiro plano. Na caixa MXQ (2026-12-06, release do `main`): `MEDIA_PLAY_PAUSE` pausa e mostra os controles e retoma; `MEDIA_NEXT` e `MEDIA_PREVIOUS` trocam de canal na categoria.
- [x] Celular sem mudança de comportamento. Emulador API 37 (2026-12-27): o toque mostra e esconde os controles, com brilho, volume, ±10 s, girar, PiP e Cast no lugar.

Andamento (2026-12-04): o teste na caixa achou o voltar preso no player. O
`BackHandler` de rotação ficava sempre ligado na TV, que é sempre paisagem.
Achou também que o D-pad não chegava ao player, porque o foco ficava no
catálogo atrás dele. As duas coisas foram corrigidas, e a correção está
registrada em [BUGS.md](../testing/BUGS.md). Na TV, o BACK vai direto ao
`OnBackPressedDispatcher`, porque o Compose o tratava como "sair do foco".

Andamento (2026-12-06): o painel do canal não recebe foco, some em 8 s e
fecha com voltar. O guia vem do servidor (`/api/guide`, "agora" e "a
seguir" por `tvg_id`); sem servidor ou sem `tvg_id` o painel mostra só a
identificação do canal.

Conferência na caixa MXQ (2026-12-06, build release): `INFO` abre o painel
com categoria, qualidade, fonte e posição; ele some sozinho em 8 s e o
voltar fecha só o painel, sem sair do player. O guia veio como "Rota não
disponível neste servidor (HTTP 404)", o esperado enquanto o gateway do
homelab não libera `/catalog/api/guide`. `GUIDE` não chega ao app: a ROM o
registra como tecla global (`dumpsys window policy` mostra `KEYCODE_GUIDE`
entregue a `com.google.android.tv`), então nessa caixa só `INFO` abre o
painel. O teclado da TV digitou na busca do catálogo e na do Cinema; a
primeira fileira ficava cortada pela barra de busca do catálogo e ganhou
folga no topo.

Guia na caixa (2026-12-06, depois do deploy no homelab): com o canal CNN em
reprodução, `INFO` mostrou "Agora 21:00 – 22:00", a barra de progresso, a
descrição e "A seguir 22:00 – 23:00". O pedido passou pelo Funnel e pelo
gateway com o bearer do aparelho. O índice do guia é montado na máquina de
cálculo e o homelab só o carrega (`docs/operations/docker-local.md`).

Conferência final (2026-12-27): todos os passos e critérios têm evidência, com
o código já no `main`.
