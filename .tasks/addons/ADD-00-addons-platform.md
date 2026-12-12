---
id: ADD-00
title: "Épico: addons, provedores do usuário, torrents e servidores remotos"
status: In Progress
assignee: bernardopg
priority: High
milestone: M8
sprint: S04
tags: [epic, addons]
related_tasks: [ADD-01, ADD-14]
last_updated: 2026-12-09
---
## Descrição

O usuário acrescenta provedores próprios ao StreamWorks, como em Stremio, Kodi
e nos players de IPTV: addons por URL (protocolo compatível com o do Stremio),
listas M3U e contas Xtream, servidores remotos (Jellyfin, Plex, NAS), debrid e
torrent. Addon é sempre um serviço HTTP; o app não executa código de terceiros
nem distribui addons. Desenho em [addons.md](../../docs/architecture/addons.md).

## Passos de implementação

- [x] [ADD-01](ADD-01-contract-manifest.md): Contrato de addons: manifesto, recursos e vetores de teste
- [x] [ADD-02](ADD-02-registry-install.md): Registro de addons no servidor: instalar, ordenar, saúde e cache
- [x] [ADD-03](ADD-03-aggregator-api.md): Agregador: catálogo, ficha, streams e legendas de todos os addons
- [x] [ADD-04](ADD-04-hub-ui.md): Hub e PWA: tela de Addons, fileiras e ficha com streams
- [ ] [ADD-05](ADD-05-android-tv.md): Android e TV: addons com servidor e standalone, instalação por QR e código
- [x] [ADD-06](ADD-06-stream-picker-subtitles.md): Seletor de streams e legendas externas no player
- [ ] [ADD-07](ADD-07-debrid-resolvers.md): Resolvedores debrid para `infoHash`
- [ ] [ADD-08](ADD-08-torrent-engine.md): Motor de torrent no servidor: stream HTTP com Range
- [ ] [ADD-09](ADD-09-builtin-providers.md): Provedores embutidos: lista M3U, conta Xtream Codes, portal Stalker e guia XMLTV
- [ ] [ADD-10](ADD-10-remote-servers.md): Servidores remotos: Jellyfin/Emby, Plex, WebDAV e SMB
- [ ] [ADD-11](ADD-11-tracking-sync.md): Progresso, listas e histórico: Trakt/SIMKL e sincronização entre aparelhos
- [x] [ADD-12](ADD-12-sdk-example.md): SDK e addon de exemplo: o catálogo do StreamWorks como addon
- [ ] [ADD-13](ADD-13-kodi-bridge.md): Ponte com o Kodi: addon de vídeo que consome o StreamWorks
- [ ] [ADD-14](ADD-14-tests-docs.md): Addons: testes de contrato, fuzzing, E2E e documentação de uso
- [ ] [ADD-15](ADD-15-saimo-lists.md): Lista do Saimo como provedor embutido: conversor do formato próprio

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [ ] Instalar um addon por URL e tocar um stream dele no Hub, no celular e na TV só com o controle.
- [ ] Lista M3U e conta Xtream do usuário funcionando em standalone no Android.
- [ ] Nenhum segredo (URL de addon, chave debrid, credencial de servidor) em API, log ou HTML.
- [ ] Nenhum addon de terceiros embutido, recomendado ou usado em teste.

## Notas

Caminho mínimo útil: ADD-01, ADD-02, ADD-03, ADD-05 e ADD-06.
