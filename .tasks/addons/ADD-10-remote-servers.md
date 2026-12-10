---
id: ADD-10
title: "Servidores remotos: Jellyfin/Emby, Plex, WebDAV e SMB"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S11
tags: [addons, servers]
related_tasks: [ADD-03, ADD-06]
last_updated: 2026-12-09
---
## Descrição

Bibliotecas que o usuário já tem em casa ou na nuvem aparecem como catálogos, com progresso sincronizado com o servidor de origem.

## Passos de implementação

- [ ] Conector Jellyfin/Emby: login por usuário ou chave de API, bibliotecas, itens, stream direto e progresso.
- [ ] Conector Plex: login por PIN (`plex.tv/link`), servidores, bibliotecas, stream direto.
- [ ] WebDAV e SMB (o NAS do homelab): navegação por pastas, nomes de arquivo viram títulos com o TMDB existente.
- [ ] Cada conector expõe o mesmo contrato interno de catálogo, ficha e stream; aparecem na tela de Addons.
- [ ] Transcodificação fica com o servidor de origem; o app pede o perfil compatível com o aparelho.

## Critérios de aceite

- [ ] Biblioteca de um Jellyfin de teste (contêiner com mídia sintética) navegável e tocável no Hub e na TV.
- [ ] Progresso volta ao servidor de origem ao pausar e ao fechar.
- [ ] Credenciais guardadas como segredo e removidas com o conector.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
