---
id: COV-12
title: "E2E do app completo contra o backend real (web e Electron)"
status: To Do
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S12
tags: [testing, e2e, playwright, hub, control-room]
related_tasks: [COV-05, COV-07, COV-08]
last_updated: 2026-12-09
---
## Descrição

Os specs do Playwright (`web`, `electron`, `dashboard`, `playbackHeaders`)
usam `apps/hub/e2e/mockBackend.ts`. O mock concorda com o que o Hub espera,
não com o que o servidor faz, então bug de integração passa. Criar uma suíte
E2E que sobe o `control_room_server.py` de verdade com banco e playlists
sintéticos e uma origem HLS local, e percorre os fluxos do usuário.

## Passos de implementação

- [ ] Criar fixture de backend real: diretório temporário com SQLite, playlists M3U e EPG sintéticos, servidor em porta efêmera.
- [ ] Gerar origem HLS local com `ffmpeg` (segmentos curtos, um canal ao vivo e um VOD) servida por HTTP local.
- [ ] Percorrer no web e no Electron: catálogo, busca, filtros, favoritos, abrir canal, abrir VOD, trocar áudio/legenda, fallback para proxy e transcode.
- [ ] Conferir efeito no servidor (eventos, histórico, status de jobs) e não só a tela.
- [ ] Coletar V8 coverage do renderer durante o E2E e juntar ao relatório como evidência separada.
- [ ] Rodar a suíte em job próprio do `ci.yml` (ou do `Coverage`, se for lenta) com vídeo e trace como artifact em falha.
- [ ] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz.

## Critérios de aceite

- [ ] Cada fallback de `docs/architecture/playback.md` é exercido contra o servidor real em pelo menos um teste.
- [ ] A suíte roda sem rede externa e sem credencial.
- [ ] Falha de E2E publica trace, vídeo e log do servidor.
- [ ] Cada defeito achado tem teste de regressão que falha sem a correção.
