---
id: ADD-13
title: "Ponte com o Kodi: addon de vídeo que consome o StreamWorks"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Low
milestone: M8
sprint: S12
tags: [addons, kodi]
related_tasks: [ADD-12]
last_updated: 2026-12-09
---
## Descrição

Addon do Kodi não roda no app. O caminho inverso é útil: um addon de vídeo do Kodi que lê o Control Room.

## Passos de implementação

- [ ] Addon `plugin.video.streamworks` (Python do Kodi): ao vivo por categoria, Cinema, busca e favoritos pela API do gateway.
- [ ] Repositório zip com `addons.xml` e soma de verificação, publicado na release.
- [ ] Manter a ponte atual (`docs/integrations/kodi.md`): M3U/XMLTV com IPTV Simple e "abrir no Kodi".
- [ ] Testes com o `kodi-addon-checker` e com stubs de `xbmc*`.

## Critérios de aceite

- [ ] Instalar pelo zip num Kodi 21 e tocar um canal e um filme.
- [ ] `kodi-addon-checker` sem erro.

## Notas

Desenho, decisões e limites em [kodi-addon.md](../../docs/architecture/kodi-addon.md).
