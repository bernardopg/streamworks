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
- [x] [ADD-15](ADD-15-saimo-lists.md): Lista do Saimo como provedor embutido: conversor do formato próprio
- [x] [ADD-16](ADD-16-xtream-player-api.md): Conta Xtream pela API do painel: categorias, capas, sinopse e temporadas
- [x] [ADD-17](ADD-17-list-artwork-tmdb.md): Capas e sinopses para títulos de lista sem arte (TMDB pelo título)
- [x] [ADD-18](ADD-18-clearkey-streams.md): Streams DASH com ClearKey no contrato e nos players
- [x] [ADD-19](ADD-19-playlist-formats.md): Listas compactadas e outros formatos de playlist
- [ ] [ADD-20](ADD-20-fast-direct.md): Provedores FAST direto da origem (Pluto TV, Samsung TV Plus, Plex)
- [ ] [ADD-21](ADD-21-acestream-usenet.md): AceStream e Usenet (NZB) como tipos de stream
- [x] [ADD-22](ADD-22-saimo-android.md): Android: lista do Saimo e fontes alternativas no aparelho
- [x] [ADD-23](ADD-23-cinema-sections.md): Seções do Cinema: Animes, Doramas, Novelas, Novelinhas e Desenhos
- [x] [ADD-24](ADD-24-slow-addon-notice.md): Addon lento avisa e entra quando responde
- [x] [ADD-25](ADD-25-source-names-in-player.md): Ajustes do player mostram idioma e qualidade de cada fonte

## Critérios de aceite

- [ ] Todas as filhas `Done`.
- [ ] Instalar um addon por URL e tocar um stream dele no Hub, no celular e na TV só com o controle.
- [ ] Lista M3U e conta Xtream do usuário funcionando em standalone no Android.
- [ ] Nenhum segredo (URL de addon, chave debrid, credencial de servidor) em API, log ou HTML.
- [ ] Nenhum addon de terceiros embutido, recomendado ou usado em teste.

## Notas

Caminho mínimo útil: ADD-01, ADD-02, ADD-03, ADD-05 e ADD-06.
