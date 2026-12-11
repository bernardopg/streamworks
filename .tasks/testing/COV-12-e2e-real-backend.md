---
id: COV-12
title: "E2E do app completo contra o backend real (web e Electron)"
status: In Progress
assignee: bernardopg
parent: COV-00
priority: High
milestone: M3
sprint: S12
tags: [testing, e2e, playwright, hub, control-room]
related_tasks: [COV-05, COV-07, COV-08]
last_updated: 2026-12-11
---
## Descrição

Os specs do Playwright (`web`, `electron`, `dashboard`, `playbackHeaders`)
usam `apps/hub/e2e/mockBackend.ts`. O mock concorda com o que o Hub espera,
não com o que o servidor faz, então bug de integração passa. Criar uma suíte
E2E que sobe o `control_room_server.py` de verdade com banco e playlists
sintéticos e uma origem HLS local, e percorre os fluxos do usuário.

## Passos de implementação

- [ ] Criar fixture de backend real: diretório temporário com SQLite, playlists M3U e EPG sintéticos, servidor em porta efêmera. Feito em `apps/hub/e2e/realBackend.ts` com playlist e configuração; faltam SQLite (catálogo, VOD) e EPG.
- [x] Gerar origem HLS local com `ffmpeg` (segmentos curtos, um canal ao vivo e um VOD) servida por HTTP local. Dois HLS e um MP4, com Range.
- [ ] Percorrer no web e no Electron: catálogo, busca, filtros, favoritos, abrir canal, abrir VOD, trocar áudio/legenda, fallback para proxy e transcode. Feito: catálogo, busca, HLS e MP4 no web, HLS no Electron; faltam favoritos, VOD do Cinema, áudio/legenda e transcode.
- [ ] Conferir efeito no servidor (eventos, histórico, status de jobs) e não só a tela. Feito: pedidos na origem, `config/runtime_settings.json`, `config/filters.txt` e `config/blocked_hosts.txt`; faltam eventos e jobs.
- [ ] Coletar V8 coverage do renderer durante o E2E e juntar ao relatório como evidência separada.
- [x] Rodar a suíte em job próprio do `ci.yml` (ou do `Coverage`, se for lenta) com vídeo e trace como artifact em falha. Roda no `hub-e2e`, que já publica `test-results/` em falha; o log do servidor vai anexado ao teste.
- [x] Registrar todo defeito achado em [BUGS.md](BUGS.md), corrigir a causa e manter o teste que o reproduz. Busca global sem dobra de acento (2026-12-11).

## Critérios de aceite

- [ ] Cada fallback de `docs/architecture/playback.md` é exercido contra o servidor real em pelo menos um teste.
- [x] A suíte roda sem rede externa e sem credencial. Origem local, só arquivos versionados de `config/` e ambiente mínimo no processo do servidor.
- [x] Falha de E2E publica trace, vídeo e log do servidor.
- [x] Cada defeito achado tem teste de regressão que falha sem a correção.
