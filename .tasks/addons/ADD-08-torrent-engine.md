---
id: ADD-08
title: "Motor de torrent no servidor: stream HTTP com Range"
status: In Progress
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S11
tags: [addons, torrent, docker]
related_tasks: [ADD-07]
last_updated: 2026-12-20
---
## Descrição

Sem debrid, o servidor baixa o torrent em ordem e entrega HTTP com `Range`. Decisão e riscos em [addons.md](../../docs/architecture/addons.md#dependências-e-pré-requisitos).

## Passos de implementação

- [ ] Escolher e medir o motor (TorrServer ou libtorrent com um servidor HTTP fino) no homelab x86-64-v1 e na máquina de cálculo. Escolhido o TorrServer (MatriX.152, imagem fixada por digest). Medido na máquina de cálculo em 2026-12-12, com `mem_limit` 768 MB, 1 CPU e sem capabilities: 38 a 45 MB de memória servindo o torrent sintético. No homelab (Phenom II, x86-64-v1), no mesmo dia, o binário sobe e responde `/echo` com 18,6 MB parado, sem rede; falta medir lá com um torrent tocando. Medido em 2026-12-20, com um filme em domínio público ("The Kid", 1921, 859 MiB): motor ligado no homelab, primeiro byte em 7,3 s e 36,8 MiB de memória no contêiner; no desktop, 2 MiB em 22 s, busca no meio do arquivo em 6,8 s e 52 MiB.
- [x] Serviço próprio no compose, desligado por padrão (profile), com `mem_limit`, teto de disco e de banda, cache no SSD. Serviço `torrent` (profile `torrent`), sem porta publicada. O cache é em memória (`STREAMWORKS_TORRENT_CACHE_MB`), então não há disco a limitar; banda e conexões em `STREAMWORKS_TORRENT_DOWN_KBPS`, `_UP_KBPS` e `_CONNECTIONS`.
- [x] Resolver `infoHash` + `fileIdx` (+ `sources`) em URL interna; só o Control Room fala com o motor. `src/addon_torrent.py` e `GET /api/addons/torrent/<bilhete>/<nome>`, com bilhete HMAC e `Range` repassado.
- [x] Limpeza: tempo de vida do cache, um stream ativo por aparelho, parada ao fechar o player. Um torrent por aparelho, saída do motor depois de 15 min parado, e o motor larga o enxame 30 s depois do último leitor (`tests/test_addon_torrent.py`).
- [ ] Aviso de P2P (o IP do servidor entra no enxame) e opção de exigir VPN/egress específico. Aviso feito no servidor (`notice`) e no Hub. `STREAMWORKS_TORRENT_PROXY` passa um proxy ao motor, mas o efeito sobre o tráfego com os pares não foi medido, e não há trava que impeça o uso sem VPN. Falta o aviso no Android.
- [ ] Avaliar motor no Android (libtorrent4j) só depois de medido na caixa de 1 GB; registrar a decisão.

## Critérios de aceite

- [ ] Um torrent sintético servido por um tracker local toca com busca (seek) no Hub e na TV. No Hub (navegador), em 2026-12-12: vídeo H.264 de 60 s, tracker HTTP local e um semeador; tocou em 640×360 e, depois da busca para 45 s, seguiu tocando. O arquivo inteiro pela rota do Control Room teve o mesmo SHA-1 do original. Falta a TV.
- [x] Com o serviço desligado, streams P2P aparecem desabilitados com o motivo. `test_hub_keeps_torrent_disabled_without_a_running_engine`: sem motor configurado e com motor fora do ar.
- [ ] Memória e disco do serviço ficam dentro dos tetos num teste de 30 min.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).

2026-12-20: motor ligado no homelab (profile `torrent`, `STREAMWORKS_TORRENT_URL` no `.env`) e no Hub desktop (contêiner em `127.0.0.1:18090`), a pedido do dono. O primeiro torrent real mostrou um defeito: num torrent com uma imagem antes do vídeo (padrão do YTS), o player recebia a imagem. O motor numera os arquivos pela ordem do nome e o código somava 1 ao `fileIdx` do protocolo, que conta pela ordem do torrent. Corrigido: o nome do arquivo que o addon manda decide, o índice só vale quando aponta um vídeo, e no resto toca o maior vídeo (`test_the_file_name_from_the_addon_beats_the_index`). Como ligar está em [Addons](../../docs/integrations/addons.md#motor-de-torrent).
