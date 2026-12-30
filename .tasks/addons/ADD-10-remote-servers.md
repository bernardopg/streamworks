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
last_updated: 2026-12-29
---
## Descrição

Bibliotecas que o usuário já tem em casa ou na nuvem aparecem como catálogos, com progresso sincronizado com o servidor de origem.

## Passos de implementação

- [x] Conector Jellyfin/Emby: login por usuário ou chave de API, bibliotecas, itens, stream direto e progresso. — `src/remote_jellyfin.py`; provado contra Jellyfin 12.4.0 e Emby 4.10.3.0 em contêiner.
- [ ] Conector Plex: login por PIN (`plex.tv/link`), servidores, bibliotecas, stream direto. — `src/remote_plex.py`; bibliotecas, arquivo, capa e legenda provados no Plex 1.43.6 sem conta. Falta o login por PIN e a conversão com uma conta real.
- [ ] WebDAV e SMB (o NAS do homelab): navegação por pastas, nomes de arquivo viram títulos com o TMDB existente. — WebDAV feito (`src/remote_webdav.py`). SMB só analisado: a recomendação é montar a pasta pelo sistema.
- [x] Cada conector expõe o mesmo contrato interno de catálogo, ficha e stream; aparecem na tela de Addons. — `src/remote_media.py`.
- [x] Transcodificação fica com o servidor de origem; o app pede o perfil compatível com o aparelho. — No Android, a próxima fonte pode ser a convertida se a original falhar.

## Critérios de aceite

- [ ] Biblioteca de um Jellyfin de teste (contêiner com mídia sintética) navegável e tocável no Hub e na TV. — Hub feito; falta a TV.
- [x] Progresso volta ao servidor de origem ao pausar e ao fechar. — Lido de volta no Jellyfin 12.4.0.
- [x] Credenciais guardadas como segredo e removidas com o conector. — `tests/test_remote_servers.py`.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

- 2026-12-28: três revisões independentes antes do merge. A primeira achou o token do Jellyfin legível no endereço do primeiro HLS e o endereço antigo valendo depois da troca de conta; a segunda, o catálogo da conta anterior voltando por uma gravação atrasada. Tudo corrigido, com teste de regressão. Desenho em [remote-servers.md](../../docs/architecture/remote-servers.md).
- 2026-12-29: Android e TV pedem remote=1, renovam a fonte com legendas e enviam progresso em segundos pelo gateway. Falta conferir a biblioteca e a posição no aparelho físico.
