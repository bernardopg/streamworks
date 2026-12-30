---
id: HUB-01
title: "Partida a frio do ao vivo no Safari: probe, primeiro segmento e retry"
status: Done
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S10
tags: [hub, pwa, ios, transcode]
related_tasks: [HUB-02]
last_updated: 2026-12-30
---
## Descrição

No iPhone o ao vivo só toca ao recarregar ou trocar de fonte: a sessão de
`/stream-transcode` faz dois ffprobe e espera até 20 s pelo primeiro segmento,
contra o prazo de 25 s do `tryNative`.

## Passos de implementação

- [x] Medir no backend o tempo de probe e do primeiro segmento por sessão.
- [x] Repetir `tryNative` uma vez na primeira carga se a sessão seguir viva.
- [x] Tratar `NotAllowedError` do `play()` com retry `muted` + "Ativar som".
- [x] Cachear o resultado dos probes por URL; devolver o manifesto no primeiro segmento.
- [x] Gravar stderr/returncode do ffmpeg em `ffmpeg.log` da sessão; sessão morta responde 502; encerrar a anterior ao trocar de canal.

## Critérios de aceite

- [x] Primeira carga do ao vivo toca no Safari sem recarregar (teste manual registrado).
- [x] Testes do relay e do player para retry e sessão morta.

## Notas

- 2026-12-30: fechada com os critérios cumpridos no simulador de iOS. A conferência num iPhone físico segue na [HUB-02](HUB-02-ios-manual-validation.md).
- 2026-12-26 (servidor): um `ffprobe` por origem em vez de dois, cache de 120 s compartilhado e espera de 50 ms pelo primeiro segmento. Com FFmpeg real e origem sintética, uma execução por cenário: HLS frio de 2,33 s para 1,51 s, MPEG-TS de 1,80 s para 1,72 s, origem parada até o 504 de 36,2 s para 18,1 s. Falta o player enviar `clientId` e repetir uma vez no 504, e a prova no Safari.
- 2026-12-26 (player): cada montagem do player envia um `clientId` aleatório; no hls.js, o 504 `segment_timeout` repete uma vez sem gastar a recuperação ao vivo, e os 502 conhecidos trocam de fonte. O HLS nativo do Safari não expõe o corpo do erro: lá só o prazo local repete. Falta a prova no iPhone.

- 2026-12-26 (Safari do iPhone simulado, iOS 27.2, MPEG-TS sintético contínuo): a primeira carga toca sem recarregar nos dois canais, em até 20 s com a máquina carregada; no servidor, probe de 182 a 380 ms e primeiro segmento de 100 a 159 ms. A conferência achou o selo "Ao vivo" sobre tela preta (o `play` e o `loadeddata` chegam antes de o vídeo andar), corrigido em `VideoPlayer.tsx` com teste de regressão e registrado em [BUGS.md](../testing/BUGS.md). O iPhone físico continua sendo a prova de codec e de tempo real de abertura.
