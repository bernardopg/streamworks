---
id: ADD-08
title: "Motor de torrent no servidor: stream HTTP com Range"
status: To Do
assignee: bernardopg
parent: ADD-00
priority: Medium
milestone: M8
sprint: S11
tags: [addons, torrent, docker]
related_tasks: [ADD-07]
last_updated: 2026-12-09
---
## Descrição

Sem debrid, o servidor baixa o torrent em ordem e entrega HTTP com `Range`. Decisão e riscos em [addons.md](../../docs/architecture/addons.md#dependências-e-pré-requisitos).

## Passos de implementação

- [ ] Escolher e medir o motor (TorrServer ou libtorrent com um servidor HTTP fino) no homelab x86-64-v1 e na máquina de cálculo.
- [ ] Serviço próprio no compose, desligado por padrão (profile), com `mem_limit`, teto de disco e de banda, cache no SSD.
- [ ] Resolver `infoHash` + `fileIdx` (+ `sources`) em URL interna; só o Control Room fala com o motor.
- [ ] Limpeza: tempo de vida do cache, um stream ativo por aparelho, parada ao fechar o player.
- [ ] Aviso de P2P (o IP do servidor entra no enxame) e opção de exigir VPN/egress específico.
- [ ] Avaliar motor no Android (libtorrent4j) só depois de medido na caixa de 1 GB; registrar a decisão.

## Critérios de aceite

- [ ] Um torrent sintético servido por um tracker local toca com busca (seek) no Hub e na TV.
- [ ] Com o serviço desligado, streams P2P aparecem desabilitados com o motivo.
- [ ] Memória e disco do serviço ficam dentro dos tetos num teste de 30 min.

## Notas

Desenho, decisões e limites em [addons.md](../../docs/architecture/addons.md).
