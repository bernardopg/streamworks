---
id: ADD-13
title: "Ponte com o Kodi: addon de vídeo que consome o StreamWorks"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S12
tags: [addons, kodi]
related_tasks: [ADD-12]
last_updated: 2026-12-28
---
## Descrição

Addon do Kodi não roda no app. O caminho inverso é útil: um addon de vídeo do Kodi que lê o Control Room.

## Passos de implementação

- [x] Addon `plugin.video.streamworks` (Python do Kodi): ao vivo por categoria, Cinema, busca e favoritos pela API do gateway.
- [x] Repositório zip com `addons.xml` e soma de verificação, publicado na release.
- [x] Manter a ponte atual (`docs/integrations/kodi.md`): M3U/XMLTV com IPTV Simple e "abrir no Kodi".
- [x] Testes com o `kodi-addon-checker` e com stubs de `xbmc*`.

## Critérios de aceite

- [ ] Instalar pelo zip num Kodi 21 e tocar um canal e um filme.
- [x] `kodi-addon-checker` sem erro.

## Notas

Desenho, decisões e limites em [kodi-addon.md](../../docs/architecture/kodi-addon.md).

- 28/12/2026: addon pronto em `integrations/kodi/`, com 100 testes por stubs e
  o `kodi-addon-checker` 0.0.37 sem erro. Num Kodi 21.2 em contêiner, instalado
  pelo zip, um canal HLS e um filme MP4 tocaram contra o servidor sintético, e o
  token não apareceu no `kodi.log`. A release monta o zip com
  `tools/build_kodi_addon.py`, e o `SHA256SUMS` assinado o cobre.
- Falta para fechar: instalar num Kodi 21 e tocar um canal e um filme do
  servidor de verdade.
