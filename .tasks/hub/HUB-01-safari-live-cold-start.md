---
id: HUB-01
title: "Partida a frio do ao vivo no Safari: probe, primeiro segmento e retry"
status: To Do
assignee: bernardopg
parent: HUB-00
priority: Medium
milestone: M7
sprint: S10
tags: [hub, pwa, ios, transcode]
related_tasks: [HUB-02]
last_updated: 2026-12-09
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
