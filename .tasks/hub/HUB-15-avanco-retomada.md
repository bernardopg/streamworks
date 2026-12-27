---
id: HUB-15
title: "Preservar avanço e retomada em filmes convertidos pelo FFmpeg"
status: Done
assignee: bernardopg
parent: HUB-00
priority: High
milestone: M7
sprint: S02
tags: [hub, player, vod, bug]
related_tasks: [COV-12, HUB-13, ADD-08]
last_updated: 2026-12-27
---
## Descrição

O relógio avança e há imagem, mas o player pode perder um salto para um
trecho que o FFmpeg ainda não converteu. Isso também põe em risco a retomada
de filmes. Reproduzir pelo Cinema antes de extrapolar o resultado do histórico.

## Passos de implementação

- [x] Testar com arquivos sintéticos de 24 segundos na rota de histórico do Hub.
- [x] Automatizar o mesmo salto pela ficha do Cinema e pelo histórico. Medir posição de destino, duração, intervalos disponíveis e quadros antes e depois.
- [x] Distinguir arquivo com Range, HLS de duração crescente e saída fragmentada do FFmpeg no Electron. Conferir em qual etapa a posição pedida se perde.
- [x] Manter o destino pendente até que seja possível reproduzir a partir dele. Para filmes longos, permitir partir do ponto solicitado sem converter o filme inteiro. Cancelar a solicitação ao trocar de título.
- [x] Preservar cabeçalhos privados, retomada local e caminhos de canais ao vivo. Confirmar encerramento do processo anterior. Cabeçalhos em `playbackHeaders.spec.ts` e no `VideoPlayer.test.tsx`; retomada em `cinemaSeek.spec.ts`; ao vivo em `liveRecovery.spec.ts`; o salto encerra o FFmpeg anterior com e sem identificador de cliente (`test_vod_seek_replaces_encoder_and_keeps_reloads`) e trocar de canal não derruba o de outro espectador (`test_live_client_switch_preserves_other_viewer`).

## Critérios de aceite

- [x] No Electron e na web, abrir H.264/AAC, HEVC/AAC e MKV/AC-3. Avançar de 1,5 s a 17 s em um arquivo de 24 s e depois voltar a 5 s. Exigir áudio, novos quadros e avanço após cada salto.
- [x] Fechar e reabrir o filme pelo Cinema. A posição retomada corresponde à posição salva com tolerância de dois segundos.
- [x] Repetir em um filme longo, em conexão lenta e com Range. Validar que trocar de filme não aplica o salto no título seguinte.
- [x] Rodar a suíte do Hub, Playwright e o roteiro de Safari. Registrar os limites de aparelho físico.

## Notas

Em 2026-12-20, com HTTP local em rede isolada, o teste definiu
`video.currentTime = 17` após 1,5 s e aguardou 4,8 s por avanço além de
17,4 s. O H.264 passou nos dois clientes. No Electron, o fim do intervalo
disponível era zero para HEVC e MKV. Na web, HEVC tinha 7,28 s disponíveis
e parou perto de 7,30 s. MKV tinha 18,08 s disponíveis e passou. A origem
era um arquivo finito aberto pelo histórico, sem usar o controle do Cinema.

Ao repetir o salto depois de 8,5 s, os dois arquivos convertidos já tinham
24,08 s disponíveis na web e passaram. No Electron, o intervalo disponível
continuou vazio e os dois falharam novamente.

### Validação local de 2026-12-20

- A barra e as setas usam a posição absoluta. Fora da janela disponível, o player reabre a origem com `-ss` e o servidor separa as sessões pelo ponto inicial. O arraste confirma só ao soltar. A troca de título cancela a consulta antiga.
- Cinema no Chromium e Electron, com H.264/AAC, HEVC/AAC e MKV/AC-3 de 24 s. Saltos a 17 e 5 s com relógio, imagem e áudio decodificado. Em MKV de 120 s a retomada ficou perto de 43 s. O Playwright em `cinemaSeek.spec.ts` exige a leitura por Range perto do ponto salvo.
- Em MKV de 1.800 s com respostas HTTP 206 limitadas a 32 KiB a cada 100 ms, o Electron expirou ao tentar 1.220 s com `+ignidx`. Preservar o índice no salto resolveu. Ambos os clientes chegaram a 1.220, 265 e 937 s e, ao reabrir, a 939 s. A troca durante a consulta e a volta por teclado são regressões do Vitest.
- Safari do simulador iOS 27.2 abriu o filme, avançou a aproximadamente 96 s e voltou a 15 s. Falta o iPhone físico. Passaram lint, typecheck, 812 testes Vitest, build e 37 Playwright. O build avisa sobre chunks acima de 500 kB. O servidor mantém o limite anterior de um VOD ativo por vez.

A ficha do Cinema alimentou o Histórico com os dados reais do título sintético. O teste voltou pelo Histórico e usou os controles do player para avançar e voltar em MKV na web e no Electron, além de HEVC no Electron. Antes da correção, reabrir HEVC falhou três vezes com erro no primeiro pacote de áudio. Cada conversão passou a receber uma URL de sessão própria. O caso HEVC passou também no Playwright (17,1 s). Um salto direto por `video.currentTime` no elemento não representa um salto pelos controles do Hub.
