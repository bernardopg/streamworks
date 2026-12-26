---
id: HUB-01
title: "Partida a frio do ao vivo no Safari: probe, primeiro segmento e retry"
status: In Progress
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S10
tags: [hub, pwa, ios, transcode]
related_tasks: [HUB-02]
last_updated: 2026-12-26
---
## Descrição

No iPhone o ao vivo só toca ao recarregar ou trocar de fonte: a sessão de
`/stream-transcode` faz dois ffprobe e espera até 20 s pelo primeiro segmento,
contra o prazo de 25 s do `tryNative`.

## Passos de implementação

- [ ] Medir no backend o tempo de probe e do primeiro segmento por sessão.
- [ ] Repetir `tryNative` uma vez na primeira carga se a sessão seguir viva.
- [ ] Tratar `NotAllowedError` do `play()` com retry `muted` + "Ativar som".
- [ ] Cachear o resultado dos probes por URL; devolver o manifesto no primeiro segmento.
- [ ] Gravar stderr/returncode do ffmpeg em `ffmpeg.log` da sessão; sessão morta responde 502; encerrar a anterior ao trocar de canal.

## Critérios de aceite

- [ ] Primeira carga do ao vivo toca no Safari sem recarregar (teste manual registrado).
- [ ] Testes do relay e do player para retry e sessão morta.

## Notas

- 2026-12-26 (servidor): um `ffprobe` por origem em vez de dois, cache de 120 s compartilhado e espera de 50 ms pelo primeiro segmento. Com FFmpeg real e origem sintética, uma execução por cenário: HLS frio de 2,33 s para 1,51 s, MPEG-TS de 1,80 s para 1,72 s, origem parada até o 504 de 36,2 s para 18,1 s. Falta o player enviar `clientId` e repetir uma vez no 504, e a prova no Safari.
- 2026-12-26 (player): cada montagem do player envia um `clientId` aleatório; no hls.js, o 504 `segment_timeout` repete uma vez sem gastar a recuperação ao vivo, e os 502 conhecidos trocam de fonte. O HLS nativo do Safari não expõe o corpo do erro: lá só o prazo local repete. Falta a prova no iPhone.
